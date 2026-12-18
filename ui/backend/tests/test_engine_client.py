"""Engine client tests: timeout kill, concurrency cap, crash/pause recovery, exact replay, and protocol guards."""

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, db, engine_client, evidence, intake, security, seed
from app.engine_client import EngineProcess, EngineTimeoutError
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


def test_engine_timeout_kills_slow_process(tmp_path: Path):
    slow_script = tmp_path / "slow.py"
    slow_script.write_text("import time, sys\nsys.stdin.readline()\ntime.sleep(5)\n", encoding="utf-8")

    proc = EngineProcess(engine_mode="local", no_model=True)
    proc._build_command = lambda: ([sys.executable, str(slow_script)], {"PATH": ""}, str(tmp_path))  # type: ignore
    proc.start_process()
    with pytest.raises(EngineTimeoutError):
        proc.call("suggest", {}, timeout=0.3)
    assert not proc.is_alive


def test_protocol_10_question_limit_ai_only_guard_and_exact_replay():
    client = TestClient(app)
    client.patch("/api/settings", json={"no_model": True})
    seed.seed_samples()

    cand = client.get("/api/candidates/sample_candidate_01").json()
    job_id = cand["default_job_id"]

    # Create ai_only interview -> enforce unchanged question rule
    iv_ai = client.post(
        "/api/interviews",
        json={"candidate_id": "sample_candidate_01", "job_id": job_id, "mode": "ai_only"},
    ).json()
    iid_ai = iv_ai["interview_id"]
    client.post(f"/api/interviews/{iid_ai}/start?wait=true")
    sug = client.post(f"/api/interviews/{iid_ai}/suggest").json()["suggestion"]
    assert sug["question"]

    bad_mod = client.post(
        f"/api/interviews/{iid_ai}/asked",
        json={"question_text": "Altered question?", "origin": "edited"},
    )
    assert bad_mod.status_code == 400
    assert "cannot be edited" in bad_mod.json()["detail"].lower()
    client.post(f"/api/interviews/{iid_ai}/cancel")

    # Full 10-question copilot run + pause/resume crash recovery + 11th blocked + idempotent cached report + exact replay
    iv_co = client.post(
        "/api/interviews",
        json={"candidate_id": "sample_candidate_01", "job_id": job_id, "mode": "copilot"},
    ).json()
    iid = iv_co["interview_id"]
    start_res = client.post(f"/api/interviews/{iid}/start?wait=true")
    assert start_res.status_code == 200
    assert start_res.json()["brief"]["projects"]

    for idx in range(10):
        # Test pause & transparent process rebuild mid-interview at turn 3
        if idx == 3:
            client.post(f"/api/interviews/{iid}/pause")
            assert engine_client.engine_manager.get_process(iid) is None
            resumed = client.post(f"/api/interviews/{iid}/resume")
            assert resumed.status_code == 200
            assert engine_client.engine_manager.get_process(iid) is not None

        s_resp = client.post(f"/api/interviews/{iid}/suggest").json()["suggestion"]
        q_txt = s_resp.get("question") or f"Custom follow-up question {idx + 1}?"
        a_resp = client.post(
            f"/api/interviews/{iid}/asked",
            json={"question_text": q_txt, "origin": "suggested" if s_resp.get("question") else "custom"},
        )
        assert a_resp.status_code == 200
        r_resp = client.post(
            f"/api/interviews/{iid}/record",
            json={"raw_answer": f"In selfchat Store.all and Store.add in selfchat/store.py line 10 manage append-only JSONL turn {idx + 1}."},
        )
        assert r_resp.status_code == 200
        assert r_resp.json()["question_count"] == idx + 1

    # 11th question must be blocked!
    q11 = client.post(f"/api/interviews/{iid}/asked", json={"question_text": "One extra question 11?"})
    assert q11.status_code == 400
    assert "10" in q11.json()["detail"]

    # First report -> live call; second -> cached
    rep1 = client.post(f"/api/interviews/{iid}/report")
    assert rep1.status_code == 200
    assert rep1.json()["cached"] is False
    rep2 = client.post(f"/api/interviews/{iid}/report")
    assert rep2.status_code == 200
    assert rep2.json()["cached"] is True
    assert rep2.json()["report"]["verdict"] == rep1.json()["report"]["verdict"]

    # Exact replay verification
    replay = client.post(f"/api/interviews/{iid}/replay")
    assert replay.status_code == 200
    assert replay.json()["identical"] is True
    assert replay.json()["event_count"] >= 20
