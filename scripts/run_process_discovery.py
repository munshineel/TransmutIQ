"""Run the Stage 3 process discovery pipeline (Groq / deterministic extraction + pm4py).

Usage:  python scripts/run_process_discovery.py [--mock] [--force] [--limit N] [--output-dir DIR]
                                                [--skip-visualizations]
Run with --help for all options. Equivalent to:  python -m transmutiq.discovery.cli
Requires the Stage 2 warehouse:  python scripts/run_data_pipeline.py --full-refresh
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.discovery.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
