"""Unit & API security tests: magic bytes, zip slip/bomb, git validation, path traversal, blind mode, and mixed JD block."""

import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import config, db, security
from app.main import app


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch):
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
    from app import engine_client, intake, evidence

    monkeypatch.setattr(engine_client, "DATA_DIR", tmp_path)
    monkeypatch.setattr(engine_client, "WORKSPACES_DIR", tmp_path / "workspaces")
    monkeypatch.setattr(intake, "WORKSPACES_DIR", tmp_path / "workspaces")
    monkeypatch.setattr(evidence, "WORKSPACES_DIR", tmp_path / "workspaces")
    db.init_db(tmp_path / "ui.db")
    yield


def test_magic_bytes_rejects_fake_pdf_and_zip():
    with pytest.raises(security.UploadValidationError):
        security.verify_magic_bytes("resume_pdf", "bad.pdf", b"not a real pdf binary")
    with pytest.raises(security.UploadValidationError):
        security.verify_magic_bytes("repo_zip", "bad.zip", b"not a zip archive")
    with pytest.raises(security.UploadValidationError):
        security.verify_magic_bytes("resume_text", "bad.exe", b"hello")


def test_zip_slip_and_symlink_blocked(tmp_path: Path):
    zpath = tmp_path / "slip.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("../escape.txt", "pwned")
    with pytest.raises(security.UploadValidationError, match="Path traversal"):
        security.safe_extract_zip(zpath, tmp_path / "out1")

    zsym = tmp_path / "sym.zip"
    with zipfile.ZipFile(zsym, "w") as zf:
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = (0o120777) << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(security.UploadValidationError, match="[Ss]ymlink"):
        security.safe_extract_zip(zsym, tmp_path / "out2")


def test_zip_bomb_file_count_and_size_caps(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(security, "MAX_ZIP_FILES", 3)
    zmany = tmp_path / "many.zip"
    with zipfile.ZipFile(zmany, "w") as zf:
        for i in range(5):
            zf.writestr(f"f{i}.txt", "x")
    with pytest.raises(security.UploadValidationError, match="exceeding limit"):
        security.safe_extract_zip(zmany, tmp_path / "out_many")

    monkeypatch.setattr(security, "MAX_ZIP_FILES", 100)
    monkeypatch.setattr(security, "MAX_ZIP_UNCOMPRESSED_BYTES", 50)
    zbig = tmp_path / "big.zip"
    with zipfile.ZipFile(zbig, "w") as zf:
        zf.writestr("a.txt", "A" * 100)
    with pytest.raises(security.UploadValidationError, match="uncompressed"):
        security.safe_extract_zip(zbig, tmp_path / "out_big")


def test_bad_uploads_and_blind_mode_and_pii_log_scrubbing():
    client = TestClient(app)
    c = client.post("/api/candidates", json={"real_name": "Alice SecretName"}).json()
    assert c["real_name"] is None
    assert c["visible_name"].startswith("Candidate ")

    # Bad PDF magic bytes rejected via HTTP 400
    resp = client.post(
        f"/api/candidates/{c['id']}/uploads",
        data={"kind": "resume_pdf"},
        files={"file": ("resume.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
    )
    assert resp.status_code == 400

    # Bad bundle rejected cleanly
    resp_b = client.post(
        f"/api/candidates/{c['id']}/uploads",
        data={"kind": "repo_bundle", "repo_name": "badrepo"},
        files={"file": ("bad.bundle", b"not-a-git-bundle", "application/octet-stream")},
    )
    assert resp_b.status_code == 400

    # Blind toggle shows real_name only when off
    client.patch("/api/settings", json={"blind_mode": False})
    c_unblind = client.get(f"/api/candidates/{c['id']}").json()
    assert c_unblind["visible_name"] == "Alice SecretName"
    client.patch("/api/settings", json={"blind_mode": True})

    # PII scrubbing in logs
    config.write_ui_log("test_event", real_name="Alice SecretName", raw_answer="secret", safe_field="ok")
    log_txt = config.UI_LOG_PATH.read_text(encoding="utf-8")
    assert "Alice SecretName" not in log_txt
    assert "safe_field" in log_txt


def test_sanitize_engine_text_and_csp_headers():
    txt, modified, trunc = security.sanitize_engine_text("hello\x00world\x07!")
    assert modified is True
    assert trunc is not None and "control characters" in trunc.lower()
    assert txt == "helloworld!"

    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    csp = res.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "object-src 'none'" in csp


def test_mixed_jd_ranking_blocked():
    client = TestClient(app)
    j1 = client.post("/api/jobs", json={"title": "JD1", "markdown_text": "# Role\n## Requirements\n- Python"}).json()["id"]
    j2 = client.post("/api/jobs", json={"title": "JD2", "markdown_text": "# Role\n## Requirements\n- Rust"}).json()["id"]
    c1 = client.post("/api/candidates", json={}).json()["id"]
    c2 = client.post("/api/candidates", json={}).json()["id"]
    client.post(f"/api/candidates/{c1}/uploads", data={"kind": "resume_text", "text_content": "PROJECTS\n- Demo"})
    client.post(f"/api/candidates/{c2}/uploads", data={"kind": "resume_text", "text_content": "PROJECTS\n- Demo"})
    iv1 = client.post("/api/interviews", json={"candidate_id": c1, "job_id": j1, "mode": "copilot"}).json()["interview_id"]
    iv2 = client.post("/api/interviews", json={"candidate_id": c2, "job_id": j2, "mode": "copilot"}).json()["interview_id"]

    resp = client.post("/api/rank", json={"job_id": j1, "interview_ids": [iv1, iv2]})
    assert resp.status_code == 400
    assert "different job descriptions" in resp.json()["detail"].lower()
