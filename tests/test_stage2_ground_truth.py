"""Stage 2 ground-truth protection: data/ground_truth never reaches discovery, DuckDB, reports or exports."""

from __future__ import annotations

import builtins
import io
import json
import re
import shutil
from pathlib import Path

import pytest

from tests.stage2_support import GROUND_TRUTH, RAW, SQL, build_warehouse, copy_raw
from transmutiq.data_generation.stage1.export import GroundTruthAccessError
from transmutiq.data_generation.stage1.quality import LABEL_COLUMNS
from transmutiq.data_platform.gold import LABEL_MARKERS
from transmutiq.data_platform.ingestion import assert_source_allowed, discover_sources

GT_ID = re.compile(r"\bGT-\d{5}\b")
GT_TABLES = {"planted_errors", "communication_links", "ground_truth", "generation_metadata", "quality_reports"}


def test_ground_truth_is_excluded_from_source_discovery() -> None:
    for fmt in ("csv", "parquet"):
        for source in discover_sources(RAW, fmt, (GROUND_TRUTH,)):
            assert not source.path.resolve().is_relative_to(GROUND_TRUTH.resolve())
            assert source.dataset not in GT_TABLES
    with pytest.raises(GroundTruthAccessError):
        assert_source_allowed(GROUND_TRUTH / "planted_errors" / "planted_errors.csv", (GROUND_TRUTH,))


def test_no_ground_truth_tables_or_columns_in_duckdb(warehouse) -> None:
    tables = warehouse.rows("SELECT table_schema, table_name FROM information_schema.tables")
    assert {s for s, _ in tables} <= {"bronze", "silver", "gold", "metadata"}
    assert not [t for _, t in tables if t in GT_TABLES or "ground" in t or "planted" in t or "label" in t]
    columns = {r[0].lower() for r in warehouse.rows("SELECT column_name FROM information_schema.columns")}
    assert not columns & set(LABEL_COLUMNS) and not columns & LABEL_MARKERS


def test_no_ground_truth_labels_in_gold_values(warehouse) -> None:
    con = warehouse.connect()
    try:
        text_cols = con.execute("SELECT table_name, column_name FROM information_schema.columns "
                                "WHERE table_schema IN ('silver', 'gold') AND data_type = 'VARCHAR'").fetchall()
        for table, column in text_cols:
            schema = "gold" if con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'gold' "
                                           "AND table_name = ?", [table]).fetchone()[0] else "silver"
            hits = con.execute(f'SELECT count(*) FROM {schema}."{table}" '
                               f"WHERE regexp_matches(\"{column}\", 'GT-[0-9]{{5}}')").fetchone()[0]
            assert hits == 0, f"{schema}.{table}.{column}"
    finally:
        con.close()


def test_ingestion_log_never_references_ground_truth(warehouse) -> None:
    paths = [r[0] for r in warehouse.rows("SELECT source_path FROM metadata.ingestion_log")]
    assert paths and all(p.startswith("data/raw/") and "ground_truth" not in p for p in paths)


def test_no_ground_truth_exports_or_report_content(warehouse) -> None:
    out = warehouse.output_dir
    files = [p for p in out.rglob("*") if p.is_file()]
    assert files
    for path in files:
        assert not any(marker in path.name for marker in ("planted", "ground_truth", "communication_links"))
        if path.suffix in (".csv", ".json", ".md"):
            text = path.read_text(encoding="utf-8")
            assert not GT_ID.search(text), path
            if path.suffix == ".csv":
                header = {h.strip().lower().replace(" ", "_") for h in text.splitlines()[0].split(",")}
                assert not header & set(LABEL_COLUMNS), path
    manifest = json.loads((out / "export_manifest.json").read_text(encoding="utf-8"))
    assert not {e["dataset"] for e in manifest["datasets"]} & GT_TABLES


def test_pipeline_runs_without_any_ground_truth(tmp_path: Path) -> None:
    """A project with no data/ground_truth at all builds the identical warehouse."""
    project = tmp_path / "project"
    raw = copy_raw(project)
    assert not (project / "data" / "ground_truth").exists()
    wh = build_warehouse(tmp_path / "wh", project_root=project, raw_dir=raw, skip_exports=True, sql_dir=SQL)
    assert wh.result.ok, wh.result.error
    assert wh.scalar("SELECT count(*) FROM gold.fact_invoice") == 720
    assert wh.result.quality_summary["technical_failures"] == 0


def test_pipeline_never_opens_ground_truth_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Record every Python-level file open during a full run in a project that does contain ground truth."""
    project = tmp_path / "project"
    raw = copy_raw(project)
    shutil.copytree(GROUND_TRUTH, project / "data" / "ground_truth")
    gt_root = (project / "data" / "ground_truth").resolve()
    opened: list[str] = []
    real_open, real_io_open = builtins.open, io.open

    def spy(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(file, str | Path):
            opened.append(str(Path(file).resolve()))
        return real_open(file, *args, **kwargs)

    def spy_io(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(file, str | Path):
            opened.append(str(Path(file).resolve()))
        return real_io_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy_io)
    wh = build_warehouse(tmp_path / "wh", project_root=project, raw_dir=raw, sql_dir=SQL)
    monkeypatch.undo()
    assert wh.result.ok, wh.result.error
    assert any(str(raw.resolve()) in p for p in opened)  # the spy did see the source reads
    assert not [p for p in opened if p.startswith(str(gt_root))]
    sources = [r[0] for r in wh.rows("SELECT source_path FROM metadata.ingestion_log")]
    assert all("ground_truth" not in s for s in sources)
