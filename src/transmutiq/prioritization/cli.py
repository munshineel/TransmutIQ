"""Command-line interface of the Stage 4 prioritisation pipeline.

Usage:  python scripts/run_prioritization.py [--config FILE] [--output-dir DIR] [--db-path FILE]
                                             [--skip-exports] [--write-default-config FILE]

Requires the Stage 2 warehouse and the Stage 3 discovery tables:
    python scripts/run_data_pipeline.py --full-refresh
    python scripts/run_process_discovery.py --mock
Exit codes: 0 success, 2 invalid arguments or configuration, 3 prioritisation error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from transmutiq.config.logging_config import configure_logging
from transmutiq.config.settings import get_settings
from transmutiq.prioritization.config import load_config
from transmutiq.prioritization.pipeline import (
    PrioritizationOptions,
    PrioritizationRunResult,
    run_prioritization,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="run_prioritization",
        description="Stage 4: score and rank AP automation opportunities and build the financial business case "
                    "from measured warehouse metrics and documented assumptions. Ground-truth labels are never read.")
    p.add_argument("--config", type=Path, default=None,
                   help="JSON configuration (weights, opportunities, assumptions); default: built-in catalogue")
    p.add_argument("--write-default-config", type=Path, default=None, metavar="FILE",
                   help="write the built-in configuration as editable JSON and exit")
    p.add_argument("--output-dir", type=Path, default=None, help="export directory (default: exports/)")
    p.add_argument("--db-path", type=Path, default=None,
                   help="DuckDB warehouse (default: DUCKDB_PATH or data/transmutiq.duckdb)")
    p.add_argument("--skip-exports", action="store_true", help="build Gold tables only, no files")
    p.add_argument("--log-level", default=None, help="DEBUG, INFO, WARNING, ERROR")
    return p


def format_result(res: PrioritizationRunResult) -> str:
    lines = [f"TransmutIQ Stage 4 prioritisation - {res.status.upper()} (run {res.run_id[:12]})",
             "  NOTE: synthetic data (fictional NordWerk GmbH); financial figures are estimates, not achieved savings."]
    if res.error:
        lines.append(f"  error : {res.error}")
    s = res.summary
    if s.get("ranking"):
        lines.append("  rank  opportunity                        score tier  net/yr EUR    ROI %   payback")
        for r in s["ranking"]:
            payback = f"{r['payback_months']:.1f} m" if r["payback_months"] is not None else r["payback_status"]
            roi = "-" if r["roi_pct"] is None else f"{r['roi_pct']:.1f}"
            net = "-" if r["net_annual_benefit"] is None else f"{r['net_annual_benefit']:,.0f}"
            lines.append(f"  {r['priority_rank']:>4}  {r['opportunity_id']} {r['opportunity_name'][:27]:<27} "
                         f"{r['priority_score']:>6.2f}  {r['priority_tier']:<3} {net:>10} {roi:>8}   {payback}")
    for p in s.get("portfolio", []):
        lines.append(f"  portfolio {p['scenario']:<12}: {p['annual_hours_saved']:,.1f} h/yr saved, realizable "
                     f"{p['annual_gross_benefit']:,.0f} EUR/yr, net {p['net_annual_benefit']:,.0f} EUR/yr, "
                     f"implementation {p['implementation_cost']:,.0f} EUR")
    for step in res.steps:
        lines.append(f"    - {step['step']:<24} {step['status']:<8} {step['seconds']:>6.2f}s  {step['detail']}")
    if res.exported_files:
        lines.append(f"  outputs: {res.output_dir} ({len(res.exported_files)} files)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(args.log_level.upper() if args.log_level else settings.log_level)
    try:
        config = load_config(args.config)
    except (ValidationError, ValueError, OSError) as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return 2
    if args.write_default_config:
        args.write_default_config.parent.mkdir(parents=True, exist_ok=True)
        args.write_default_config.write_text(load_config(None).to_json(), encoding="utf-8", newline="\n")
        print(f"wrote {args.write_default_config}")
        return 0
    result = run_prioritization(PrioritizationOptions(config=config, db_path=args.db_path,
                                                      output_dir=args.output_dir, skip_exports=args.skip_exports),
                                settings)
    print(format_result(result))
    return 0 if result.ok else 3


if __name__ == "__main__":
    sys.exit(main())
