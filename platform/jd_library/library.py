"""Job description library API supporting list, search, duplicate, versioned edit, import, and export."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .checker import check_jd_markdown
from .parse import parse_jd_markdown

DATA_DIR = Path(__file__).resolve().parent / "data"
METADATA_PATH = DATA_DIR / "metadata.json"


def _load_metadata(data_dir: Path = DATA_DIR) -> List[Dict[str, Any]]:
    meta_file = data_dir / "metadata.json"
    if not meta_file.is_file():
        return []
    raw = json.loads(meta_file.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    return list(raw.get("jobs") or [])


def _save_metadata(entries: List[Dict[str, Any]], data_dir: Path = DATA_DIR) -> None:
    meta_file = data_dir / "metadata.json"
    data_dir.mkdir(parents=True, exist_ok=True)
    meta_file.write_text(json.dumps(entries, sort_keys=True, indent=2), encoding="utf-8")


def list_jobs(*, data_dir: Path = DATA_DIR, include_markdown: bool = False) -> List[Dict[str, Any]]:
    entries = _load_metadata(data_dir)
    out: List[Dict[str, Any]] = []
    for e in entries:
        item = dict(e)
        if include_markdown:
            md_path = data_dir / str(item.get("filename") or f"{item['id']}.md")
            item["markdown"] = md_path.read_text(encoding="utf-8") if md_path.is_file() else ""
        out.append(item)
    return out


def search_jobs(
    query: str = "",
    *,
    family: Optional[str] = None,
    seniority: Optional[str] = None,
    technology: Optional[str] = None,
    data_dir: Path = DATA_DIR,
) -> List[Dict[str, Any]]:
    q = query.strip().lower()
    tech_q = technology.strip().lower() if technology else None
    results: List[Dict[str, Any]] = []
    for item in list_jobs(data_dir=data_dir, include_markdown=True):
        if family and str(item.get("family", "")).lower() != family.lower():
            continue
        if seniority and str(item.get("seniority", "")).lower() != seniority.lower():
            continue
        techs = [str(t).lower() for t in (item.get("technologies") or [])]
        if tech_q and tech_q not in techs:
            continue
        if q:
            hay = f"{item.get('id', '')} {item.get('title', '')} {item.get('family', '')} {' '.join(techs)} {item.get('markdown', '')}".lower()
            if q not in hay:
                continue
        results.append(item)
    return results


def get_job(job_id: str, *, data_dir: Path = DATA_DIR) -> Dict[str, Any]:
    for item in list_jobs(data_dir=data_dir, include_markdown=True):
        if item["id"] == job_id:
            parsed = parse_jd_markdown(item["markdown"])
            item["parsed"] = parsed
            return item
    raise KeyError(f"Job '{job_id}' not found in library.")


def import_job(
    markdown_text: str,
    *,
    job_id: Optional[str] = None,
    title: Optional[str] = None,
    family: str = "custom",
    seniority: str = "mid",
    technologies: Optional[List[str]] = None,
    data_dir: Path = DATA_DIR,
    enforce_strict: bool = False,
) -> Dict[str, Any]:
    parsed = parse_jd_markdown(markdown_text)
    if parsed["total"] == 0:
        raise ValueError("Refusing to save job description that parses to zero requirements.")
    if enforce_strict:
        chk = check_jd_markdown(markdown_text)
        if not chk.valid:
            raise ValueError("; ".join(chk.issues))

    entries = _load_metadata(data_dir)
    inferred_title = title or next(
        (ln.lstrip("# ").strip() for ln in markdown_text.splitlines() if ln.strip().startswith("#")),
        "Custom Role",
    )
    slug = job_id or re.sub(r"[^a-z0-9]+", "_", inferred_title.lower()).strip("_") or "custom_job"
    existing_ids = {e["id"] for e in entries}
    base_slug = slug
    n = 2
    while slug in existing_ids:
        slug = f"{base_slug}_{n}"
        n += 1

    fname = f"{slug}.md"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / fname).write_text(markdown_text, encoding="utf-8")
    sha = hashlib.sha256(markdown_text.encode("utf-8")).hexdigest()
    meta = {
        "id": slug,
        "title": inferred_title,
        "family": family,
        "seniority": seniority,
        "technologies": list(technologies or []),
        "version": 1,
        "sha256": sha,
        "must_have_count": parsed["must_have_count"],
        "nice_to_have_count": parsed["nice_to_have_count"],
        "filename": fname,
    }
    entries.append(meta)
    _save_metadata(entries, data_dir)
    return {**meta, "markdown": markdown_text, "parsed": parsed}


def duplicate_job(job_id: str, new_title: Optional[str] = None, *, data_dir: Path = DATA_DIR) -> Dict[str, Any]:
    orig = get_job(job_id, data_dir=data_dir)
    title = new_title or f"{orig['title']} (Copy)"
    return import_job(
        orig["markdown"],
        job_id=f"{orig['id']}_copy",
        title=title,
        family=orig["family"],
        seniority=orig["seniority"],
        technologies=orig.get("technologies"),
        data_dir=data_dir,
    )


def edit_job(
    job_id: str,
    markdown_text: str,
    *,
    title: Optional[str] = None,
    technologies: Optional[List[str]] = None,
    data_dir: Path = DATA_DIR,
) -> Dict[str, Any]:
    parsed = parse_jd_markdown(markdown_text)
    if parsed["total"] == 0:
        raise ValueError("Refusing to save edited job description that parses to zero requirements.")

    entries = _load_metadata(data_dir)
    target = next((e for e in entries if e["id"] == job_id), None)
    if target is None:
        raise KeyError(f"Job '{job_id}' not found.")

    old_ver = int(target.get("version", 1))
    hist_dir = data_dir / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)
    cur_md_path = data_dir / str(target["filename"])
    if cur_md_path.is_file():
        (hist_dir / f"{job_id}.v{old_ver}.md").write_text(cur_md_path.read_text(encoding="utf-8"), encoding="utf-8")

    cur_md_path.write_text(markdown_text, encoding="utf-8")
    target["version"] = old_ver + 1
    if title is not None:
        target["title"] = title
    if technologies is not None:
        target["technologies"] = list(technologies)
    target["sha256"] = hashlib.sha256(markdown_text.encode("utf-8")).hexdigest()
    target["must_have_count"] = parsed["must_have_count"]
    target["nice_to_have_count"] = parsed["nice_to_have_count"]
    _save_metadata(entries, data_dir)
    return {**target, "markdown": markdown_text, "parsed": parsed}


def export_job_markdown(job_id: str, *, data_dir: Path = DATA_DIR) -> str:
    return str(get_job(job_id, data_dir=data_dir)["markdown"])
