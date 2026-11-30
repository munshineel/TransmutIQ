"""Stage 3 end-to-end (mock mode) on a copy of the Stage 2 warehouse: Gold tables, checks, exports, reruns."""

from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb
import pytest

from tests.stage2_support import ROOT, build_warehouse
from tests.stage3_support import copy_warehouse, run_mock_discovery
from tests.test_llm_provider import FakeClient, _completion
from tests.conftest import FAKE_KEY, make_settings
from transmutiq.discovery.quality import GRAINS
from transmutiq.discovery.vocabulary import REWORK_CATEGORIES, WAITING_SEGMENTS
from transmutiq.integrations.llm_provider import GroqProvider

SQL_DIR = ROOT / "sql" / "discovery"


def gold_datasets() -> list[str]:
    names: list[str] = []
    for path in sorted(SQL_DIR.glob("*.sql")):
        names += re.findall(r"^-- dataset: gold\.(\w+)", path.read_text(encoding="utf-8"), flags=re.M)
    return names


# --- run outcome ---------------------------------------------------------------------------
def test_mock_run_succeeds_and_is_labelled_as_mock(discovery_run) -> None:
    res = discovery_run.result
    assert res.ok and res.extraction_method == "deterministic_rules" and res.extraction_model is None
    run = res.summary["run"]
    assert "Mock mode" in run["extraction_note"] and "no LLM was called" in run["extraction_note"]
    assert res.summary["sources"]["llm_usage"]["prompt_tokens"] == 0 if res.summary["sources"].get("llm_usage") \
        else True
    assert "synthetic" in res.summary["disclaimer"].lower()


def test_every_output_check_passes(discovery_run) -> None:
    checks = discovery_run.rows("SELECT check_id, status FROM discovery.quality_checks")
    assert len(checks) >= 38 and {s for _, s in checks} == {"pass"}


def test_all_declared_gold_tables_exist_with_rows(discovery_run) -> None:
    declared = gold_datasets()
    assert len(declared) == 25 and set(declared) == set(GRAINS)
    for table in declared:
        assert discovery_run.scalar(f"SELECT count(*) FROM gold.{table}") > 0, table


def test_every_silver_event_is_kept_and_mined_events_are_precise(discovery_run) -> None:
    silver = discovery_run.scalar("SELECT count(*) FROM silver.process_events")
    ops = discovery_run.scalar("SELECT count(*) FROM discovery.event_log WHERE source_type = 'process_event'")
    assert silver == ops
    extracted = discovery_run.scalar("SELECT count(*) FROM discovery.event_log WHERE source_type <> 'process_event'")
    assert extracted > 0
    bad = discovery_run.scalar("SELECT count(*) FROM gold.process_event_log WHERE timestamp_quality NOT IN "
                               "('recorded', 'source_record', 'explicit_datetime')")
    assert bad == 0
    statuses = {r[0] for r in discovery_run.rows("SELECT DISTINCT validation_status FROM discovery.event_log")}
    assert statuses <= {"accepted", "accepted_with_warnings", "rejected", "duplicate_candidate"}


def test_extraction_log_covers_every_communication(discovery_run) -> None:
    comms = discovery_run.scalar("SELECT (SELECT count(*) FROM silver.emails) + (SELECT count(*) FROM silver.support_tickets)")
    logged = discovery_run.scalar("SELECT count(*) FROM discovery.extraction_log")
    assert comms == logged
    assert discovery_run.scalar("SELECT count(*) FROM discovery.extraction_log WHERE status = 'failed'") == 0


def test_vocabulary_mirrors_the_sql() -> None:
    rework_sql = (SQL_DIR / "06_rework.sql").read_text(encoding="utf-8")
    pairs = dict(re.findall(r"\('([^']+)', '([a-z_]+)'\)", rework_sql))
    assert pairs == REWORK_CATEGORIES
    waits_sql = (SQL_DIR / "04_transitions_waiting_times.sql").read_text(encoding="utf-8")
    segments = re.findall(r"\('(\d\d_[a-z_]+)',\s*'([^']+)',\s*'([^']+)'\)", waits_sql)
    assert tuple(segments) == WAITING_SEGMENTS


def test_variants_reconcile_with_pm4py(discovery_run) -> None:
    share = discovery_run.scalar("SELECT sum(share_of_cases) FROM gold.process_variants")
    assert share == pytest.approx(1.0, abs=0.01)  # shares are rounded to 4 decimals
    cases = discovery_run.scalar("SELECT sum(case_count) FROM gold.process_variants")
    assert cases == discovery_run.scalar("SELECT count(DISTINCT case_id) FROM gold.process_event_log")
    gold = discovery_run.scalar("SELECT count(*) FROM gold.process_variants")
    assert gold == discovery_run.result.summary["discovery"]["variants_pm4py"]


def test_approval_levels_are_not_rework(discovery_run) -> None:
    # a level-2 request after level 1 is policy: repeats only count the same level again
    mixed = discovery_run.scalar(
        "SELECT count(*) FROM gold.process_event_log l WHERE l.activity = 'Approval requested' AND l.is_repeat_activity "
        "AND NOT EXISTS (SELECT 1 FROM gold.process_event_log p WHERE p.case_id = l.case_id AND p.activity = l.activity "
        "AND coalesce(p.approval_level, 0) = coalesce(l.approval_level, 0) AND p.case_event_sequence < l.case_event_sequence)")
    assert mixed == 0


