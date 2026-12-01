"""Run the Stage 8 before/after business-impact simulation (offline; synthetic data).

Usage:  python scripts/run_simulation.py                  # compute, print and save a run
        python scripts/run_simulation.py --no-save        # compute and print only
        python scripts/run_simulation.py --list           # saved runs
Run with --help for all options. Equivalent to:  python -m transmutiq.simulation.cli
Needs the Stage 2 warehouse and the Stage 6 agent results.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.simulation.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
