"""Step 11 tests: FastAPI contract, security headers, upload validation, call order, and 10-question block."""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

PLATFORM_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = PLATFORM_DIR.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from api.main import create_app, export_openapi_schema  # noqa: E402
from fetch.store import make_tree_writable  # noqa: E402


def _make_candidates_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx in range(1, 7):
            cdir = STARTER_KIT_DIR / "candidates" / f"candidate_{idx:02d}"
            for f in cdir.rglob("*"):
                if f.is_file():
                    rel = f.relative_to(STARTER_KIT_DIR / "candidates")
                    zf.write(f, arcname=rel.as_posix())
    return buf.getvalue()


def test_openapi_schema_generation_and_security_headers(tmp_path: Path):
    schema_out = tmp_path / "openapi.json"
    export_openapi_schema(schema_out)
    schema = json.loads(schema_out.read_text(encoding="utf-8"))
    paths = set(schema.get("paths", {}).keys())
    for expected in (
        "/api/jobs",
        "/api/batches",
        "/api/batches/{batch_id}/uploads",
        "/api/batches/{batch_id}/priority",
        "/api/interviews/start",
        "/api/interviews/{interview_id}/suggest",
        "/api/interviews/{interview_id}/asked",
        "/api/interviews/{interview_id}/record",
        "/api/interviews/{interview_id}/notes",
        "/api/interviews/{interview_id}/report",
        "/api/evidence/code",
        "/api/evidence/commit",
        "/api/evidence/build",
        "/api/evidence/answer",
        "/api/rankings",
    ):
        assert expected in paths

    data_dir = tmp_path / "data"
    try:
        with TestClient(create_app(data_dir=data_dir, seed_samples=False)) as client:
            resp = client.get("/api/health")
            assert resp.status_code == 200
            csp = resp.headers["content-security-policy"]
            assert "script-src 'self'" in csp
            assert "'unsafe-inline'" not in csp.split("style-src")[0]
            assert resp.headers["x-content-type-options"] == "nosniff"
            assert resp.headers["x-frame-options"] == "DENY"
            assert resp.json()["default_bind"] == "127.0.0.1"
    finally:
        make_tree_writable(data_dir / "repo_store")


