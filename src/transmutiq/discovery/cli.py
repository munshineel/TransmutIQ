"""Command-line interface of the Stage 3 process discovery pipeline.

Usage:  python scripts/run_process_discovery.py [--mock] [--force] [--limit N] [--output-dir DIR]
                                                [--skip-visualizations] [--db-path FILE]

Without --mock the Groq API is used when GROQ_API_KEY is configured (LLM_MODE=auto); otherwise the
deterministic rule-based extraction (mock mode) runs. Exit codes: 0 success, 2 invalid arguments,
3 discovery error (details in exports/process_discovery/discovery_summary.json).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from transmutiq.config.logging_config import configure_logging
from transmutiq.config.settings import get_settings
from transmutiq.discovery.pipeline import DiscoveryOptions, DiscoveryRunResult, run_discovery


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="run_process_discovery",
        description="Stage 3: extract events from e-mails/tickets (Groq or deterministic mock), combine them with "
                    "the recorded process events and discover the AP process with pm4py. Requires the Stage 2 "
                    "warehouse (python scripts/run_data_pipeline.py). Ground-truth labels are never read.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--mock", action="store_true",
                      help="deterministic rule-based extraction, no LLM call (default when no GROQ_API_KEY)")
    mode.add_argument("--groq", action="store_true", help="require Groq extraction (fails without GROQ_API_KEY)")
    p.add_argument("--force", action="store_true", help="ignore cached LLM extractions and call the model again")
    p.add_argument("--limit", type=int, default=None,
                   help="examine at most N e-mails/tickets (deterministic stratified sample); use to bound Groq cost")
    p.add_argument("--output-dir", type=Path, default=None,
                   help="exports, maps and reports (default: exports/process_discovery)")
    p.add_argument("--db-path", type=Path, default=None,
                   help="DuckDB warehouse (default: DUCKDB_PATH or data/transmutiq.duckdb)")
    p.add_argument("--skip-visualizations", action="store_true", help="do not render process maps and charts")
    p.add_argument("--skip-exports", action="store_true", help="do not write CSV/Parquet/XES/report files")
    p.add_argument("--fallback-to-rules", action="store_true",
                   help="extract records whose LLM call failed with the deterministic rules (labelled as such)")
    p.add_argument("--noise-threshold", type=float, default=0.2, help="Inductive Miner noise threshold (0-1)")
    p.add_argument("--min-confidence", type=float, default=0.6,
                   help="extracted events below this confidence are kept but not mined (default 0.6)")
    p.add_argument("--llm-min-interval", type=float, default=1.0,
                   help="minimum seconds between Groq calls (rate-limit pacing, default 1.0)")
    p.add_argument("--log-level", default=None, help="DEBUG, INFO, WARNING, ERROR")
    return p


def format_result(res: DiscoveryRunResult) -> str:
    s = res.summary
    lines = [f"TransmutIQ Stage 3 process discovery - {res.status.upper()} (run {res.run_id[:12]})",
             "  NOTE: synthetic data (fictional NordWerk GmbH)."]
    if res.error:
        lines.append(f"  error      : {res.error}")
    run, src, ev, log = s.get("run", {}), s.get("sources", {}), s.get("events", {}), s.get("event_log", {})
    if src:
        lines += [
            f"  extraction : {run.get('extraction_method')} ({run.get('extraction_model') or 'no LLM'})",
            f"  sources    : {src.get('records_examined')} of {src.get('communications_available')} communications "
            f"examined; status {src.get('extraction_status')}",
            f"  events     : {ev.get('original_process_events')} recorded + {ev.get('extracted_events')} extracted; "
            f"status {ev.get('validation_status')}",
            f"  event log  : {log.get('events')} events, {log.get('cases')} cases, {log.get('activities')} activities "
            f"({ev.get('extracted_in_mining_log')} extracted events mined)",
            f"  discovery  : {s.get('discovery', {}).get('dfg_edges')} DFG edges, {s.get('variants', {}).get('count')} "
            f"variants, model metrics {s.get('discovery', {}).get('metrics')}",
            f"  bottlenecks: {len(s.get('bottlenecks', []))} meeting the documented rule",
            f"  outputs    : {res.output_dir}",
        ]
    for step in res.steps:
        lines.append(f"    - {step['step']:<20} {step['status']:<8} {step['seconds']:>6.2f}s  {step['detail']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must be zero or positive")
    if not 0 <= args.noise_threshold <= 1:
        parser.error("--noise-threshold must be between 0 and 1")
    if not 0 <= args.min_confidence <= 1:
        parser.error("--min-confidence must be between 0 and 1")
    settings = get_settings()
    configure_logging(args.log_level.upper() if args.log_level else settings.log_level)
    options = DiscoveryOptions(
        mock=True if args.mock else (False if args.groq else None), force=args.force, limit=args.limit,
        output_dir=args.output_dir, db_path=args.db_path, skip_visualizations=args.skip_visualizations,
        skip_exports=args.skip_exports, fallback_to_rules=args.fallback_to_rules,
        noise_threshold=args.noise_threshold, min_confidence=args.min_confidence,
        llm_min_interval_seconds=args.llm_min_interval)
    result = run_discovery(options, settings)
    print(format_result(result))
    return 0 if result.ok else 3


if __name__ == "__main__":
    sys.exit(main())
