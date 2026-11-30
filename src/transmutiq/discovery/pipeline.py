"""Stage 3 orchestration: extraction -> event log -> pm4py discovery -> SQL Gold -> maps, charts, exports.

Steps (each timed and recorded in the run summary):

 1. load settings, open the Stage 2 DuckDB warehouse (must exist)
 2. read operational source records (Silver only)
 3. extract events from e-mails and tickets (Groq, or deterministic rules in mock mode)
 4. normalise, validate, de-duplicate and combine with the recorded process events
 5. build the pm4py event log and run discovery (DFG, Inductive Miner, Petri net, token replay)
 6. write staging tables (schema ``discovery``) and build the Stage 3 Gold datasets from
    ``sql/discovery/*.sql`` (statistics, variants, waiting times, bottlenecks, rework, deviations)
 7. run technical checks (grain, reconciliation of SQL with pm4py, no labels)
 8. render process maps and charts, export CSV/Parquet/XES/JSON, write the summary

Re-running replaces every Stage 3 table and export, so counts never accumulate. Only the
LLM extraction cache persists between runs (``--force`` ignores it).
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

import pandas as pd

from transmutiq.config.logging_config import get_logger
from transmutiq.config.settings import LLMMode, Settings, get_settings
from transmutiq.data_platform.database import Database, DataPlatformError, sql_files
from transmutiq.data_platform.gold import parse_gold_datasets
from transmutiq.discovery import mining
from transmutiq.discovery.extraction import (
    ExtractionAttempt,
    LLMEventExtractor,
    RuleBasedExtractor,
    extract_records,
    select_records,
)
from transmutiq.discovery.models import CommunicationExtraction, ExtractionMethod, SourceRecord
from transmutiq.discovery.normalization import EVENT_LOG_COLUMNS, ValidationConfig, build_event_log
from transmutiq.discovery.quality import category_consistency, compare_methods, discovery_checks, load_categories
from transmutiq.discovery.sources import (
    load_communication_records,
    load_operational_events,
    load_reference_data,
    require_sources,
)
from transmutiq.integrations.llm_provider import GroqProvider, LLMProvider

logger = get_logger(__name__)
R = TypeVar("R")

DISCLAIMER = ("All data describes the fictional NordWerk GmbH and is synthetic. Discovered processes describe the "
              "synthetic event log, not a real company's accounts payable department.")
OUTPUT_SUBDIRS = ("csv", "parquet", "maps", "charts", "reports")


class DiscoveryError(DataPlatformError):
    """Stage 3 failed (message explains why)."""


@dataclass
class DiscoveryOptions:
    mock: bool | None = None                 # True: rules; False: Groq required; None: Groq if a key is set
    force: bool = False                      # ignore the LLM extraction cache
    limit: int | None = None                 # examine at most N communications (stratified sample)
    output_dir: Path | None = None           # default: <exports>/process_discovery
    skip_visualizations: bool = False
    skip_exports: bool = False
    db_path: Path | None = None
    sql_dir: Path | None = None
    fallback_to_rules: bool = False          # extract failed/skipped LLM records with the rules (labelled as such)
    compare_with_rules: bool = True          # in Groq runs, also run the rules on the same records for agreement
    noise_threshold: float = 0.2             # Inductive Miner noise threshold (IMf)
    min_confidence: float = 0.6
    reject_confidence: float = 0.3
    duplicate_window_minutes: int = 120
    bottleneck_min_cases: int = 20
    bottleneck_median_hours: float = 48.0
    bottleneck_p90_hours: float = 120.0
    bottleneck_threshold_hours: float = 72.0
    bottleneck_exceed_share: float = 0.25
    term_driven_due_share: float = 0.9
    long_gap_hours: float = 240.0
    unusual_variant_max_share: float = 0.01
    main_path_share: float = 0.02
    llm_min_interval_seconds: float = 1.0
    llm_max_consecutive_failures: int = 5

    def sql_variables(self) -> dict[str, float]:
        return {
            "min_confidence": float(self.min_confidence),
            "bottleneck_min_cases": float(self.bottleneck_min_cases),
            "bottleneck_median_hours": float(self.bottleneck_median_hours),
            "bottleneck_p90_hours": float(self.bottleneck_p90_hours),
            "bottleneck_threshold_hours": float(self.bottleneck_threshold_hours),
            "bottleneck_exceed_share": float(self.bottleneck_exceed_share),
            "term_driven_due_share": float(self.term_driven_due_share),
            "long_gap_hours": float(self.long_gap_hours),
            "unusual_variant_max_share": float(self.unusual_variant_max_share),
        }


@dataclass
class DiscoveryRunResult:
    run_id: str
    started_at: str
    status: str = "running"
    extraction_method: str | None = None
    extraction_model: str | None = None
    database_path: str | None = None
    output_dir: str | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success"


# ---------------------------------------------------------------------------
# DDL of the staging schema
# ---------------------------------------------------------------------------
EVENT_LOG_DDL = """
CREATE OR REPLACE TABLE discovery.event_log (
    event_id VARCHAR NOT NULL, case_id VARCHAR, invoice_id VARCHAR, supplier_id VARCHAR, activity VARCHAR,
    activity_raw VARCHAR, event_timestamp TIMESTAMP, event_date DATE, timestamp_quality VARCHAR NOT NULL,
    timestamp_upper_bound TIMESTAMP, department_id VARCHAR, employee_id VARCHAR, employee_role VARCHAR,
    performer_type VARCHAR, outcome VARCHAR, exception_category VARCHAR, confidence DOUBLE NOT NULL,
    source_type VARCHAR NOT NULL, source_record_id VARCHAR NOT NULL, source_system VARCHAR,
    extraction_method VARCHAR NOT NULL, extraction_model VARCHAR, prompt_version VARCHAR,
    extraction_timestamp TIMESTAMP NOT NULL, evidence VARCHAR, case_link_method VARCHAR NOT NULL,
    validation_status VARCHAR NOT NULL, validation_messages VARCHAR, duplicate_of_event_id VARCHAR,
    include_in_mining BOOLEAN NOT NULL, source_priority INTEGER NOT NULL, approval_level INTEGER,
    run_id VARCHAR NOT NULL
)"""

EXTRACTION_LOG_DDL = """
CREATE OR REPLACE TABLE discovery.extraction_log (
    source_type VARCHAR NOT NULL, source_record_id VARCHAR NOT NULL, content_sha256 VARCHAR NOT NULL,
    extraction_method VARCHAR NOT NULL, extraction_model VARCHAR, prompt_version VARCHAR, status VARCHAR NOT NULL,
    candidate_count INTEGER, event_count INTEGER, attempts INTEGER, prompt_tokens BIGINT, completion_tokens BIGINT,
    latency_ms DOUBLE, from_cache BOOLEAN, error VARCHAR, extracted_at TIMESTAMP NOT NULL, run_id VARCHAR NOT NULL
)"""

CACHE_DDL = """
CREATE TABLE IF NOT EXISTS discovery.extraction_cache (
    source_type VARCHAR NOT NULL, source_record_id VARCHAR NOT NULL, content_sha256 VARCHAR NOT NULL,
    extraction_method VARCHAR NOT NULL, extraction_model VARCHAR NOT NULL, prompt_version VARCHAR NOT NULL,
    status VARCHAR NOT NULL, response_json VARCHAR NOT NULL, attempts INTEGER, prompt_tokens BIGINT,
    completion_tokens BIGINT, latency_ms DOUBLE, created_at TIMESTAMP NOT NULL
)"""

RUNS_DDL = """
CREATE TABLE IF NOT EXISTS discovery.runs (
    run_id VARCHAR NOT NULL, started_at TIMESTAMP NOT NULL, finished_at TIMESTAMP, status VARCHAR NOT NULL,
    extraction_method VARCHAR, extraction_model VARCHAR, records_examined INTEGER, events_total INTEGER,
    events_mined INTEGER, error VARCHAR
)"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


