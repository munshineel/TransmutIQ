"""Make ``src/`` and the app folder importable when the app runs without ``pip install -e .``."""

from __future__ import annotations

import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = APP_DIR.parent
for p in (PROJECT_ROOT / "src", APP_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
