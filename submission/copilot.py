"""Entry point for --class, notebook, --cmd, and Docker stdin/stdout modes."""

import os
import sys

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(_HERE, "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from interviewer.adapter import run_stdio_loop  # noqa: E402
from interviewer.session import AIInterviewerCopilot  # noqa: E402

__all__ = ["AIInterviewerCopilot", "main"]


def main() -> None:
    run_stdio_loop(AIInterviewerCopilot)


if __name__ == "__main__":
    main()
