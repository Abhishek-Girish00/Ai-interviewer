"""Prepare and SHA-256-verify the pinned local Qwen2.5-3B-Instruct Q4_K_M GGUF model for offline runs."""

import argparse
import hashlib
import os
import shutil
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LLM_DIR = os.path.join(_ROOT, "models", "llm")
_HF_REPO = "Qwen/Qwen2.5-3B-Instruct-GGUF"
_HF_FILE = "qwen2.5-3b-instruct-q4_k_m.gguf"
_HF_SHA256 = "626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d"
_OLLAMA_BLOB_SHA256 = "5ee4f07cdb9beadbbb293e85803c569b01bd37ed059d2715faa7bb405f31caa6"


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _write_sums(out_dir: str, digest: str, source_note: str) -> None:
    sums_path = os.path.join(out_dir, "SHA256SUMS")
    with open(sums_path, "w", encoding="utf-8") as fh:
        fh.write(f"revision={source_note}\n")
        fh.write(f"{digest}  instruct.gguf\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Stage and verify pinned local Qwen2.5-3B-Instruct GGUF model.")
    parser.add_argument("--use-ollama-blob", action="store_true", help="Reuse local Ollama qwen2.5:3b blob offline.")
    parser.add_argument("--copy", action="store_true", help="Copy instead of symlink (required before docker build).")
    args = parser.parse_args()

    os.makedirs(_LLM_DIR, exist_ok=True)
    dest = os.path.join(_LLM_DIR, "instruct.gguf")

    if args.use_ollama_blob:
        blob = os.path.expanduser(f"~/.ollama/models/blobs/sha256-{_OLLAMA_BLOB_SHA256}")
        if not os.path.isfile(blob):
            print(f"Ollama blob not found at {blob}", file=sys.stderr)
            return 1
        actual = _sha256_file(blob)
        if actual != _OLLAMA_BLOB_SHA256:
            print(f"SHA-256 mismatch for Ollama blob: got {actual}", file=sys.stderr)
            return 1
        if os.path.lexists(dest):
            os.remove(dest)
        if args.copy:
            shutil.copy2(blob, dest)
        else:
            os.symlink(blob, dest)
        _write_sums(_LLM_DIR, actual, "ollama:qwen2.5:3b")
        print(f"Verified and staged Ollama qwen2.5:3b ({actual[:16]}) -> {dest}")
        return 0

    from huggingface_hub import hf_hub_download  # type: ignore

    local_path = hf_hub_download(repo_id=_HF_REPO, filename=_HF_FILE, revision="main")
    actual = _sha256_file(local_path)
    if actual != _HF_SHA256:
        print(f"SHA-256 mismatch for {_HF_REPO}/{_HF_FILE}: got {actual}, expected {_HF_SHA256}", file=sys.stderr)
        return 1
    if os.path.lexists(dest):
        os.remove(dest)
    shutil.copy2(local_path, dest)
    _write_sums(_LLM_DIR, actual, f"{_HF_REPO}@{_HF_SHA256[:12]}")
    print(f"Verified and staged {_HF_REPO}/{_HF_FILE} ({actual[:16]}) -> {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
