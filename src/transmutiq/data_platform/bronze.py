"""Bronze layer: land operational source files in DuckDB with ingestion metadata.

Design
------
* One Bronze table per source dataset (``bronze.<dataset>``), holding exactly one
  snapshot of the source file: the Stage 1 files are full extracts, so a changed
  file *replaces* its Bronze table inside a transaction instead of appending.
  Re-running can therefore never inflate record counts.
* CSV is landed with every column as ``VARCHAR`` (values exactly as delivered);
  Parquet keeps its stored types. Nothing is trimmed, cast or corrected here.
* Every row carries lineage columns: ``_source_row_number`` (1-based position in
  the file), ``_source_file``, ``_source_format``, ``_source_checksum``,
  ``_ingestion_id`` and ``_ingested_at``.
* ``metadata.ingestion_log`` records every attempt (loaded, skipped_unchanged,
  failed). In incremental mode a dataset whose file checksum and format equal the
  last successful load is skipped.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from transmutiq.config.logging_config import get_logger
from transmutiq.data_platform.database import Database, DataPlatformError
from transmutiq.data_platform.ingestion import (
    SourceFile,
    assert_not_ground_truth,
    check_schema,
    count_source_records,
)
from transmutiq.data_platform.quality import CheckCategory, QualityResult, Severity, make_result

logger = get_logger(__name__)

LINEAGE_COLUMNS: tuple[str, ...] = (
    "_source_row_number", "_source_file", "_source_format", "_source_checksum", "_ingestion_id", "_ingested_at",
)


class IngestionError(DataPlatformError):
    """A source file could not be landed in Bronze."""


METADATA_DDL = """
CREATE TABLE IF NOT EXISTS metadata.ingestion_log (
    ingestion_id              VARCHAR PRIMARY KEY,
    execution_id              VARCHAR NOT NULL,
    dataset                   VARCHAR NOT NULL,
    bronze_table              VARCHAR NOT NULL,
    source_path               VARCHAR NOT NULL,
    source_format             VARCHAR NOT NULL,
    source_checksum           VARCHAR NOT NULL,
    manifest_checksum         VARCHAR,
    checksum_matches_manifest BOOLEAN,
    file_size_bytes           BIGINT,
    record_count              BIGINT,
    expected_record_count     BIGINT,
    column_count              INTEGER,
    ingested_at               TIMESTAMP NOT NULL,
    duration_seconds          DOUBLE,
    status                    VARCHAR NOT NULL,
    message                   VARCHAR
);
CREATE TABLE IF NOT EXISTS metadata.bronze_reconciliation (
    execution_id              VARCHAR NOT NULL,
    dataset                   VARCHAR NOT NULL,
    source_path               VARCHAR NOT NULL,
    source_format             VARCHAR NOT NULL,
    source_records            BIGINT,
    bronze_records            BIGINT,
    manifest_records          BIGINT,
    bronze_checksum           VARCHAR,
    source_checksum           VARCHAR,
    checksum_matches_manifest BOOLEAN,
    distinct_ingestions       BIGINT,
    status                    VARCHAR NOT NULL,
    checked_at                TIMESTAMP NOT NULL
);
"""


@dataclass(frozen=True)
class IngestionResult:
    dataset: str
    status: str  # loaded | skipped_unchanged | failed
    record_count: int | None
    ingestion_id: str
    message: str = ""


def utc_now() -> datetime:
    """Naive UTC timestamp (DuckDB TIMESTAMP has no zone)."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def ensure_metadata_tables(db: Database) -> None:
    db.execute(METADATA_DDL)


def _sql_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _source_relation(source: SourceFile, columns: list[str]) -> str:
    """A DuckDB table function that reads the source file without type inference for CSV."""
    path = _sql_str(source.path.resolve().as_posix())
    if source.fmt == "csv":
        cols = ", ".join(f"{_sql_str(c)}: 'VARCHAR'" for c in columns)
        return (f"read_csv({path}, header = true, delim = ',', quote = '\"', escape = '\"', "
                f"auto_detect = false, columns = {{{cols}}})")
    return f"read_parquet({path})"


