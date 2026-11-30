"""Export Gold datasets to CSV, Parquet and Power BI-ready CSV, with read-back verification.

Layout under the output directory (default ``exports/``)::

    csv/<dataset>.csv            snake_case columns, UTF-8, comma, dot decimals, ISO dates
    parquet/<dataset>.parquet    typed (DECIMAL, DATE, TIMESTAMP, BOOLEAN), snappy
    powerbi/<dataset>.csv        same rows with business-friendly column names
    powerbi/powerbi_model.json   tables, friendly names, types and star-schema relationships
    export_manifest.json         dataset, description, grain, counts, columns, types, sources, SQL file, paths

Only Gold tables are exported, so ground-truth labels can never reach an export.
Rows are written in a deterministic order (ORDER BY ALL).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from transmutiq.config.logging_config import get_logger
from transmutiq.data_platform.database import Database, DataPlatformError
from transmutiq.data_platform.gold import GoldDataset
from transmutiq.data_platform.ingestion import file_sha256

logger = get_logger(__name__)

EXPORT_FORMATS: tuple[str, ...] = ("csv", "parquet", "powerbi")
MANIFEST_NAME = "export_manifest.json"
POWERBI_MODEL_NAME = "powerbi_model.json"

UNITS_NOTE = (
    "Monetary columns (amounts, values) are decimal numbers with 2 decimal places in the ISO 4217 currency "
    "given by the row's 'currency' column (KPI rows: 'currency'/'unit'). Amounts in different currencies are "
    "never summed together. Durations ending in _hours are decimal hours; *_days are whole days; rates and "
    "shares are ratios between 0 and 1. Status values are as of the data snapshot date."
)

_TOKEN_MAP = {
    "id": "ID", "vat": "VAT", "po": "PO", "gr": "GR", "iban": "IBAN", "eur": "EUR", "kpi": "KPI", "sla": "SLA",
    "p90": "P90", "iso": "ISO", "avg": "Avg", "dq": "DQ", "bic": "BIC", "gbp": "GBP", "chf": "CHF",
}

# Star-schema relationships for Power BI (many-side table.column -> one-side table.column).
POWERBI_RELATIONSHIPS: tuple[tuple[str, str, str, str], ...] = (
    ("fact_invoice", "supplier_id", "dim_supplier", "supplier_id"),
    ("fact_invoice", "invoice_date", "dim_date", "date_key"),
    ("invoice_processing_times", "invoice_id", "fact_invoice", "invoice_id"),
    ("approval_performance", "invoice_id", "fact_invoice", "invoice_id"),
    ("approval_performance", "employee_id", "dim_employee", "employee_id"),
    ("invoice_exceptions", "invoice_id", "fact_invoice", "invoice_id"),
    ("supplier_performance", "supplier_id", "dim_supplier", "supplier_id"),
    ("supplier_monthly_activity", "supplier_id", "dim_supplier", "supplier_id"),
    ("supplier_workload", "supplier_id", "dim_supplier", "supplier_id"),
)


class ExportError(DataPlatformError):
    """An export could not be written or failed read-back verification."""


def friendly_name(column: str) -> str:
    """snake_case -> business-friendly title ('vat_amount' -> 'VAT Amount', 'po_id' -> 'PO ID')."""
    return " ".join(_TOKEN_MAP.get(t, t.capitalize()) for t in column.split("_") if t)


def _sql_str(path: Path) -> str:
    return "'" + path.resolve().as_posix().replace("'", "''") + "'"


def _rel(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


@dataclass(frozen=True)
class ExportedDataset:
    dataset: str
    record_count: int
    files: dict[str, Path]


def _verify_parquet(db: Database, table: str, path: Path) -> None:
    diff = db.scalar(
        f"SELECT count(*) FROM ((SELECT * FROM {table} EXCEPT ALL SELECT * FROM read_parquet({_sql_str(path)})) "
        f"UNION ALL (SELECT * FROM read_parquet({_sql_str(path)}) EXCEPT ALL SELECT * FROM {table}))"
    )
    schema_db = [(c, t) for c, t in db.fetchall(f"SELECT column_name, column_type FROM (DESCRIBE {table})")]
    schema_file = [(c, t) for c, t in db.fetchall(
        f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet({_sql_str(path)}))")]
    if diff or schema_db != schema_file:
        raise ExportError(f"Parquet read-back of {table} differs (rows differing: {diff}; "
                          f"schema equal: {schema_db == schema_file})")


def _verify_csv(db: Database, table: str, path: Path, header: list[str]) -> None:
    types = db.fetchall(f"SELECT column_name, column_type FROM (DESCRIBE {table})")
    cols = ", ".join(f"'{h.replace(chr(39), chr(39) * 2)}': '{t}'" for h, (_, t) in zip(header, types))
    reader = f"read_csv({_sql_str(path)}, header = true, auto_detect = false, columns = {{{cols}}})"
    file_header = [r[0] for r in db.fetchall(f"SELECT column_name FROM (DESCRIBE SELECT * FROM "
                                             f"read_csv({_sql_str(path)}, header = true, all_varchar = true))")]
    if file_header != header:
        raise ExportError(f"CSV header of {path.name} differs from the expected columns")
    diff = db.scalar(
        f"SELECT count(*) FROM ((SELECT * FROM {table} EXCEPT ALL SELECT * FROM {reader}) "
        f"UNION ALL (SELECT * FROM {reader} EXCEPT ALL SELECT * FROM {table}))"
    )
    if diff:
        raise ExportError(f"CSV read-back of {table} -> {path.name} differs in {diff} rows")


def export_gold(db: Database, datasets: list[GoldDataset], output_dir: Path, project_root: Path,
                execution_id: str) -> Path:
    """Write all exports, verify each by reading it back, then write the manifest. Returns the manifest path."""
    dirs = {fmt: output_dir / fmt for fmt in EXPORT_FORMATS}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    _remove_stale_exports(output_dir, {d.name for d in datasets}, project_root)

    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    entries: list[dict[str, Any]] = []
    powerbi_tables: list[dict[str, Any]] = []
    for ds in datasets:
        table = ds.table
        columns = db.fetchall(f"SELECT column_name, column_type FROM (DESCRIBE {table})")
        names = [c for c, _ in columns]
        friendly = [friendly_name(c) for c in names]
        if len(set(friendly)) != len(friendly):
            raise ExportError(f"friendly column names of {table} are not unique")
        ordered = f"SELECT * FROM {table} ORDER BY ALL"
        csv_path = dirs["csv"] / f"{ds.name}.csv"
        parquet_path = dirs["parquet"] / f"{ds.name}.parquet"
        pbi_path = dirs["powerbi"] / f"{ds.name}.csv"
        db.execute(f"COPY ({ordered}) TO {_sql_str(csv_path)} (FORMAT CSV, HEADER, DELIMITER ',')")
        db.execute(f"COPY ({ordered}) TO {_sql_str(parquet_path)} (FORMAT PARQUET, COMPRESSION SNAPPY)")
        renamed = ", ".join(f'"{c}" AS "{f}"' for c, f in zip(names, friendly))
        db.execute(f"COPY (SELECT {renamed} FROM ({ordered})) TO {_sql_str(pbi_path)} "
                   f"(FORMAT CSV, HEADER, DELIMITER ',')")
        _verify_csv(db, table, csv_path, names)
        _verify_csv(db, table, pbi_path, friendly)
        _verify_parquet(db, table, parquet_path)
        count = db.row_count("gold", ds.name)
        entries.append({
            "dataset": ds.name,
            "table": table,
            "description": ds.description,
            "grain": ds.grain,
            "record_count": count,
            "columns": [{"name": c, "powerbi_name": f, "type": t} for (c, t), f in zip(columns, friendly)],
            "source_tables": list(ds.source_tables),
            "sql_file": _rel(ds.sql_file, project_root),
            "outputs": {
                "csv": _rel(csv_path, project_root),
                "parquet": _rel(parquet_path, project_root),
                "powerbi_csv": _rel(pbi_path, project_root),
            },
            "csv_sha256": file_sha256(csv_path),
            "read_back_verified": True,
        })
        powerbi_tables.append({"table": ds.name, "file": pbi_path.name, "description": ds.description,
                               "grain": ds.grain,
                               "columns": [{"name": f, "source_column": c, "type": t}
                                           for (c, t), f in zip(columns, friendly)]})
        logger.info("exported %s (%d rows)", table, count)

    exported = {d.name for d in datasets}
    relationships = [
        {"from_table": a, "from_column": friendly_name(b), "to_table": c, "to_column": friendly_name(d),
         "cardinality": "many-to-one"}
        for a, b, c, d in POWERBI_RELATIONSHIPS if a in exported and c in exported
    ]
    model = {
        "model": "TransmutIQ AP analytics (Stage 2 Gold layer)",
        "disclaimer": "Fictional company NordWerk GmbH; all data is synthetic.",
        "generated_at": generated_at,
        "import_notes": [
            "Files are UTF-8 CSV with a header row, comma delimiter, dot decimal separator and ISO 8601 dates.",
            "In Power BI Desktop use Get Data > Text/CSV and set File Origin 65001 (UTF-8) and Locale "
            "'English (United States)' so dot decimals and ISO dates are parsed correctly on German systems.",
            UNITS_NOTE,
        ],
        "tables": powerbi_tables,
        "relationships": relationships,
    }
    (dirs["powerbi"] / POWERBI_MODEL_NAME).write_text(json.dumps(model, indent=2, ensure_ascii=False) + "\n",
                                                      encoding="utf-8", newline="\n")
    manifest = {
        "manifest": "TransmutIQ Gold exports",
        "disclaimer": "Fictional company NordWerk GmbH; all data is synthetic. Ground-truth labels are never exported.",
        "execution_id": execution_id,
        "generated_at": generated_at,
        "units": UNITS_NOTE,
        "formats": {
            "csv": "UTF-8, header row, comma delimiter, dot decimal separator, ISO 8601 dates/timestamps, "
                   "empty field = null, LF line endings",
            "parquet": "typed columns (DECIMAL, DATE, TIMESTAMP, BOOLEAN, BIGINT, DOUBLE, VARCHAR), snappy",
            "powerbi": "CSV with business-friendly column names plus powerbi_model.json",
        },
        "datasets": entries,
    }
    manifest_path = output_dir / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8", newline="\n")
    logger.info("wrote %s (%d datasets)", manifest_path, len(entries))
    return manifest_path


def _remove_stale_exports(output_dir: Path, current: set[str], project_root: Path) -> None:
    """Delete files of datasets that a previous export produced but that no longer exist."""
    manifest = output_dir / MANIFEST_NAME
    if not manifest.is_file():
        return
    try:
        previous = json.loads(manifest.read_text(encoding="utf-8")).get("datasets", [])
    except json.JSONDecodeError:
        return
    for entry in previous:
        if entry.get("dataset") in current:
            continue
        for rel in entry.get("outputs", {}).values():
            for candidate in (project_root / rel, Path(rel)):
                if candidate.is_file() and candidate.suffix in (".csv", ".parquet"):
                    candidate.unlink()
                    logger.info("removed stale export %s", candidate)
                    break
