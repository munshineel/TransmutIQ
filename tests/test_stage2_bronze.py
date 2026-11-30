"""Stage 2 Bronze: discovery, CSV/Parquet ingestion, metadata, checksums, duplicate protection, reconciliation."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest

from tests.stage2_support import GROUND_TRUTH, RAW, ROOT, edit_table, read_csv_rows
from transmutiq.data_generation.stage1.export import GroundTruthAccessError
from transmutiq.data_platform.bronze import LINEAGE_COLUMNS, IngestionError, ingest_bronze, reconcile_bronze
from transmutiq.data_platform.database import Database
from transmutiq.data_platform.ingestion import (
    SchemaMismatchError,
    SourceDiscoveryError,
    discover_sources,
    file_sha256,
)

MANIFEST = json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))
TABLES = sorted(MANIFEST["tables"])


@pytest.fixture()
def db(tmp_path: Path):
    database = Database(tmp_path / "landing.duckdb")
    database.connect()
    database.initialize()
    yield database
    database.close()


# --- discovery ----------------------------------------------------------------
def test_discovers_all_stage1_operational_tables() -> None:
    sources = discover_sources(RAW, "csv", (GROUND_TRUTH,))
    assert [s.dataset for s in sources] == TABLES
    assert len(sources) == 16
    assert {s.fmt for s in sources} == {"csv"}
    assert all(s.expected_records == MANIFEST["record_counts"][s.dataset] for s in sources)
    assert all("stage0" not in s.path.parts and "ground_truth" not in s.path.parts for s in sources)


def test_discovers_parquet_sources() -> None:
    sources = discover_sources(RAW, "parquet", (GROUND_TRUTH,))
    assert [s.dataset for s in sources] == TABLES
    assert all(s.path.suffix == ".parquet" and s.manifest_checksum is None for s in sources)


def test_discovery_rejects_unknown_format_and_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(SourceDiscoveryError):
        discover_sources(RAW, "xlsx")
    with pytest.raises(SourceDiscoveryError):
        discover_sources(tmp_path / "missing", "csv")


def test_discovery_without_manifest_scans_table_folders(raw_copy: Path) -> None:
    (raw_copy / "manifest.json").unlink()
    shutil.copytree(RAW / "stage0", raw_copy / "stage0")
    sources = discover_sources(raw_copy, "csv")
    assert [s.dataset for s in sources] == TABLES
    assert all(s.expected_records is None and not s.columns for s in sources)


def test_discovery_refuses_ground_truth_locations(tmp_path: Path) -> None:
    with pytest.raises(GroundTruthAccessError):
        discover_sources(GROUND_TRUTH, "csv", (GROUND_TRUTH,))
    fake = tmp_path / "ground_truth" / "raw"
    fake.mkdir(parents=True)
    with pytest.raises(GroundTruthAccessError):
        discover_sources(fake, "csv")


def test_source_checksums_match_file_hashes_and_manifest() -> None:
    for s in discover_sources(RAW, "csv"):
        assert s.checksum == file_sha256(s.path)
        assert s.checksum_matches_manifest is True


# --- CSV ingestion -----------------------------------------------------------
def test_csv_ingestion_lands_every_record_as_text_with_lineage(db: Database) -> None:
    sources = discover_sources(RAW, "csv")
    results = ingest_bronze(db, sources, "exec-1", ROOT)
    assert [r.status for r in results] == ["loaded"] * 16
    for s in sources:
        assert db.row_count("bronze", s.dataset) == MANIFEST["record_counts"][s.dataset]
        cols = db.columns("bronze", s.dataset)
        source_cols = [c["name"] for c in MANIFEST["tables"][s.dataset]["schema"]]
        assert [c for c, _ in cols] == source_cols + list(LINEAGE_COLUMNS)
        assert all(t == "VARCHAR" for c, t in cols if c in source_cols)


def test_csv_ingestion_preserves_original_values_and_order(db: Database) -> None:
    sources = [s for s in discover_sources(RAW, "csv") if s.dataset == "invoices"]
    ingest_bronze(db, sources, "exec-1", ROOT)
    header, rows = read_csv_rows(RAW / "invoices" / "invoices.csv")
    landed = db.fetchall(f"SELECT {', '.join(header)}, _source_row_number, _source_file FROM bronze.invoices "
                         "ORDER BY _source_row_number")
    assert len(landed) == len(rows)
    for i, (src, got) in enumerate(zip(rows, landed), start=1):
        assert tuple(src[h] or None for h in header) == got[: len(header)]
        assert got[len(header)] == i
        assert got[len(header) + 1] == "data/raw/invoices/invoices.csv"


def test_parquet_ingestion_keeps_stored_types(db: Database) -> None:
    sources = discover_sources(RAW, "parquet")
    ingest_bronze(db, sources, "exec-1", ROOT)
    for s in sources:
        assert db.row_count("bronze", s.dataset) == MANIFEST["record_counts"][s.dataset]
    types = dict(db.columns("bronze", "invoices"))
    assert types["gross_amount"] == "DECIMAL(18,2)" and types["invoice_date"] == "DATE"
    assert db.scalar("SELECT min(_source_format) FROM bronze.invoices") == "parquet"


def test_ingestion_metadata_is_recorded(db: Database) -> None:
    sources = discover_sources(RAW, "csv")
    ingest_bronze(db, sources, "exec-42", ROOT)
    rows = db.fetchall("SELECT dataset, execution_id, source_path, source_format, source_checksum, record_count, "
                       "expected_record_count, status, checksum_matches_manifest, ingested_at FROM "
                       "metadata.ingestion_log ORDER BY dataset")
    assert [r[0] for r in rows] == TABLES
    by_name = {s.dataset: s for s in sources}
    for dataset, exec_id, path, fmt, checksum, count, expected, status, matches, ingested_at in rows:
        assert exec_id == "exec-42" and fmt == "csv" and status == "loaded" and matches is True
        assert path == f"data/raw/{dataset}/{dataset}.csv" and "\\" not in path
        assert checksum == by_name[dataset].checksum
        assert count == expected == MANIFEST["record_counts"][dataset]
        assert ingested_at is not None


# --- duplicate ingestion protection / incremental ------------------------------
def test_rerun_never_appends_the_same_file_twice(db: Database) -> None:
    sources = discover_sources(RAW, "csv")
    ingest_bronze(db, sources, "run-1", ROOT)
    second = ingest_bronze(db, sources, "run-2", ROOT, incremental=True)
    assert {r.status for r in second} == {"skipped_unchanged"}
    forced = ingest_bronze(db, sources, "run-3", ROOT, incremental=False)
    assert {r.status for r in forced} == {"loaded"}
    for s in sources:
        assert db.row_count("bronze", s.dataset) == MANIFEST["record_counts"][s.dataset]
        assert db.scalar(f"SELECT count(DISTINCT _ingestion_id) FROM bronze.{s.dataset}") == 1
    statuses = db.fetchall("SELECT status, count(*) FROM metadata.ingestion_log GROUP BY 1 ORDER BY 1")
    assert statuses == [("loaded", 32), ("skipped_unchanged", 16)]


def test_modified_source_is_reloaded_and_replaces_its_snapshot(db: Database, raw_copy: Path) -> None:
    project = raw_copy.parents[1]
    ingest_bronze(db, discover_sources(raw_copy, "csv"), "run-1", project)

    def bump(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        rows[0]["amount"] = "1.23"
        return rows

    edit_table(raw_copy, "payments", bump)
    results = {r.dataset: r.status for r in ingest_bronze(db, discover_sources(raw_copy, "csv"), "run-2", project)}
    assert results.pop("payments") == "loaded"
    assert set(results.values()) == {"skipped_unchanged"}
    assert db.row_count("bronze", "payments") == 700
    assert db.scalar("SELECT amount FROM bronze.payments WHERE _source_row_number = 1") == "1.23"


def test_full_refresh_rebuilds_identical_bronze(tmp_path: Path) -> None:
    from transmutiq.data_platform.database import remove_database_files

    path = tmp_path / "refresh.duckdb"
    counts = []
    for run in range(2):
        remove_database_files(path)
        with Database(path) as database:
            database.initialize()
            ingest_bronze(database, discover_sources(RAW, "csv"), f"run-{run}", ROOT, incremental=False)
            counts.append({t: database.row_count("bronze", t) for t in database.list_tables("bronze")})
            assert database.scalar("SELECT count(*) FROM metadata.ingestion_log") == 16
    assert counts[0] == counts[1] == MANIFEST["record_counts"]


# --- error handling -------------------------------------------------------------
def test_database_file_named_like_a_schema_is_rejected(tmp_path: Path) -> None:
    from transmutiq.data_platform.database import DataPlatformError

    with pytest.raises(DataPlatformError, match="schema name"):
        Database(tmp_path / "bronze.duckdb").connect()


def test_schema_mismatch_is_rejected_and_logged(db: Database, raw_copy: Path) -> None:
    path = raw_copy / "departments" / "departments.csv"
    text = path.read_text(encoding="utf-8").replace("cost_center", "cost_centre", 1)
    path.write_text(text, encoding="utf-8", newline="")
    sources = [s for s in discover_sources(raw_copy, "csv") if s.dataset == "departments"]
    with pytest.raises(IngestionError) as info:
        ingest_bronze(db, sources, "run-x", raw_copy.parents[1])
    assert isinstance(info.value.__cause__, SchemaMismatchError)
    assert "cost_centre" in str(info.value)
    assert db.fetchall("SELECT status FROM metadata.ingestion_log") == [("failed",)]
    assert not db.table_exists("bronze", "departments")


def test_record_count_mismatch_with_manifest_fails(db: Database, raw_copy: Path) -> None:
    edit_table(raw_copy, "departments", lambda rows: rows[:-1])
    manifest = json.loads((raw_copy / "manifest.json").read_text(encoding="utf-8"))
    manifest["tables"]["departments"]["records"] = 5  # manifest now disagrees with the file (4 rows)
    (raw_copy / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    sources = [s for s in discover_sources(raw_copy, "csv") if s.dataset == "departments"]
    with pytest.raises(IngestionError, match="manifest declares 5"):
        ingest_bronze(db, sources, "run-x", raw_copy.parents[1])
    assert not db.table_exists("bronze", "departments")


# --- reconciliation ---------------------------------------------------------------
def test_source_to_bronze_reconciliation_passes(db: Database) -> None:
    sources = discover_sources(RAW, "csv")
    ingest_bronze(db, sources, "run-1", ROOT)
    results = reconcile_bronze(db, sources, "run-1", ROOT)
    assert len(results) == 48 and all(r.status == "pass" for r in results)
    assert db.fetchall("SELECT DISTINCT status FROM metadata.bronze_reconciliation") == [("pass",)]


def test_reconciliation_detects_an_appended_duplicate(db: Database) -> None:
    sources = [s for s in discover_sources(RAW, "csv") if s.dataset == "departments"]
    ingest_bronze(db, sources, "run-1", ROOT)
    db.execute("INSERT INTO bronze.departments SELECT * REPLACE ('other' AS _ingestion_id) "
               "FROM bronze.departments LIMIT 1")
    results = {r.name: r for r in reconcile_bronze(db, sources, "run-1", ROOT)}
    assert results["record_count_reconciliation"].blocking
    assert results["single_snapshot"].blocking


def test_crlf_checkout_is_ingested_and_reported_but_not_blocking(db: Database, raw_copy: Path) -> None:
    """Windows autocrlf checkouts (ADR-019) change the file hash; Bronze reports it, Silver normalises it."""
    path = raw_copy / "emails" / "emails.csv"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    sources = [s for s in discover_sources(raw_copy, "csv") if s.dataset == "emails"]
    ingest_bronze(db, sources, "run-1", raw_copy.parents[1])
    assert db.row_count("bronze", "emails") == 675
    results = {r.name: r for r in reconcile_bronze(db, sources, "run-1", raw_copy.parents[1])}
    assert results["manifest_checksum"].status == "fail" and not results["manifest_checksum"].blocking
    assert results["record_count_reconciliation"].status == "pass"
    with path.open(encoding="utf-8", newline="") as handle:
        assert sum(1 for _ in csv.DictReader(handle)) == 675
