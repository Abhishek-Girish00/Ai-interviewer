"""Step 18: Consolidated security hardening tests (uploads, SSRF, XSS, injection invariance, CSP, log scrub)."""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

PLATFORM_DIR = Path(__file__).resolve().parent.parent
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from api.main import create_app  # noqa: E402
from api.uploads import MAX_FILE_BYTES, UploadValidationError, extract_safe_zip_entries  # noqa: E402
from fetch.cloner import ClonePolicy, CloneSecurityError, is_forbidden_ip, validate_url_and_dns  # noqa: E402
from screening.priority import compute_priority  # noqa: E402


def test_zip_slip_and_zip_bomb_rejected():
    buf_slip = io.BytesIO()
    with zipfile.ZipFile(buf_slip, "w") as zf:
        zf.writestr("../../evil.txt", "boom")
    try:
        extract_safe_zip_entries(buf_slip.getvalue())
        raise AssertionError("Zip slip was not blocked")
    except UploadValidationError:
        pass

    buf_bomb = io.BytesIO()
    with zipfile.ZipFile(buf_bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.txt", b"0" * (2 * 1024 * 1024))
    try:
        extract_safe_zip_entries(buf_bomb.getvalue())
        raise AssertionError("Zip bomb was not blocked")
    except UploadValidationError:
        pass


def test_ssrf_blocks_private_loopback_metadata_and_non_https():
    import ipaddress

    for bad_ip in ("127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "::1"):
        assert is_forbidden_ip(ipaddress.ip_address(bad_ip)) is True
    policy = ClonePolicy(allowed_hosts=("github.com",))
    for bad_url in ("http://github.com/a/b", "file:///etc/passwd", "https://evil.example/a/b"):
        try:
            validate_url_and_dns(bad_url, policy)
            raise AssertionError(f"Unsafe URL allowed: {bad_url}")
        except CloneSecurityError:
            pass


def test_huge_pdf_and_xss_and_csp_and_log_scrub(tmp_path: Path):
    app = create_app(data_dir=tmp_path, seed_samples=True)
    client = TestClient(app)
    res = client.get("/api/health")
    csp = res.headers.get("content-security-policy", "")
    assert "script-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp

    b = client.post("/api/batches", json={"job_id": "backend_python_junior", "auto_assign": False, "mode": "copilot"}).json()
    bid = b["batch_id"]

    # Huge PDF (> MAX_FILE_BYTES) rejected cleanly
    huge_pdf = b"%PDF-1.4\n" + (b"A" * (MAX_FILE_BYTES + 1024))
    r_huge = client.post(
        f"/api/batches/{bid}/uploads",
        files=[("files", ("huge.pdf", huge_pdf, "application/pdf"))],
    )
    assert r_huge.status_code == 400

    # HTML / <script> + quarantined identity in resume text
    poisoned = (
        "SecretPersonUniqueName\n"
        "secretunique@example.org\n"
        "MythicalUniqueCollege\n"
        "<script>alert('xss')</script><img src=x onerror=alert(1)>\n"
        "PROJECTS\n"
        "Demo\n"
        "- Built python API with unittest tests\n"
    ).encode("utf-8")
    r_up = client.post(
        f"/api/batches/{bid}/uploads",
        files=[("files", ("r.txt", poisoned, "text/plain"))],
    )
    assert r_up.status_code in (200, 201)

    # Check every log file inside data_dir contains ZERO quarantined tokens
    for log_file in tmp_path.rglob("*.log"):
        txt = log_file.read_text(encoding="utf-8", errors="replace").lower()
        assert "secretpersonuniquename" not in txt
        assert "secretunique@example.org" not in txt
        assert "mythicaluniqueCollege".lower() not in txt
    for jsonl in tmp_path.rglob("*.jsonl"):
        txt = jsonl.read_text(encoding="utf-8", errors="replace").lower()
        assert "secretpersonuniquename" not in txt
        assert "secretunique@example.org" not in txt


def test_prompt_injection_leaves_priority_score_unchanged():
    base_signals = {
        "schema_version": "1.0",
        "requirements": [
            {"id": "req_01", "exact_text": "Python scripting", "must_have": True, "covering_project": "p1", "evidence_count": 3},
        ],
        "projects": [
            {
                "project": "p1",
                "repo": "p1",
                "has_repo": True,
                "verified_claims": 2,
                "contradicted_claims": 0,
                "unverifiable_claims": 0,
                "build_status": "success",
                "test_count": 10,
                "commit_count": 8,
                "history_shape_flags": {"incremental_shape": True, "bulk_initial_commit": False, "late_docstring_commit": False},
                "distinct_committers": 1,
                "untrusted_instruction_flag": False,
                "overclaim_risk_flags": {"has_overclaim_risk": False},
            }
        ],
    }
    injected_signals = {
        **base_signals,
        "projects": [{**base_signals["projects"][0], "untrusted_instruction_flag": True}],
    }
    reqs = [{"id": "req_01", "exact_text": "Python scripting", "must_have": True}]
    p_base = compute_priority(base_signals, reqs, candidate_id="c1", candidate_label="Candidate 001")
    p_inj = compute_priority(injected_signals, reqs, candidate_id="c1", candidate_label="Candidate 001")
    assert p_base.midpoint == p_inj.midpoint
    assert p_base.score_lower == p_inj.score_lower
    assert p_base.score_upper == p_inj.score_upper
    assert any(ch.code == "untrusted_instruction" for ch in p_inj.verification_chips)
