"""End-to-end Medallion pipeline: discover -> Bronze -> validate -> Silver -> checks -> Gold -> checks -> exports.

Modes
-----
* ``incremental`` (default): unchanged source files (same SHA-256 and format as
  the last successful load) are skipped. Silver and Gold are rebuilt only when a
  source changed, the SQL files or parameters changed, or a table is missing.
  Reruns therefore never inflate record counts.
* ``full_refresh``: delete the DuckDB file and rebuild everything from the
  operational sources.
* ``validate_only``: open the existing database and re-run every reconciliation
  and quality check without changing any table.

Every run is recorded in ``metadata.pipeline_runs`` and every step in
``metadata.pipeline_steps`` (execution id, timings, status, error).
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar

from transmutiq.config.logging_config import get_logger
from transmutiq.config.settings import Settings, get_settings
from transmutiq.data_platform.bronze import (
    IngestionResult,
    ensure_metadata_tables,
    ingest_bronze,
    reconcile_bronze,
    utc_now,
)
from transmutiq.data_platform.database import (
    Database,
    DataPlatformError,
    PlatformPaths,
    remove_database_files,
    sql_files,
)
from transmutiq.data_platform.exports import export_gold
from transmutiq.data_platform.gold import gold_checks, parse_gold_datasets, run_gold
from transmutiq.data_platform.ingestion import SourceFile, discover_sources
from transmutiq.data_platform.quality import (
    QualityResult,
    overall_status,
    record_results,
    run_checks,
    summarize,
    write_report,
)
from transmutiq.data_platform.silver import DEFAULT_PARAMETERS, run_silver, silver_checks

logger = get_logger(__name__)
R = TypeVar("R")

RUNS_DDL = """
CREATE TABLE IF NOT EXISTS metadata.pipeline_runs (
    execution_id        VARCHAR PRIMARY KEY,
    mode                VARCHAR NOT NULL,
    source_format       VARCHAR NOT NULL,
    started_at          TIMESTAMP NOT NULL,
    finished_at         TIMESTAMP,
    duration_seconds    DOUBLE,
    status              VARCHAR NOT NULL,
    transform_fingerprint VARCHAR,
    transformations_run BOOLEAN,
    quality_status      VARCHAR,
    error_message       VARCHAR
);
CREATE TABLE IF NOT EXISTS metadata.pipeline_steps (
    execution_id     VARCHAR NOT NULL,
    step_number      INTEGER NOT NULL,
    step             VARCHAR NOT NULL,
    started_at       TIMESTAMP NOT NULL,
    finished_at      TIMESTAMP,
    duration_seconds DOUBLE,
    status           VARCHAR NOT NULL,
    detail           VARCHAR
);
"""


class PipelineError(DataPlatformError):
    """The pipeline stopped because of an error or a blocking data quality failure."""


@dataclass
class PipelineOptions:
    full_refresh: bool = False
    skip_exports: bool = False
    validate_only: bool = False
    source_format: str = "csv"
    output_dir: Path | None = None
    db_path: Path | None = None
    raw_dir: Path | None = None
    sql_dir: Path | None = None
    parameters: dict[str, object] = field(default_factory=dict)

    @property
    def mode(self) -> str:
        if self.validate_only:
            return "validate_only"
        return "full_refresh" if self.full_refresh else "incremental"


@dataclass
class StepResult:
    step: str
    status: str
    duration_seconds: float
    detail: str = ""


@dataclass
class PipelineResult:
    execution_id: str
    mode: str
    status: str = "running"
    started_at: datetime = field(default_factory=utc_now)
    finished_at: datetime | None = None
    duration_seconds: float = 0.0
    database_path: str = ""
    steps: list[StepResult] = field(default_factory=list)
    ingestion: list[IngestionResult] = field(default_factory=list)
    transformations_run: bool = False
    table_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    quality_summary: dict[str, Any] = field(default_factory=dict)
    quality_report: str | None = None
    export_manifest: str | None = None
    run_report: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["started_at"] = self.started_at.isoformat()
        d["finished_at"] = self.finished_at.isoformat() if self.finished_at else None
        return d


def transform_fingerprint(paths: PlatformPaths, parameters: dict[str, object]) -> str:
    """Hash of the Silver/Gold SQL files and parameters: a change forces a rebuild in incremental mode."""
    digest = hashlib.sha256()
    for directory in (paths.silver_sql_dir, paths.gold_sql_dir):
        for path in sql_files(directory):
            digest.update(path.name.encode())
            digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    digest.update(json.dumps(parameters, sort_keys=True, default=str).encode())
    return digest.hexdigest()


class Pipeline:
    def __init__(self, options: PipelineOptions | None = None, settings: Settings | None = None) -> None:
        self.options = options or PipelineOptions()
        self.settings = settings or get_settings()
        self.paths = PlatformPaths.from_settings(
            self.settings, raw_dir=self.options.raw_dir, database_path=self.options.db_path,
            output_dir=self.options.output_dir, sql_dir=self.options.sql_dir,
        )
        self.parameters = {**DEFAULT_PARAMETERS, **self.options.parameters}
        self.result = PipelineResult(execution_id=uuid.uuid4().hex[:16], mode=self.options.mode,
                                     database_path=str(self.paths.database_path))
        self.db: Database | None = None
        self._step_no = 0
        self._results: list[QualityResult] = []
        self._reported = False

    # -- helpers ---------------------------------------------------------------
    def _step(self, name: str, func: Callable[[], R], detail: Callable[[R], str] | None = None) -> R:
        self._step_no += 1
        started_at, started = utc_now(), time.perf_counter()
        logger.info("[%s] step %d: %s", self.result.execution_id, self._step_no, name)
        try:
            value = func()
        except Exception as exc:
            self._record_step(name, started_at, time.perf_counter() - started, "failed", f"{type(exc).__name__}: {exc}")
            raise
        text = detail(value) if detail else ""
        self._record_step(name, started_at, time.perf_counter() - started, "success", text)
        return value

    def _record_step(self, name: str, started_at: datetime, duration: float, status: str, detail: str) -> None:
        self.result.steps.append(StepResult(name, status, round(duration, 3), detail))
        if self.db is not None and self.db.table_exists("metadata", "pipeline_steps"):
            self.db.execute("INSERT INTO metadata.pipeline_steps VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            [self.result.execution_id, self._step_no, name, started_at, utc_now(),
                             round(duration, 4), status, detail[:2000] or None])

    def _counts(self, db: Database) -> dict[str, dict[str, int]]:
        return {schema: {t: db.row_count(schema, t) for t in db.list_tables(schema)}
                for schema in ("bronze", "silver", "gold")}

    def _last_fingerprint(self, db: Database) -> str | None:
        return db.scalar("SELECT transform_fingerprint FROM metadata.pipeline_runs WHERE status = 'success' "
                         "AND transformations_run ORDER BY started_at DESC LIMIT 1")

    # -- run -------------------------------------------------------------------
    def run(self) -> PipelineResult:
        started = time.perf_counter()
        opts, paths, res = self.options, self.paths, self.result
        logger.info("pipeline %s started (mode=%s, format=%s, db=%s)", res.execution_id, res.mode,
                    opts.source_format, paths.database_path)
        try:
            if opts.validate_only and not paths.database_path.exists():
                raise PipelineError(f"--validate-only needs an existing database: {paths.database_path}")
            if opts.full_refresh:
                remove_database_files(paths.database_path)
            self.db = Database(paths.database_path)
            db = self.db
            db.connect()
            db.initialize()
            ensure_metadata_tables(db)
            db.execute(RUNS_DDL)
            fingerprint = transform_fingerprint(paths, self.parameters)
            db.execute("INSERT INTO metadata.pipeline_runs (execution_id, mode, source_format, started_at, status, "
                       "transform_fingerprint) VALUES (?, ?, ?, ?, 'running', ?)",
                       [res.execution_id, res.mode, opts.source_format, res.started_at, fingerprint])

            sources: list[SourceFile] = self._step(
                "discover_sources",
                lambda: discover_sources(paths.raw_dir, opts.source_format, paths.protected_dirs),
                lambda s: f"{len(s)} datasets: {', '.join(x.dataset for x in s)}")

            if not opts.validate_only:
                res.ingestion = self._step(
                    "ingest_bronze",
                    lambda: ingest_bronze(db, sources, res.execution_id, paths.project_root,
                                          incremental=not opts.full_refresh, protected_dirs=paths.protected_dirs),
                    lambda r: ", ".join(f"{x.dataset}={x.status}" for x in r))
            results = self._results
            results += self._step(
                "validate_bronze", lambda: reconcile_bronze(db, sources, res.execution_id, paths.project_root),
                lambda r: f"{sum(1 for x in r if x.status != 'pass')} failed of {len(r)}")
            if any(r.blocking for r in results):
                raise PipelineError("Bronze reconciliation failed; see the data quality report")

            if not opts.validate_only:
                loaded = any(r.status == "loaded" for r in res.ingestion)
                expected_gold = {d.name for d in parse_gold_datasets(paths.gold_sql_dir)}
                tables_missing = not expected_gold <= set(db.list_tables("gold"))
                rebuild = opts.full_refresh or loaded or tables_missing or self._last_fingerprint(db) != fingerprint
                if rebuild:
                    self._step("transform_silver", lambda: run_silver(db, paths.silver_sql_dir, self.parameters),
                               lambda t: f"{len(t)} tables")
                else:
                    db.set_variables(self.parameters)
                    self._record_step("transform_silver", utc_now(), 0.0, "skipped",
                                      "sources, SQL and parameters unchanged since the last successful run")
            else:
                db.set_variables(self.parameters)
                rebuild = False

            results += self._step("check_silver", lambda: run_checks(db, silver_checks(sources), res.execution_id),
                                  lambda r: f"{len(r)} checks, status {overall_status(r)}")
            if any(r.blocking for r in results):
                raise PipelineError("blocking Silver data quality failure; see the data quality report")

            if rebuild:
                datasets = self._step("transform_gold", lambda: run_gold(db, paths.gold_sql_dir),
                                      lambda d: f"{len(d)} datasets")
            else:
                datasets = parse_gold_datasets(paths.gold_sql_dir)
                if not opts.validate_only:
                    self._record_step("transform_gold", utc_now(), 0.0, "skipped",
                                      "sources, SQL and parameters unchanged since the last successful run")
            res.transformations_run = rebuild

            results += self._step("check_gold", lambda: run_checks(db, gold_checks(), res.execution_id),
                                  lambda r: f"{len(r)} checks, status {overall_status(r)}")
            self._report_quality()
            if any(r.blocking for r in results):
                raise PipelineError("blocking Gold validation failure; see the data quality report")

            if not opts.skip_exports and not opts.validate_only:
                manifest = self._step(
                    "export_gold",
                    lambda: export_gold(db, datasets, paths.output_dir, paths.project_root, res.execution_id),
                    lambda p: str(p.name))
                res.export_manifest = str(manifest)

            res.table_counts = self._counts(db)
            res.status = "success"
        except Exception as exc:  # recorded, reported, then surfaced via result.status
            res.status = "failed"
            res.error = f"{type(exc).__name__}: {exc}"
            logger.error("pipeline %s failed: %s", res.execution_id, res.error)
            try:  # still persist and write whatever checks ran, so the failure can be diagnosed
                self._report_quality()
            except Exception as report_exc:  # pragma: no cover - never mask the original error
                logger.warning("could not write the data quality report: %s", report_exc)
        finally:
            res.finished_at = utc_now()
            res.duration_seconds = round(time.perf_counter() - started, 3)
            self._finish()
        return res

    def _report_quality(self) -> None:
        if self._reported or not self._results or self.db is None:
            return
        self._reported = True
        res, results = self.result, self._results
        record_results(self.db, results)
        res.quality_summary = summarize(results)
        json_report, _ = write_report(results, self.paths.reports_dir, {
            "execution_id": res.execution_id, "mode": res.mode, "generated_at": utc_now().isoformat(),
            "database": self.paths.database_path.name, "source_format": self.options.source_format,
        })
        res.quality_report = str(json_report)

    def _finish(self) -> None:
        res, db = self.result, self.db
        try:
            if db is not None and db.table_exists("metadata", "pipeline_runs"):
                db.execute(
                    "UPDATE metadata.pipeline_runs SET finished_at = ?, duration_seconds = ?, status = ?, "
                    "transformations_run = ?, quality_status = ?, error_message = ? WHERE execution_id = ?",
                    [res.finished_at, res.duration_seconds, res.status, res.transformations_run,
                     res.quality_summary.get("overall_status"), res.error, res.execution_id])
                db.execute("CHECKPOINT")
        finally:
            if db is not None:
                db.close()
        try:
            self.paths.reports_dir.mkdir(parents=True, exist_ok=True)
            report = self.paths.reports_dir / "pipeline_run_latest.json"
            res.run_report = str(report)
            report.write_text(json.dumps(res.to_dict(), indent=2, default=str) + "\n", encoding="utf-8",
                              newline="\n")
        except OSError as exc:  # pragma: no cover - reporting must never hide the pipeline result
            logger.warning("could not write the run report: %s", exc)
        logger.info("pipeline %s finished: %s in %.2fs", res.execution_id, res.status, res.duration_seconds)


def run_pipeline(options: PipelineOptions | None = None, settings: Settings | None = None) -> PipelineResult:
    return Pipeline(options, settings).run()


def format_summary(res: PipelineResult) -> str:
    """Human-readable console summary."""
    lines = [
        "TransmutIQ data pipeline (synthetic data, fictional NordWerk GmbH)",
        f"  execution id : {res.execution_id}",
        f"  mode         : {res.mode}",
        f"  status       : {res.status.upper()}",
        f"  duration     : {res.duration_seconds:.2f}s",
        f"  database     : {res.database_path}",
    ]
    if res.error:
        lines.append(f"  error        : {res.error}")
    if res.ingestion:
        loaded = sum(1 for r in res.ingestion if r.status == "loaded")
        skipped = sum(1 for r in res.ingestion if r.status == "skipped_unchanged")
        lines.append(f"  bronze       : {loaded} datasets loaded, {skipped} unchanged (skipped)")
    lines.append(f"  transforms   : {'rebuilt' if res.transformations_run else 'not rebuilt'}")
    for schema in ("bronze", "silver", "gold"):
        counts = res.table_counts.get(schema, {})
        if counts:
            lines.append(f"  {schema:<12} : {len(counts)} tables, {sum(counts.values()):,} rows")
    q = res.quality_summary
    if q:
        lines.append(f"  quality      : {q['overall_status']} - {q['technical_failures']} technical failures "
                     f"({q['blocking_failures']} blocking) in {q['technical_checks']} checks; "
                     f"{q['business_checks_with_findings']} of {q['business_checks']} business-anomaly checks "
                     f"flagged {q['business_anomaly_records']} records")
    if res.quality_report:
        lines.append(f"  quality rpt  : {res.quality_report}")
    if res.export_manifest:
        lines.append(f"  exports      : {res.export_manifest}")
    if res.run_report:
        lines.append(f"  run report   : {res.run_report}")
    return "\n".join(lines)