def test_waiting_times_and_bottleneck_rule(discovery_run) -> None:
    assert discovery_run.scalar("SELECT count(*) FROM gold.process_waiting_times WHERE elapsed_hours < 0") == 0
    assert discovery_run.scalar("SELECT bool_and(NOT processing_time_observable) FROM gold.process_waiting_time_summary")
    term_driven_flagged = discovery_run.scalar(
        "SELECT count(*) FROM gold.process_bottlenecks WHERE term_driven_wait AND is_bottleneck")
    assert term_driven_flagged == 0
    flagged = discovery_run.rows("SELECT sufficient_volume, long_median, long_tail, high_exceedance "
                                 "FROM gold.process_bottlenecks WHERE is_bottleneck")
    assert all(vol and (med or (tail and exc)) for vol, med, tail, exc in flagged)


def test_deviations_are_indicators_with_evidence(discovery_run) -> None:
    rows = discovery_run.rows("SELECT DISTINCT deviation_type FROM gold.process_deviations")
    assert rows
    assert discovery_run.scalar("SELECT count(*) FROM gold.process_deviations WHERE case_id IS NULL") == 0


# --- exports and visualisations --------------------------------------------------------------
def test_exports_and_manifest(discovery_run) -> None:
    out = discovery_run.output_dir
    for table in gold_datasets():
        assert (out / "csv" / f"{table}.csv").is_file(), table
        parquet = out / "parquet" / f"{table}.parquet"
        assert duckdb.sql(f"SELECT count(*) FROM read_parquet('{parquet.as_posix()}')").fetchall()[0][0] == \
            discovery_run.scalar(f"SELECT count(*) FROM gold.{table}")
    manifest = json.loads((out / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest
    summary = json.loads((out / "discovery_summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "success" and summary["run"]["extraction_method"] == "deterministic_rules"
    reports = out / "reports"
    for name in ("extraction_log.csv", "quality_checks.csv", "category_consistency.csv", "event_log.xes",
                 "discovery_quality_report.md"):
        assert (reports / name).is_file(), name
    report = (reports / "discovery_quality_report.md").read_text(encoding="utf-8")
    assert "synthetic" in report.lower() and "Mock mode" in report


def test_visualisations_written(discovery_run) -> None:
    charts = sorted(p.name for p in (discovery_run.output_dir / "charts").glob("*.png"))
    assert len(charts) == 8
    dots = sorted((discovery_run.output_dir / "maps").glob("*.dot"))
    assert len(dots) == 5 and all(p.stat().st_size > 100 for p in dots)


def test_no_secrets_in_outputs(discovery_run) -> None:
    for path in discovery_run.output_dir.rglob("*"):
        if path.suffix in (".json", ".md", ".csv"):
            assert "gsk_" not in path.read_text(encoding="utf-8"), path


# --- reruns and coexistence with Stage 2 -------------------------------------------------------
@pytest.fixture(scope="module")
def rerun_copy(warehouse, tmp_path_factory):  # type: ignore[no-untyped-def]
    root = tmp_path_factory.mktemp("stage3_rerun")
    db = copy_warehouse(warehouse.db_path, root)
    first = run_mock_discovery(db, root / "out1", skip_visualizations=True)
    assert first.ok, first.error
    return root, db


def _counts(db: Path) -> dict[str, int]:
    con = duckdb.connect(str(db), read_only=True)
    try:
        return {t: con.execute(f"SELECT count(*) FROM gold.{t}").fetchone()[0] for t in gold_datasets()} | {
            "event_log": con.execute("SELECT count(*) FROM discovery.event_log").fetchone()[0]}
    finally:
        con.close()


def test_repeat_run_does_not_inflate_counts(rerun_copy) -> None:
    root, db = rerun_copy
    before = _counts(db)
    again = run_mock_discovery(db, root / "out2", skip_visualizations=True)
    assert again.ok, again.error
    assert _counts(db) == before
    con = duckdb.connect(str(db), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM discovery.runs").fetchone()[0] >= 2
    finally:
        con.close()


def test_stage2_rerun_keeps_working_with_stage3_tables(rerun_copy) -> None:
    root, db = rerun_copy
    before = _counts(db)
    wh = build_warehouse(root, full_refresh=False, skip_exports=True, parameters={"approval_sla_days": 6})
    assert wh.db_path == db and wh.result.ok, wh.result.error
    after = _counts(db)
    assert after == before  # Stage 2 never drops or rewrites Stage 3 tables


def test_groq_required_without_key_fails_clearly(warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_warehouse(warehouse.db_path, tmp_path)
    res = run_mock_discovery(db, tmp_path / "out", mock=False, skip_visualizations=True, skip_exports=True)
    assert not res.ok and ("GROQ_API_KEY" in (res.error or "") or "LLMConfigurationError" in (res.error or ""))


def test_groq_run_with_fake_client_is_labelled_and_compared(warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_warehouse(warehouse.db_path, tmp_path)
    client = FakeClient([_completion('{"events": []}')] * 3)
    provider = GroqProvider(make_settings(groq_api_key=FAKE_KEY), client=client, sleep=lambda s: None)
    res = run_mock_discovery(db, tmp_path / "out", mock=False, provider=provider, limit=3,
                             llm_min_interval_seconds=0, skip_visualizations=True)
    assert res.ok, res.error
    assert res.extraction_method == "groq_llm" and len(client.requests) == 3
    con = duckdb.connect(str(db), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM discovery.extraction_log").fetchone()[0] == 3
        assert con.execute("SELECT count(*) FROM discovery.extraction_cache").fetchone()[0] == 3
    finally:
        con.close()
    assert res.summary["quality"]["groq_vs_rules"]["records_compared"] == 3
    assert (tmp_path / "out" / "reports" / "extraction_groq_vs_rules.csv").is_file()
