"""Hardened upload validation: size limits, magic-byte inspection, and safe Zip extraction."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Tuple

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB per file
MAX_BATCH_BYTES = 100 * 1024 * 1024  # 100 MiB per batch upload
MAX_ZIP_ENTRIES = 500
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ZIP_RATIO = 50.0

ALLOWED_RESUME_EXTENSIONS = frozenset({".txt", ".md", ".pdf"})
FORBIDDEN_MAGIC_PREFIXES = (
    b"MZ",  # PE/DOS executable
    b"\x7fELF",  # ELF binary
    b"\xca\xfe\xba\xbe",  # Mach-O / Java class
    b"\xcf\xfa\xed\xfe",  # Mach-O 64-bit
    b"\xce\xfa\xed\xfe",  # Mach-O 32-bit
    b"\xfe\xed\xfa\xcf",
    b"\xfe\xed\xfa\xce",
    b"#!/",  # shell script
)


class UploadValidationError(ValueError):
    """Raised when an uploaded file or archive violates format or security limits."""


def validate_magic_and_content(filename: str, raw: bytes) -> str:
    """Validate uploaded file bytes against extension, size, and magic bytes. Returns 'pdf'|'txt'|'zip'."""
    if not raw:
        raise UploadValidationError(f"Uploaded file '{Path(filename).name}' is empty.")
    if len(raw) > MAX_FILE_BYTES:
        raise UploadValidationError(f"Uploaded file '{Path(filename).name}' exceeds {MAX_FILE_BYTES} byte limit.")

    ext = Path(filename).suffix.lower()
    for bad in FORBIDDEN_MAGIC_PREFIXES:
        if raw.startswith(bad):
            raise UploadValidationError(f"Executable or script binary content is not allowed in '{Path(filename).name}'.")

    if ext == ".zip":
        if not (raw.startswith(b"PK\x03\x04") or raw.startswith(b"PK\x05\x06")):
            raise UploadValidationError(f"File '{Path(filename).name}' has .zip extension but invalid ZIP magic bytes.")
        return "zip"

    if ext == ".pdf":
        if not raw.startswith(b"%PDF-"):
            raise UploadValidationError(f"File '{Path(filename).name}' does not have valid %PDF- magic bytes.")
        return "pdf"

    if ext in (".txt", ".md"):
        if raw.startswith(b"%PDF-") or raw.startswith(b"PK\x03\x04"):
            raise UploadValidationError(f"Text file '{Path(filename).name}' contains archive/PDF magic bytes.")
        if b"\x00" in raw:
            raise UploadValidationError(f"Text file '{Path(filename).name}' contains null bytes.")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UploadValidationError(f"Text file '{Path(filename).name}' is not valid UTF-8.") from exc
        return "txt"

    raise UploadValidationError(f"Unsupported upload extension '{ext or '(none)'}'; allowed: .txt, .md, .pdf, .zip.")


def _validate_zip_member_path(member_name: str) -> PurePosixPath:
    if not member_name or member_name.startswith("/") or member_name.startswith("\\"):
        raise UploadValidationError(f"Unsafe absolute path in ZIP archive: '{member_name}'.")
    if ":" in member_name.split("/")[0]:
        raise UploadValidationError(f"Unsafe drive prefix in ZIP archive: '{member_name}'.")
    norm = PurePosixPath(member_name.replace("\\", "/"))
    if any(part == ".." for part in norm.parts):
        raise UploadValidationError(f"Zip Slip path traversal detected in archive entry: '{member_name}'.")
    return norm


def extract_safe_zip_entries(raw_zip: bytes) -> Dict[PurePosixPath, bytes]:
    """Validate and extract regular files safely in memory with zip-slip & zip-bomb guards."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip))
    except zipfile.BadZipFile as exc:
        raise UploadValidationError("Corrupted ZIP archive.") from exc

    files: Dict[PurePosixPath, bytes] = {}
    total_uncompressed = 0
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise UploadValidationError(f"ZIP archive has {len(infos)} entries (limit {MAX_ZIP_ENTRIES}).")

        for info in infos:
            # Check Unix symlink mode bits
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise UploadValidationError(f"Symlink entry blocked inside ZIP archive: '{info.filename}'.")
            if info.is_dir():
                continue

            rel = _validate_zip_member_path(info.filename)
            if any(p == "__MACOSX" or p == ".DS_Store" or p.startswith("._") for p in rel.parts):
                continue

            if info.file_size > MAX_FILE_BYTES:
                raise UploadValidationError(f"ZIP entry '{info.filename}' exceeds max file size ({MAX_FILE_BYTES} bytes).")
            comp = max(1, int(info.compress_size))
            if info.file_size > 1024 * 1024 and (info.file_size / comp) > MAX_ZIP_RATIO:
                raise UploadValidationError(f"ZIP bomb compression ratio exceeded in '{info.filename}'.")

            total_uncompressed += int(info.file_size)
            if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise UploadValidationError("ZIP archive total uncompressed size exceeds 100 MiB safety limit.")

            data = zf.read(info.filename)
            if len(data) > MAX_FILE_BYTES:
                raise UploadValidationError(f"ZIP entry '{info.filename}' actual bytes exceeded cap.")
            files[rel] = data
    return files