def test_upload_validation_blocks_bad_magic_zip_slip_and_zip_bomb(tmp_path: Path):
    data_dir = tmp_path / "data"
    try:
        with TestClient(create_app(data_dir=data_dir, seed_samples=False)) as client:
            b = client.post("/api/batches", json={"job_id": "starter-kit-default", "mode": "copilot"})
            assert b.status_code == 200
            bid = b.json()["batch_id"]

            # 1. PE executable disguised as .txt
            r1 = client.post(
                f"/api/batches/{bid}/uploads",
                files=[("files", ("evil.txt", b"MZ\x90\x00hello", "text/plain"))],
            )
            assert r1.status_code == 400

            # 2. Bad PDF magic
            r2 = client.post(
                f"/api/batches/{bid}/uploads",
                files=[("files", ("fake.pdf", b"NOTAPDF_12345", "application/pdf"))],
            )
            assert r2.status_code == 400

            # 3. Zip Slip traversal
            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr("../../outside.txt", "PROJECTS\nhack\n")
            r3 = client.post(
                f"/api/batches/{bid}/uploads",
                files=[("files", ("slip.zip", zbuf.getvalue(), "application/zip"))],
            )
            assert r3.status_code == 400
            assert "traversal" in r3.json()["detail"].lower() or "zip slip" in r3.json()["detail"].lower()

            # 4. Zip bomb (highly compressible > 50:1 over > 1 MiB)
            zbuf_bomb = io.BytesIO()
            with zipfile.ZipFile(zbuf_bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("huge.txt", b"A" * (2 * 1024 * 1024))
            r4 = client.post(
                f"/api/batches/{bid}/uploads",
                files=[("files", ("bomb.zip", zbuf_bomb.getvalue(), "application/zip"))],
            )
            assert r4.status_code == 400
            assert "ratio" in r4.json()["detail"].lower()
    finally:
        make_tree_writable(data_dir / "repo_store")


def test_api_contract_six_samples_call_order_11th_question_block_and_ranking(tmp_path: Path):
    data_dir = tmp_path / "data"
    zip_bytes = _make_candidates_zip()
    try:
        with TestClient(create_app(data_dir=data_dir, seed_samples=True)) as client:
            # Verify library & blind setting defaults
            jobs_res = client.get("/api/jobs").json()
            assert jobs_res["total"] >= 40
            assert client.get("/api/settings").json()["blind_mode"] is True

            # Create batch, upload zip of 6 samples, run synchronously
            b_res = client.post("/api/batches", json={"job_id": "starter-kit-default", "mode": "copilot"})
            assert b_res.status_code == 200
            bid = b_res.json()["batch_id"]

            up = client.post(
                f"/api/batches/{bid}/uploads",
                files=[("files", ("six_samples.zip", zip_bytes, "application/zip"))],
            )
            assert up.status_code == 200
            assert up.json()["uploaded"] == 6

            started = client.post(f"/api/batches/{bid}/start?sync=true")
            assert started.status_code == 200
            assert started.json()["status"] == "completed"

            # Check SSE snapshot cleanly
            sse = client.get(f"/api/batches/{bid}/events?once=true")
            assert sse.status_code == 200
            assert "event: snapshot" in sse.text

            # Priority list & blind enforcement
            prio = client.get(f"/api/batches/{bid}/priority").json()["entries"]
            assert len(prio) == 6
            assert all(e["identity"] is None for e in prio)

            # Evidence endpoints (server-side opaque IDs)
            top_cid = prio[0]["candidate_id"]
            cand_detail = client.get(f"/api/candidates/{top_cid}").json()
            first_repo = next(r["name"] for r in cand_detail["repos"] if r["matched"])

            ev_code = client.get("/api/evidence/code", params={"candidate_id": top_cid, "repo": first_repo, "file": "README.md"}).json()
            assert ev_code["found"] is True
            assert ev_code["branch"] == "main"
            ev_missing_q = client.get(
                "/api/evidence/code",
                params={"candidate_id": top_cid, "repo": first_repo, "file": "README.md", "quote": "NONEXISTENT_SNIPPET_XYZ"},
            ).json()
            assert ev_missing_q["quote_matched"] is False
            assert ev_missing_q["error_chip"] is not None

            ev_traversal = client.get("/api/evidence/code", params={"candidate_id": top_cid, "repo": first_repo, "file": "../../etc/passwd"}).json()
            assert ev_traversal["found"] is False

            assert client.get("/api/evidence/commit", params={"candidate_id": top_cid, "repo": first_repo}).json()["found"] is True
            assert client.get("/api/evidence/build", params={"candidate_id": top_cid, "repo": first_repo}).json()["found"] is True
            assert client.get("/api/evidence/resume", params={"candidate_id": top_cid}).json()["found"] is True
            assert client.get("/api/evidence/job_description", params={"job_id": "starter-kit-default"}).json()["found"] is True

            # Start Interview #1 -> verify strict call order rejections + 10-question max + 11th blocked!
            iv1_resp = client.post("/api/interviews/start", json={"candidate_id": top_cid, "mode": "copilot", "answer_source": "human"})
            assert iv1_resp.status_code == 200
            iv1 = iv1_resp.json()["interview"]
            iv1_id = iv1["interview_id"]
            portal_token = iv1["portal_token"]
            assert portal_token

            # Candidate Portal hides brief, notes, and verdict
            portal_view = client.get(f"/api/portal/{portal_token}").json()
            assert "brief" not in portal_view
            assert "verdict" not in portal_view
            assert "latest_notes" not in portal_view

            # Wrong order before suggest: asked / record / notes must fail with 409
            assert client.post(f"/api/interviews/{iv1_id}/asked", json={"question": "early?"}).status_code == 409
            assert client.post(f"/api/interviews/{iv1_id}/record", json={"candidate_answer": "ans"}).status_code == 409
            assert client.post(f"/api/interviews/{iv1_id}/notes").status_code == 409

            for turn in range(1, 11):
                sug = client.post(f"/api/interviews/{iv1_id}/suggest")
                assert sug.status_code == 200
                qtext = sug.json()["suggestion"]["question"]
                assert qtext

                # Wrong order: cannot call suggest again or record before asked
                assert client.post(f"/api/interviews/{iv1_id}/suggest").status_code == 409
                assert client.post(f"/api/interviews/{iv1_id}/record", json={"candidate_answer": "early"}).status_code == 409

                asked = client.post(f"/api/interviews/{iv1_id}/asked", json={"question": qtext})
                assert asked.status_code == 200
                assert asked.json()["interview"]["question_count"] == turn

                # Wrong order: cannot call notes before record
                assert client.post(f"/api/interviews/{iv1_id}/notes").status_code == 409

                rec = client.post(f"/api/interviews/{iv1_id}/record", json={"candidate_answer": "Detailed project explanation with symbols."})
                assert rec.status_code == 200
                notes = client.post(f"/api/interviews/{iv1_id}/notes")
                assert notes.status_code == 200

            # Attempting an 11th suggest OR 11th asked is strictly blocked!
            s11 = client.post(f"/api/interviews/{iv1_id}/suggest")
            assert s11.status_code in (400, 409)
            a11 = client.post(f"/api/interviews/{iv1_id}/asked", json={"question": "Eleventh?"})
            assert a11.status_code == 400

            # Report succeeds and answer evidence resolves!
            rep1 = client.post(f"/api/interviews/{iv1_id}/report")
            assert rep1.status_code == 200
            assert rep1.json()["report"]["verdict"] in ("Author", "Inconclusive", "Not Author")
            assert client.get("/api/evidence/answer", params={"interview_id": iv1_id, "turn": 1}).json()["found"] is True

            # Interview #2 in ai_only simulated mode -> test verbatim check + ranking + mixed-JD block
            cid2 = prio[1]["candidate_id"]
            iv2_resp = client.post("/api/interviews/start", json={"candidate_id": cid2, "mode": "ai_only", "answer_source": "simulated"})
            iv2_id = iv2_resp.json()["interview"]["interview_id"]
            s2 = client.post(f"/api/interviews/{iv2_id}/suggest").json()["suggestion"]
            bad_ai_ask = client.post(f"/api/interviews/{iv2_id}/asked", json={"question": "Edited custom question?"})
            assert bad_ai_ask.status_code == 400
            assert client.post(f"/api/interviews/{iv2_id}/asked", json={"question": s2["question"]}).status_code == 200
            assert client.post(f"/api/interviews/{iv2_id}/record", json={"candidate_answer": "Ans"}).status_code == 200
            assert client.post(f"/api/interviews/{iv2_id}/notes").status_code == 200
            # Run 1 simulated step too
            sim_res = client.post(f"/api/interviews/{iv2_id}/simulate-step", json={"persona_id": "A_genuine_fluent"})
            assert sim_res.status_code == 200
            rep2 = client.post(f"/api/interviews/{iv2_id}/report")
            assert rep2.status_code == 200

            # Rank 2 finished interviews -> reproducible!
            rk = client.post(
                "/api/rankings",
                json={"job_id": "starter-kit-default", "interview_ids": [iv1_id, iv2_id], "batch_id": bid},
            )
            assert rk.status_code == 200
            assert rk.json()["ranking"]["reproducible"] is True
            assert len(rk.json()["ranking"]["ranking"]) == 2

            # Mixed JD blocked cleanly
            other_job_id = next(j["job_id"] for j in jobs_res["jobs"] if j["job_id"] != "starter-kit-default")
            bad_rk = client.post(
                "/api/rankings",
                json={"job_id": other_job_id, "interview_ids": [iv1_id, iv2_id], "batch_id": bid},
            )
            assert bad_rk.status_code == 400

            # Combined view shows both without merging numbers
            comb = client.get("/api/rankings/combined", params={"batch_id": bid}).json()
            assert comb["numbers_merged"] is False
            assert len(comb["interviewed_final_order"]) == 2
            assert len(comb["awaiting_interview_priority_order"]) == 4

            # Exports work (json, csv, markdown)
            assert client.get(f"/api/exports/{bid}?format=json").status_code == 200
            assert "candidate_label" in client.get(f"/api/exports/{bid}?format=csv").text
            assert "## Interview Priority" in client.get(f"/api/exports/{bid}?format=markdown").text
    finally:
        make_tree_writable(data_dir / "repo_store")
