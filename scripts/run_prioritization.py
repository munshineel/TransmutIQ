"""Run the Stage 4 automation-opportunity prioritisation (scores, ROI, payback, scenarios, exports).

Usage:  python scripts/run_prioritization.py [--config FILE] [--output-dir DIR] [--skip-exports]
Run with --help for all options. Equivalent to:  python -m transmutiq.prioritization.cli
Requires:  python scripts/run_data_pipeline.py --full-refresh  and  python scripts/run_process_discovery.py --mock
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.prioritization.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
