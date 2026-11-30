"""Regenerate docs/methodology/DATA_DICTIONARY.md from a built warehouse.

Usage (after ``python scripts/run_data_pipeline.py``)::

    python scripts/generate_data_dictionary.py [--db-path data/transmutiq.duckdb] [--output PATH]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from transmutiq.data_platform.dictionary import write_data_dictionary  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db-path", type=Path, default=ROOT / "data" / "transmutiq.duckdb")
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "methodology" / "DATA_DICTIONARY.md")
    args = parser.parse_args(argv)
    path = write_data_dictionary(args.db_path, ROOT / "sql", ROOT / "data" / "raw" / "manifest.json", args.output)
    print(f"data dictionary written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
