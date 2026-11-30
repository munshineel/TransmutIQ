"""Stage 2 Gold: SQL execution, datasets, grain, KPIs, reconciliation, currency separation, durations."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import mean

import pytest

from tests.stage2_support import RAW, ROOT, SQL, read_csv_rows
from transmutiq.data_platform.database import DataPlatformError, Database
from transmutiq.data_platform.gold import parse_gold_datasets, run_gold

REQUIRED = {
    "fact_invoice", "supplier_performance", "supplier_monthly_activity", "invoice_processing_times",
    "processing_time_summary", "approval_performance", "approval_summary", "invoice_exceptions",
    "exception_summary", "activity_statistics", "activity_monthly", "automation_activity_inputs",
    "automation_process_inputs", "supplier_workload", "monthly_finance", "ap_kpis",
}


def _invoices() -> list[dict[str, str]]:
    return read_csv_rows(RAW / "invoices" / "invoices.csv")[1]


def _hours(a: str, b: str) -> float:
    return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600, 2)


# --- SQL datasets ---------------------------------------------------------------------
def test_every_gold_dataset_is_declared_in_sql_and_built(warehouse) -> None:
    datasets = parse_gold_datasets(SQL / "gold")
    names = {d.name for d in datasets}
    assert REQUIRED <= names
    assert all(d.description and d.grain and d.sql_file.suffix == ".sql" for d in datasets)
    built = {r[0] for r in warehouse.rows(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'gold'")}
    assert built == names
    for name in names:
        assert warehouse.scalar(f"SELECT count(*) FROM gold.{name}") > 0, name


def test_gold_python_does_not_compute_business_metrics_with_pandas() -> None:
    tree = ast.parse((ROOT / "src" / "transmutiq" / "data_platform" / "gold.py").read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import | ast.ImportFrom)
                for a in (n.names if isinstance(n, ast.Import) else [ast.alias(n.module or "")])}
    assert "pandas" not in imported


def test_undeclared_gold_table_is_rejected(tmp_path: Path, warehouse) -> None:
    sql_dir = tmp_path / "gold"
    sql_dir.mkdir()
    (sql_dir / "01_x.sql").write_text("CREATE OR REPLACE TABLE gold.undeclared AS SELECT 1 AS x;\n", encoding="utf-8")
    with Database(tmp_path / "x.duckdb") as db:
        db.initialize()
        with pytest.raises(DataPlatformError, match="without a '-- dataset:' header"):
            run_gold(db, sql_dir)


def test_gold_validation_checks_all_pass(warehouse) -> None:
    rows = warehouse.rows("SELECT check_id, affected_count FROM metadata.data_quality_results WHERE layer = 'gold'")
    assert len(rows) >= 30 and all(n == 0 for _, n in rows), [r for r in rows if r[1]]


# --- grain ----------------------------------------------------------------------------
@pytest.mark.parametrize("table,key,expected", [
    ("fact_invoice", "invoice_id", 720), ("invoice_processing_times", "invoice_id", 720),
    ("approval_performance", "approval_id", 567), ("dim_supplier", "supplier_id", 120),
    ("supplier_workload", "supplier_id", 120),
])
def test_one_to_many_joins_preserve_grain(warehouse, table: str, key: str, expected: int) -> None:
    assert warehouse.rows(f"SELECT count(*), count(DISTINCT {key}) FROM gold.{table}") == [(expected, expected)]


# --- financial reconciliation and currency separation ------------------------------------
def test_fact_totals_reconcile_with_source_files_per_currency(warehouse) -> None:
    expected: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0)] * 3)
    counts: Counter[str] = Counter()
    for r in _invoices():
        acc = expected[r["currency"]]
        for i, col in enumerate(("net_amount", "vat_amount", "gross_amount")):
            acc[i] += Decimal(r[col])
        counts[r["currency"]] += 1
    got = warehouse.rows("SELECT currency, count(*), sum(net_amount), sum(vat_amount), sum(gross_amount) "
                         "FROM gold.fact_invoice GROUP BY currency ORDER BY currency")
    assert got == [(c, counts[c], *expected[c]) for c in sorted(expected)]
    assert len(got) >= 2  # EUR and GBP both present, kept apart


def test_amount_paid_reconciles_with_executed_payments(warehouse) -> None:
    _, payments = read_csv_rows(RAW / "payments" / "payments.csv")
    executed = sum((Decimal(p["amount"]) for p in payments if p["status"] == "executed"), Decimal(0))
    assert warehouse.scalar("SELECT sum(amount_paid) FROM gold.fact_invoice") == executed


def test_monthly_finance_never_mixes_currencies(warehouse) -> None:
    assert warehouse.scalar("SELECT count(*) FROM (SELECT invoice_month, currency FROM gold.monthly_finance "
                            "GROUP BY 1, 2 HAVING count(*) > 1)") == 0
    gbp_months = {r[0] for r in warehouse.rows("SELECT invoice_month FROM gold.monthly_finance WHERE currency = 'GBP'")}
    expected_gbp = {r["invoice_date"][:7] for r in _invoices() if r["currency"] == "GBP"}
    assert {m.strftime("%Y-%m") for m in gbp_months} == expected_gbp
    split = warehouse.scalar("SELECT count(*) FROM gold.monthly_finance WHERE paid_gross_amount + "
                             "outstanding_gross_amount + rejected_gross_amount <> gross_amount")
    assert split == 0


def test_monthly_invoice_counts_match_source(warehouse) -> None:
    expected = Counter((r["invoice_date"][:7], r["currency"]) for r in _invoices())
    got = {(m.strftime("%Y-%m"), c): n for m, c, n in warehouse.rows(
        "SELECT invoice_month, currency, invoice_count FROM gold.monthly_finance")}
    assert got == dict(expected)


def test_monetary_kpis_are_per_currency(warehouse) -> None:
    rows = warehouse.rows("SELECT kpi_id, currency, value FROM gold.ap_kpis WHERE kpi_id = 'total_invoice_value'")
    expected = defaultdict(Decimal)
    for r in _invoices():
        expected[r["currency"]] += Decimal(r["gross_amount"])
    assert {c: round(v, 2) for _, c, v in rows} == {c: float(v) for c, v in expected.items()}
    assert warehouse.scalar("SELECT count(*) FROM gold.ap_kpis WHERE kpi_id LIKE '%value%' AND currency IS NULL") == 0


# --- KPIs ---------------------------------------------------------------------------------
def test_kpi_values_match_independent_counts(warehouse) -> None:
    inv = _invoices()
    kpi = {k: v for k, v in warehouse.rows("SELECT kpi_id, value FROM gold.ap_kpis WHERE dimension IS NULL "
                                           "AND currency IS NULL")}
    assert kpi["total_invoices"] == len(inv) == 720
    assert kpi["paid_invoices"] == sum(r["payment_status"] == "paid" for r in inv)
    open_ = [r for r in inv if r["payment_status"] not in ("paid", "not_payable") and r["processing_status"] != "rejected"]
    assert kpi["outstanding_invoices"] == len(open_)
    assert kpi["overdue_invoices"] == sum(r["due_date"] < "2026-06-30" for r in open_)
    assert kpi["invoices_paid_late"] == sum(bool(r["payment_date"]) and r["payment_date"] > r["due_date"] for r in inv)
    status = dict(warehouse.rows("SELECT dimension_value, value FROM gold.ap_kpis "
                                 "WHERE kpi_id = 'invoices_by_processing_status'"))
    assert status == {k: float(v) for k, v in Counter(r["processing_status"] for r in inv).items()}
    monthly = warehouse.rows("SELECT sum(value) FROM gold.ap_kpis WHERE kpi_id = 'monthly_invoice_volume'")[0][0]
    assert monthly == 720
    assert warehouse.scalar("SELECT count(*) FROM gold.ap_kpis WHERE definition IS NULL OR definition = ''") == 0


def test_approval_durations(warehouse) -> None:
    _, approvals = read_csv_rows(RAW / "approvals" / "approvals.csv")
    decided = {a["approval_id"]: _hours(a["assigned_at"], a["decided_at"]) for a in approvals if a["decided_at"]}
    got = dict(warehouse.rows("SELECT approval_id, duration_hours FROM gold.approval_performance "
                              "WHERE duration_hours IS NOT NULL"))
    assert {k: float(v) for k, v in got.items()} == pytest.approx(decided, abs=0.006)
    pending = warehouse.rows("SELECT count(*) FROM gold.approval_performance WHERE is_pending AND duration_hours IS NULL "
                             "AND open_age_hours > 0")[0][0]
    assert pending == sum(not a["decided_at"] for a in approvals)
    avg_kpi = warehouse.scalar("SELECT value FROM gold.ap_kpis WHERE kpi_id = 'average_approval_duration'")
    raw_avg = mean((datetime.fromisoformat(a["decided_at"]) - datetime.fromisoformat(a["assigned_at"])).total_seconds()
                   / 3600 for a in approvals if a["decided_at"])
    assert avg_kpi == pytest.approx(raw_avg, abs=0.01)
    summary = warehouse.rows("SELECT sum(approval_steps), sum(pending_steps) FROM gold.approval_summary")[0]
    assert summary == (567, sum(not a["decided_at"] for a in approvals))


def test_processing_times_use_recorded_timestamps_only(warehouse) -> None:
    _, events = read_csv_rows(RAW / "process_events" / "process_events.csv")
    first: dict[tuple[str, str], str] = {}
    for e in events:
        key = (e["invoice_id"], e["activity"])
        if key not in first or e["timestamp"] < first[key]:
            first[key] = e["timestamp"]
    invoices = {r["invoice_id"] for r in _invoices()}
    got = {i: (r2r, p2p) for i, r2r, p2p in warehouse.rows(
        "SELECT invoice_id, receipt_to_registration_hours, posting_to_payment_hours FROM gold.invoice_processing_times")}
    for inv in invoices:
        rec, reg = first.get((inv, "Invoice received")), first.get((inv, "Invoice registered"))
        post, paid = first.get((inv, "Invoice posted")), first.get((inv, "Payment completed"))
        exp_r2r = _hours(rec, reg) if rec and reg else None
        exp_p2p = _hours(post, paid) if post and paid else None
        r2r, p2p = got[inv]
        assert (None if r2r is None else float(r2r)) == exp_r2r, inv
        assert (None if p2p is None else float(p2p)) == exp_p2p, inv
    unpaid = warehouse.scalar("SELECT count(*) FROM gold.invoice_processing_times "
                              "WHERE payment_completed_at IS NULL AND receipt_to_payment_hours IS NOT NULL")
    assert unpaid == 0  # missing timestamps stay missing
    summary = dict(warehouse.rows("SELECT stage, invoices_measured FROM gold.processing_time_summary"))
    assert summary["total_observed"] == 720


def test_supplier_performance(warehouse) -> None:
    inv = _invoices()
    assert warehouse.scalar("SELECT sum(invoice_count) FROM gold.supplier_performance") == 720
    sup = Counter(r["supplier_id"] for r in inv).most_common(1)[0][0]
    mine = [r for r in inv if r["supplier_id"] == sup]
    row = warehouse.rows("SELECT sum(invoice_count), sum(total_gross_amount), sum(paid_invoice_count) "
                         "FROM gold.supplier_performance WHERE supplier_id = ?", [sup])[0]
    assert row == (len(mine), sum(Decimal(r["gross_amount"]) for r in mine),
                   sum(r["payment_status"] == "paid" for r in mine))
    assert warehouse.scalar("SELECT sum(invoice_count) FROM gold.supplier_monthly_activity") == 720


def test_exception_summary_matches_silver_flags_and_events(warehouse) -> None:
    flag = warehouse.scalar("SELECT count(*) FROM silver.invoice_validation WHERE flag_vat_rate_unexpected")
    summary = warehouse.scalar("SELECT sum(invoice_count) FROM gold.exception_summary "
                               "WHERE exception_source = 'silver_validation' AND exception_type = 'vat_rate_unexpected'")
    assert summary == flag > 0
    _, events = read_csv_rows(RAW / "process_events" / "process_events.csv")
    by_cat: dict[str, set[str]] = defaultdict(set)
    for e in events:
        if e["activity"] == "Exception detected" and e["exception_category"]:
            by_cat[e["exception_category"]].add(e["invoice_id"])
    got = dict(warehouse.rows("SELECT exception_type, sum(invoice_count) FROM gold.exception_summary "
                              "WHERE exception_source = 'process_event' GROUP BY 1"))
    assert got == {k: len(v) for k, v in by_cat.items()}


def test_activity_statistics_are_descriptive_counts(warehouse) -> None:
    _, events = read_csv_rows(RAW / "process_events" / "process_events.csv")
    expected = Counter(e["activity"] for e in events)
    assert dict(warehouse.rows("SELECT activity, event_count FROM gold.activity_statistics")) == dict(expected)
    assert warehouse.scalar("SELECT sum(event_count) FROM gold.activity_monthly") == len(events)
    assert warehouse.scalar("SELECT sum(event_count) FROM gold.activity_department") == len(events)


def test_automation_inputs_contain_no_scores_or_roi(warehouse) -> None:
    for table in ("automation_activity_inputs", "automation_process_inputs", "supplier_workload"):
        cols = [r[0] for r in warehouse.rows("SELECT column_name FROM information_schema.columns "
                                             "WHERE table_schema = 'gold' AND table_name = ?", [table])]
        assert not [c for c in cols if any(w in c for w in ("score", "roi", "saving", "payback", "benefit"))]
    metrics = {r[0] for r in warehouse.rows("SELECT metric FROM gold.automation_process_inputs")}
    assert {"invoices_per_month_avg", "manual_event_share", "rework_invoice_share", "avg_approval_step_hours"} <= metrics
