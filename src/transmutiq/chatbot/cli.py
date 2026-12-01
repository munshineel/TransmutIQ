"""Command-line interface of the Stage 7 invoice-status chatbot.

Usage:
  python scripts/run_chatbot.py                       # interactive session (type 'exit' to quit)
  python scripts/run_chatbot.py --ask "Welche Rechnungen sind überfällig?" [--ask "..."]
  python scripts/run_chatbot.py --demo [--language de|en]
  Options: --language de|en, --llm off|mock|groq, --reference-date YYYY-MM-DD, --db-path FILE, --json

Read-only and offline by default: no Groq key or internet is needed (``--llm off``). Exit codes: 0 success,
2 invalid arguments, 3 the database is missing or unreadable.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from transmutiq.chatbot.chatbot import InvoiceChatbot
from transmutiq.chatbot.database_retriever import RetrievalError
from transmutiq.chatbot.schemas import ChatResponse, Language, ResponseKind
from transmutiq.config.logging_config import configure_logging
from transmutiq.config.settings import get_settings
from transmutiq.integrations.llm_provider import LLMConfigurationError

DEMO_QUESTIONS = {
    Language.DE: [
        "Wo ist meine Rechnung INV-000711?", "Wann wird meine Rechnung bezahlt?",
        "Warum wurde Rechnung INV-000643 blockiert?", "Welche Rechnungen sind überfällig?",
        "Welche Rechnungen warten auf Genehmigung?", "Wie viele Rechnungen sind aktuell offen?",
        "Welche Lieferanten haben die meisten Ausnahmen?", "Wurde Rechnung INV-000700 bereits bezahlt?",
        "Warum wurde meine Rechnung abgelehnt?",
    ],
    Language.EN: [
        "Where is my invoice INV-000711?", "When will my invoice be paid?", "Why was invoice INV-000643 blocked?",
        "Which invoices are overdue?", "How many invoices are awaiting approval?",
        "Which suppliers have the most exceptions?", "Has invoice INV-000700 been paid?",
        "Why was my invoice rejected?",
    ],
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="run_chatbot", description=(
        "Stage 7: German/English invoice-status chatbot over whitelisted, parameterised, read-only queries. "
        "Never writes to the database, never runs LLM-generated SQL, never reads evaluation labels."))
    p.add_argument("--db-path", type=Path, default=None, help="DuckDB warehouse (default: data/transmutiq.duckdb)")
    p.add_argument("--language", choices=["de", "en"], default=None,
                   help="answer language (default: detected from the first question)")
    p.add_argument("--llm", choices=["off", "mock", "groq"], default="off",
                   help="optional LLM for unclear questions and rewording; answers are fact-checked (default off)")
    p.add_argument("--reference-date", type=date.fromisoformat, default=None,
                   help="date for overdue/waiting calculations (default: warehouse snapshot date)")
    p.add_argument("--ask", action="append", default=None, metavar="QUESTION", help="ask and exit (repeatable)")
    p.add_argument("--demo", action="store_true", help="run the example questions of the chosen language")
    p.add_argument("--json", action="store_true", help="print full responses as JSON")
    p.add_argument("--log-level", default="WARNING")
    return p


def _print(question: str, resp: ChatResponse, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"question": question, **resp.model_dump(mode="json")}, ensure_ascii=False, indent=2))
        return
    print(f"\n> {question}")
    print(resp.text)
    meta = f"[{resp.intent.value} · {resp.kind.value}"
    if resp.templates_used:
        meta += " · " + ", ".join(dict.fromkeys(resp.templates_used))
    print(meta + "]")


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0) if exc.code in (0, None) else 2
    configure_logging(args.log_level)
    settings = get_settings()
    db = args.db_path or settings.database_path
    if not Path(db).exists():
        print(f"Database not found: {db}. Run: python scripts/run_data_pipeline.py --full-refresh", file=sys.stderr)
        return 3
    ref = args.reference_date
    try:
        bot = InvoiceChatbot(db, settings, language=args.language, llm_mode=args.llm,
                             date_provider=(lambda: ref) if ref else None)
    except LLMConfigurationError as exc:
        print(f"LLM configuration error: {exc} The chatbot works fully offline with --llm off (default) or mock.",
              file=sys.stderr)
        return 2
    try:
        bot.reference_date()
    except RetrievalError as exc:  # pragma: no cover - defensive
        print(f"Database error: {exc}", file=sys.stderr)
        return 3
    questions = list(args.ask or [])
    if args.demo:
        questions += DEMO_QUESTIONS[Language(args.language or "de")]
    if questions:
        failed = False
        for q in questions:
            resp = bot.ask(q)
            _print(q, resp, args.json)
            failed |= resp.kind is ResponseKind.ERROR and resp.facts.get("error") == "missing_database"
        return 3 if failed else 0
    print("TransmutIQ invoice assistant (synthetic NordWerk data, read-only). Type 'exit' to quit, 'reset' to "
          "clear the context, '/de' or '/en' to switch language.")
    while True:
        try:
            q = input("\n? ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q.lower() in {"exit", "quit", "q", "beenden"}:
            return 0
        _print(q, bot.ask(q), args.json)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
