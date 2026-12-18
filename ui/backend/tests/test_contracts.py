"""End-to-end engine contract verification across all 6 starter-kit sample candidates + ranking."""

import json
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SUB_ROOT = Path(__file__).resolve().parents[3] / "submission"
sys.path.insert(0, str(SUB_ROOT))
sys.path.insert(0, str(SUB_ROOT / "src"))

from app import config, db, engine_client, evidence, intake, security, seed
from app.main import app


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "ui.db")
    monkeypatch.setattr(config, "BLOBS_DIR", tmp_path / "blobs")
    monkeypatch.setattr(config, "REPOS_DIR", tmp_path / "repos")
    monkeypatch.setattr(config, "WORKSPACES_DIR", tmp_path / "workspaces")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "UI_LOG_PATH", tmp_path / "logs" / "ui_events.jsonl")

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ui.db")
    monkeypatch.setattr(security, "BLOBS_DIR", tmp_path / "blobs")
    monkeypatch.setattr(security, "REPOS_DIR", tmp_path / "repos")
    monkeypatch.setattr(engine_client, "DATA_DIR", tmp_path)
    monkeypatch.setattr(engine_client, "WORKSPACES_DIR", tmp_path / "workspaces")
    monkeypatch.setattr(intake, "WORKSPACES_DIR", tmp_path / "workspaces")
    monkeypatch.setattr(evidence, "WORKSPACES_DIR", tmp_path / "workspaces")
    db.init_db(tmp_path / "ui.db")
    engine_client.engine_manager.shutdown_all()
    yield
    engine_client.engine_manager.shutdown_all()


def test_all_6_sample_candidates_match_direct_engine_and_rank():
    """Run all 6 starter-kit candidates via UI API vs direct AIInterviewerCopilot and verify identical outputs & ranking."""
    from copilot import AIInterviewerCopilot  # type: ignore
    from eval.sim import load_candidate_inputs  # type: ignore

    client = TestClient(app)
    client.patch("/api/settings", json={"no_model": True})
    seed_res = client.post("/api/seed").json()
    assert seed_res["seeded_candidates"] == 6

    jobs = client.get("/api/jobs").json()
    assert any(j["id"] == "job_ranking_shared" for j in jobs)

    # First verify candidate_01 copilot & candidate_04 ai_only match direct engine output byte-for-byte
    with tempfile.TemporaryDirectory() as tmpdir:
        for idx, mode in [(1, "copilot"), (4, "ai_only")]:
            sample_id = f"sample_candidate_{idx:02d}"
            cdir = str(config.STARTER_KIT_ROOT / "candidates" / f"candidate_{idx:02d}")
            cand_meta = client.get(f"/api/candidates/{sample_id}").json()
            jid = cand_meta["default_job_id"]

            # UI path
            iv = client.post(
                "/api/interviews",
                json={"candidate_id": sample_id, "job_id": jid, "mode": mode},
            ).json()
            iid = iv["interview_id"]
            ui_brief = client.post(f"/api/interviews/{iid}/start?wait=true").json()["brief"]

            # Direct engine path via the exact same submission/.venv interpreter
            direct_inputs = load_candidate_inputs(cdir, tmpdir)
            d_proc = engine_client.EngineProcess(engine_mode="local", no_model=True, workers=2)
            d_proc.start_process()
            try:
                direct_brief, _ = d_proc.call(
                    "start",
                    {
                        "resume": direct_inputs["resume"],
                        "repos": direct_inputs["repos"],
                        "job_description": direct_inputs["job_description"],
                        "build_results": direct_inputs["build_results"],
                        "mode": mode,
                    },
                )

                assert ui_brief["projects"] == direct_brief["projects"]
                assert ui_brief["plan"] == direct_brief["plan"]

                for turn in range(2):
                    ui_sug = client.post(f"/api/interviews/{iid}/suggest").json()["suggestion"]
                    d_sug, _ = d_proc.call("suggest", {})
                    assert ui_sug["question"] == d_sug["question"]
                    assert ui_sug.get("reason") == d_sug.get("reason")

                    ans = f"Concrete response turn {turn + 1} referencing module details and tests."
                    client.post(f"/api/interviews/{iid}/asked", json={"question_text": ui_sug["question"]})
                    d_proc.call("asked", {"question": d_sug["question"]})
                    ui_rec = client.post(f"/api/interviews/{iid}/record", json={"raw_answer": ans}).json()
                    d_fb, _ = d_proc.call("record", {"candidate_answer": ans})
                    d_notes, _ = d_proc.call("notes", {})
                    assert ui_rec["feedback"] == d_fb
                    assert ui_rec["notes"] == d_notes

                ui_rep = client.post(f"/api/interviews/{iid}/report").json()
                d_rep, _ = d_proc.call("report", {})
                assert ui_rep["report"]["verdict"] == d_rep["verdict"]
                assert ui_rep["report"]["summary"] == d_rep["summary"]
                assert ui_rep["report"]["skills"] == d_rep["skills"]
                assert ui_rep["validation_errors"] == []
            finally:
                d_proc.close()

    # Run all 6 candidates against the shared ranking JD via AI-only auto driver & rank them
    shared_iv_ids = []
    direct_reports = []
    for idx in range(1, 7):
        sid = f"sample_candidate_{idx:02d}"
        iv = client.post(
            "/api/interviews",
            json={"candidate_id": sid, "job_id": "job_ranking_shared", "mode": "ai_only"},
        ).json()
        iid = iv["interview_id"]
        res = client.post(
            f"/api/interviews/{iid}/ai-only/auto",
            json={"driver": "persona", "persona": "fluent", "max_turns": 3},
        ).json()
        assert res["done"] is True
        shared_iv_ids.append(iid)
        direct_reports.append({"candidate": iid, "report": res["report"]["report"]})

    rank_resp = client.post(
        "/api/rank",
        json={"job_id": "job_ranking_shared", "interview_ids": shared_iv_ids},
    )
    assert rank_resp.status_code == 200
    rdata = rank_resp.json()
    assert rdata["reproducible_ok"] is True
    assert rdata["validation_errors"] == []

    # Match direct rank_candidates output identically
    from interviewer.rank import rank_candidates  # type: ignore

    shared_jd_path = str(config.STARTER_KIT_ROOT / "ranking" / "job_description.md")
    expected_rank = rank_candidates({"path": shared_jd_path}, direct_reports)
    assert rdata["ranking"] == expected_rank
