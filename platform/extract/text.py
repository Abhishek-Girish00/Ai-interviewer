"""Resume text & PDF link-annotation extraction with no-text OCR detection (OCR off by default)."""

import hashlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional


@dataclass(frozen=True)
class ExtractedResumeText:
    text: str
    annotations: List[str]
    extractor: str
    needs_ocr: bool
    page_count: int
    sha256: str


def extract_resume_text(
    *,
    text_path: Optional[Path] = None,
    pdf_path: Optional[Path] = None,
    raw_text: Optional[str] = None,
) -> ExtractedResumeText:
    """Prefer resume text if present; otherwise extract text and URI annotations from PDF."""
    annotations: List[str] = []
    page_count = 0
    needs_ocr = False
    extractor = "text"
    text = ""

    if pdf_path is not None and pdf_path.is_file():
        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(str(pdf_path))
            page_count = len(reader.pages)
            for page in reader.pages:
                annots = page.get("/Annots") or []
                for ref in annots:
                    obj = ref.get_object()
                    action = obj.get("/A") if hasattr(obj, "get") else None
                    if action and hasattr(action, "get") and action.get("/URI"):
                        uri = str(action.get("/URI")).strip()
                        if uri and uri not in annotations:
                            annotations.append(uri)
        except Exception:
            pass

    if raw_text is not None:
        text = raw_text
        extractor = "raw_text"
    elif text_path is not None and text_path.is_file():
        text = text_path.read_text(encoding="utf-8", errors="replace")
        extractor = "text_file"
    elif pdf_path is not None and pdf_path.is_file():
        extractor = "pdf"
        pdftotext_bin = shutil.which("pdftotext")
        if pdftotext_bin:
            try:
                out = subprocess.check_output(
                    [pdftotext_bin, "-layout", str(pdf_path), "-"],
                    stdin=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=15,
                )
                txt = out.decode("utf-8", "replace")
                if txt.strip():
                    text = txt
                    extractor = "pdftotext"
            except Exception:
                pass
        if not text.strip():
            try:
                import pypdf  # type: ignore

                reader = pypdf.PdfReader(str(pdf_path))
                page_count = len(reader.pages)
                text = "\n".join(p.extract_text() or "" for p in reader.pages)
                if text.strip():
                    extractor = "pypdf"
            except Exception:
                text = ""
        if not text.strip():
            needs_ocr = True

    canonical_bytes = (
        pdf_path.read_bytes()
        if (pdf_path is not None and pdf_path.is_file() and text_path is None and raw_text is None)
        else text.encode("utf-8", "replace")
    )
    digest = hashlib.sha256(canonical_bytes).hexdigest()
    return ExtractedResumeText(
        text=text.replace("\x00", ""),
        annotations=annotations,
        extractor=extractor,
        needs_ocr=needs_ocr,
        page_count=page_count,
        sha256=digest,
    )