def _rewrite_sample_build_results(
    cjson: Dict[str, Any], candidate_dir: Path, extra_files: Dict[str, bytes]
) -> List[Dict[str, Any]]:
    raw_builds = cjson.get("build_results")
    if not isinstance(raw_builds, list):
        return []
    out: List[Dict[str, Any]] = []
    logs_dir = candidate_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    for idx, b in enumerate(raw_builds):
        if not isinstance(b, dict):
            continue
        item = dict(b)
        blog_rel = str(b.get("build_log") or "")
        if blog_rel and blog_rel in extra_files:
            bp = logs_dir / f"build_{idx}.log"
            bp.write_bytes(extra_files[blog_rel])
            item["build_log_path"] = str(bp)
        rout_rel = str(b.get("run_output") or "")
        if rout_rel and rout_rel in extra_files:
            rp = logs_dir / f"run_{idx}.txt"
            rp.write_bytes(extra_files[rout_rel])
            item["run_output_path"] = str(rp)
        out.append(item)
    return out


def store_batch_uploads(
    uploads_root: Path,
    batch_id: str,
    raw_files: List[Tuple[str, bytes]],
) -> List[Dict[str, Any]]:
    """Validate and materialize uploaded files/folders/zips cleanly into DB upload descriptors."""
    batch_dir = uploads_root / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    total_bytes = sum(len(b) for _, b in raw_files)
    if total_bytes > MAX_BATCH_BYTES:
        raise UploadValidationError(f"Batch upload size exceeds {MAX_BATCH_BYTES} bytes.")

    # Expand zips and collect candidate file groups
    expanded: List[Tuple[PurePosixPath, bytes, str]] = []
    for orig_name, raw in raw_files:
        kind = validate_magic_and_content(orig_name, raw)
        if kind == "zip":
            entries = extract_safe_zip_entries(raw)
            for rel_path, content in sorted(entries.items()):
                expanded.append((rel_path, content, str(rel_path)))
        else:
            norm = PurePosixPath(Path(orig_name).as_posix().lstrip("/"))
            if any(p == ".." for p in norm.parts):
                raise UploadValidationError("Invalid relative upload path.")
            expanded.append((norm, raw, orig_name))

    # Group companion files (e.g. candidate_01/resume.txt + resume.pdf + candidate.json + logs/*)
    # under any folder containing 'resume.txt' or 'resume.pdf'; otherwise handle standalone files!
    bundle_roots: set[str] = {
        rel.parent.as_posix()
        for rel, _content, _orig in expanded
        if rel.name.lower() in ("resume.txt", "resume.pdf") and rel.parent.as_posix() not in ("", ".")
    }
    folder_groups: Dict[str, Dict[str, Tuple[bytes, str]]] = {}
    standalone: List[Tuple[str, bytes, str]] = []
    for rel, content, orig_name in expanded:
        rel_str = rel.as_posix()
        matched_root: str | None = None
        for root in sorted(bundle_roots, key=len, reverse=True):
            if rel_str.startswith(root + "/"):
                matched_root = root
                break
        if matched_root is not None:
            sub_key = rel_str[len(matched_root) + 1 :]
            folder_groups.setdefault(matched_root, {})[sub_key] = (content, orig_name)
        else:
            standalone.append((rel.name, content, orig_name))

    upload_items: List[Dict[str, Any]] = []

    for folder, group in sorted(folder_groups.items()):
        has_res_txt = "resume.txt" in group
        has_res_pdf = "resume.pdf" in group
        if has_res_txt or has_res_pdf:
            primary_key = "resume.txt" if has_res_txt else "resume.pdf"
            primary_bytes, orig_primary = group[primary_key]
            primary_kind = validate_magic_and_content(primary_key, primary_bytes)
            sha = hashlib.sha256(primary_bytes).hexdigest()
            cdir = batch_dir / sha
            cdir.mkdir(parents=True, exist_ok=True)
            ext = ".txt" if primary_kind == "txt" else ".pdf"
            stored_path = cdir / f"resume{ext}"
            stored_path.write_bytes(primary_bytes)

            comp_pdf: str | None = None
            if has_res_txt and has_res_pdf:
                pdf_bytes, _ = group["resume.pdf"]
                validate_magic_and_content("resume.pdf", pdf_bytes)
                pdf_out = cdir / "resume.pdf"
                pdf_out.write_bytes(pdf_bytes)
                comp_pdf = str(pdf_out)

            sample_builds = None
            if "candidate.json" in group:
                try:
                    cjson = json.loads(group["candidate.json"][0].decode("utf-8"))
                    extra_map = {k: v[0] for k, v in group.items() if k != "candidate.json"}
                    parsed_builds = _rewrite_sample_build_results(cjson, cdir, extra_map)
                    if parsed_builds:
                        sample_builds = parsed_builds
                except Exception:
                    pass

            upload_items.append(
                {
                    "resume_sha256": sha,
                    "stored_path": str(stored_path),
                    "companion_pdf_path": comp_pdf,
                    "sample_build_results": sample_builds,
                    "file_kind": primary_kind,
                    "byte_size": len(primary_bytes),
                    "original_filename": f"{folder}/{orig_primary}",
                }
            )
            continue

        # Folder didn't contain 'resume.*' bundle -> treat each valid resume file individually
        for subname, (raw_sub, orig_sub) in sorted(group.items()):
            if Path(subname).suffix.lower() in ALLOWED_RESUME_EXTENSIONS:
                standalone.append((subname, raw_sub, orig_sub))

    for fname, raw, orig_name in standalone:
        ext_low = Path(fname).suffix.lower()
        if ext_low not in ALLOWED_RESUME_EXTENSIONS:
            raise UploadValidationError(f"Unsupported resume file '{fname}'.")
        kind = validate_magic_and_content(fname, raw)
        sha = hashlib.sha256(raw).hexdigest()
        cdir = batch_dir / sha
        cdir.mkdir(parents=True, exist_ok=True)
        out_path = cdir / f"resume{'.pdf' if kind == 'pdf' else '.txt'}"
        out_path.write_bytes(raw)
        upload_items.append(
            {
                "resume_sha256": sha,
                "stored_path": str(out_path),
                "companion_pdf_path": None,
                "sample_build_results": None,
                "file_kind": kind,
                "byte_size": len(raw),
                "original_filename": orig_name,
            }
        )

    if not upload_items:
        raise UploadValidationError("No valid resume files (.txt, .md, .pdf) were found in upload.")
    return upload_items
