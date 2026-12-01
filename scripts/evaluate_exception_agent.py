"""Evaluate the Stage 6 exception agent against the separate Stage 1 labels (after the agent has run).

Usage:  python scripts/evaluate_exception_agent.py [--db-path DB] [--output-dir DIR]
The agent itself never reads the labels; this script reads the agent's stored findings and compares them.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.evaluation.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
