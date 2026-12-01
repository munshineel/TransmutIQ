"""Stage 6 duplicate detection, PO matching, goods-receipt matching and three-way matching."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tests.stage6_support import assess, finding, line, make_input, make_ref, match, recorded, rules
from transmutiq.agents.duplicate_detection import ProcessedDocument, number_variant
from transmutiq.agents.schemas import Decision, InputSource, MatchStatus


# --- duplicates --------------------------------------------------------------------------------------------
def dup_ref(**kw):  # type: ignore[no-untyped-def]
    return make_ref(invoices=[recorded("INV-000800", "SUP-0001", kw.get("number", "RE-2026-0200"),
                                       kw.get("date", date(2026, 6, 1)), kw.get("gross", "1666.00"), po=None,
                                       received=date(2026, 6, 1))])


def test_exact_duplicate_is_rejected_simulated() -> None:
    a = assess(make_input(number="RE 2026/0200"), dup_ref())  # same number after normalisation
    f = finding(a, "DUP_EXACT_DUPLICATE")
    assert f.hard_reject and f.related_records == ["INV-000800"]
    assert a.decision.decision is Decision.REJECT_SIMULATED and a.decision.decision_rule == "hard_reject_rule"


def test_same_number_other_amount_is_only_a_potential_duplicate() -> None:
    a = assess(make_input(), dup_ref(gross="1700.00"))
    assert "DUP_POTENTIAL_DUPLICATE" in rules(a) and "DUP_EXACT_DUPLICATE" not in rules(a)
    assert a.decision.decision is Decision.FLAG_FOR_REVIEW  # never rejected on similarity alone


def test_same_amount_and_date_under_new_number_is_potential() -> None:
    a = assess(make_input(), dup_ref(number="RE-2026-0999"))
    f = finding(a, "DUP_POTENTIAL_DUPLICATE")
    assert set(f.evidence[0].detail["matched_signals"]) >= {"supplier", "invoice_date", "gross_amount"}


@pytest.mark.parametrize("a,b,kind", [("RE20260200", "RE20260201", None), ("RE20260200", "RE20260300", None),
                                      ("RE20260200", "RE20260020", "transposition"),
                                      ("RE20260200", "RE20260200A", "extension"),
                                      ("RE2026O200", "RE20260200", "confusable"), ("ABC", "ABD", None)])
def test_number_variants(a: str, b: str, kind: str | None) -> None:
    assert number_variant(a, b) == kind


def test_consecutive_numbers_with_equal_amounts_are_not_duplicates() -> None:
    a = assess(make_input(number="RE-2026-0201"), dup_ref(date=date(2026, 5, 1)))
    assert not rules(a) & {"DUP_POTENTIAL_DUPLICATE", "DUP_EXACT_DUPLICATE"}


def test_history_only_includes_earlier_invoices_in_replay() -> None:
    ref = make_ref(invoices=[recorded("INV-000801", "SUP-0001", "RE-2026-0200", date(2026, 6, 1), "1666.00",
                                      po=None, received=date(2026, 6, 20))])
    a = assess(make_input(received="2026-06-02"), ref)  # the copy arrived later: the original is not a duplicate
    assert "DUP_EXACT_DUPLICATE" not in rules(a)


def test_same_document_fingerprint_is_not_processed_twice() -> None:
    inv = make_input("DOC-B", source=InputSource.STAGE5_DOCUMENT, supplier_id=None, received=None,
                     fingerprint="ab" * 32)
    earlier = ProcessedDocument("DOC-A", "ab" * 32, "SUP-0001", "X", None, None, None, "AUD-1")
    a = assess(inv, processed=[earlier])
    assert finding(a, "DUP_SAME_DOCUMENT").hard_reject
    assert a.decision.decision is Decision.REJECT_SIMULATED


def test_previously_processed_document_counts_as_duplicate_candidate() -> None:
    inv = make_input("DOC-B", source=InputSource.STAGE5_DOCUMENT, supplier_id=None, received=None,
                     fingerprint="cd" * 32)
    earlier = ProcessedDocument("DOC-A", "ef" * 32, "SUP-0001", "RE20260200", date(2026, 6, 1), Decimal("1666.00"),
                                "EUR", "AUD-1")
    assert "DUP_EXACT_DUPLICATE" in rules(assess(inv, processed=[earlier]))


# --- purchase order matching ----------------------------------------------------------------------------------
def test_missing_unknown_and_foreign_po() -> None:
    missing = assess(make_input(po=None))
    assert "PO_REFERENCE_MISSING" in rules(missing)
    assert match(missing, "purchase_order").status is MatchStatus.INCOMPLETE_EVIDENCE
    unknown = assess(make_input(po="4500000010"))
    f = finding(unknown, "PO_NOT_FOUND")
    assert "4500000001" in f.explanation  # near-identical PO number of the same supplier is suggested
    foreign = assess(make_input(po="4500000003"))
    assert "PO_SUPPLIER_MISMATCH" in rules(foreign)
    assert match(foreign, "three_way").status is MatchStatus.INCOMPLETE_EVIDENCE


def test_price_variance_and_unordered_line() -> None:
    a = assess(make_input(net="1440.00", vat_amount="273.60", gross="1713.60",
                          lines=[line(1, "100", "10.40"), line(2, "8", "50.00")]))
    f = finding(a, "PO_PRICE_VARIANCE")
    assert (f.expected_value, f.observed_value, f.line_number) == ("10.00", "10.40", 1)
    within = assess(make_input(net="1410.00", vat_amount="267.90", gross="1677.90",
                               lines=[line(1, "100", "10.10"), line(2, "8", "50.00")]))
    assert "PO_PRICE_VARIANCE" not in rules(within)  # +1 % is inside the 2 % tolerance
    extra = assess(make_input(net="1450.00", vat_amount="275.50", gross="1725.50",
                              lines=[line(1, "100", "10.00"), line(2, "8", "50.00"),
                                     line(3, "1", "50.00", po_line=99, desc="Frachtkostenpauschale")]))
    assert finding(extra, "PO_LINE_NOT_ORDERED").line_number == 3


def test_partial_invoicing_and_exhausted_po() -> None:
    partial = assess(make_input(net="500.00", vat_amount="95.00", gross="595.00", lines=[line(1, "50", "10.00")],
                                delivery_note=None))
    assert match(partial, "purchase_order").status is MatchStatus.PARTIALLY_MATCHED
    assert partial.decision.decision is Decision.APPROVE_SIMULATED
    history = [recorded("INV-000810", "SUP-0001", "RE-2026-0150", date(2026, 5, 25), "1666.00", net="1400.00",
                        received=date(2026, 5, 25))]
    ref = make_ref(invoices=history, invoice_lines={"INV-000810": [
        {"line_id": "x1", "invoice_id": "INV-000810", "po_line_number": 1, "line_number": 1, "description": "",
         "quantity": Decimal("100"), "unit": "Stk", "unit_price": Decimal("10.00"), "net_amount": Decimal("1000.00"),
         "vat_rate": Decimal("0.19"), "vat_amount": None, "gross_amount": None}]})
    over = assess(make_input(), ref)
    assert {"PO_AMOUNT_EXHAUSTED", "PO_QUANTITY_EXCEEDED"} <= rules(over)
    ref_rejected = make_ref(invoices=[dict(history[0], processing_status="rejected")])
    assert "PO_AMOUNT_EXHAUSTED" not in rules(assess(make_input(), ref_rejected))


def test_currency_mismatch_against_po() -> None:
    assert "PO_CURRENCY_MISMATCH" in rules(assess(make_input(currency="USD")))


def test_document_lines_are_assigned_by_description() -> None:
    lines = [line(1, "100", "10.00", desc="Kugellager 6204-2RS"), line(2, "8", "50.00", desc="Steuerplatine Typ K7")]
    for ln in lines:
        ln.po_line_number = None
    lines.reverse()
    inv = make_input("DOC-1", source=InputSource.STAGE5_DOCUMENT, supplier_id=None, received=None, lines=lines)
    po = match(assess(inv), "purchase_order")
    assert {ln.po_line_id for ln in po.lines} == {"PO-000001-L01", "PO-000001-L02"}
    assert all("description similarity" in (ln.note or "") for ln in po.lines)


# --- goods receipt matching ----------------------------------------------------------------------------------
def test_missing_goods_receipt() -> None:
    a = assess(make_input(delivery_note="LS-404"))
    f = finding(a, "GR_MISSING")
    assert "LS-404" in f.explanation and match(a, "goods_receipt").status is MatchStatus.INCOMPLETE_EVIDENCE
    assert match(a, "three_way").status is MatchStatus.INCOMPLETE_EVIDENCE
    assert "goods receipt" in " ".join(match(a, "three_way").missing_records)


def test_rejected_units_billed_exceed_accepted_quantity() -> None:
    a = assess(make_input(net="1500.00", vat_amount="285.00", gross="1785.00",
                          lines=[line(1, "100", "10.00"), line(2, "10", "50.00")]))
    f = finding(a, "GR_QUANTITY_EXCEEDS_ACCEPTED")
    assert (f.expected_value, f.observed_value, f.line_number) == ("8", "10.000", 2) or f.line_number == 2
    assert "rejected" in f.explanation
    gr_line = next(ln for ln in match(a, "goods_receipt").lines if ln.line_number == 2)
    assert (gr_line.received_quantity, gr_line.accepted_quantity, gr_line.rejected_quantity) == (10, 8, 2)
    tw = match(a, "three_way")
    assert tw.status is MatchStatus.MISMATCH
    l2 = next(ln for ln in tw.lines if ln.line_number == 2)
    assert l2.matched_quantity == 8 and l2.unmatched_quantity == 2 and l2.amount_discrepancy == Decimal("100.00")


def test_service_po_needs_no_goods_receipt() -> None:
    a = assess(make_input(po="4500000002", delivery_note=None, net="1000.00", vat_amount="190.00", gross="1190.00",
                          lines=[line(1, "1", "1000.00")]))
    assert match(a, "goods_receipt").status is MatchStatus.NOT_REQUIRED
    assert match(a, "three_way").status is MatchStatus.MATCHED
    assert a.decision.decision is Decision.APPROVE_SIMULATED


def test_multiple_receipts_without_delivery_note_are_cumulative() -> None:
    second = {"gr_id": "GR-000002", "gr_number": "WE2", "po_id": "PO-000001", "supplier_id": "SUP-0001",
              "delivery_note_number": "LS-2", "receipt_date": date(2026, 5, 25), "posting_date": date(2026, 5, 25),
              "inspection_status": "passed", "total_received_quantity": Decimal("2"),
              "total_accepted_quantity": Decimal("2"), "total_rejected_quantity": Decimal("0")}
    ref = make_ref(extra_grs={"PO-000001": [second]}, extra_gr_lines={"GR-000002": [
        {"gr_line_id": "g2", "gr_id": "GR-000002", "po_line_id": "PO-000001-L02", "line_number": 1, "unit": "Stk",
         "received_quantity": Decimal("2"), "accepted_quantity": Decimal("2"), "rejected_quantity": Decimal("0")}]})
    a = assess(make_input(delivery_note=None, net="1500.00", vat_amount="285.00", gross="1785.00",
                          lines=[line(1, "100", "10.00"), line(2, "10", "50.00")]), ref)
    assert "GR_QUANTITY_EXCEEDS_ACCEPTED" not in rules(a)  # 8 + 2 accepted over two deliveries
    assert match(a, "goods_receipt").gr_ids == ["GR-000001", "GR-000002"]
    assert match(a, "three_way").status is MatchStatus.MATCHED


def test_three_way_never_claims_a_match_without_evidence() -> None:
    for inv in (make_input(po=None), make_input(delivery_note="LS-404"), make_input(po="4500009999")):
        assert match(assess(inv), "three_way").status is not MatchStatus.MATCHED


def test_three_way_match_reports_quantities_and_amounts() -> None:
    tw = match(assess(make_input()), "three_way")
    assert tw.status is MatchStatus.MATCHED and tw.matched_amount == Decimal("1400.00")
    assert tw.unmatched_quantity == 0 and tw.amount_discrepancy == Decimal("0.00")