def last_successful_load(db: Database, dataset: str) -> tuple[str, str, int] | None:
    row = db.con.execute(
        "SELECT source_checksum, source_format, record_count FROM metadata.ingestion_log "
        "WHERE dataset = ? AND status = 'loaded' ORDER BY ingested_at DESC, ingestion_id DESC LIMIT 1",
        [dataset],
    ).fetchone()
    return None if row is None else (row[0], row[1], int(row[2]))


def _log(db: Database, *, ingestion_id: str, execution_id: str, source: SourceFile, root: Path,
         record_count: int | None, column_count: int | None, ingested_at: datetime, duration: float,
         status: str, message: str = "") -> None:
    db.con.execute(
        "INSERT INTO metadata.ingestion_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [ingestion_id, execution_id, source.dataset, source.bronze_table, source.display_path(root), source.fmt,
         source.checksum, source.manifest_checksum, source.checksum_matches_manifest, source.size_bytes,
         record_count, source.expected_records, column_count, ingested_at, round(duration, 4), status,
         message or None],
    )


def ingest_source(db: Database, source: SourceFile, execution_id: str, root: Path,
                  incremental: bool = True, ground_truth_dir: Path | None = None) -> IngestionResult:
    """Land one source file in ``bronze.<dataset>`` (replace semantics) and log the attempt."""
    assert_not_ground_truth(source.path, ground_truth_dir)
    ingestion_id = uuid.uuid4().hex
    started = time.perf_counter()
    ingested_at = utc_now()

    if incremental:
        previous = last_successful_load(db, source.dataset)
        if (previous is not None and previous[0] == source.checksum and previous[1] == source.fmt
                and db.table_exists("bronze", source.dataset)
                and db.row_count("bronze", source.dataset) == previous[2]):
            _log(db, ingestion_id=ingestion_id, execution_id=execution_id, source=source, root=root,
                 record_count=previous[2], column_count=None, ingested_at=ingested_at,
                 duration=time.perf_counter() - started, status="skipped_unchanged",
                 message="source checksum unchanged since the last successful load")
            logger.info("bronze.%s unchanged (checksum %s...), skipped", source.dataset, source.checksum[:12])
            return IngestionResult(source.dataset, "skipped_unchanged", previous[2], ingestion_id)

    try:
        columns = check_schema(source)
        select_cols = ", ".join(f'"{c}"' for c in columns)
        relation = _source_relation(source, columns)
        lineage = (
            f"row_number() OVER () AS _source_row_number, "
            f"{_sql_str(source.display_path(root))} AS _source_file, "
            f"{_sql_str(source.fmt)} AS _source_format, "
            f"{_sql_str(source.checksum)} AS _source_checksum, "
            f"{_sql_str(ingestion_id)} AS _ingestion_id, "
            f"CAST(? AS TIMESTAMP) AS _ingested_at"
        )
        with db.transaction():
            db.con.execute(
                f"CREATE OR REPLACE TABLE {source.bronze_table} AS SELECT {select_cols}, {lineage} FROM {relation}",
                [ingested_at],
            )
            count = db.row_count("bronze", source.dataset)
            if source.expected_records is not None and count != source.expected_records:
                raise IngestionError(
                    f"{source.dataset}: {count} rows landed but the manifest declares {source.expected_records}"
                )
            _log(db, ingestion_id=ingestion_id, execution_id=execution_id, source=source, root=root,
                 record_count=count, column_count=len(columns), ingested_at=ingested_at,
                 duration=time.perf_counter() - started, status="loaded")
    except (DataPlatformError, duckdb.Error, OSError, ValueError) as exc:
        message = f"{type(exc).__name__}: {exc}"
        _log(db, ingestion_id=ingestion_id, execution_id=execution_id, source=source, root=root,
             record_count=None, column_count=None, ingested_at=ingested_at,
             duration=time.perf_counter() - started, status="failed", message=message[:2000])
        logger.error("bronze ingestion failed for %s: %s", source.dataset, message)
        raise IngestionError(f"ingestion of {source.dataset} from {source.path} failed: {exc}") from exc

    logger.info("bronze.%s loaded: %d rows from %s", source.dataset, count, source.display_path(root))
    return IngestionResult(source.dataset, "loaded", count, ingestion_id)


