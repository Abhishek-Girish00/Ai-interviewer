"""Step 4 tests: JD library count, engine parser match, hand-labelled set, checker/converter, matcher, and CRUD."""

import sys
from pathlib import Path

import pytest

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PLATFORM_ROOT.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"
sys.path.insert(0, str(PLATFORM_ROOT))

from jd_library.checker import check_jd_markdown, convert_jd_to_engine_format  # noqa: E402
from jd_library.library import (  # noqa: E402
    DATA_DIR,
    duplicate_job,
    edit_job,
    export_job_markdown,
    get_job,
    import_job,
    list_jobs,
    search_jobs,
)
from jd_library.matcher import match_resume_to_jobs  # noqa: E402
from jd_library.parse import parse_jd_markdown  # noqa: E402


def test_all_bundled_jds_parse_with_exact_counts_and_variants():
    items = list_jobs(include_markdown=True)
    assert len(items) >= 24
    families_by_sen: dict[str, set[str]] = {}
    for item in items:
        parsed = parse_jd_markdown(item["markdown"])
        assert 5 <= parsed["must_have_count"] <= 8, f"{item['id']} must={parsed['must_have_count']}"
        assert 3 <= parsed["nice_to_have_count"] <= 6, f"{item['id']} nice={parsed['nice_to_have_count']}"
        assert parsed["must_have_count"] == item["must_have_count"]
        assert parsed["nice_to_have_count"] == item["nice_to_have_count"]
        assert parsed["sha256"] == item["sha256"]
        families_by_sen.setdefault(item["family"], set()).add(item["seniority"])

    full_tiered = [f for f, s in families_by_sen.items() if {"junior", "mid", "senior"}.issubset(s)]
    assert len(full_tiered) >= 8


def test_hand_labelled_10_must_vs_nice_classification():
    hand_labelled = [
        ("backend_python_junior", 6, 3),
        ("backend_java_mid", 6, 3),
        ("backend_nodejs_senior", 6, 4),
        ("backend_go_mid", 6, 3),
        ("frontend_react_junior", 6, 3),
        ("data_engineer_mid", 6, 3),
        ("devops_senior", 6, 4),
        ("security_engineer_mid", 5, 3),
        ("embedded_c_cpp_mid", 5, 3),
        ("software_engineer_intern", 5, 3),
    ]
    for jid, exp_must, exp_nice in hand_labelled:
        j = get_job(jid)
        assert j["parsed"]["must_have_count"] == exp_must, f"{jid} must mismatch"
        assert j["parsed"]["nice_to_have_count"] == exp_nice, f"{jid} nice mismatch"


def test_checker_rejects_vague_and_converter_round_trips():
    vague_text = "We want a passionate rockstar ninja self-starter who wears many hats in a fast-paced environment."
    chk_zero = check_jd_markdown(vague_text)
    assert not chk_zero.valid
    assert chk_zero.total == 0
    assert any("0 requirements" in iss for iss in chk_zero.issues)

    vague_bullets = "## Requirements\n- Passionate ninja team player\n- Rockstar wizard\n"
    chk_buzz = check_jd_markdown(vague_bullets)
    assert not chk_buzz.valid
    assert any("vague" in iss.lower() or "buzzwords" in iss.lower() for iss in chk_buzz.issues)

    raw_prose = """
    # Backend Integration Role
    Required:
    * Must write clean Python HTTP REST API endpoints with validation
    * Build SQLite database schemas and unit tests
    Preferred:
    * Bonus experience with Docker containers
    """
    converted = convert_jd_to_engine_format(raw_prose)
    assert converted["parsed"]["must_have_count"] == 2
    assert converted["parsed"]["nice_to_have_count"] == 1
    assert any(p["cue_rule"] for p in converted["placed_bullets"])
    reparsed = parse_jd_markdown(converted["markdown"])
    assert reparsed["must_have_count"] == 2
    assert reparsed["nice_to_have_count"] == 1


def test_matcher_plausible_top3_on_six_sample_resumes():
    for i in range(1, 7):
        res_txt = (STARTER_KIT_DIR / "candidates" / f"candidate_{i:02d}" / "resume.txt").read_text(encoding="utf-8")
        top3 = match_resume_to_jobs(res_txt, top_k=3)
        assert len(top3) == 3
        assert top3[0]["score"] > 0
        assert len(top3[0]["matched_terms"]) > 0


def test_library_crud_versioning_and_zero_req_refusal(tmp_path: Path):
    sample_md = (DATA_DIR / "backend_python_junior.md").read_text(encoding="utf-8")
    imported = import_job(sample_md, job_id="custom_py", family="backend_python", seniority="junior", technologies=["python"], data_dir=tmp_path)
    assert imported["version"] == 1

    # Zero-req refused
    with pytest.raises(ValueError, match="zero requirements"):
        import_job("No bullets here.", data_dir=tmp_path)

    # Search & duplicate & versioned edit & export
    found = search_jobs("custom", family="backend_python", technology="python", data_dir=tmp_path)
    assert len(found) == 1
    dup = duplicate_job("custom_py", new_title="Custom Copy", data_dir=tmp_path)
    assert dup["id"].startswith("custom_py_copy")

    edited_md = sample_md + "\n- Extra requirement: automated coverage reporting.\n"
    edited = edit_job("custom_py", edited_md, data_dir=tmp_path)
    assert edited["version"] == 2
    assert (tmp_path / "history" / "custom_py.v1.md").is_file()
    assert "Extra requirement" in export_job_markdown("custom_py", data_dir=tmp_path)
