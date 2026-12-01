"""Stage 6 financial validation: Decimal arithmetic, tolerances, VAT rates, lines, dates, input quality."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tests.stage6_support import assess, finding, line, make_input, make_ref, rules
from transmutiq.agents.config import AgentConfig
from transmutiq.agents.invoice_validation import net_days
from transmutiq.agents.schemas import Decision, InputSource, ValueState, field


def test_clean_invoice_passes_every_check() -> None:
    a = assess(make_input())
    assert a.findings == [] and a.risk.score == 0
    assert a.decision.decision is Decision.APPROVE_SIMULATED
    assert {c.status.value for c in a.checks} <= {"passed", "not_applicable"}


@pytest.mark.parametrize("vat,flagged", [("266.02", False), ("265.98", False), ("266.04", True), ("265.00", True)])
def test_vat_amount_tolerance_boundary(vat: str, flagged: bool) -> None:
    # tolerance = 0.02 + 2 lines x 0.005 = 0.03
    gross = str(Decimal("1400.00") + Decimal(vat))
    a = assess(make_input(vat_amount=vat, gross=gross))
    assert ("FIN_VAT_AMOUNT_MISMATCH" in rules(a)) is flagged


def test_vat_mismatch_keeps_original_values() -> None:
    inv = make_input(vat_amount="250.00", gross="1650.00")
    a = assess(inv)
    f = finding(a, "FIN_VAT_AMOUNT_MISMATCH")
    assert (f.expected_value, f.observed_value) == ("266.00", "250.00")
    assert inv.vat_amount.value == "250.00" and a.input_snapshot["vat_amount"]["value"] == "250.00"
    assert f.rejectable and f.blocks_approval


def test_gross_mismatch_and_configurable_tolerance() -> None:
    assert "FIN_GROSS_AMOUNT_MISMATCH" in rules(assess(make_input(gross="1666.05")))
    loose = AgentConfig(amount_tolerance=Decimal("0.10"))
    assert "FIN_GROSS_AMOUNT_MISMATCH" not in rules(assess(make_input(gross="1666.05"), cfg=loose))


@pytest.mark.parametrize("supplier_id,category,rate,expected_flag", [
    ("SUP-0001", "components", "19", False), ("SUP-0001", "components", "7", True),
    ("SUP-0002", "catering", "7", False), ("SUP-0002", "catering", "19", True)])
def test_expected_vat_rate_by_country_and_category(supplier_id: str, category: str, rate: str,
                                                   expected_flag: bool) -> None:
    from tests.stage6_support import IBAN_2, VAT_2
    net = Decimal("1400.00")
    vat = (net * Decimal(rate) / 100).quantize(Decimal("0.01"))
    kwargs = {} if supplier_id == "SUP-0001" else {"name": "Kantine Nord GmbH", "vat": VAT_2, "iban": IBAN_2,
                                                   "po": None}
    inv = make_input(supplier_id=supplier_id, rate=rate, vat_amount=str(vat), gross=str(net + vat),
                     lines=[line(1, "100", "10.00", rate=rate), line(2, "8", "50.00", rate=rate)], **kwargs)
    a = assess(inv)
    assert ("FIN_VAT_RATE_UNEXPECTED" in rules(a)) is expected_flag
    if expected_flag:
        assert finding(a, "FIN_VAT_RATE_UNEXPECTED").expected_value == ("7" if category == "catering" else "19")


def test_multi_rate_vat_is_computed_per_rate_group() -> None:
    lines = [line(1, "100", "10.00", rate="19"), line(2, "8", "50.00", rate="7")]
    vat = Decimal("190.00") + Decimal("28.00")
    a = assess(make_input(rate=None, vat_amount=str(vat), gross=str(Decimal("1400") + vat), lines=lines))
    assert "FIN_VAT_AMOUNT_MISMATCH" not in rules(a)
    assert "FIN_VAT_RATE_UNEXPECTED" in rules(a)  # 7 % is not expected for a components supplier


def test_line_arithmetic_and_header_total() -> None:
    bad_line = [line(1, "100", "10.00", net="1010.00"), line(2, "8", "50.00")]
    a = assess(make_input(net="1410.00", vat_amount="267.90", gross="1677.90", lines=bad_line))
    f = finding(a, "FIN_LINE_ARITHMETIC_ERROR")
    assert f.line_number == 1 and f.expected_value == "1000.00" and f.observed_value == "1010.00"
    b = assess(make_input(net="1500.00", vat_amount="285.00", gross="1785.00"))
    assert finding(b, "FIN_LINE_TOTAL_MISMATCH").expected_value == "1400.00"


def test_missing_and_invalid_input_is_reported_not_replaced() -> None:
    inv = make_input(net=None, gross="abc")
    a = assess(inv)
    missing = [f for f in a.findings if f.rule == "INPUT_REQUIRED_FIELD_MISSING"]
    assert [f.field_name for f in missing] == ["net_amount"]
    assert finding(a, "INPUT_FIELD_INVALID").field_name == "gross_amount"
    assert inv.gross_amount.value == "abc"
    assert a.decision.decision is not Decision.APPROVE_SIMULATED


def test_stage5_value_states_are_respected() -> None:
    inv = make_input(source=InputSource.STAGE5_DOCUMENT, received=None)
    inv.gross_amount = field("gross_amount", "1666.00", state=ValueState.CONFLICTING)
    inv.net_amount = field("net_amount", "1400.00", state=ValueState.INFERRED)
    inv.extraction_confidence = 0.4
    inv.extraction_warnings = ["CHK (warning): something"]
    r = rules(assess(inv))
    assert {"INPUT_EXTRACTION_CONFLICT", "INPUT_EXTRACTION_UNCERTAIN", "INPUT_LOW_EXTRACTION_CONFIDENCE",
            "INPUT_EXTRACTION_WARNING"} <= r


def test_dates_and_payment_terms() -> None:
    assert "FIN_INVOICE_DATE_IN_FUTURE" in rules(assess(make_input(inv_date="2026-06-10", received="2026-06-02",
                                                                     due="2026-07-10")))
    assert "FIN_DUE_BEFORE_INVOICE_DATE" in rules(assess(make_input(due="2026-05-01")))
    assert "FIN_DUE_DATE_TERMS_MISMATCH" in rules(assess(make_input(due="2026-07-15")))
    assert "FIN_PAYMENT_TERMS_DIFFER" in rules(assess(make_input(terms="NET60", due="2026-07-31")))
    assert "FIN_INVOICE_DATE_OLD" in rules(assess(make_input(inv_date="2024-01-02", received="2026-06-02",
                                                               due="2024-02-01")))
    assert net_days("2/14NET30") == 30 and net_days("NET45") == 45 and net_days("bogus") is None


def test_currency_and_non_positive_amounts() -> None:
    assert "FIN_CURRENCY_INVALID" in rules(assess(make_input(currency="EUX")))
    credit = assess(make_input(net="-1400.00", vat_amount="-266.00", gross="-1666.00"))
    assert "FIN_NON_POSITIVE_AMOUNT" in rules(credit)


def test_values_use_decimal_not_float() -> None:
    a = assess(make_input(vat_amount="266.004", gross="1666.004"))
    # Decimal keeps the third decimal: 266.004 vs 266.00 is within tolerance, and nothing is rounded silently
    assert "FIN_VAT_AMOUNT_MISMATCH" not in rules(a)
    assert a.gross_amount == Decimal("1666.004")


def test_unknown_supplier_makes_vat_rate_check_not_evaluable() -> None:
    a = assess(make_input(supplier_id="SUP-9999"))
    assert any(c.check == "vat_rate_expected" and c.status.value == "not_evaluable" for c in a.checks)


def test_reference_unchanged_by_assessment() -> None:
    ref = make_ref()
    invoices_before = [dict(r) for r in ref.invoices]
    assess(make_input(vat_amount="1.00"), ref)
    assert [dict(r) for r in ref.invoices] == invoices_before
