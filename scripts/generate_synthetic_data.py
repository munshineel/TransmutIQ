"""Generate the Stage 1 NordWerk GmbH (fictional) synthetic AP dataset.

Usage:  python scripts/generate_synthetic_data.py [--seed 42] [--profile small] [--output-dir DIR] ...
Run with --help for all options. Equivalent to:  python -m transmutiq.data_generation.stage1.cli
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.data_generation.stage1.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
