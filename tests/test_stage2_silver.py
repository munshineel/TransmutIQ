"""Stage 2 Silver: schema/types, normalisation, financial and supplier validation, duplicates,
referential integrity, anomaly preservation and quality reporting."""

from __future__ import annotations

import json
import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from tests.stage2_support import RAW, SQL, build_warehouse, edit_table, read_csv_rows
from transmutiq.data_generation.models import german_vat_check_digit, iban_is_valid
from transmutiq.data_platform.silver import PRIMARY_KEYS

MANIFEST = json.loads((RAW / "manifest.json").read_text(encoding="utf-8"))


def money(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# --- schema and types --------------------------------------------------------------
def test_silver_has_every_entity_and_keeps_every_record(warehouse) -> None:
    tables = {r[0] for r in warehouse.rows(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'silver'")}
    assert tables == set(PRIMARY_KEYS) | {"invoice_validation"}
    for table in PRIMARY_KEYS:
        assert warehouse.scalar(f"SELECT count(*) FROM silver.{table}") == MANIFEST["record_counts"][table]
    assert warehouse.scalar("SELECT count(*) FROM silver.invoice_validation") == 720


def test_silver_data_types_are_normalised(warehouse) -> None:
    def types(table: str) -> dict[str, str]:
        return dict(warehouse.rows("SELECT column_name, data_type FROM information_schema.columns "
                                   "WHERE table_schema = 'silver' AND table_name = ?", [table]))

    inv = types("invoices")
    assert inv["invoice_date"] == "DATE" and inv["gross_amount"] == "DECIMAL(18,2)"
    assert inv["vat_rate"] == "DECIMAL(18,4)"
    assert types("approvals")["assigned_at"] == "TIMESTAMP"
    assert types("employees")["is_active"] == "BOOLEAN"
    assert types("emails")["sent_at"] == "TIMESTAMP" and "timestamp" not in types("emails")
    assert types("process_events")["event_timestamp"] == "TIMESTAMP"
    assert types("purchase_order_line_items")["quantity"] == "DECIMAL(18,3)"


def test_every_silver_record_traces_back_to_bronze(warehouse) -> None:
    for table in PRIMARY_KEYS:
        orphans = warehouse.scalar(
            f"SELECT count(*) FROM silver.{table} s LEFT JOIN bronze.{table} b "
            f"ON b._source_row_number = s._bronze_row_id WHERE b._source_row_number IS NULL")
        assert orphans == 0, table


def test_timestamps_are_parsed_from_iso_source_text(warehouse) -> None:
    header, rows = read_csv_rows(RAW / "process_events" / "process_events.csv")
    expected = {r["event_id"]: datetime.fromisoformat(r["timestamp"]) for r in rows}
    got = dict(warehouse.rows("SELECT event_id, event_timestamp FROM silver.process_events"))
    assert got == expected


def test_standardisation_macros(warehouse) -> None:
    row = warehouse.rows(
        "SELECT silver.std_id('  sup-0001 '), silver.std_text('   '), silver.std_code(' Paid '), "
        "silver.std_currency(' eur'), silver.std_iban('de44 2633 0371 9599 4467 40'), "
        "silver.invoice_number_key('re-2025/00852'), silver.vat_id_key('CHE-123.456.789 MWST'), "
        "silver.std_long_text('a' || chr(13) || chr(10) || 'b')")[0]
    assert row == ("SUP-0001", None, "paid", "EUR", "DE44263303719599446740", "RE202500852",
                   "CHE123456789MWST", "a\nb")


def test_iban_macro_matches_the_python_mod97_check(warehouse) -> None:
    ibans = [r[0] for r in warehouse.rows(
        "SELECT iban FROM silver.suppliers UNION SELECT iban FROM silver.supplier_master_records WHERE iban IS NOT NULL "
        "UNION SELECT supplier_iban_on_invoice FROM silver.invoices UNION SELECT iban_used FROM silver.payments")]
    ibans += ["DE44263303719599446741", "DE4426330371959944674", "GB82WEST12345698765432", "XX00", "de44"]
    con = warehouse.connect()
    try:
        for iban in ibans:
            assert con.execute("SELECT silver.iban_is_valid(?)", [iban]).fetchone()[0] is iban_is_valid(iban), iban
    finally:
        con.close()


def test_vat_id_validation_is_country_specific(warehouse) -> None:
    first8 = "29384756"
    valid_de = f"DE{first8}{german_vat_check_digit(first8)}"
    wrong_de = f"DE{first8}{(german_vat_check_digit(first8) + 1) % 10}"
    cases = {valid_de: True, wrong_de: False, "ATU12345678": True, "NL123456789B01": True,
             "FR12345678901": True, "GB123456789": True, "CHE-123.456.789 MWST": True, "PL1234567890": True,
             "DE12345": False, "ATU1234": False, "US123456789": None}
    con = warehouse.connect()
    try:
        for vat, expected in cases.items():
            assert con.execute("SELECT silver.vat_id_format_valid(?)", [vat]).fetchone()[0] is expected, vat
    finally:
        con.close()
    # Registered suppliers (validated strictly in Stage 1, 10 countries) all pass: no German-only assumption.
    assert warehouse.scalar("SELECT count(*) FROM silver.suppliers WHERE dq_vat_id_format_invalid") == 0
    assert warehouse.scalar("SELECT count(DISTINCT country) FROM silver.suppliers") > 1


# --- financial validation (independently recomputed in Python) --------------------------
def test_vat_amount_flag_equals_independent_recalculation(warehouse) -> None:
    _, rows = read_csv_rows(RAW / "invoices" / "invoices.csv")
    expected = {r["invoice_id"] for r in rows
                if Decimal(r["vat_amount"]) != money(Decimal(r["net_amount"]) * Decimal(r["vat_rate"]))}
    got = {r[0] for r in warehouse.rows("SELECT invoice_id FROM silver.invoices WHERE dq_vat_amount_mismatch")}
    assert got == expected and expected


def test_line_and_header_total_flags_equal_independent_recalculation(warehouse) -> None:
    _, lines = read_csv_rows(RAW / "invoice_line_items" / "invoice_line_items.csv")
    _, invoices = read_csv_rows(RAW / "invoices" / "invoices.csv")
    line_bad = {r["line_id"] for r in lines
                if Decimal(r["net_amount"]) != money(Decimal(r["quantity"]) * Decimal(r["unit_price"]))}
    totals: dict[str, Decimal] = {}
    for r in lines:
        totals[r["invoice_id"]] = totals.get(r["invoice_id"], Decimal(0)) + Decimal(r["net_amount"])
    header_bad = {r["invoice_id"] for r in invoices if Decimal(r["net_amount"]) != totals.get(r["invoice_id"])}
    assert {r[0] for r in warehouse.rows(
        "SELECT line_id FROM silver.invoice_line_items WHERE dq_net_amount_mismatch")} == line_bad
    assert {r[0] for r in warehouse.rows(
        "SELECT invoice_id FROM silver.invoice_validation WHERE flag_line_total_mismatch")} == header_bad


def test_iban_flags_equal_python_check(warehouse) -> None:
    _, invoices = read_csv_rows(RAW / "invoices" / "invoices.csv")
    expected = {r["invoice_id"] for r in invoices if not iban_is_valid(r["supplier_iban_on_invoice"])}
    got = {r[0] for r in warehouse.rows("SELECT invoice_id FROM silver.invoices WHERE dq_iban_invalid")}
    assert got == expected and expected


def test_duplicate_candidates_follow_the_documented_rule(warehouse) -> None:
    _, rows = read_csv_rows(RAW / "invoices" / "invoices.csv")
    seen_num: dict[tuple[str, str], str] = {}
    seen_amt: dict[tuple[str, str, str], str] = {}
    expected: dict[str, str] = {}
    for r in sorted(rows, key=lambda r: (r["received_date"], r["invoice_id"])):
        k1 = (r["supplier_id"], re.sub(r"[^0-9A-Z]", "", r["invoice_number"].upper()))
        k2 = (r["supplier_id"], r["gross_amount"], r["invoice_date"])
        if k1 in seen_num or k2 in seen_amt:
            expected[r["invoice_id"]] = seen_num.get(k1) or seen_amt[k2]
        seen_num.setdefault(k1, r["invoice_id"])
        seen_amt.setdefault(k2, r["invoice_id"])
    got = dict(warehouse.rows("SELECT invoice_id, duplicate_of_invoice_id FROM silver.invoice_validation "
                              "WHERE flag_duplicate_candidate"))
    assert got == expected and expected


def test_exception_flag_count_matches_the_flags(warehouse) -> None:
    cols = [r[0] for r in warehouse.rows(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'silver' "
        "AND table_name = 'invoice_validation' AND column_name LIKE 'flag_%' AND column_name <> 'flag_partial_delivery'")]
    summed = " + ".join(f"CAST({c} AS INTEGER)" for c in cols)
    assert warehouse.scalar(f"SELECT count(*) FROM silver.invoice_validation WHERE exception_flag_count <> {summed}") == 0


def test_exceptions_sql_unpivots_every_counted_flag() -> None:
    sql = (SQL / "gold" / "06_exceptions.sql").read_text(encoding="utf-8")
    flags = set(re.findall(r"AS (flag_[a-z_]+)", (SQL / "silver" / "08_invoice_validation.sql").read_text()))
    in_list = sql.split("IN (", 1)[1].split("))", 1)[0]
    assert {f for f in flags if f != "flag_partial_delivery"} == set(re.findall(r"flag_[a-z_]+", in_list))


# --- referential integrity and quality report ----------------------------------------------
def test_no_technical_defects_in_the_committed_data(warehouse) -> None:
    rows = warehouse.rows("SELECT check_id, affected_count FROM metadata.data_quality_results "
                          "WHERE check_category = 'technical_defect' AND affected_count > 0")
    assert rows == []
    fk_checks = warehouse.scalar("SELECT count(*) FROM metadata.data_quality_results WHERE check_name LIKE 'fk_%'")
    assert fk_checks >= 30


def test_quality_report_is_machine_readable_and_complete(warehouse) -> None:
    report = json.loads((warehouse.output_dir / "reports" / "data_quality_report.json").read_text(encoding="utf-8"))
    assert report["summary"]["overall_status"] == "PASS"
    assert report["summary"]["technical_failures"] == 0
    assert report["summary"]["business_checks_with_findings"] > 0
    categories = {c["category"] for c in report["checks"]}
    assert categories == {"technical_defect", "business_anomaly"}
    for check in report["checks"]:
        assert {"dataset", "name", "severity", "description", "affected_count", "affected_ids",
                "executed_at", "status", "category"} <= set(check)
        assert check["affected_count"] == len(check["affected_ids"]) or check["affected_ids_truncated"]
    stored = warehouse.scalar("SELECT count(*) FROM metadata.data_quality_results WHERE execution_id = ?",
                              [warehouse.result.execution_id])
    assert stored == len(report["checks"])
    assert (warehouse.output_dir / "reports" / "data_quality_report.md").is_file()


def test_vat_anomaly_is_a_business_anomaly_not_a_defect(warehouse) -> None:
    row = warehouse.rows("SELECT check_category, status, blocking, affected_count FROM metadata.data_quality_results "
                         "WHERE check_id = 'silver.invoices.vat_amount_mismatch'")[0]
    assert row[:3] == ("business_anomaly", "flagged", False) and row[3] > 0


def test_business_anomalies_are_preserved_not_corrected(warehouse) -> None:
    diff = warehouse.scalar(
        "SELECT count(*) FROM silver.invoices s JOIN bronze.invoices b ON b._source_row_number = s._bronze_row_id "
        "WHERE s.net_amount <> CAST(b.net_amount AS DECIMAL(18,2)) OR s.vat_amount <> CAST(b.vat_amount AS DECIMAL(18,2)) "
        "OR s.gross_amount <> CAST(b.gross_amount AS DECIMAL(18,2)) "
        "OR s.supplier_iban_on_invoice IS DISTINCT FROM b.supplier_iban_on_invoice "
        "OR s.po_reference IS DISTINCT FROM b.po_reference")
    assert diff == 0
    rework = warehouse.scalar("SELECT count(DISTINCT case_id) FROM silver.process_events "
                              "WHERE activity = 'Invoice validated' AND activity_occurrence > 1")
    assert rework > 0
    assert warehouse.scalar("SELECT count(*) FROM silver.process_events") == 7584


# --- planted anomalies in an isolated copy ----------------------------------------------------
@pytest.fixture(scope="module")
def planted(tmp_path_factory: pytest.TempPathFactory):
    """Pipeline over a copy of the data with known edits: duplicate, wrong VAT, bad IBAN, missing PO,
    messy supplier id. The orphan approval of the failure test is in a separate copy."""
    from tests.stage2_support import copy_raw

    project = tmp_path_factory.mktemp("planted") / "project"
    raw = copy_raw(project)
    _, original_lines = read_csv_rows(raw / "invoice_line_items" / "invoice_line_items.csv")

    def edit_invoices(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        by_id = {r["invoice_id"]: r for r in rows}
        dup = dict(by_id["INV-000001"])
        dup.update(invoice_id="INV-999001", invoice_number=" re 2025 00852 ", received_date="2025-01-20")
        by_id["INV-000003"].update(vat_amount="99.99", gross_amount=str(Decimal("482.80") + Decimal("99.99")))
        iban = by_id["INV-000005"]["supplier_iban_on_invoice"]
        by_id["INV-000005"]["supplier_iban_on_invoice"] = iban[:-1] + str((int(iban[-1]) + 1) % 10)
        by_id["INV-000007"]["po_reference"] = ""
        by_id["INV-000009"]["supplier_id"] = "  " + by_id["INV-000009"]["supplier_id"].lower() + " "
        return rows + [dup]

    def edit_lines(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        extra = [dict(r, line_id=r["line_id"].replace("INV-000001", "INV-999001"), invoice_id="INV-999001")
                 for r in original_lines if r["invoice_id"] == "INV-000001"]
        return rows + extra

    edit_table(raw, "invoices", edit_invoices)
    edit_table(raw, "invoice_line_items", edit_lines)
    wh = build_warehouse(project.parent / "wh", project_root=project, raw_dir=raw, skip_exports=True)
    assert wh.result.ok, wh.result.error
    return wh


def test_planted_duplicate_is_identified(planted) -> None:
    assert planted.rows("SELECT flag_duplicate_candidate, duplicate_of_invoice_id, duplicate_match_rule "
                        "FROM silver.invoice_validation WHERE invoice_id = 'INV-999001'") == [
        (True, "INV-000001", "same_normalized_invoice_number")]
    assert planted.scalar("SELECT invoice_number FROM silver.invoices WHERE invoice_id = 'INV-999001'") == "re 2025 00852"


def test_planted_financial_and_supplier_anomalies_are_flagged_and_kept(planted) -> None:
    rows = dict(planted.rows("SELECT invoice_id, vat_amount FROM silver.invoices WHERE dq_vat_amount_mismatch"))
    assert rows["INV-000003"] == Decimal("99.99")  # value preserved, not recalculated
    assert planted.scalar("SELECT dq_iban_invalid FROM silver.invoices WHERE invoice_id = 'INV-000005'") is True
    assert planted.scalar("SELECT flag_po_reference_missing FROM silver.invoice_validation "
                          "WHERE invoice_id = 'INV-000007'") is True
    assert planted.scalar("SELECT count(*) FROM silver.invoices") == 721


def test_messy_supplier_id_is_normalised_and_resolves(planted) -> None:
    sid = planted.scalar("SELECT supplier_id FROM silver.invoices WHERE invoice_id = 'INV-000009'")
    assert re.fullmatch(r"SUP-\d{4}", sid)
    assert planted.scalar("SELECT supplier_exists FROM silver.invoice_validation WHERE invoice_id = 'INV-000009'")
    # The only technical finding is the planted duplicate having no process case (non-blocking).
    failures = planted.rows("SELECT check_id, affected_ids FROM metadata.data_quality_results "
                            "WHERE check_category = 'technical_defect' AND affected_count > 0")
    assert failures == [("silver.invoices.has_process_case", ["INV-999001"])]


def test_broken_hard_reference_is_a_blocking_technical_defect(tmp_path: Path, raw_copy: Path) -> None:
    def orphan(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        rows[0]["invoice_id"] = "INV-999999"
        return rows

    edit_table(raw_copy, "approvals", orphan)
    wh = build_warehouse(tmp_path / "wh", project_root=raw_copy.parents[1], raw_dir=raw_copy, skip_exports=True)
    assert wh.result.status == "failed" and "blocking Silver" in (wh.result.error or "")
    report = json.loads((wh.output_dir / "reports" / "data_quality_report.json").read_text(encoding="utf-8"))
    assert report["summary"]["overall_status"] == "FAIL"
    failing = [c for c in report["checks"] if c["blocking"]]
    assert [(c["check_id"], c["affected_ids"]) for c in failing] == [("silver.approvals.fk_invoice_id", ["APR-000001"])]
    assert wh.rows("SELECT status FROM metadata.pipeline_runs") == [("failed",)]
    assert not wh.rows("SELECT table_name FROM information_schema.tables WHERE table_schema = 'gold'")
