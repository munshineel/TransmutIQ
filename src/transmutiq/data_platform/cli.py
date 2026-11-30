"""Command-line interface of the Stage 2 data pipeline.

Usage:  python scripts/run_data_pipeline.py [--full-refresh] [--skip-exports] [--validate-only]
                                            [--output-dir DIR] [--db-path FILE] [--source-format csv|parquet]

Exit codes: 0 success, 1 blocking data quality failure, 2 invalid arguments, 3 pipeline error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from transmutiq.config.logging_config import configure_logging
from transmutiq.config.settings import get_settings
from transmutiq.data_platform.ingestion import SUPPORTED_FORMATS
from transmutiq.data_platform.pipeline import PipelineOptions, format_summary, run_pipeline


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="run_data_pipeline",
        description="Build the TransmutIQ Bronze/Silver/Gold DuckDB warehouse from the operational "
                    "Stage 1 data (data/raw). Ground truth (data/ground_truth) is never read.",
    )
    p.add_argument("--full-refresh", action="store_true",
                   help="delete the DuckDB file and rebuild every layer from the sources")
    p.add_argument("--skip-exports", action="store_true", help="do not write CSV/Parquet/Power BI exports")
    p.add_argument("--validate-only", action="store_true",
                   help="re-run reconciliation and quality checks on the existing database without changes")
    p.add_argument("--output-dir", type=Path, default=None,
                   help="directory for exports and reports (default: exports/)")
    p.add_argument("--db-path", type=Path, default=None,
                   help="DuckDB file (default: DUCKDB_PATH or data/transmutiq.duckdb)")
    p.add_argument("--raw-dir", type=Path, default=None, help="operational source directory (default: data/raw)")
    p.add_argument("--source-format", choices=SUPPORTED_FORMATS, default="csv",
                   help="which source files to ingest (default: csv, the hashed reference files)")
    p.add_argument("--approval-sla-days", type=int, default=None, help="approval SLA in days (default: 5)")
    p.add_argument("--price-tolerance", type=float, default=None,
                   help="relative unit-price tolerance against the PO (default: 0.02)")
    p.add_argument("--log-level", default=None, help="DEBUG, INFO, WARNING, ERROR (default: LOG_LEVEL or INFO)")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.validate_only and args.full_refresh:
        parser.error("--validate-only cannot be combined with --full-refresh")
    if args.approval_sla_days is not None and args.approval_sla_days < 1:
        parser.error("--approval-sla-days must be at least 1")
    if args.price_tolerance is not None and not 0 <= args.price_tolerance < 1:
        parser.error("--price-tolerance must be between 0 and 1")
    settings = get_settings()
    configure_logging(args.log_level.upper() if args.log_level else settings.log_level)
    parameters: dict[str, object] = {}
    if args.approval_sla_days is not None:
        parameters["approval_sla_days"] = args.approval_sla_days
    if args.price_tolerance is not None:
        parameters["price_tolerance"] = args.price_tolerance
    options = PipelineOptions(full_refresh=args.full_refresh, skip_exports=args.skip_exports,
                              validate_only=args.validate_only, source_format=args.source_format,
                              output_dir=args.output_dir, db_path=args.db_path, raw_dir=args.raw_dir,
                              parameters=parameters)
    result = run_pipeline(options, settings)
    print(format_summary(result))
    if result.ok:
        return 0
    if result.quality_summary.get("blocking_failures"):
        return 1
    return 3


if __name__ == "__main__":
    sys.exit(main())
