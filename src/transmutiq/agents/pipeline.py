"""Batch execution of the exception agent: inputs -> assessments -> DuckDB (audit trail) -> exports.

Input modes:
* ``operational``: every recorded invoice (silver.invoices), replayed in receipt order. Duplicate detection and
  PO consumption only see invoices received earlier; the other controls use the operational state at the
  warehouse snapshot (a retrospective control review). Used for the evaluation against the Stage 1 labels.
* ``documents``: Stage 5 extraction results (``exports/document_intelligence/documents/*.json``).

Re-running is safe and repeatable: invoices already assessed are skipped unless ``reprocess`` is set (then a new
assessment is appended; nothing is overwritten); ``full_refresh`` drops and rebuilds the ``exception_agent``
schema. Findings, scores and decisions are deterministic for the same data and configuration.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

import duckdb

from transmutiq.agents.audit import SCHEMA, AuditStore, drop_schema, verify_audit_chain
from transmutiq.agents.config import AgentConfig
from transmutiq.agents.exception_agent import ExceptionAgent, as_processed
from transmutiq.agents.inputs import from_extracted_document, from_operational, load_stage5_documents
from transmutiq.agents.llm_assist import NarrativeWriter
from transmutiq.agents.outputs import write_outputs
from transmutiq.agents.repository import RepositoryError, load_reference_data
from transmutiq.agents.schemas import AgentInvoiceInput, InputSource, InvoiceAssessment
from transmutiq.config.data_access import assert_operational_path
from transmutiq.config.logging_config import get_logger
from transmutiq.config.settings import Settings, get_settings
from transmutiq.integrations.llm_provider import GroqProvider, LLMProvider, MockLLMProvider

logger = get_logger(__name__)
DEFAULT_DOCUMENTS = Path("exports") / "document_intelligence" / "documents"
DEFAULT_OUTPUT = Path("exports") / "exception_agent"


@dataclass
class AgentRunOptions:
    db_path: Path | None = None
    output_dir: Path | None = None
    mode: str = "operational"                       # operational | documents | both
    invoice_ids: list[str] | None = None
    limit: int | None = None
    documents: list[Path] | None = None
    full_refresh: bool = False
    reprocess: bool = False
    llm_mode: str = "off"                           # off | mock | groq
    llm_limit: int = 10
    llm_min_interval: float = 0.0
    config_path: Path | None = None
    config: AgentConfig | None = None
    processed_at: datetime | None = None
    reference_date: date | None = None              # processing date for Stage 5 documents
    skip_exports: bool = False
    sql_dir: Path | None = None
    provider: LLMProvider | None = None             # injected provider (tests)


@dataclass
class AgentRunResult:
    ok: bool
    run_id: str = ""
    assessments: list[InvoiceAssessment] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    decisions: dict[str, int] = field(default_factory=dict)
    outputs: dict[str, Path] = field(default_factory=dict)
    audit: dict[str, object] = field(default_factory=dict)
    db_path: Path | None = None
    output_dir: Path | None = None
    error: str | None = None


def _provider(options: AgentRunOptions, settings: Settings) -> LLMProvider | None:
    if options.llm_mode == "off":
        return None
    if options.provider is not None:
        return options.provider
    if options.llm_mode == "mock":
        return MockLLMProvider()
    if not settings.has_groq_credentials:
        raise ValueError("--llm groq needs GROQ_API_KEY (or use --llm mock / off; the agent works fully offline)")
    return GroqProvider(settings)


def _resolve(path: Path | None, default: Path, settings: Settings) -> Path:
    path = Path(path) if path is not None else default
    return path if path.is_absolute() else settings.project_root / path


def run_agent(options: AgentRunOptions, settings: Settings | None = None) -> AgentRunResult:
    settings = settings or get_settings()
    db_path = Path(options.db_path) if options.db_path else settings.database_path
    out_dir = _resolve(options.output_dir, DEFAULT_OUTPUT, settings)
    result = AgentRunResult(ok=False, db_path=db_path, output_dir=out_dir)
    try:
        cfg = options.config or AgentConfig.load(options.config_path)
        provider = _provider(options, settings)
        if not db_path.exists():
            raise RepositoryError(f"DuckDB warehouse not found: {db_path}. Run scripts/run_data_pipeline.py first.")
        assert_operational_path(db_path, settings.protected_dirs)
        started = options.processed_at or datetime.now(UTC).replace(tzinfo=None)
        run_id = "RUN-" + started.strftime("%Y%m%dT%H%M%S") + "-" + hashlib.sha256(
            f"{started.isoformat()}|{options.mode}|{cfg.config_hash()}".encode()).hexdigest()[:6].upper()
        con = duckdb.connect(str(db_path))
        try:
            if options.full_refresh:
                drop_schema(con)
            store = AuditStore(con)
            run_id = store.unique_run_id(run_id)  # two runs started in the same second get distinct ids
            result.run_id = run_id
            ref = load_reference_data(con)
            inputs = _inputs(options, ref, settings)
            done = store.assessed_keys()
            processed = store.processed_documents()
            agent = ExceptionAgent(cfg, ref, NarrativeWriter(provider, options.llm_mode, max_calls=options.llm_limit,
                                                             min_interval_seconds=options.llm_min_interval))
            doc_date = options.reference_date or started.date()
            con.execute("BEGIN TRANSACTION")
            for inv in inputs:
                if inv.invoice_key in done and not options.reprocess:
                    result.skipped.append(inv.invoice_key)
                    continue
                is_doc = inv.source is InputSource.STAGE5_DOCUMENT
                # a re-processed document only sees documents that were processed before it the first time,
                # so the original of a re-submitted copy never becomes a duplicate of its own copy
                first = next((n for n, p in enumerate(processed) if p.invoice_key == inv.invoice_key), None)
                visible = processed if first is None else processed[:first]
                assessment = agent.assess(inv, run_id=run_id, processed_at=started,
                                          processing_date=doc_date if is_doc else None, processed=visible)
                store.save_assessment(assessment)
                if is_doc:
                    entry = as_processed(assessment, inv)
                    processed.append(entry)
                    store.register_document(entry, run_id, started)
                result.assessments.append(assessment)
            counts = Counter(a.decision.decision.value for a in result.assessments)
            result.decisions = dict(sorted(counts.items()))
            store.save_run({
                "run_id": run_id, "started_at": started, "finished_at": datetime.now(UTC).replace(tzinfo=None),
                "agent_version": cfg.agent_version, "config_hash": cfg.config_hash(), "input_mode": options.mode,
                "llm_mode": options.llm_mode, "full_refresh": options.full_refresh,
                "invoices_assessed": len(result.assessments), "invoices_skipped": len(result.skipped),
                "approve_simulated": counts.get("APPROVE_SIMULATED", 0),
                "flag_for_review": counts.get("FLAG_FOR_REVIEW", 0),
                "reject_simulated": counts.get("REJECT_SIMULATED", 0),
                "escalate_to_human": counts.get("ESCALATE_TO_HUMAN", 0), "config_json": cfg.model_dump_json()})
            con.execute("COMMIT")
            _run_sql(con, options.sql_dir or settings.sql_dir / "exception_agent")
            result.audit = verify_audit_chain(con)
        except Exception:
            try:
                con.execute("ROLLBACK")
            except duckdb.Error:
                pass
            raise
        finally:
            con.close()
        if not options.skip_exports:
            result.outputs = write_outputs(result, cfg, out_dir)
        result.ok = True
    except (RepositoryError, ValueError, FileNotFoundError, duckdb.Error) as exc:
        result.error = f"{type(exc).__name__}: {exc}"
        logger.error("Exception agent run failed: %s", result.error)
    return result


def _inputs(options: AgentRunOptions, ref, settings: Settings) -> list[AgentInvoiceInput]:  # type: ignore[no-untyped-def]
    out: list[AgentInvoiceInput] = []
    if options.mode in ("operational", "both"):
        ids = options.invoice_ids or [r["invoice_id"] for r in ref.invoices]
        unknown = [i for i in ids if i not in ref.invoices_by_id]
        if unknown:
            raise ValueError(f"unknown invoice ids: {unknown[:5]}")
        order = {r["invoice_id"]: n for n, r in enumerate(ref.invoices)}
        out.extend(from_operational(ref, i) for i in sorted(ids, key=order.__getitem__))
    if options.mode in ("documents", "both"):
        paths = options.documents or [_resolve(None, DEFAULT_DOCUMENTS, settings)]
        for p in paths:
            if not Path(p).exists():
                raise FileNotFoundError(f"Stage 5 results not found: {p}. Run scripts/process_invoice_documents.py.")
        docs = load_stage5_documents(paths, settings.protected_dirs)
        out.extend(from_extracted_document(d) for d in docs)
    if options.limit is not None:
        out = out[: options.limit]
    return out


def _run_sql(con: duckdb.DuckDBPyConnection, sql_dir: Path) -> None:
    """Create the reporting views (constant SQL files shipped with the repository)."""
    if not sql_dir.exists():
        return
    for path in sorted(sql_dir.glob("*.sql")):
        con.execute(path.read_text(encoding="utf-8"))


def summary_rows(con: duckdb.DuckDBPyConnection) -> list[tuple]:
    return con.execute(f"SELECT decision, count(*) FROM {SCHEMA}.agent_assessments GROUP BY 1 ORDER BY 1").fetchall()


def as_json(result: AgentRunResult) -> str:
    return json.dumps({"run_id": result.run_id, "decisions": result.decisions, "skipped": len(result.skipped),
                       "audit": result.audit}, indent=2)
