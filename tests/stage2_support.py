"""Helpers shared by the Stage 2 tests (isolated temp projects, warehouses and source edits)."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from transmutiq.config.settings import Settings
from transmutiq.data_platform.pipeline import PipelineOptions, PipelineResult, run_pipeline

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
SQL = ROOT / "sql"
GROUND_TRUTH = ROOT / "data" / "ground_truth"


def make_settings(project_root: Path = ROOT) -> Settings:
    return Settings(_env_file=None, project_root=project_root)  # type: ignore[call-arg]


@dataclass
class Warehouse:
    root: Path
    db_path: Path
    output_dir: Path
    result: PipelineResult

    def connect(self) -> duckdb.DuckDBPyConnection:
        return duckdb.connect(str(self.db_path), read_only=True)

    def rows(self, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
        con = self.connect()
        try:
            return con.execute(sql, params or []).fetchall()
        finally:
            con.close()

    def scalar(self, sql: str, params: list[Any] | None = None) -> Any:
        return self.rows(sql, params)[0][0]


def build_warehouse(root: Path, *, project_root: Path = ROOT, raw_dir: Path | None = None,
                    full_refresh: bool = True, skip_exports: bool = False, source_format: str = "csv",
                    sql_dir: Path | None = SQL, validate_only: bool = False,
                    parameters: dict[str, object] | None = None) -> Warehouse:
    db_path, output_dir = root / "wh.duckdb", root / "exports"
    options = PipelineOptions(full_refresh=full_refresh, skip_exports=skip_exports, validate_only=validate_only,
                              source_format=source_format, output_dir=output_dir, db_path=db_path,
                              raw_dir=raw_dir, sql_dir=sql_dir, parameters=parameters or {})
    result = run_pipeline(options, make_settings(project_root))
    return Warehouse(root, db_path, output_dir, result)


def copy_raw(project: Path) -> Path:
    """Copy the operational tables and manifest (not stage0, never ground truth) into project/data/raw."""
    target = project / "data" / "raw"
    target.mkdir(parents=True)
    shutil.copy2(RAW / "manifest.json", target / "manifest.json")
    for table in json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))["tables"]:
        shutil.copytree(RAW / table, target / table)
    return target


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def write_csv_rows(path: Path, header: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def edit_table(raw_dir: Path, table: str, edit: Callable[[list[dict[str, str]]], list[dict[str, str]]],
               *, drop_parquet: bool = True) -> None:
    """Rewrite a CSV source table and keep the manifest's record count and hash consistent."""
    path = raw_dir / table / f"{table}.csv"
    header, rows = read_csv_rows(path)
    rows = edit(rows)
    write_csv_rows(path, header, rows)
    if drop_parquet:
        (raw_dir / table / f"{table}.parquet").unlink(missing_ok=True)
    manifest_path = raw_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    spec = manifest["tables"][table]
    spec["records"] = len(rows)
    manifest["record_counts"][table] = len(rows)
    spec["files"]["csv"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
