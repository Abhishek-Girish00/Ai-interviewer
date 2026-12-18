"""Central configuration, security limits, paths, and PII-scrubbed structured file logging."""

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Tuple

APP_VERSION = "1.0.0"

# /Users/.../ai-interviewer/ui/backend/app/config.py -> parent^3 is ai-interviewer/ui, parent^4 is ai-interviewer
UI_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = UI_ROOT.parent
SUBMISSION_ROOT = PROJECT_ROOT / "submission"
STARTER_KIT_ROOT = PROJECT_ROOT / "starter-kit"

DATA_DIR = Path(os.environ.get("UI_DATA_DIR", str(UI_ROOT / "data"))).resolve()
DB_PATH = DATA_DIR / "ui.db"
BLOBS_DIR = DATA_DIR / "blobs"
REPOS_DIR = DATA_DIR / "repos"
WORKSPACES_DIR = DATA_DIR / "workspaces"
LOGS_DIR = DATA_DIR / "logs"
UI_LOG_PATH = LOGS_DIR / "ui_events.jsonl"
FRONTEND_DIST_DIR = UI_ROOT / "frontend" / "dist"

# Harness protocol limits (aligned with starter-kit/harness/limits.py)
START_TIMEOUT_S = 600.0
RANK_TIMEOUT_S = 600.0
CALL_TIMEOUT_S = 20.0
EXIT_TIMEOUT_S = 10.0
MAX_QUESTIONS = 10

# Resource & upload limits (Section 9)
MAX_CONCURRENT_INTERVIEWS = 2
MAX_UPLOAD_FILE_BYTES = 25 * 1024 * 1024  # 25 MiB per uploaded file
MAX_CANDIDATE_TOTAL_BYTES = 100 * 1024 * 1024  # 100 MiB per candidate
MAX_ZIP_FILES = 5000
MAX_ZIP_UNCOMPRESSED_BYTES = 60 * 1024 * 1024
MAX_TEXT_INPUT_CHARS = 100_000
MAX_QUESTION_CHARS = 2000

GIT_TIMEOUT_S = 15
HARDENED_GIT_FLAGS: Tuple[str, ...] = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "protocol.allow=never",
    "-c", "core.fsmonitor=false",
    "-c", "core.pager=cat",
    "-c", "safe.directory=*",
    "-c", "submodule.recurse=false",
)

# Risky optional build runner resource caps (always off by default)
SANDBOX_BUILD_TIMEOUT_S = 60
SANDBOX_BUILD_CPUS = "1.0"
SANDBOX_BUILD_MEMORY = "512m"

_SENSITIVE_LOG_KEYS = frozenset({
    "name", "real_name", "email", "college", "school", "location",
    "answer", "candidate_answer", "raw_answer", "resume", "resume_text",
    "portal_token", "token", "question_text",
})


def ensure_data_dirs() -> None:
    """Create runtime data folders if missing."""
    for d in (DATA_DIR, BLOBS_DIR, REPOS_DIR, WORKSPACES_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def write_ui_log(event: str, **fields: Any) -> None:
    """Append one PII-scrubbed structured JSON event line to the local log file."""
    ensure_data_dirs()
    payload: Dict[str, Any] = {
        "ts": round(time.time(), 3),
        "event": event,
    }
    for key in sorted(fields.keys()):
        if key.lower() in _SENSITIVE_LOG_KEYS:
            continue
        val = fields[key]
        if isinstance(val, (str, int, float, bool)) or val is None:
            payload[key] = round(val, 4) if isinstance(val, float) else val
        else:
            payload[key] = str(val)[:200]
    with open(UI_LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, sort_keys=True, ensure_ascii=True) + "\n")
