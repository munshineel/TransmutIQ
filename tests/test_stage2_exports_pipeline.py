"""Stage 2 exports (CSV, Parquet, Power BI, manifest) and pipeline behaviour (repeat, refresh,
incremental, validate-only, errors, logging, CLI)."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import pandas as pd
import pytest

from tests.stage2_support import ROOT, SQL, build_warehouse, edit_table
from transmutiq.data_platform.cli import main as cli_main
from transmutiq.data_platform.exports import friendly_name
from transmutiq.data_platform.gold import parse_gold_datasets

DATASETS = [d.name for d in parse_gold_datasets(SQL / "gold")]


# --- exports -------------------------------------------------------------------------------
def test_every_gold_dataset_is_exported_in_all_formats(warehouse) -> None:
    out = warehouse.output_dir
    for name in DATASETS:
        for path in (out / "csv" / f"{name}.csv", out / "parquet" / f"{name}.parquet", out / "powerbi" / f"{name}.csv"):
            assert path.is_file() and path.stat().st_size > 0, path


def test_manifest_describes_every_export(warehouse) -> None:
    manifest = json.loads((warehouse.output_dir / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest["execution_id"] == warehouse.result.execution_id
    assert "currency" in manifest["units"] and manifest["generated_at"]
    entries = {e["dataset"]: e for e in manifest["datasets"]}
    assert set(entries) == set(DATASETS)
    for name, e in entries.items():
        assert e["description"] and e["grain"] and e["sql_file"].startswith("sql/gold/")
        assert e["record_count"] == warehouse.scalar(f"SELECT count(*) FROM gold.{name}")
        assert [c["name"] for c in e["columns"]] == [r[0] for r in warehouse.rows(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'gold' AND table_name = ? "
            "ORDER BY ordinal_position", [name])]
        assert all(c["type"] for c in e["columns"]) and e["read_back_verified"] is True
        assert all(t.startswith(("silver.", "gold.")) for t in e["source_tables"])
        assert set(e["outputs"]) == {"csv", "parquet", "powerbi_csv"}
    assert "silver.invoices" in entries["fact_invoice"]["source_tables"]


def test_exports_read_back_with_consistent_schemas(warehouse) -> None:
    out = warehouse.output_dir
    for name in DATASETS:
        csv_df = pd.read_csv(out / "csv" / f"{name}.csv")
        pq_df = pd.read_parquet(out / "parquet" / f"{name}.parquet")
        pbi_df = pd.read_csv(out / "powerbi" / f"{name}.csv")
        assert len(csv_df) == len(pq_df) == len(pbi_df) == warehouse.scalar(f"SELECT count(*) FROM gold.{name}")
        assert list(csv_df.columns) == list(pq_df.columns)
        assert list(pbi_df.columns) == [friendly_name(c) for c in csv_df.columns]
    fact = pd.read_parquet(out / "parquet" / "fact_invoice.parquet")
    assert str(fact["invoice_date"].dtype).startswith(("datetime64", "date", "object"))
    assert fact["gross_amount"].map(type).iloc[0].__name__ == "Decimal"


def test_csv_exports_use_lf_line_endings(warehouse) -> None:
    for path in (warehouse.output_dir / "csv").glob("*.csv"):
        assert b"\r" not in path.read_bytes(), path


def test_powerbi_model_relationships_reference_exported_columns(warehouse) -> None:
    model = json.loads((warehouse.output_dir / "powerbi" / "powerbi_model.json").read_text(encoding="utf-8"))
    tables = {t["table"]: {c["name"] for c in t["columns"]} for t in model["tables"]}
    assert set(tables) == set(DATASETS)
    assert model["relationships"]
    for rel in model["relationships"]:
        assert rel["from_column"] in tables[rel["from_table"]]
        assert rel["to_column"] in tables[rel["to_table"]]


@pytest.mark.parametrize("column,expected", [
    ("vat_amount", "VAT Amount"), ("po_id", "PO ID"), ("avg_days_receipt_to_payment", "Avg Days Receipt To Payment"),
    ("iban_used", "IBAN Used"), ("kpi_name", "KPI Name"), ("p90_hours", "P90 Hours"),
])
def test_friendly_names(column: str, expected: str) -> None:
    assert friendly_name(column) == expected


# --- pipeline behaviour -----------------------------------------------------------------------
def _counts(wh) -> dict[str, int]:
    return {f"{s}.{t}": n for s, t, n in (
        (s, t, wh.scalar(f'SELECT count(*) FROM {s}."{t}"'))
        for s, t in wh.rows("SELECT table_schema, table_name FROM information_schema.tables "
                            "WHERE table_schema IN ('bronze', 'silver', 'gold')"))}


def test_repeat_run_is_idempotent_and_full_refresh_rebuilds(tmp_path: Path) -> None:
    first = build_warehouse(tmp_path, full_refresh=True, skip_exports=True)
    assert first.result.ok and first.result.transformations_run
    before = _counts(first)
    second = build_warehouse(tmp_path, full_refresh=False, skip_exports=True)
    assert second.result.ok and not second.result.transformations_run
    assert {r.status for r in second.result.ingestion} == {"skipped_unchanged"}
    assert _counts(second) == before
    assert second.rows("SELECT status, count(*) FROM metadata.ingestion_log GROUP BY 1 ORDER BY 1") == [
        ("loaded", 16), ("skipped_unchanged", 16)]
    assert second.scalar("SELECT count(*) FROM metadata.pipeline_runs WHERE status = 'success'") == 2
    third = build_warehouse(tmp_path, full_refresh=True, skip_exports=True)
    assert third.result.ok and _counts(third) == before
    assert third.scalar("SELECT count(*) FROM metadata.pipeline_runs") == 1  # database file was rebuilt
    steps = third.rows("SELECT step, status FROM metadata.pipeline_steps ORDER BY step_number")
    assert [s for s, _ in steps] == ["discover_sources", "ingest_bronze", "validate_bronze", "transform_silver",
                                     "check_silver", "transform_gold", "check_gold"]
    assert {st for _, st in steps} == {"success"}


def test_incremental_run_reloads_only_the_changed_source(tmp_path: Path, raw_copy: Path) -> None:
    project = raw_copy.parents[1]
    first = build_warehouse(tmp_path, project_root=project, raw_dir=raw_copy, skip_exports=True)
    assert first.result.ok

    def change(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        rows[0]["payment_reference"] = "NW-ZL-2025-999999"
        return rows

    edit_table(raw_copy, "payments", change)
    second = build_warehouse(tmp_path, project_root=project, raw_dir=raw_copy, full_refresh=False, skip_exports=True)
    assert second.result.ok and second.result.transformations_run
    statuses = {r.dataset: r.status for r in second.result.ingestion}
    assert statuses.pop("payments") == "loaded" and set(statuses.values()) == {"skipped_unchanged"}
    assert second.scalar("SELECT payment_reference FROM silver.payments WHERE payment_id = 'PAY-000001'") \
        == "NW-ZL-2025-999999"
    assert second.scalar("SELECT count(*) FROM bronze.payments") == 700
    assert second.scalar("SELECT count(*) FROM silver.payments") == 700


def test_sql_change_triggers_a_rebuild(tmp_path: Path) -> None:
    sql_copy = tmp_path / "sql"
    shutil.copytree(SQL, sql_copy)
    first = build_warehouse(tmp_path, sql_dir=sql_copy, skip_exports=True)
    assert first.result.ok
    path = sql_copy / "gold" / "10_ap_kpis.sql"
    path.write_text(path.read_text(encoding="utf-8") + "\n-- changed\n", encoding="utf-8")
    second = build_warehouse(tmp_path, sql_dir=sql_copy, full_refresh=False, skip_exports=True)
    assert second.result.ok and second.result.transformations_run


def test_validate_only_changes_nothing(tmp_path: Path) -> None:
    build_warehouse(tmp_path, skip_exports=True)
    before = _counts(build_warehouse(tmp_path, validate_only=True, full_refresh=False))
    wh = build_warehouse(tmp_path, validate_only=True, full_refresh=False)
    assert wh.result.ok and wh.result.mode == "validate_only" and not wh.result.ingestion
    assert _counts(wh) == before
    assert wh.scalar("SELECT count(*) FROM metadata.ingestion_log") == 16
    assert wh.result.quality_summary["overall_status"] == "PASS"


def test_validate_only_without_database_fails_cleanly(tmp_path: Path) -> None:
    wh = build_warehouse(tmp_path, validate_only=True, full_refresh=False)
    assert wh.result.status == "failed" and "existing database" in wh.result.error
    assert not wh.db_path.exists()


def test_missing_source_directory_is_reported(tmp_path: Path) -> None:
    wh = build_warehouse(tmp_path, raw_dir=tmp_path / "nowhere", skip_exports=True)
    assert wh.result.status == "failed" and "source directory not found" in wh.result.error
    assert wh.rows("SELECT status, error_message LIKE '%source directory not found%' FROM metadata.pipeline_runs") == [
        ("failed", True)]
    assert wh.rows("SELECT step, status FROM metadata.pipeline_steps") == [("discover_sources", "failed")]
    report = json.loads(Path(wh.result.run_report).read_text(encoding="utf-8"))
    assert report["status"] == "failed" and report["execution_id"] == wh.result.execution_id


def test_pipeline_logs_execution_id_and_steps(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="transmutiq")
    logging.getLogger("transmutiq").propagate = True
    try:
        wh = build_warehouse(tmp_path, skip_exports=True)
    finally:
        logging.getLogger("transmutiq").propagate = False
    text = caplog.text
    assert wh.result.execution_id in text and "step 1: discover_sources" in text and "finished: success" in text


def test_run_report_lists_steps_and_counts(warehouse) -> None:
    report = json.loads(Path(warehouse.result.run_report).read_text(encoding="utf-8"))
    assert report["status"] == "success" and report["mode"] == "full_refresh"
    assert [s["step"] for s in report["steps"]][-1] == "export_gold"
    assert report["table_counts"]["bronze"]["invoices"] == 720
    assert report["table_counts"]["gold"]["fact_invoice"] == 720


# --- CLI ------------------------------------------------------------------------------------------
def test_cli_runs_and_prints_a_summary(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli_main(["--db-path", str(tmp_path / "cli.duckdb"), "--output-dir", str(tmp_path / "out"),
                     "--skip-exports", "--log-level", "WARNING"])
    out = capsys.readouterr().out
    assert code == 0 and "status       : SUCCESS" in out and "quality      : PASS" in out
    assert (tmp_path / "out" / "reports" / "data_quality_report.json").is_file()
    assert not (tmp_path / "out" / "export_manifest.json").exists()


def test_cli_rejects_invalid_arguments(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as info:
        cli_main(["--validate-only", "--full-refresh"])
    assert info.value.code == 2
    with pytest.raises(SystemExit):
        cli_main(["--source-format", "xlsx"])


def test_cli_exit_code_for_blocking_quality_failure(tmp_path: Path, raw_copy: Path) -> None:
    def orphan(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        rows[0]["invoice_id"] = "INV-999999"
        return rows

    edit_table(raw_copy, "payments", orphan)
    code = cli_main(["--db-path", str(tmp_path / "cli.duckdb"), "--output-dir", str(tmp_path / "out"),
                     "--raw-dir", str(raw_copy), "--log-level", "ERROR"])
    assert code == 1


def test_script_entry_point_exists() -> None:
    text = (ROOT / "scripts" / "run_data_pipeline.py").read_text(encoding="utf-8")
    assert "transmutiq.data_platform.cli" in text
