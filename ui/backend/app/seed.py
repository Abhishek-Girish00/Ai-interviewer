"""Seed the database with the 6 starter-kit sample candidates and job descriptions."""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

from .config import STARTER_KIT_ROOT, ensure_data_dirs
from .db import get_conn, new_id, next_candidate_label
from .intake import extract_resume_pdf_text, parse_jd_requirements
from .security import ingest_repository_source, store_content_addressed_blob


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def seed_samples() -> Dict[str, Any]:
    """Idempotently load starter-kit/ranking/job_description.md and candidate_01..candidate_06."""
    ensure_data_dirs()
    created_jobs = 0
    created_candidates = 0
    seeded_ids: List[str] = []

    with get_conn() as conn:
        # 1. Seed shared ranking JD first
        ranking_jd_path = STARTER_KIT_ROOT / "ranking" / "job_description.md"
        jd_hash_to_id: Dict[str, str] = {}

        for row in conn.execute("SELECT id, stored_path FROM jobs").fetchall():
            p = Path(row["stored_path"])
            if p.is_file():
                jd_hash_to_id[_sha256_text(p.read_text(encoding="utf-8", errors="replace"))] = row["id"]

        if ranking_jd_path.is_file():
            jd_text = ranking_jd_path.read_text(encoding="utf-8", errors="replace")
            jd_h = _sha256_text(jd_text)
            if jd_h not in jd_hash_to_id:
                blob_path, sha, size = store_content_addressed_blob(
                    "job_description", "ranking_job_description.md", jd_text.encode("utf-8")
                )
                parsed = parse_jd_requirements(jd_text)
                job_id = "job_ranking_shared"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO jobs(id, title, source_filename, stored_path, parsed_requirements, created_at)
                    VALUES (?, ?, ?, ?, ?, strftime('%s','now'))
                    """,
                    (
                        job_id,
                        "Junior Python / Backend Developer (Shared Ranking JD)",
                        "ranking/job_description.md",
                        str(blob_path),
                        json.dumps(parsed),
                    ),
                )
                jd_hash_to_id[jd_h] = job_id
                created_jobs += 1

        # 2. Seed candidates 01..06
        cands_root = STARTER_KIT_ROOT / "candidates"
        for idx in range(1, 7):
            sample_key = f"candidate_{idx:02d}"
            cdir = cands_root / sample_key
            cjson_path = cdir / "candidate.json"
            if not cjson_path.is_file():
                continue

            cj = json.loads(cjson_path.read_text(encoding="utf-8"))
            cand_id = f"sample_{sample_key}"
            seeded_ids.append(cand_id)

            existing = conn.execute("SELECT id FROM candidates WHERE id = ?", (cand_id,)).fetchone()
            if existing is not None:
                continue

            # Job description for this candidate (shared if identical content)
            c_jd_file = cdir / str(cj.get("job_description") or "job_description.md")
            cand_job_id = jd_hash_to_id.get(_sha256_text(ranking_jd_path.read_text(encoding="utf-8"))) if ranking_jd_path.is_file() else ""
            if c_jd_file.is_file():
                c_jd_text = c_jd_file.read_text(encoding="utf-8", errors="replace")
                c_jd_h = _sha256_text(c_jd_text)
                if c_jd_h in jd_hash_to_id:
                    cand_job_id = jd_hash_to_id[c_jd_h]
                else:
                    blob_path, sha, size = store_content_addressed_blob(
                        "job_description", f"{sample_key}_job_description.md", c_jd_text.encode("utf-8")
                    )
                    parsed = parse_jd_requirements(c_jd_text)
                    new_jid = f"job_{sample_key}"
                    first_line = next((ln.lstrip("# ").strip() for ln in c_jd_text.splitlines() if ln.strip()), sample_key)
                    conn.execute(
                        """
                        INSERT INTO jobs(id, title, source_filename, stored_path, parsed_requirements, created_at)
                        VALUES (?, ?, ?, ?, ?, strftime('%s','now'))
                        """,
                        (
                            new_jid,
                            f"{first_line[:60]} ({sample_key})",
                            f"{sample_key}/job_description.md",
                            str(blob_path),
                            json.dumps(parsed),
                        ),
                    )
                    jd_hash_to_id[c_jd_h] = new_jid
                    cand_job_id = new_jid
                    created_jobs += 1

            display_label = f"Candidate {idx:03d}"
            exists_lbl = conn.execute("SELECT 1 FROM candidates WHERE display_label = ?", (display_label,)).fetchone()
            if exists_lbl:
                display_label = next_candidate_label(conn)

            conn.execute(
                """
                INSERT INTO candidates(id, display_label, real_name, created_at)
                VALUES (?, ?, ?, strftime('%s','now'))
                """,
                (cand_id, display_label, f"Sample Profile ({sample_key})"),
            )
            created_candidates += 1

            # Resume text + PDF
            res_info = cj.get("resume") or {}
            res_pdf_rel = res_info.get("pdf")
            res_txt_rel = res_info.get("text")
            res_txt_bytes = b""
            if res_txt_rel and (cdir / res_txt_rel).is_file():
                res_txt_bytes = (cdir / res_txt_rel).read_bytes()
            elif res_pdf_rel and (cdir / res_pdf_rel).is_file():
                extracted = extract_resume_pdf_text(cdir / res_pdf_rel)
                res_txt_bytes = extracted["text"].encode("utf-8")

            if res_pdf_rel and (cdir / res_pdf_rel).is_file():
                pdf_bytes = (cdir / res_pdf_rel).read_bytes()
                pdf_path, pdf_sha, pdf_size = store_content_addressed_blob(
                    "resume_pdf", f"{sample_key}_resume.pdf", pdf_bytes
                )
                conn.execute(
                    """
                    INSERT INTO uploads(id, candidate_id, kind, original_filename, stored_path, sha256, size, meta_json, created_at)
                    VALUES (?, ?, 'resume_pdf', ?, ?, ?, ?, '{}', strftime('%s','now'))
                    """,
                    (new_id("up"), cand_id, f"{sample_key}_resume.pdf", str(pdf_path), pdf_sha, pdf_size),
                )

            if res_txt_bytes:
                txt_path, txt_sha, txt_size = store_content_addressed_blob(
                    "resume_text", f"{sample_key}_resume.txt", res_txt_bytes
                )
                conn.execute(
                    """
                    INSERT INTO uploads(id, candidate_id, kind, original_filename, stored_path, sha256, size, meta_json, created_at)
                    VALUES (?, ?, 'resume_text', ?, ?, ?, ?, ?, strftime('%s','now'))
                    """,
                    (
                        new_id("up"),
                        cand_id,
                        f"{sample_key}_resume.txt",
                        str(txt_path),
                        txt_sha,
                        txt_size,
                        json.dumps({"default_job_id": cand_job_id, "sample_key": sample_key}),
                    ),
                )

            # Git bundle repos
            for r in cj.get("repos") or []:
                bundle_file = cdir / str(r.get("bundle") or "")
                if not bundle_file.is_file():
                    continue
                ingested = ingest_repository_source(
                    source_kind="bundle",
                    repo_name=str(r.get("name") or bundle_file.stem),
                    raw_bytes=bundle_file.read_bytes(),
                    original_filename=bundle_file.name,
                )
                meta = {
                    "repo_name": ingested["repo_name"],
                    "default_branch": ingested.get("default_branch", "main"),
                    "branches": ingested.get("branches", ["main"]),
                    "url": r.get("url") or "",
                }
                conn.execute(
                    """
                    INSERT INTO uploads(id, candidate_id, kind, original_filename, stored_path, sha256, size, meta_json, created_at)
                    VALUES (?, ?, 'repo', ?, ?, ?, ?, ?, strftime('%s','now'))
                    """,
                    (
                        new_id("up"),
                        cand_id,
                        bundle_file.name,
                        ingested["stored_path"],
                        ingested["sha256"],
                        ingested["blob_size"],
                        json.dumps(meta),
                    ),
                )

            # Build results + logs
            staged_builds: List[Dict[str, Any]] = []
            for b in cj.get("build_results") or []:
                b_log_file = cdir / str(b.get("build_log") or "")
                r_log_file = cdir / str(b.get("run_output") or "") if b.get("run_output") else None
                b_blob = ""
                r_blob = ""
                if b_log_file.is_file():
                    bp, _, _ = store_content_addressed_blob("build_log", f"{sample_key}_{b['repo']}_build.log", b_log_file.read_bytes())
                    b_blob = str(bp)
                if r_log_file and r_log_file.is_file():
                    rp, _, _ = store_content_addressed_blob("build_log", f"{sample_key}_{b['repo']}_run.log", r_log_file.read_bytes())
                    r_blob = str(rp)
                staged_builds.append({
                    "repo": b["repo"],
                    "command": b.get("build_command") or b.get("command") or "",
                    "status": b.get("status") or "success",
                    "exit_code": int(b.get("build_exit_code") if b.get("build_exit_code") is not None else 0),
                    "build_log_path": b_blob,
                    "run_output_path": r_blob,
                })

            b_meta_bytes = json.dumps({"builds": staged_builds}, indent=2).encode("utf-8")
            bp_meta, bm_sha, bm_size = store_content_addressed_blob("build_config", f"{sample_key}_builds.json", b_meta_bytes)
            conn.execute(
                """
                INSERT INTO uploads(id, candidate_id, kind, original_filename, stored_path, sha256, size, meta_json, created_at)
                VALUES (?, ?, 'build_config', ?, ?, ?, ?, ?, strftime('%s','now'))
                """,
                (
                    new_id("up"),
                    cand_id,
                    f"{sample_key}_builds.json",
                    str(bp_meta),
                    bm_sha,
                    bm_size,
                    json.dumps({"builds": staged_builds, "default_job_id": cand_job_id}),
                ),
            )

    return {
        "seeded_candidates": created_candidates,
        "created_jobs": created_jobs,
        "sample_ids": seeded_ids,
    }


if __name__ == "__main__":
    from .db import init_db

    init_db()
    print(json.dumps(seed_samples(), indent=2))
