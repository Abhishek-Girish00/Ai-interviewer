"""Step 5 tests: 40+ link normalization cases, 6-sample engine agreement, no-text PDF, identity isolation, overrides."""

import json
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PLATFORM_ROOT.parent
STARTER_KIT_DIR = PROJECT_ROOT / "starter-kit"
SUBMISSION_SRC = PROJECT_ROOT / "submission" / "src"

sys.path.insert(0, str(PLATFORM_ROOT))
sys.path.insert(0, str(SUBMISSION_SRC))

from extract.identity import assign_candidate_labels, extract_identity  # noqa: E402
from extract.links import extract_links  # noqa: E402
from extract.profile import apply_manual_override, extract_resume_profile  # noqa: E402
from extract.text import extract_resume_text  # noqa: E402


@pytest.mark.parametrize(
    ("raw_text", "expected_url"),
    [
        ("https://github.com/alice/app", "https://github.com/alice/app"),
        ("http://github.com/alice/app", "https://github.com/alice/app"),
        ("https://www.github.com/alice/app", "https://github.com/alice/app"),
        ("github.com/alice/app", "https://github.com/alice/app"),
        ("www.github.com/alice/app", "https://github.com/alice/app"),
        ("https://github.com/alice/app.git", "https://github.com/alice/app"),
        ("https://github.com/alice/app/", "https://github.com/alice/app"),
        ("https://github.com/alice/app/tree/main", "https://github.com/alice/app"),
        ("https://github.com/alice/app/tree/main/src/index.ts", "https://github.com/alice/app"),
        ("https://github.com/alice/app/blob/master/README.md", "https://github.com/alice/app"),
        ("https://github.com/alice/app/issues/42", "https://github.com/alice/app"),
        ("https://github.com/alice/app/pulls", "https://github.com/alice/app"),
        ("https://github.com/alice/app.", "https://github.com/alice/app"),
        ("https://github.com/alice/app,", "https://github.com/alice/app"),
        ("(https://github.com/alice/app)", "https://github.com/alice/app"),
        ("[Code](https://github.com/alice/app)", "https://github.com/alice/app"),
        ("[Code](https://github.com/alice/app/tree/v2);", "https://github.com/alice/app"),
        ("git@github.com:alice/app.git", "https://github.com/alice/app"),
        ("ssh://git@github.com/alice/app.git", "https://github.com/alice/app"),
        ("https://github.com/alice/\nmy-app", "https://github.com/alice/my-app"),
        ("https://github.com/alice/my-\napp", "https://github.com/alice/my-app"),
        ("GitHub: alice/app", "https://github.com/alice/app"),
        ("GitHub - alice/app", "https://github.com/alice/app"),
        ("GitHub repo: alice/app", "https://github.com/alice/app"),
        ("https://gitlab.com/bob/service", "https://gitlab.com/bob/service"),
        ("www.gitlab.com/bob/service.git", "https://gitlab.com/bob/service"),
        ("https://gitlab.com/bob/service/-/tree/main", "https://gitlab.com/bob/service"),
        ("GitLab: bob/service", "https://gitlab.com/bob/service"),
        ("https://bitbucket.org/team/tool", "https://bitbucket.org/team/tool"),
        ("www.bitbucket.org/team/tool.git", "https://bitbucket.org/team/tool"),
        ("Bitbucket: team/tool", "https://bitbucket.org/team/tool"),
        ("https://gitforge.example/puii-chhangte/selfchat", "https://gitforge.example/puii-chhangte/selfchat"),
        ("gitforge.example/u/proj.git", "https://gitforge.example/u/proj"),
        ("See github.com/a-b/c_d.1!", "https://github.com/a-b/c_d.1"),
        ("git://github.com/org/lib-x.git", "https://github.com/org/lib-x"),
        ("https://github.com/org/lib_y/releases/tag/v1.0", "https://github.com/org/lib_y"),
        ("https://untrusted.bad/alice/app", None),
        ("Built and/or deployed with src/main.py", None),
        ("Visit https://github.com/explore for trending", None),
        ("Simple text with zero URLs here.", None),
    ],
)
def test_40_plus_link_extraction_cases(raw_text: str, expected_url):
    links = extract_links(raw_text)
    if expected_url is None:
        assert links == []
    else:
        assert len(links) >= 1
        assert links[0].normalized_url == expected_url


