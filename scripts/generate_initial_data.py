"""Generate the Stage 0 NordWerk GmbH (fictional) dataset.

Usage:  python scripts/generate_initial_data.py [--seed 42]
Equivalent to:  python -m transmutiq.data_generation.generator
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.data_generation.generator import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
