"""Write the optional Power BI datasets, semantic model, DAX measures and dashboard specification (Stage 8).

Usage:  python scripts/export_powerbi.py [--db-path FILE] [--exports-dir DIR]
Run after the pipeline, prioritization, exception agent and (optionally) a saved simulation.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.app.services.export_service import export_powerbi  # noqa: E402
from transmutiq.config.settings import get_settings  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="export_powerbi", description=__doc__)
    p.add_argument("--db-path", type=Path, default=None)
    p.add_argument("--exports-dir", type=Path, default=None)
    args = p.parse_args(argv)
    s = get_settings()
    db = args.db_path or s.database_path
    if not db.exists():
        print(f"Database not found: {db}", file=sys.stderr)
        return 3
    m = export_powerbi(db, args.exports_dir or s.exports_dir)
    print(f"{len(m['datasets'])} datasets exported to exports/powerbi (+ csv/parquet); skipped: {len(m['skipped'])}")
    for s_ in m["skipped"]:
        print(f"  skipped {s_['dataset']}: {s_['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
