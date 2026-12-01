"""Evaluate the stored Stage 6 agent findings against the Stage 1 labels (separate, after-the-fact process).

Usage:  python scripts/evaluate_exception_agent.py [--db-path DB] [--output-dir DIR]
Run the agent first:  python scripts/run_exception_agent.py run --full-refresh
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from transmutiq.config.settings import get_settings
from transmutiq.evaluation.exception_agent_evaluation import evaluate, write_report

DEFAULT_OUTPUT = Path("exports") / "exception_agent" / "evaluation"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="evaluate_exception_agent", description=__doc__)
    p.add_argument("--db-path", type=Path, default=None)
    p.add_argument("--output-dir", type=Path, default=None)
    args = p.parse_args(argv)
    settings = get_settings()
    db = args.db_path or settings.database_path
    out = args.output_dir or settings.project_root / DEFAULT_OUTPUT
    try:
        result = evaluate(db, settings.data_dir)
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    paths = write_report(result, out)
    o = result.overall
    print(f"{result.assessed_invoices} invoices · observable labels {o['observable_labels']} · detected "
          f"{o['detected_labels (TP)']} · FP pairs {o['finding_false_positives (FP)']}")
    print(f"precision {o['precision']} · recall {o['recall']} · F1 {o['f1']}")
    for c in result.by_category:
        print(f"  {c['category']:<36} P={c['precision']!s:<7} R={c['recall']!s:<7} "
              f"TP={c['detected_labels (TP)']:<3} FN={c['missed_labels (FN)']:<3} FP={c['finding_false_positives (FP)']}")
    il = result.invoice_level
    print(f"invoice level: precision {il['precision']} · recall {il['recall']} · F1 {il['f1']}")
    print(f"report: {paths['md']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
