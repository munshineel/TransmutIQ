"""Command-line interface of the Stage 5 invoice document processing pipeline.

Usage:  python scripts/process_invoice_documents.py [--input-dir DIR] [--output-dir DIR] [--select GLOB ...]
                                                   [--mock | --groq | --llm off|mock|groq] [--ocr auto|off|force]
                                                   [--validate-only] [--no-db] [--check-ocr]

Defaults: input data/invoices/stage5_samples, output exports/document_intelligence, LLM off, OCR auto
(used when Tesseract is installed), DuckDB tables in the schema ``document_intelligence``.
Exit codes: 0 batch processed (individual documents may still be rejected), 2 invalid arguments or
configuration, 3 pipeline error.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from transmutiq.config.logging_config import configure_logging, get_logger
from transmutiq.config.settings import get_settings
from transmutiq.document_intelligence.config import DocumentIntelligenceConfig
from transmutiq.document_intelligence.ocr import check_availability
from transmutiq.document_intelligence.outputs import write_duckdb, write_files
from transmutiq.document_intelligence.processing_pipeline import BatchResult, DocumentProcessor, process_batch

logger = get_logger(__name__)
DEFAULT_INPUT = Path("data") / "invoices" / "stage5_samples"
DEFAULT_OUTPUT = Path("exports") / "document_intelligence"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="process_invoice_documents",
        description="Stage 5: identify invoice documents (XRechnung, ZUGFeRD/Factur-X, PDF, scans), extract fields "
                    "deterministically with provenance, validate them and save JSON/CSV/DuckDB results. Never "
                    "approves, rejects or pays invoices.")
    p.add_argument("--input-dir", type=Path, default=None, help=f"documents to process (default: {DEFAULT_INPUT})")
    p.add_argument("--output-dir", type=Path, default=None, help=f"result directory (default: {DEFAULT_OUTPUT})")
    p.add_argument("--select", nargs="+", default=None, metavar="GLOB",
                   help="process only files whose name or relative path matches (e.g. '*.xml' 'edge_cases/*')")
    p.add_argument("--no-recursive", action="store_true", help="do not descend into sub-directories")
    llm = p.add_mutually_exclusive_group()
    llm.add_argument("--llm", choices=["off", "mock", "groq"], default=None,
                     help="optional LLM assistance for missing text fields (default: off)")
    llm.add_argument("--mock", action="store_true", help="LLM assistance with the deterministic mock provider")
    llm.add_argument("--groq", action="store_true", help="LLM assistance with Groq (needs GROQ_API_KEY)")
    p.add_argument("--llm-limit", type=int, default=None, help="maximum number of documents sent to the LLM")
    p.add_argument("--llm-min-interval", type=float, default=0.0, help="seconds between LLM calls (rate limits)")
    p.add_argument("--llm-max-chars", type=int, default=6000, help="characters of redacted text sent per document")
    p.add_argument("--ocr", choices=["auto", "off", "force"], default="auto",
                   help="auto: OCR scanned input when Tesseract is available; off: never; force: also digital PDFs")
    p.add_argument("--ocr-languages", default="deu+eng", help="Tesseract languages (default: deu+eng)")
    p.add_argument("--ocr-dpi", type=int, default=300, help="rendering resolution for OCR (default: 300)")
    p.add_argument("--tesseract-cmd", default=None, help="path of the tesseract executable (else TESSERACT_CMD/PATH)")
    p.add_argument("--check-ocr", action="store_true", help="report OCR availability and exit")
    p.add_argument("--validate-only", action="store_true",
                   help="identify formats and check file safety, XML well-formedness and XSD only (no extraction)")
    p.add_argument("--no-xsd", action="store_true", help="skip XSD validation of XML")
    p.add_argument("--no-db", action="store_true", help="do not write the DuckDB tables")
    p.add_argument("--db-path", type=Path, default=None, help="DuckDB file (default: DUCKDB_PATH or data/transmutiq.duckdb)")
    p.add_argument("--reference-date", default=None, help="ISO date for date plausibility checks (default: today)")
    p.add_argument("--max-file-mb", type=float, default=20.0, help="maximum input file size in MiB (default: 20)")
    p.add_argument("--log-level", default=None, help="DEBUG, INFO, WARNING, ERROR")
    return p


def format_result(batch: BatchResult, written: dict[str, Path], db_counts: dict[str, int] | None) -> str:
    docs = batch.documents
    lines = [f"TransmutIQ Stage 5 document processing - {len(docs)} document(s) from {batch.input_dir}",
             "  NOTE: synthetic sample documents (fictional NordWerk GmbH). Extraction and validation only; "
             "no invoice is approved, rejected or paid.",
             f"  OCR : {'available - ' + (batch.ocr.version or '') if batch.ocr.available else 'NOT available'}",
             f"  LLM : {batch.llm_mode} ({batch.llm_calls} call(s))",
             "  file                                         format               method        status                   conf"]
    for d in sorted(docs, key=lambda x: x.metadata.relative_path):
        m, c = d.metadata, d.confidence
        lines.append(f"  {m.relative_path[:44]:<44} {m.detected_format.value[:20]:<20} {m.extraction_method.value:<13} "
                     f"{m.processing_status.value:<24} {f'{c.score:.2f}' if c else '-'}")
    if not batch.ocr.available and any(d.metadata.processing_status.value == "ocr_unavailable" for d in docs):
        lines.append(f"  OCR unavailable: {batch.ocr.message}")
    if written:
        lines.append(f"  results: {written['extraction_results'].parent}")
        lines.append(f"  report : {written['report']}")
    if db_counts is not None:
        lines.append(f"  DuckDB : document_intelligence.doc_documents = {db_counts.get('doc_documents')} rows")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging(args.log_level or settings.log_level)
    if args.check_ocr:
        avail = check_availability(args.ocr_languages, args.tesseract_cmd)
        print(f"OCR available: {avail.available}")
        print(f"  tesseract : {avail.command or 'not found'} ({avail.version or '-'})")
        print(f"  languages : {', '.join(avail.languages) or '-'}"
              + (f" (missing: {', '.join(avail.missing_languages)})" if avail.missing_languages else ""))
        print(f"  renderer  : {'pypdfium2' if avail.renderer_available else 'missing'}")
        print(f"  {avail.message}")
        return 0
    llm_mode = "mock" if args.mock else "groq" if args.groq else (args.llm or "off")
    try:
        if args.reference_date:
            date.fromisoformat(args.reference_date)
        config = DocumentIntelligenceConfig(
            llm_mode=llm_mode, llm_max_documents=args.llm_limit, llm_min_interval_seconds=args.llm_min_interval,
            llm_max_chars=args.llm_max_chars, ocr_mode=args.ocr, ocr_languages=args.ocr_languages,
            ocr_dpi=args.ocr_dpi, tesseract_cmd=args.tesseract_cmd, xsd_validation=not args.no_xsd,
            reference_date=args.reference_date, max_file_bytes=int(args.max_file_mb * 1024 * 1024),
            write_duckdb=not args.no_db)
    except (ValidationError, ValueError) as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return 2
    provider = None
    if llm_mode != "off" and not args.validate_only:
        from transmutiq.integrations.llm_provider import GroqProvider, LLMConfigurationError, MockLLMProvider  # noqa: PLC0415

        if llm_mode == "mock":
            provider = MockLLMProvider()
        else:
            try:
                provider = GroqProvider(settings)
            except LLMConfigurationError as exc:
                print(f"Groq mode needs GROQ_API_KEY: {exc}", file=sys.stderr)
                return 2
    input_dir = args.input_dir or settings.project_root / DEFAULT_INPUT
    output_dir = args.output_dir or settings.project_root / DEFAULT_OUTPUT
    try:
        processor = DocumentProcessor(config, llm_provider=provider, protected_dirs=settings.protected_dirs,
                                      validate_only=args.validate_only)
        batch = process_batch(input_dir, processor, select=args.select, recursive=not args.no_recursive)
        run_id = "DIRUN-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        written = write_files(batch, output_dir, run_id)
        counts = None
        if config.write_duckdb:
            counts = write_duckdb(batch, args.db_path or settings.database_path, run_id,
                                  sql_dir=settings.sql_dir / "document_intelligence")
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        logger.exception("document processing failed")
        print(f"pipeline error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    print(format_result(batch, written, counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