def test_pdf_annotations_and_no_text_pdf_needs_ocr(tmp_path: Path):
    # Minimal valid 1-page blank PDF with no text operators -> pdftotext/pypdf yields empty -> needs_ocr=True
    blank_pdf = tmp_path / "scan.pdf"
    blank_pdf.write_bytes(
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
        b"3 0 obj<</Type/Page/MediaBox[0 0 100 100]/Parent 2 0 R>>endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000056 00000 n \n0000000113 00000 n \n"
        b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n182\n%%EOF\n"
    )
    res = extract_resume_text(pdf_path=blank_pdf)
    assert res.needs_ocr is True

    # PDF URI annotations test cleanly picked up even if absent in plain text
    links = extract_links("Project Alpha", annotations=["https://github.com/anno/repo/tree/main"])
    assert len(links) == 1
    assert links[0].source == "pdf_annotation"
    assert links[0].normalized_url == "https://github.com/anno/repo"


def test_six_samples_agree_with_engine_and_zero_identity_in_profile():
    from interviewer import ingest  # type: ignore

    for i in range(1, 7):
        cdir = STARTER_KIT_DIR / "candidates" / f"candidate_{i:02d}"
        ext = extract_resume_text(text_path=cdir / "resume.txt", pdf_path=cdir / "resume.pdf")
        prof = extract_resume_profile(ext.text, resume_sha256=ext.sha256, annotations=ext.annotations)
        prof2 = extract_resume_profile(ext.text, resume_sha256=ext.sha256, annotations=ext.annotations)
        assert prof == prof2

        header, sections = ingest.parse_resume_sections(ext.text)
        sk = ingest._extract_skills_tokens(sections)
        eng_projs, _ = ingest._extract_projects_from_section(sections.get("PROJECTS", []), sk, {})
        assert [p.title for p in prof.projects] == [ep.name for ep in eng_projs]
        for p, ep in zip(prof.projects, eng_projs):
            assert [t.value for t in p.technologies] == list(ep.technologies)

        # Ensure zero quarantined personal header tokens appear inside profile non-URL fields
        ident = extract_identity(ext.text)
        prof_dict = asdict(prof)
        for proj in prof_dict["projects"]:
            proj["links"] = []
        prof_dict["unattached_links"] = []
        prof_json = json.dumps(prof_dict).lower()
        if ident.email:
            assert ident.email.lower() not in prof_json
        if ident.phone:
            assert ident.phone.lower() not in prof_json
        if ident.name:
            for part in ident.name.lower().split():
                if len(part) >= 4:
                    assert part not in prof_json

        # Manual override auditability
        apply_manual_override(prof, who="reviewer_1", what_changed="added repo link", project_index=0, new_link="https://github.com/test/fixed")
        assert prof.manual_override is True
        assert prof.overrides[-1].who == "reviewer_1"


def test_non_english_six_projects_no_links_and_sha_labeling():
    text = (
        "María González\nmaria@ejemplo.es\n+34 600 123 456\n\n"
        "EDUCATION\nUniversidad Politécnica\n\n"
        "PROJECTS\n"
        "Proyecto Uno\n- Built Python parser\n"
        "Proyecto Dos\n- Built SQLite tool\n"
        "Proyecto Tres\n- Built REST API\n"
        "Proyecto Cuatro\n- Built C++ cache\n"
        "Proyecto Cinco\n- Built Docker CLI\n"
        "Proyecto Seis\n- Built React dashboard\n"
    )
    ext = extract_resume_text(raw_text=text)
    prof = extract_resume_profile(ext.text, resume_sha256=ext.sha256)
    assert len(prof.projects) == 6
    assert prof.unattached_links == []

    # SHA-256 deterministic Candidate 001.. labeling independent of filename
    labels = assign_candidate_labels(["ffff" * 16, "0000" * 16, "aaaa" * 16])
    assert labels["0000" * 16] == "Candidate 001"
    assert labels["aaaa" * 16] == "Candidate 002"
    assert labels["ffff" * 16] == "Candidate 003"