class DiscoveryPipeline:
    def __init__(self, options: DiscoveryOptions | None = None, settings: Settings | None = None,
                 provider: LLMProvider | None = None) -> None:
        self.options = options or DiscoveryOptions()
        self.settings = settings or get_settings()
        self._provider = provider
        s = self.settings
        self.db_path = Path(self.options.db_path) if self.options.db_path else s.database_path
        self.sql_dir = (Path(self.options.sql_dir) if self.options.sql_dir else s.sql_dir) / "discovery"
        self.output_dir = (Path(self.options.output_dir) if self.options.output_dir
                           else s.exports_dir / "process_discovery")
        self.result = DiscoveryRunResult(run_id=uuid.uuid4().hex, started_at=_utc_now().isoformat(),
                                         database_path=str(self.db_path), output_dir=str(self.output_dir))
        self.extracted_at = _utc_now()
        self.notes: list[str] = []

    # -- helpers ---------------------------------------------------------------
    def _step(self, name: str, func: Callable[[], R], detail: Callable[[R], str] | None = None) -> R:
        started = time.perf_counter()
        logger.info("discovery step %s ...", name)
        try:
            value = func()
        except Exception as exc:
            self.result.steps.append({"step": name, "status": "failed", "seconds": round(time.perf_counter() - started, 2),
                                      "detail": f"{type(exc).__name__}: {exc}"})
            raise
        self.result.steps.append({"step": name, "status": "success", "seconds": round(time.perf_counter() - started, 2),
                                  "detail": detail(value) if detail else ""})
        return value

    def _extractor(self) -> RuleBasedExtractor | LLMEventExtractor:
        opts = self.options
        if opts.mock is True:
            return RuleBasedExtractor()
        if self._provider is not None:
            provider = self._provider
        elif opts.mock is False or self.settings.effective_llm_mode is LLMMode.GROQ:
            provider = GroqProvider(self.settings)  # raises LLMConfigurationError without a key
        else:
            return RuleBasedExtractor()
        return LLMEventExtractor(provider, min_interval_seconds=opts.llm_min_interval_seconds,
                                 max_consecutive_failures=opts.llm_max_consecutive_failures)

    # -- cache -------------------------------------------------------------------
    def _cache_get(self, db: Database) -> Callable[..., ExtractionAttempt | None]:
        def get(record: SourceRecord, digest: str, method: str, model: str | None, prompt: str) -> ExtractionAttempt | None:
            if self.options.force or model is None:
                return None
            row = db.execute(
                "SELECT status, response_json, attempts, prompt_tokens, completion_tokens, latency_ms, extraction_model "
                "FROM discovery.extraction_cache WHERE source_type = ? AND source_record_id = ? AND content_sha256 = ? "
                "AND extraction_method = ? AND extraction_model = ? AND prompt_version = ?",
                [record.source_type.value, record.source_record_id, digest, method, model, prompt]).fetchone()
            if row is None:
                return None
            parsed = CommunicationExtraction.model_validate_json(row[1])  # re-validated, never trusted blindly
            return ExtractionAttempt(candidates=list(parsed.events), status=row[0], attempts=row[2] or 0,
                                     prompt_tokens=0, completion_tokens=0, latency_ms=0.0, model=row[6], raw=row[1])
        return get

    def _cache_put(self, db: Database) -> Callable[..., None]:
        def put(record: SourceRecord, digest: str, method: str, model: str | None, prompt: str,
                attempt: ExtractionAttempt) -> None:
            if model is None or attempt.raw is None:
                return
            key = [record.source_type.value, record.source_record_id, method, model, prompt]
            db.execute("DELETE FROM discovery.extraction_cache WHERE source_type = ? AND source_record_id = ? "
                       "AND extraction_method = ? AND extraction_model = ? AND prompt_version = ?", key)
            db.execute("INSERT INTO discovery.extraction_cache VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       [record.source_type.value, record.source_record_id, digest, method, model, prompt,
                        attempt.status, attempt.raw, attempt.attempts, attempt.prompt_tokens,
                        attempt.completion_tokens, attempt.latency_ms, _utc_now()])
        return put

    # -- run ---------------------------------------------------------------------
    def run(self) -> DiscoveryRunResult:
        res, opts = self.result, self.options
        started = time.perf_counter()
        db: Database | None = None
        try:
            if not self.db_path.exists():
                raise DiscoveryError(f"DuckDB warehouse not found: {self.db_path}. "
                                     "Build it first: python scripts/run_data_pipeline.py --full-refresh")
            if not self.sql_dir.is_dir():
                raise DiscoveryError(f"Stage 3 SQL directory not found: {self.sql_dir}")
            db = Database(self.db_path)
            db.connect()
            require_sources(db)
            db.execute("CREATE SCHEMA IF NOT EXISTS discovery")
            db.execute(CACHE_DDL)
            db.execute(RUNS_DDL)

            ops, records, ref = self._step(
                "load_sources",
                lambda: (load_operational_events(db), load_communication_records(db), load_reference_data(db)),
                lambda v: f"{len(v[0])} process events, {len(v[1])} communications")
            selected = select_records(records, opts.limit)
            extractor = self._extractor()
            res.extraction_method = extractor.method.value
            res.extraction_model = extractor.model
            output = self._step(
                "extract_events",
                lambda: extract_records(selected, extractor, ref, extracted_at=self.extracted_at,
                                        cache_get=self._cache_get(db), cache_put=self._cache_put(db)),
                lambda o: f"{extractor.method.value}: {len(o.events)} events from {len(selected)} records")
            if output.circuit_open_reason:
                self.notes.append(output.circuit_open_reason)
            events, logs = list(output.events), list(output.logs)

            if opts.fallback_to_rules and extractor.method is ExtractionMethod.GROQ_LLM:
                retry_ids = {lg.source_record_id for lg in logs if lg.status in ("failed", "skipped")}
                if retry_ids:
                    fb = extract_records([r for r in selected if r.source_record_id in retry_ids], RuleBasedExtractor(),
                                         ref, extracted_at=self.extracted_at)
                    events += fb.events
                    logs = [lg for lg in logs if lg.source_record_id not in retry_ids] + fb.logs
                    self.notes.append(f"{len(retry_ids)} records whose LLM extraction failed or was skipped were "
                                      "extracted with the deterministic rules (labelled deterministic_rules)")

            comparison = None
            if extractor.method is ExtractionMethod.GROQ_LLM and opts.compare_with_rules:
                rules_out = extract_records(selected, RuleBasedExtractor(), ref, extracted_at=self.extracted_at)
                llm_ok = {lg.source_record_id for lg in output.logs if lg.status in ("extracted", "no_events")}
                comparison = compare_methods(sorted(llm_ok), [e for e in output.events if e.source_record_id in llm_ok],
                                             rules_out.events)
            categories = load_categories(db)
            examined_ok = [lg.source_record_id for lg in logs if lg.status in ("extracted", "no_events")]
            consistency = category_consistency(examined_ok, events, categories)

            cfg = ValidationConfig(min_confidence=opts.min_confidence, reject_confidence=opts.reject_confidence,
                                   duplicate_window_minutes=opts.duplicate_window_minutes)
            log = self._step("normalize_validate", lambda: build_event_log(ops, events, ref, self.extracted_at, cfg),
                             lambda df: f"{len(df)} events, {int(df['include_in_mining'].sum())} for mining")
            pm_df = self._step("build_pm4py_log", lambda: mining.to_pm4py_dataframe(log),
                               lambda df: f"{len(df)} events, {df[mining.CASE_KEY].nunique() if len(df) else 0} cases")
            discovery = self._step("discover_process", lambda: mining.discover(pm_df, noise_threshold=opts.noise_threshold),
                                   lambda r: f"{len(r.dfg)} DFG edges, {len(r.variants)} variants, "
                                             f"model={'yes' if r.model_discovered else 'no'}")
            if discovery.errors:
                self.notes.extend(discovery.errors)

            self._step("write_staging", lambda: self._write_staging(db, log, logs, discovery, comparison, consistency,
                                                                    selected, records),
                       lambda _: "discovery.* tables written")
            datasets = self._step("transform_gold", lambda: self._run_sql(db), lambda d: f"{len(d)} Gold datasets")
            checks = self._step("check_outputs", lambda: discovery_checks(db),
                                lambda c: f"{sum(1 for x in c if x['status'] != 'pass')} failed of {len(c)}")
            self._write_checks(db, checks)

            maps: dict[str, Any] = {"files": [], "notes": ["visualizations skipped (--skip-visualizations)"]}
            charts: dict[str, Any] = {"files": [], "errors": []}
            if not opts.skip_visualizations:
                self._reset_output_dirs(("maps", "charts"))
                maps = self._step("render_process_maps", lambda: mining.write_process_maps(
                    discovery, pm_df, self.output_dir / "maps", main_path_share=opts.main_path_share),
                    lambda m: f"{len(m['files'])} files, renderer={m.get('renderer')}")
                from transmutiq.discovery.visualizations import write_charts  # noqa: PLC0415 - matplotlib is heavy

                charts = self._step("render_charts", lambda: write_charts(db, self.output_dir / "charts"),
                                    lambda c: f"{len(c['files'])} charts")
                self.notes.extend(maps.get("notes", []))
                self.notes.extend(charts.get("errors", []))

            summary = self._summary(db, log, logs, discovery, datasets, checks, maps, charts, comparison, consistency,
                                    selected, records)
            res.summary = summary
            if not opts.skip_exports:
                self._step("export", lambda: self._export(db, datasets, pm_df, summary, comparison, consistency),
                           lambda files: f"{len(files)} files")
            failed = [c["check_id"] for c in checks if c["status"] != "pass"]
            if failed:
                raise DiscoveryError(f"Stage 3 output checks failed: {failed}")
            res.status = "success"
        except Exception as exc:
            res.status = "failed"
            res.error = f"{type(exc).__name__}: {exc}"
            logger.error("discovery run %s failed: %s", res.run_id, res.error)
        finally:
            res.summary.setdefault("run", {})["seconds"] = round(time.perf_counter() - started, 2)
            if db is not None:
                try:
                    self._record_run(db)
                finally:
                    db.close()
            if res.summary and not self.options.skip_exports:
                try:
                    self._write_summary_files(res)
                except OSError as exc:  # pragma: no cover - never mask the original outcome
                    logger.warning("could not write the run summary: %s", exc)
        return res

    # -- staging -----------------------------------------------------------------------------
    def _write_staging(self, db: Database, log: pd.DataFrame, logs: list[Any], discovery: mining.DiscoveryResult,
                       comparison: dict[str, Any] | None, consistency: Any, selected: list[SourceRecord],
                       records: list[SourceRecord]) -> None:
        run_id = self.result.run_id
        with db.transaction():
            db.execute(EVENT_LOG_DDL)
            frame = log.assign(run_id=run_id)
            db.con.register("event_log_df", frame)
            cols = ", ".join(f'"{c}"' for c in [*EVENT_LOG_COLUMNS, "run_id"])
            db.execute(f"INSERT INTO discovery.event_log ({cols}) SELECT {cols} FROM event_log_df")
            db.con.unregister("event_log_df")

            db.execute(EXTRACTION_LOG_DDL)
            rows = [[lg.source_type.value, lg.source_record_id, lg.content_sha256, lg.extraction_method.value,
                     lg.extraction_model, lg.prompt_version, lg.status, lg.candidate_count, lg.event_count,
                     lg.attempts, lg.prompt_tokens, lg.completion_tokens, lg.latency_ms, lg.from_cache, lg.error,
                     lg.extracted_at, run_id] for lg in logs]
            if rows:
                db.con.executemany("INSERT INTO discovery.extraction_log VALUES "
                                   "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)

            db.execute("CREATE OR REPLACE TABLE discovery.pm4py_dfg (from_activity VARCHAR, to_activity VARCHAR, "
                       "frequency BIGINT, median_seconds DOUBLE, mean_seconds DOUBLE, min_seconds DOUBLE, "
                       "max_seconds DOUBLE)")
            dfg_rows = []
            for (a, b), n in sorted(discovery.dfg.items()):
                perf = discovery.performance_dfg.get((a, b), {})
                dfg_rows.append([a, b, n, perf.get("median"), perf.get("mean"), perf.get("min"), perf.get("max")])
            if dfg_rows:
                db.con.executemany("INSERT INTO discovery.pm4py_dfg VALUES (?, ?, ?, ?, ?, ?, ?)", dfg_rows)

            db.execute("CREATE OR REPLACE TABLE discovery.pm4py_endpoints (kind VARCHAR, activity VARCHAR, "
                       "case_count BIGINT)")
            ends = [["start", a, n] for a, n in sorted(discovery.start_activities.items())]
            ends += [["end", a, n] for a, n in sorted(discovery.end_activities.items())]
            if ends:
                db.con.executemany("INSERT INTO discovery.pm4py_endpoints VALUES (?, ?, ?)", ends)

            db.execute("CREATE OR REPLACE TABLE discovery.pm4py_variants (variant VARCHAR, activity_count INTEGER, "
                       "case_count BIGINT)")
            var_rows = [[mining.VARIANT_SEPARATOR.join(v), len(v), n] for v, n in sorted(discovery.variants.items())]
            if var_rows:
                db.con.executemany("INSERT INTO discovery.pm4py_variants VALUES (?, ?, ?)", var_rows)

            db.execute("CREATE OR REPLACE TABLE discovery.pm4py_algorithms (algorithm VARCHAR, parameters VARCHAR, "
                       "status VARCHAR, seconds DOUBLE, error VARCHAR)")
            alg = [[a["algorithm"], json.dumps(a.get("parameters", {})), a["status"], a.get("seconds"), a.get("error")]
                   for a in discovery.algorithms]
            if alg:
                db.con.executemany("INSERT INTO discovery.pm4py_algorithms VALUES (?, ?, ?, ?, ?)", alg)

            db.execute("CREATE OR REPLACE TABLE discovery.run_info (section VARCHAR, metric VARCHAR, "
                       "value_numeric DOUBLE, value_text VARCHAR, description VARCHAR)")
            db.con.executemany("INSERT INTO discovery.run_info VALUES (?, ?, ?, ?, ?)",
                               self._run_info(discovery, comparison, consistency, selected, records))

            db.execute("CREATE OR REPLACE TABLE discovery.category_consistency (category VARCHAR, consistent BIGINT, "
                       "inconsistent BIGINT)")
            cc = [[k, v.get("consistent", 0), v.get("inconsistent", 0)] for k, v in consistency.by_category.items()]
            if cc:
                db.con.executemany("INSERT INTO discovery.category_consistency VALUES (?, ?, ?)", cc)

    def _run_info(self, d: mining.DiscoveryResult, comparison: dict[str, Any] | None, consistency: Any,
                  selected: list[SourceRecord], records: list[SourceRecord]) -> list[list[Any]]:
        o, r = self.options, self.result
        rows: list[list[Any]] = [
            ["run", "run_id", None, r.run_id, "Identifier of the discovery run"],
            ["run", "run_started_at", None, r.started_at, "UTC start time"],
            ["run", "extraction_method", None, r.extraction_method,
             "groq_llm = Groq LLM extraction; deterministic_rules = offline mock mode (rule-based, not an LLM)"],
            ["run", "extraction_model", None, r.extraction_model or "none (deterministic rules)", "LLM model id"],
            ["run", "communications_available", float(len(records)), None, "E-mails and tickets in Silver"],
            ["run", "communications_selected", float(len(selected)), None,
             "Communications examined (all, or a stratified sample with --limit)"],
            ["run", "limit", float(o.limit) if o.limit is not None else None, None, "--limit value (null = none)"],
            ["discovery", "algorithms", float(len(d.algorithms)), "; ".join(a["algorithm"] for a in d.algorithms),
             "pm4py algorithms executed"],
            ["discovery", "noise_threshold", o.noise_threshold, None, "Inductive Miner noise threshold"],
            ["discovery", "log_events", float(d.diagnostics.events), None, "Events in the pm4py event log"],
            ["discovery", "log_cases", float(d.diagnostics.cases), None, "Cases in the pm4py event log"],
            ["discovery", "log_activities", float(d.diagnostics.activities), None, "Activities in the pm4py event log"],
            ["discovery", "log_suitable", float(d.diagnostics.suitable), "; ".join(d.diagnostics.reasons) or None,
             "1 = log suitable for discovery"],
            ["discovery", "timestamp_ties", float(d.diagnostics.timestamp_ties), None,
             "Events sharing a timestamp with another event of the same case (ordered by source priority, id)"],
            ["discovery", "dfg_edges", float(len(d.dfg)), None, "Directly-follows relations discovered"],
            ["discovery", "pm4py_variants", float(len(d.variants)), None, "Variants according to pm4py.get_variants"],
        ]
        for key, value in sorted(d.metrics.items()):
            rows.append(["model", key, float(value), None, "pm4py Inductive Miner model / token-based replay metric"])
        for key, value in sorted(o.sql_variables().items()):
            rows.append(["thresholds", key, value, None, "Documented threshold (DiscoveryOptions)"])
        rows.append(["thresholds", "duplicate_window_minutes", float(o.duplicate_window_minutes), None,
                     "Same case + same business event within this window = duplicate candidate"])
        rows.append(["quality", "category_consistency_rate", consistency.rate, None,
                     "Share of examined records whose extracted activity agrees with the operational mailbox/"
                     "service-desk category (never shown to the extractor)"])
        if comparison is not None:
            rows.append(["quality", "groq_rules_identical_share", comparison["identical_share"], None,
                         "Share of records where Groq and the rules extracted the same activity set"])
        return rows

    def _write_checks(self, db: Database, checks: list[dict[str, Any]]) -> None:
        db.execute("CREATE OR REPLACE TABLE discovery.quality_checks (check_id VARCHAR, description VARCHAR, "
                   "status VARCHAR, affected_count BIGINT, affected_examples VARCHAR, error VARCHAR)")
        db.con.executemany("INSERT INTO discovery.quality_checks VALUES (?, ?, ?, ?, ?, ?)",
                           [[c["check_id"], c["description"], c["status"], c["affected_count"],
                             "; ".join(c["affected_examples"]), c["error"]] for c in checks])

    def _run_sql(self, db: Database) -> list[Any]:
        datasets = parse_gold_datasets(self.sql_dir)
        db.set_variables(self.options.sql_variables())
        for path in sql_files(self.sql_dir):
            logger.info("discovery gold: executing %s", path.name)
            db.execute_sql_file(path)
        missing = [d.table for d in datasets if not db.table_exists("gold", d.name)]
        if missing:
            raise DiscoveryError(f"Stage 3 SQL declared datasets that were not created: {missing}")
        return datasets

    def _record_run(self, db: Database) -> None:
        r = self.result
        s = r.summary
        try:
            db.execute("INSERT INTO discovery.runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                r.run_id, datetime.fromisoformat(r.started_at), _utc_now(), r.status, r.extraction_method,
                r.extraction_model, s.get("sources", {}).get("records_examined"),
                s.get("events", {}).get("total_events"), s.get("event_log", {}).get("events"), r.error])
        except Exception as exc:  # noqa: BLE001 - run history must never mask the run outcome
            logger.warning("could not record the discovery run: %s", exc)

    # -- summary and exports -------------------------------------------------------------------
    def _summary(self, db: Database, log: pd.DataFrame, logs: list[Any], d: mining.DiscoveryResult, datasets: list[Any],
                 checks: list[dict[str, Any]], maps: dict[str, Any], charts: dict[str, Any],
                 comparison: dict[str, Any] | None, consistency: Any, selected: list[SourceRecord],
                 records: list[SourceRecord]) -> dict[str, Any]:
        def rows(sql: str) -> list[dict[str, Any]]:
            df = db.execute(sql).df()
            return json.loads(df.to_json(orient="records", date_format="iso"))

        status_counts = Counter(lg.status for lg in logs)
        extracted = log[log["source_type"] != "process_event"]
        usage = {"prompt_tokens": int(sum(lg.prompt_tokens for lg in logs)),
                 "completion_tokens": int(sum(lg.completion_tokens for lg in logs)),
                 "llm_calls_from_cache": int(sum(1 for lg in logs if lg.from_cache))}
        return {
            "disclaimer": DISCLAIMER,
            "run": {"run_id": self.result.run_id, "started_at": self.result.started_at,
                    "extraction_method": self.result.extraction_method,
                    "extraction_model": self.result.extraction_model,
                    "extraction_note": ("Events extracted by the Groq-hosted LLM." if self.result.extraction_method ==
                                        "groq_llm" else "Mock mode: events extracted by deterministic rules; no LLM "
                                        "was called."),
                    "options": {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(self.options).items()},
                    "database": str(self.db_path)},
            "sources": {"communications_available": len(records), "records_examined": len(selected),
                        "emails_examined": sum(1 for r in selected if r.source_type.value == "email"),
                        "tickets_examined": sum(1 for r in selected if r.source_type.value == "support_ticket"),
                        "extraction_status": dict(status_counts), "llm_usage": usage},
            "events": {
                "total_events": len(log),
                "original_process_events": int((log["source_type"] == "process_event").sum()),
                "extracted_events": len(extracted),
                "extracted_by_method": extracted["extraction_method"].value_counts().to_dict(),
                "validation_status": log["validation_status"].value_counts().to_dict(),
                "extracted_validation_status": extracted["validation_status"].value_counts().to_dict(),
                "timestamp_quality": log["timestamp_quality"].value_counts().to_dict(),
                "extracted_in_mining_log": int(extracted["include_in_mining"].sum()),
                "extracted_mined_by_activity": extracted[extracted["include_in_mining"]]["activity"]
                .value_counts().to_dict(),
            },
            "event_log": asdict(d.diagnostics),
            "discovery": {"algorithms": d.algorithms, "metrics": d.metrics, "dfg_edges": len(d.dfg),
                          "variants_pm4py": len(d.variants), "errors": d.errors,
                          "process_tree": str(d.process_tree) if d.process_tree is not None else None},
            "variants": {"count": db.scalar("SELECT count(*) FROM gold.process_variants"),
                         "unusual": db.scalar("SELECT count(*) FROM gold.process_variants WHERE is_unusual"),
                         "top": rows("SELECT variant_id, case_count, share_of_cases, cumulative_share_of_cases, "
                                     "has_rework, has_exception, variant FROM gold.process_variants "
                                     "ORDER BY variant_rank LIMIT 10")},
            "activities": rows("SELECT activity, event_count, case_count, share_of_cases, repeat_event_count, "
                               "operational_event_count, email_event_count, ticket_event_count, "
                               "median_hours_since_previous_event FROM gold.process_activity_statistics "
                               "ORDER BY event_count DESC"),
            "waiting_times": rows("SELECT segment, cases_with_start, cases_observed, cases_missing_end, "
                                  "median_elapsed_hours, p90_elapsed_hours, share_over_threshold "
                                  "FROM gold.process_waiting_time_summary ORDER BY segment"),
            "bottlenecks": rows("SELECT scope, item, affected_cases, median_hours, p90_hours, share_over_threshold, "
                                "total_elapsed_case_hours, share_paid_by_due_date, bottleneck_rank FROM gold.process_bottlenecks "
                                "WHERE is_bottleneck ORDER BY scope, bottleneck_rank"),
            "term_driven_waits": rows("SELECT scope, item, affected_cases, median_hours, share_paid_by_due_date "
                                      "FROM gold.process_bottlenecks WHERE term_driven_wait AND sufficient_volume "
                                      "ORDER BY total_elapsed_case_hours DESC"),
            "approval_delays": rows("SELECT coalesce(approver_role, 'unknown') AS approver_role, count(*) AS approvals, "
                                    "round(median(approval_hours), 2) AS median_hours, "
                                    "round(quantile_cont(approval_hours, 0.9), 2) AS p90_hours, "
                                    "count(CASE WHEN over_threshold THEN 1 END) AS over_threshold "
                                    "FROM gold.process_approval_delays GROUP BY 1 ORDER BY median_hours DESC"),
            "rework": rows("SELECT * FROM gold.process_rework_summary ORDER BY cases_with_rework DESC"),
            "rework_loops": rows("SELECT * FROM gold.process_rework_loops ORDER BY loop_count DESC LIMIT 10"),
            "deviations": rows("SELECT * FROM gold.process_deviation_summary ORDER BY case_count DESC"),
            "exception_delays": rows("SELECT * FROM gold.process_exception_delays ORDER BY case_count DESC"),
            "departments": rows("SELECT * FROM gold.process_department_summary ORDER BY event_count DESC"),
            "quality": {"metrics": rows("SELECT section, metric, value FROM gold.process_discovery_quality"),
                        "category_consistency": {"records": consistency.records, "consistent": consistency.consistent,
                                                 "rate": consistency.rate, "by_category": consistency.by_category,
                                                 "inconsistent_examples": consistency.inconsistent[:20]},
                        "groq_vs_rules": ({k: v for k, v in comparison.items() if k != "rows"}
                                          if comparison else None),
                        "checks": checks},
            "gold_datasets": {d_.table: db.row_count("gold", d_.name) for d_ in datasets},
            "visualizations": {"process_maps": maps, "charts": charts},
            "notes": self.notes,
            "limitations": LIMITATIONS,
        }

    def _reset_output_dirs(self, names: tuple[str, ...]) -> None:
        for name in names:
            target = self.output_dir / name
            if target.is_dir():
                shutil.rmtree(target)
            target.mkdir(parents=True, exist_ok=True)

    def _export(self, db: Database, datasets: list[Any], pm_df: pd.DataFrame, summary: dict[str, Any],
                comparison: dict[str, Any] | None, consistency: Any) -> list[str]:
        self._reset_output_dirs(("csv", "parquet", "reports"))
        out = self.output_dir
        written: list[str] = []
        manifest: list[dict[str, Any]] = []
        for ds in datasets:
            csv_path, pq_path = out / "csv" / f"{ds.name}.csv", out / "parquet" / f"{ds.name}.parquet"
            db.execute(f"COPY (SELECT * FROM {ds.table}) TO '{_sql_path(csv_path)}' (HEADER, DELIMITER ',')")
            db.execute(f"COPY (SELECT * FROM {ds.table}) TO '{_sql_path(pq_path)}' (FORMAT PARQUET)")
            rows = db.row_count("gold", ds.name)
            back = db.scalar(f"SELECT count(*) FROM read_parquet('{_sql_path(pq_path)}')")
            if back != rows:
                raise DiscoveryError(f"Parquet export of {ds.table} has {back} rows, expected {rows}")
            manifest.append({"dataset": ds.table, "description": ds.description, "grain": ds.grain, "rows": rows,
                             "csv": _rel(csv_path, out), "parquet": _rel(pq_path, out)})
            written += [str(csv_path), str(pq_path)]
        reports = out / "reports"
        extra_tables = {"extraction_log": "discovery.extraction_log", "quality_checks": "discovery.quality_checks",
                        "category_consistency": "discovery.category_consistency",
                        "pm4py_algorithms": "discovery.pm4py_algorithms"}
        for name, table in extra_tables.items():
            path = reports / f"{name}.csv"
            db.execute(f"COPY (SELECT * FROM {table}) TO '{_sql_path(path)}' (HEADER, DELIMITER ',')")
            written.append(str(path))
        if comparison is not None:
            path = reports / "extraction_groq_vs_rules.csv"
            pd.DataFrame(comparison["rows"]).to_csv(path, index=False, lineterminator="\n")
            written.append(str(path))
        if len(pm_df):
            pm4py = mining.import_pm4py()
            xes = reports / "event_log.xes"
            import contextlib  # noqa: PLC0415
            import io  # noqa: PLC0415
            import warnings  # noqa: PLC0415

            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                    warnings.catch_warnings():
                # pm4py advertises an optional faster XES writer (r4pm); the bundled writer is used deliberately
                warnings.filterwarnings("ignore", message=".*r4pm.*", category=UserWarning)
                pm4py.write_xes(pm_df[[mining.CASE_KEY, mining.ACTIVITY_KEY, mining.TIMESTAMP_KEY, "event_id",
                                       "source_type", "extraction_method"]], str(xes))
            written.append(str(xes))
        quality_md = reports / "discovery_quality_report.md"
        quality_md.write_text(render_quality_markdown(summary), encoding="utf-8", newline="\n")
        written.append(str(quality_md))
        (out / "export_manifest.json").write_text(json.dumps(
            {"run_id": self.result.run_id, "disclaimer": DISCLAIMER, "datasets": manifest}, indent=2,
            ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        written.append(str(out / "export_manifest.json"))
        return written

    def _write_summary_files(self, res: DiscoveryRunResult) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        payload = {"status": res.status, "error": res.error, "steps": res.steps, **res.summary}
        (self.output_dir / "discovery_summary.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8", newline="\n")


def _sql_path(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path).replace("\\", "/").replace("'", "''")


def _rel(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()


LIMITATIONS: list[str] = [
    "The company and all records are synthetic; process maps describe the synthetic event log only.",
    "Events are instantaneous (no start/complete lifecycle), so active processing time is not observable; all "
    "durations are observed elapsed times between events.",
    "Events with only a date, an upper bound or no time are kept in gold.discovered_events but excluded from mining.",
    "Absence of an event is reported as a missing-event indicator, not as proof that the activity did not happen.",
    "The deterministic rules (mock mode) were written for the correspondence phrasing of the synthetic data set; "
    "unfamiliar wording yields no event. The Groq path is not limited to those phrases but is non-deterministic "
    "across model versions and was only run on a bounded sample.",
    "Duplicate detection across sources uses a documented time window; two genuinely separate identical events "
    "within the window would be flagged as duplicate candidates (never deleted).",
    "Bottleneck thresholds are documented parameters, not industry benchmarks.",
]


def render_quality_markdown(summary: dict[str, Any]) -> str:
    run, src, ev = summary["run"], summary["sources"], summary["events"]
    q = {m["metric"]: m["value"] for m in summary["quality"]["metrics"]}
    lines = [
        "# Stage 3 discovery quality report",
        "",
        f"> {summary['disclaimer']}",
        "",
        f"* Run: `{run['run_id']}` started {run['started_at']} UTC",
        f"* Extraction: **{run['extraction_method']}** ({run['extraction_model'] or 'no LLM'}) - {run['extraction_note']}",
        f"* Communications examined: {src['records_examined']} of {src['communications_available']} "
        f"({src['emails_examined']} e-mails, {src['tickets_examined']} tickets); status: {src['extraction_status']}",
        "",
        "## Events",
        "",
        "| Metric | Value |",
        "|---|---:|",
    ]
    for key in ("original_process_events", "extracted_events", "extracted_in_mining_log"):
        lines.append(f"| {key.replace('_', ' ')} | {ev[key]:,} |")
    for key, value in sorted(ev["validation_status"].items()):
        lines.append(f"| status: {key} | {value:,} |")
    for key, value in sorted(ev["timestamp_quality"].items()):
        lines.append(f"| timestamp quality: {key} | {value:,} |")
    lines += ["", "## Quality metrics", "", "| Metric | Value |", "|---|---:|"]
    for key, value in q.items():
        lines.append(f"| {key} | {value:,.4g} |" if value is not None else f"| {key} | - |")
    cc = summary["quality"]["category_consistency"]
    lines += ["", "## Consistency with the operational category (independent plausibility check)", "",
              f"{cc['consistent']} of {cc['records']} examined records ({cc['rate']}) agree with their mailbox / "
              "service-desk category, which the extractor never sees.", ""]
    gv = summary["quality"]["groq_vs_rules"]
    if gv:
        lines += [f"Groq vs rules on the same records: identical activity sets for {gv['identical_activity_sets']} "
                  f"of {gv['records_compared']} ({gv['identical_share']}).", ""]
    lines += ["## Output checks", "", "| Check | Status | Affected |", "|---|---|---:|"]
    for c in summary["quality"]["checks"]:
        lines.append(f"| {c['check_id']} | {c['status']} | {c['affected_count']} |")
    lines += ["", "## Limitations", ""] + [f"* {x}" for x in summary["limitations"]]
    if summary.get("notes"):
        lines += ["", "## Notes from this run", ""] + [f"* {x}" for x in summary["notes"]]
    return "\n".join(lines) + "\n"


def run_discovery(options: DiscoveryOptions | None = None, settings: Settings | None = None,
                  provider: LLMProvider | None = None) -> DiscoveryRunResult:
    return DiscoveryPipeline(options, settings, provider).run()
