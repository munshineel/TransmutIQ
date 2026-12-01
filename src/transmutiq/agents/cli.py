"""Command-line interface of the Stage 6 AP exception agent.

Usage:
  python scripts/run_exception_agent.py run [--mode operational|documents|both] [--invoice-id ID ...] [--limit N]
                                            [--documents PATH ...] [--full-refresh] [--reprocess]
                                            [--llm off|mock|groq] [--config FILE] [--reference-date YYYY-MM-DD]
  python scripts/run_exception_agent.py queue [--limit N]
  python scripts/run_exception_agent.py review AUDIT_ID --reviewer ID --decision DECISION [--reason TEXT] [--comment TEXT]
  python scripts/run_exception_agent.py show AUDIT_ID|INVOICE_KEY
  python scripts/run_exception_agent.py verify-audit
  python scripts/run_exception_agent.py --write-default-config FILE

The agent runs fully offline (no Groq key, no internet): LLM narratives are off by default. All decisions are
simulated: nothing is paid and no e-mail is sent. Exit codes: 0 success, 2 invalid arguments/configuration or
review rule violation, 3 run error, 4 audit chain invalid.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import duckdb
from pydantic import ValidationError

from transmutiq.agents.audit import SCHEMA, AuditIntegrityError, verify_audit_chain
from transmutiq.agents.config import AgentConfig
from transmutiq.agents.human_review import ReviewError, apply_review, pending_reviews
from transmutiq.agents.pipeline import AgentRunOptions, run_agent
from transmutiq.agents.schemas import SYNTHETIC_NOTICE, Decision
from transmutiq.config.logging_config import configure_logging
from transmutiq.config.settings import get_settings


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="run_exception_agent", description=(
        "Stage 6: deterministic AP exception agent (supplier verification, financial validation, duplicates, "
        "PO / goods-receipt / three-way matching, explainable risk score, simulated decisions, German e-mail "
        "drafts, human review, hash-chained audit trail). Simulated only: never pays, never sends e-mail."))
    p.add_argument("--db-path", type=Path, default=None, help="DuckDB warehouse (default: data/transmutiq.duckdb)")
    p.add_argument("--log-level", default="WARNING")
    p.add_argument("--write-default-config", type=Path, default=None, metavar="FILE",
                   help="write the default agent configuration (rules, points, thresholds) as JSON and exit")
    sub = p.add_subparsers(dest="command")
    r = sub.add_parser("run", help="assess invoices (default command)")
    r.add_argument("--mode", choices=["operational", "documents", "both"], default="operational")
    r.add_argument("--invoice-id", nargs="+", default=None, help="only these recorded invoices")
    r.add_argument("--limit", type=int, default=None)
    r.add_argument("--documents", nargs="+", type=Path, default=None,
                   help="Stage 5 JSON files or folders (default: exports/document_intelligence/documents)")
    r.add_argument("--output-dir", type=Path, default=None, help="exports (default: exports/exception_agent)")
    r.add_argument("--full-refresh", action="store_true", help="drop and rebuild the exception_agent schema")
    r.add_argument("--reprocess", action="store_true", help="assess again invoices assessed in earlier runs")
    r.add_argument("--llm", choices=["off", "mock", "groq"], default="off",
                   help="optional reviewer narrative (advisory only, never part of the decision); default off")
    r.add_argument("--llm-limit", type=int, default=10, help="maximum LLM calls per run")
    r.add_argument("--llm-min-interval", type=float, default=0.0, help="seconds between LLM calls")
    r.add_argument("--config", type=Path, default=None, help="agent configuration JSON")
    r.add_argument("--reference-date", type=date.fromisoformat, default=None,
                   help="processing date for Stage 5 documents (default: today)")
    r.add_argument("--skip-exports", action="store_true")
    q = sub.add_parser("queue", help="list assessments waiting for human review")
    q.add_argument("--limit", type=int, default=25)
    rv = sub.add_parser("review", help="record a (simulated) human review decision")
    rv.add_argument("audit_id")
    rv.add_argument("--reviewer", required=True, help="reviewer id (e.g. EMP-0003)")
    rv.add_argument("--reviewer-name", default=None)
    rv.add_argument("--decision", required=True, choices=[d.value for d in Decision])
    rv.add_argument("--reason", default=None, help="override reason (required if the decision differs)")
    rv.add_argument("--comment", default=None)
    sh = sub.add_parser("show", help="show an assessment (latest for an invoice key)")
    sh.add_argument("key")
    sub.add_parser("verify-audit", help="verify the hash chain of the audit trail")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    configure_logging(args.log_level)
    settings = get_settings()
    if args.write_default_config:
        AgentConfig().write(args.write_default_config)
        print(f"default configuration written to {args.write_default_config}")
        return 0
    command = args.command or "run"
    if command == "run" and args.command is None:
        args = parser.parse_args([*(argv or []), "run"])
    db_path = args.db_path or settings.database_path
    if command == "run":
        try:
            options = AgentRunOptions(db_path=db_path, output_dir=args.output_dir, mode=args.mode,
                                      invoice_ids=args.invoice_id, limit=args.limit, documents=args.documents,
                                      full_refresh=args.full_refresh, reprocess=args.reprocess, llm_mode=args.llm,
                                      llm_limit=args.llm_limit, llm_min_interval=args.llm_min_interval,
                                      config=AgentConfig.load(args.config), reference_date=args.reference_date,
                                      skip_exports=args.skip_exports)
        except (ValidationError, ValueError, OSError) as exc:
            print(f"invalid configuration: {exc}", file=sys.stderr)
            return 2
        result = run_agent(options, settings)
        if not result.ok:
            print(f"ERROR: {result.error}", file=sys.stderr)
            return 2 if result.error and result.error.startswith("ValueError") else 3
        print(SYNTHETIC_NOTICE)
        print(f"run {result.run_id}: {len(result.assessments)} assessed, {len(result.skipped)} skipped "
              "(already assessed; use --reprocess)")
        for decision, n in result.decisions.items():
            print(f"  {decision:<20} {n}")
        print(f"  audit chain        : {result.audit.get('events')} events, valid={result.audit.get('valid')}")
        if result.outputs:
            print(f"  exports            : {result.output_dir}")
        return 0
    if not Path(db_path).exists():
        print(f"ERROR: DuckDB warehouse not found: {db_path}", file=sys.stderr)
        return 3
    con = duckdb.connect(str(db_path), read_only=command in ("queue", "show", "verify-audit"))
    try:
        if command == "queue":
            rows = pending_reviews(con, args.limit)
            print(f"{len(rows)} pending review(s) (most urgent first):")
            for r in rows:
                print(f"  {r['audit_id']}  {r['invoice_key']:<22} {r['agent_decision']:<18} {r['priority']:<7} "
                      f"score {r['risk_score']:>3}  {r['supplier_name'] or ''}")
            return 0
        if command == "review":
            try:
                rec = apply_review(con, args.audit_id, args.reviewer, args.decision, reviewer_name=args.reviewer_name,
                                   override_reason=args.reason, comments=args.comment)
            except ReviewError as exc:
                print(f"review refused: {exc}", file=sys.stderr)
                return 2
            print(f"{rec.review_id}: {rec.original_decision.value} -> {rec.human_decision.value} "
                  f"({'override' if rec.is_override else 'confirmed'}), final status {rec.final_status} (simulated)")
            if rec.open_critical_findings:
                print("  critical findings remain open and visible: " + ", ".join(rec.open_critical_findings))
            return 0
        if command == "show":
            row = con.execute(f"SELECT payload_json FROM {SCHEMA}.agent_audit_log WHERE event_type = 'assessment' "
                              "AND (audit_id = ? OR invoice_key = ?) ORDER BY sequence_no DESC LIMIT 1",
                              [args.key, args.key]).fetchone()
            if row is None:
                print(f"no assessment for {args.key}", file=sys.stderr)
                return 2
            print(json.dumps(json.loads(row[0]), indent=2, ensure_ascii=False))
            return 0
        if command == "verify-audit":
            try:
                info = verify_audit_chain(con)
            except AuditIntegrityError as exc:
                print(f"AUDIT CHAIN INVALID: {exc}", file=sys.stderr)
                return 4
            print(f"audit chain valid: {info['events']} events, last hash {info['last_hash'][:16]}...")
            return 0
    finally:
        con.close()
    return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
