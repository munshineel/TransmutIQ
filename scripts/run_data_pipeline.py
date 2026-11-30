"""Run the Stage 2 Bronze/Silver/Gold data pipeline (DuckDB + SQL).

Usage:  python scripts/run_data_pipeline.py [--full-refresh] [--skip-exports] [--validate-only] [--output-dir DIR]
Run with --help for all options. Equivalent to:  python -m transmutiq.data_platform.cli
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.data_platform.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
