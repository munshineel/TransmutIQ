"""Stage 4 pipeline: Gold tables, checks, ranking, formulas in SQL, exports, repeatability, Stage 2 coexistence."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from tests.stage2_support import ROOT, build_warehouse
from tests.stage3_support import copy_warehouse
from tests.stage4_support import config_with, run_stage4
from transmutiq.data_platform.gold import parse_gold_datasets
from transmutiq.prioritization.catalogue import default_config
from transmutiq.prioritization.config import Dimension
from transmutiq.prioritization.exports import MANIFEST_NAME

STAGE4_SQL = ROOT / "sql" / "prioritization"
EXPECTED = {"automation_metric_library", "automation_effort_pool_allocation", "automation_opportunity_scores",
            "automation_backlog", "automation_scenario_analysis", "automation_financial_estimates",
            "automation_roi_comparison", "automation_payback_analysis", "automation_portfolio_summary",
            "automation_feasibility_assessment", "automation_scoring_assumptions",
            "automation_weight_sensitivity", "automation_financial_sensitivity"}


def test_gold_datasets_are_declared_and_created(prioritization_run) -> None:
    declared = {d.name for d in parse_gold_datasets(STAGE4_SQL)}
    assert declared == EXPECTED
    tables = {r[0] for r in prioritization_run.rows(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'gold'")}
    assert EXPECTED <= tables
    for name in EXPECTED:
        assert prioritization_run.scalar(f"SELECT count(*) FROM gold.{name}") > 0, name


def test_all_output_checks_pass(prioritization_run) -> None:
    checks = prioritization_run.result.summary["checks"]
    assert len(checks) >= 25
    assert [c["check_id"] for c in checks if c["status"] != "pass"] == []


def test_every_opportunity_is_scored_on_nine_dimensions(prioritization_run) -> None:
    rows = prioritization_run.rows("SELECT opportunity_id, count(*), count(DISTINCT dimension) "
                                   "FROM gold.automation_opportunity_scores GROUP BY 1")
    assert len(rows) == len(default_config().enabled_opportunities)
    assert all(n == 9 and d == 9 for _, n, d in rows)


def test_ranking_follows_calculated_scores(prioritization_run) -> None:
    rows = prioritization_run.rows("SELECT priority_rank, priority_score FROM gold.automation_backlog "
                                   "ORDER BY priority_rank")
    scores = [s for _, s in rows]
    assert scores == sorted(scores, reverse=True)
    assert rows[0][0] == 1


def test_scores_reproduce_from_published_dimension_rows(prioritization_run) -> None:
    rows = prioritization_run.rows(
        "SELECT b.opportunity_id, b.priority_score, sum(s.applied_score * s.effective_weight_pct / 100) "
        "FROM gold.automation_backlog b JOIN gold.automation_opportunity_scores s USING (opportunity_id) "
        "WHERE s.applied_score IS NOT NULL GROUP BY 1, 2")
    for _, score, recomputed in rows:
        assert score == pytest.approx(recomputed, abs=0.01)


def test_measured_and_estimated_dimensions_are_labelled(prioritization_run) -> None:
    kinds = dict(prioritization_run.rows(
        "SELECT dimension, string_agg(DISTINCT evidence_type, ',' ORDER BY evidence_type) "
        "FROM gold.automation_opportunity_scores GROUP BY 1"))
    assert kinds[Dimension.TRANSACTION_VOLUME.value] == "measured"
    assert kinds[Dimension.MANUAL_PROCESSING_TIME.value] == "derived"
    assert kinds[Dimension.IMPLEMENTATION_COST.value] == "estimated"
    assert kinds[Dimension.AUTOMATION_FEASIBILITY.value] == "estimated"
    # opportunities without a defined error metric are explicitly missing, not invented
    missing = prioritization_run.rows("SELECT opportunity_id FROM gold.automation_opportunity_scores "
                                      "WHERE dimension = 'error_rate' AND evidence_type = 'missing'")
    assert {r[0] for r in missing} == {"OPP-06", "OPP-07"}


def test_metric_library_values_match_the_warehouse(prioritization_run) -> None:
    lib = dict(prioritization_run.rows("SELECT metric_key, value FROM gold.automation_metric_library"))
    invoices = prioritization_run.scalar("SELECT count(*) FROM gold.fact_invoice")
    months = prioritization_run.scalar(
        "SELECT count(DISTINCT date_trunc('month', event_timestamp)) FROM silver.process_events")
    assert lib["invoices_per_month"] == pytest.approx(invoices / months, abs=1e-6)
    manual_reg = prioritization_run.scalar("SELECT count(*) FROM silver.process_events "
                                           "WHERE activity = 'Invoice registered' AND is_manual")
    assert lib["manual_registration_events_per_month"] == pytest.approx(manual_reg / months, abs=1e-6)
    shares = [v for k, v in lib.items() if k.startswith("exception_mix_")]
    # each share is rounded to 6 decimals in SQL, so the sum may be off by up to half a unit per share
    assert sum(shares) == pytest.approx(1.0, abs=len(shares) * 0.5e-6 + 1e-12)


def test_bottleneck_severity_uses_stage3_flags(prioritization_run) -> None:
    flagged = {r[0] for r in prioritization_run.rows("SELECT item FROM gold.process_bottlenecks WHERE is_bottleneck")}
    sev = dict(prioritization_run.rows("SELECT opportunity_id, raw_value FROM gold.automation_opportunity_scores "
                                       "WHERE dimension = 'bottleneck_severity'"))
    for opp in default_config().enabled_opportunities:
        linked = set(opp.bottleneck_items) & flagged
        assert (sev[opp.opportunity_id] > 0) == bool(linked), opp.opportunity_id


def test_sql_tables_match_python_financials(prioritization_run) -> None:
    fin = prioritization_run.rows(
        "SELECT opportunity_id, annual_hours_saved, monthly_hours_saved, annual_gross_benefit, potential_cost_avoidance, "
        "hourly_labour_cost, realizable_savings_factor, net_annual_benefit, annual_recurring_cost "
        "FROM gold.automation_financial_estimates")
    for _, annual, monthly, gross, avoid, hourly, factor, net, recurring in fin:
        assert annual == pytest.approx(monthly * 12, abs=1e-3)
        assert gross == pytest.approx(annual * hourly * factor, abs=0.01)
        assert avoid == pytest.approx(annual * hourly, abs=0.01)
        assert net == pytest.approx(gross - recurring, abs=0.01)


def test_scenarios_are_ordered_conservative_base_optimistic(prioritization_run) -> None:
    rows = prioritization_run.rows("SELECT scenario, net_annual_benefit FROM gold.automation_portfolio_summary "
                                   "ORDER BY scenario_order")
    assert [r[0] for r in rows] == ["conservative", "base", "optimistic"]
    assert rows[0][1] < rows[1][1] < rows[2][1]


def test_portfolio_does_not_double_count(prioritization_run) -> None:
    claimed = prioritization_run.scalar("SELECT max(claimed_share) FROM gold.automation_effort_pool_allocation")
    assert claimed <= 1.0
    hours = prioritization_run.scalar("SELECT current_manual_hours_per_month FROM gold.automation_portfolio_summary "
                                      "WHERE scenario = 'base'")
    pool_claimed = prioritization_run.scalar(
        "SELECT sum(claimed_hours_per_month) FROM gold.automation_effort_pool_allocation")
    modelled = prioritization_run.scalar("SELECT sum(baseline_hours_per_month) FROM gold.automation_effort_pool_allocation")
    assert hours == pytest.approx(pool_claimed, abs=1e-3)
    assert hours <= modelled


def test_assumption_register_is_complete(prioritization_run) -> None:
    cats = dict(prioritization_run.rows("SELECT category, count(*) FROM gold.automation_scoring_assumptions GROUP BY 1"))
    assert cats["weight"] == 9 and cats["normalization"] == 9
    for c in ("financial", "scenario", "effort_pool", "pool_claim", "opportunity"):
        assert cats.get(c, 0) > 0, c
    assert prioritization_run.scalar("SELECT count(*) FROM gold.automation_scoring_assumptions "
                                     "WHERE basis IS NULL AND category IN ('financial', 'effort_pool')") == 0


def test_exports_are_written_and_read_back(prioritization_run) -> None:
    out = prioritization_run.output_dir
    manifest = json.loads((out / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert {d["dataset"] for d in manifest["datasets"]} == EXPECTED
    con = duckdb.connect(str(prioritization_run.db_path), read_only=True)
    try:
        for entry in manifest["datasets"]:
            assert entry["read_back_verified"]
            name = entry["dataset"]
            for fmt in ("csv", "parquet", "powerbi"):
                ext = "parquet" if fmt == "parquet" else "csv"
                path = out / fmt / f"{name}.{ext}"
                assert path.is_file(), path
            pq = (out / "parquet" / f"{name}.parquet").as_posix()
            assert con.execute(f"SELECT count(*) FROM read_parquet('{pq}')").fetchone()[0] == entry["record_count"]
            schema = con.execute(f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM read_parquet('{pq}'))"
                                 ).fetchall()
            assert [list(x) for x in schema] == [[c["name"], c["type"]] for c in entry["columns"]]
            assert b"\r\n" not in (out / "csv" / f"{name}.csv").read_bytes()
    finally:
        con.close()
    for extra in ("powerbi/prioritization_powerbi_model.json", "powerbi/prioritization_dashboard_spec.json",
                  "reports/prioritization_summary.json", "reports/prioritization_report.md"):
        assert (out / extra).is_file(), extra
    model = json.loads((out / "powerbi" / "prioritization_powerbi_model.json").read_text(encoding="utf-8"))
    assert model["relationships"] and model["measures"]
    header = (out / "powerbi" / "automation_roi_comparison.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "ROI % Base" in header


def test_rerun_is_repeatable_and_replaces_tables(prioritization_run, tmp_path: Path) -> None:
    db = copy_warehouse(prioritization_run.db_path, tmp_path / "wh")
    first = run_stage4(db, None, skip_exports=True)
    second = run_stage4(db, None, skip_exports=True)
    assert first.ok and second.ok
    assert first.summary["ranking"] == second.summary["ranking"] == prioritization_run.result.summary["ranking"]
    assert first.summary["portfolio"] == second.summary["portfolio"]
    con = duckdb.connect(str(db), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM gold.automation_backlog").fetchone()[0] == 8
        # the copied warehouse already holds the fixture's run: two more successful runs are appended
        assert con.execute("SELECT count(*) FROM prioritization.runs WHERE status = 'success'").fetchone()[0] == 3
    finally:
        con.close()


def test_configuration_change_changes_ranking_inputs(prioritization_run, tmp_path: Path) -> None:
    """Rankings come from the scores: weighting only volume reorders the backlog by measured volume."""
    from transmutiq.prioritization.config import ScoringWeights

    weights = ScoringWeights(weights={d: (100.0 if d is Dimension.TRANSACTION_VOLUME else 0.0) for d in Dimension})
    db = copy_warehouse(prioritization_run.db_path, tmp_path / "wh")
    res = run_stage4(db, None, config=config_with(weights=weights.model_dump()), skip_exports=True)
    assert res.ok, res.error
    con = duckdb.connect(str(db), read_only=True)
    try:
        rows = con.execute("SELECT b.priority_rank, s.raw_value FROM gold.automation_backlog b "
                           "JOIN gold.automation_opportunity_scores s USING (opportunity_id) "
                           "WHERE s.dimension = 'transaction_volume' ORDER BY b.priority_rank, s.raw_value DESC"
                           ).fetchall()
    finally:
        con.close()
    volumes = [v for _, v in rows]
    assert volumes == sorted(volumes, reverse=True)


def test_missing_stage3_tables_fail_clearly(warehouse, tmp_path: Path) -> None:
    db = copy_warehouse(warehouse.db_path, tmp_path / "wh")  # Stage 2 only
    res = run_stage4(db, None, skip_exports=True)
    assert not res.ok and "run_process_discovery" in res.error


def test_stage2_pipeline_still_runs_with_stage4_tables_present(prioritization_run, tmp_path: Path) -> None:
    """An incremental Stage 2 run must accept the Stage 4 Gold tables as declared later-stage datasets."""
    root = tmp_path / "s2"
    copy_warehouse(prioritization_run.db_path, root)        # -> root / "wh.duckdb", the path build_warehouse uses
    # a changed parameter forces the incremental run to rebuild Silver and Gold (otherwise Gold is skipped)
    wh = build_warehouse(root, full_refresh=False, skip_exports=True, parameters={"price_tolerance": 0.021})
    assert wh.result.ok, wh.result.error
    assert any(s.step == "transform_gold" and s.status == "success" for s in wh.result.steps)
    con = duckdb.connect(str(root / "wh.duckdb"), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM gold.automation_backlog").fetchone()[0] == 8
    finally:
        con.close()