def ingest_bronze(db: Database, sources: list[SourceFile], execution_id: str, root: Path,
                  incremental: bool = True, ground_truth_dir: Path | None = None) -> list[IngestionResult]:
    ensure_metadata_tables(db)
    return [ingest_source(db, s, execution_id, root, incremental, ground_truth_dir) for s in sources]


def reconcile_bronze(db: Database, sources: list[SourceFile], execution_id: str,
                     root: Path) -> list[QualityResult]:
    """Source-to-Bronze reconciliation: counts, checksums and single-snapshot guarantee."""
    ensure_metadata_tables(db)
    results: list[QualityResult] = []
    checked_at = utc_now()
    for s in sources:
        exists = db.table_exists("bronze", s.dataset)
        source_records = count_source_records(s)
        bronze_records = db.row_count("bronze", s.dataset) if exists else None
        bronze_checksum, distinct_ingestions = (None, None)
        if exists:
            bronze_checksum, distinct_ingestions = db.con.execute(
                f"SELECT min(_source_checksum), count(DISTINCT _ingestion_id) FROM {s.bronze_table}"
            ).fetchone()
        count_ok = exists and bronze_records == source_records and (
            s.expected_records is None or bronze_records == s.expected_records)
        status = "pass" if count_ok and bronze_checksum == s.checksum and distinct_ingestions == 1 else "fail"
        db.con.execute(
            "INSERT INTO metadata.bronze_reconciliation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [execution_id, s.dataset, s.display_path(root), s.fmt, source_records, bronze_records,
             s.expected_records, bronze_checksum, s.checksum, s.checksum_matches_manifest, distinct_ingestions,
             status, checked_at],
        )
        results.append(make_result(
            check_id=f"bronze.{s.dataset}.record_count_reconciliation", layer="bronze", dataset=s.bronze_table,
            name="record_count_reconciliation", category=CheckCategory.TECHNICAL_DEFECT, severity=Severity.CRITICAL,
            description="Bronze row count equals the independently counted source records and the manifest count",
            affected_ids=[] if count_ok else [
                f"source={source_records}; bronze={bronze_records}; manifest={s.expected_records}"],
            execution_id=execution_id))
        results.append(make_result(
            check_id=f"bronze.{s.dataset}.single_snapshot", layer="bronze", dataset=s.bronze_table,
            name="single_snapshot", category=CheckCategory.TECHNICAL_DEFECT, severity=Severity.CRITICAL,
            description="All Bronze rows come from one ingestion of the current source file (no duplicate appends)",
            affected_ids=[] if (distinct_ingestions == 1 and bronze_checksum == s.checksum) else [
                f"ingestions={distinct_ingestions}; bronze_checksum={bronze_checksum}; file_checksum={s.checksum}"],
            execution_id=execution_id))
        if s.manifest_checksum is not None:
            results.append(make_result(
                check_id=f"bronze.{s.dataset}.manifest_checksum", layer="bronze", dataset=s.bronze_table,
                name="manifest_checksum", category=CheckCategory.TECHNICAL_DEFECT, severity=Severity.MEDIUM,
                description=("Source file SHA-256 equals the hash recorded in data/raw/manifest.json. A mismatch "
                             "usually means a CRLF checkout (see DECISIONS.md ADR-019); Silver normalises line "
                             "endings, so it is reported but does not block the pipeline"),
                affected_ids=[] if s.checksum_matches_manifest else [s.display_path(root)],
                execution_id=execution_id))
    return results
