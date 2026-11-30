"""Stage 1 dataset: volumes, referential integrity, ground truth, data quality, reproducibility."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal

import pytest

from transmutiq.data_generation.stage1.config import SMALL_PROFILE, GenerationConfig
from transmutiq.data_generation.stage1.generator import generate_dataset
from transmutiq.data_generation.stage1.models import (
    Activity,
    EntityType,
    ErrorCategory,
    InvoiceFormat,
    POType,
    Stage1Dataset,
)
from transmutiq.data_generation.stage1.quality import (
    STAGE1_MINIMUMS,
    build_quality_report,
    check_dates,
    check_financials,
    check_ground_truth,
    check_integrity,
    check_leakage,
    duplicate_keys,
    observe_issues,
)


# --- A. record counts ------------------------------------------------------------------
@pytest.mark.parametrize("table,minimum", sorted(STAGE1_MINIMUMS.items()))
def test_minimum_record_counts(stage1_dataset: Stage1Dataset, table: str, minimum: int) -> None:
    assert len(getattr(stage1_dataset, table)) >= minimum


def test_emails_and_tickets_combined(stage1_dataset: Stage1Dataset) -> None:
    assert len(stage1_dataset.emails) + len(stage1_dataset.support_tickets) >= 300


def test_configured_sizes_are_exact(stage1_dataset: Stage1Dataset) -> None:
    cfg = GenerationConfig()
    assert len(stage1_dataset.suppliers) == cfg.suppliers
    assert len(stage1_dataset.employees) == cfg.employees
    assert len(stage1_dataset.invoices) == cfg.invoices
    assert len(stage1_dataset.purchase_orders) == cfg.purchase_orders
    assert len(stage1_dataset.goods_receipts) == cfg.goods_receipts
    assert len(stage1_dataset.departments) == 5


def test_realistic_mix(stage1_dataset: Stage1Dataset) -> None:
    ds = stage1_dataset
    countries = Counter(s.country for s in ds.suppliers)
    assert countries["DE"] / len(ds.suppliers) >= 0.7 and len(countries) >= 4
    assert {i.currency.value for i in ds.invoices} >= {"EUR", "CHF"} or {"EUR", "GBP"}
    assert set(Counter(i.invoice_format for i in ds.invoices)) == set(InvoiceFormat)
    assert {i.language.value for i in ds.emails} == {"de", "en"}
    assert {i.vat_rate for i in ds.invoices} >= {Decimal("0.19"), Decimal("0.07"), Decimal("0.00")}
    months = Counter(i.invoice_date.month for i in ds.invoices)
    assert len(months) == 12  # the date range covers every calendar month
    # partial deliveries: some goods POs have several goods receipts
    assert max(Counter(g.po_id for g in ds.goods_receipts).values()) >= 2
    assert any(g.posting_date > g.receipt_date for g in ds.goods_receipts)  # delayed GR recording
    assert {p.po_type for p in ds.purchase_orders} == set(POType)


def test_process_variants_are_genuinely_different(stage1_dataset: Stage1Dataset) -> None:
    traces: dict[str, list[str]] = {}
    for e in stage1_dataset.process_events:
        traces.setdefault(e.case_id, []).append(e.activity.value)
    variants = Counter(tuple(t) for t in traces.values())
    assert len(variants) >= 20
    assert variants.most_common(1)[0][1] / len(traces) < 0.6
    activities = {e.activity for e in stage1_dataset.process_events}
    assert {Activity.INVOICE_RECEIVED, Activity.EXCEPTION_DETECTED, Activity.SUPPLIER_CONTACTED,
            Activity.INVOICE_CORRECTED, Activity.APPROVAL_COMPLETED, Activity.PAYMENT_COMPLETED,
            Activity.INVOICE_REJECTED} <= activities


def test_approvals_have_multiple_levels_and_escalations(stage1_dataset: Stage1Dataset) -> None:
    levels = Counter(a.approval_level for a in stage1_dataset.approvals)
    assert set(levels) == {1, 2, 3}
    assert any(a.escalation_status.value == "escalated" for a in stage1_dataset.approvals)
    assert max(Counter(a.invoice_id for a in stage1_dataset.approvals).values()) >= 2


# --- C. referential integrity -----------------------------------------------------------
def test_referential_integrity_has_no_unexpected_violations(stage1_dataset: Stage1Dataset) -> None:
    unexpected, expected = check_integrity(stage1_dataset)
    assert unexpected == []
    assert expected  # planted incorrect references / missing goods receipts are visible


def test_referenced_entities_exist(stage1_dataset: Stage1Dataset) -> None:
    ds = stage1_dataset
    suppliers = {s.supplier_id for s in ds.suppliers}
    employees = {e.employee_id for e in ds.employees}
    invoices = {i.invoice_id for i in ds.invoices}
    pos = {p.po_id: p for p in ds.purchase_orders}
    assert {i.supplier_id for i in ds.invoices} <= suppliers
    assert {p.buyer_employee_id for p in ds.purchase_orders} <= employees
    assert {a.employee_id for a in ds.approvals} <= employees and {a.invoice_id for a in ds.approvals} <= invoices
    assert {p.invoice_id for p in ds.payments} <= invoices
    assert {e.invoice_id for e in ds.process_events} == invoices  # every invoice is a case
    for g in ds.goods_receipts:
        assert pos[g.po_id].supplier_id == g.supplier_id
    assert {gl.gr_id for gl in ds.goods_receipt_line_items} == {g.gr_id for g in ds.goods_receipts}


# --- D. ground truth ----------------------------------------------------------------------
def test_every_error_category_is_represented(stage1_dataset: Stage1Dataset) -> None:
    by_cat = Counter(g.error_category for g in stage1_dataset.planted_errors if g.planted)
    assert set(by_cat) == set(ErrorCategory)
    assert all(n >= GenerationConfig().min_planted_per_category for n in by_cat.values())


def test_ground_truth_matches_oracle_exactly(stage1_dataset: Stage1Dataset) -> None:
    assert check_ground_truth(stage1_dataset) == []


def test_ground_truth_records_are_complete(stage1_dataset: Stage1Dataset) -> None:
    ids = [g.gt_id for g in stage1_dataset.planted_errors]
    assert len(ids) == len(set(ids))
    for g in stage1_dataset.planted_errors:
        assert g.description and g.expected_detection_target and g.injection_method and g.relevant_fields
        assert g.independently_detectable is True
        assert g.planted or g.injection_method.startswith("emergent:")


def test_interacting_errors_exist_and_are_symmetric(stage1_dataset: Stage1Dataset) -> None:
    labels = {g.gt_id: g for g in stage1_dataset.planted_errors}
    multi = [g for g in labels.values() if g.interacts_with]
    assert multi
    for g in multi:
        for other in g.interacts_with:
            assert g.gt_id in labels[other].interacts_with
    # at least one invoice carries two different planted categories
    per_invoice = Counter(g.entity_id for g in labels.values() if g.planted and g.entity_type is EntityType.INVOICE)
    assert max(per_invoice.values()) >= 2


def test_delayed_approvals_are_all_planted_and_show_a_bottleneck(stage1_dataset: Stage1Dataset) -> None:
    delayed = [g for g in stage1_dataset.planted_errors if g.error_category is ErrorCategory.DELAYED_APPROVAL]
    assert delayed and all(g.planted for g in delayed)  # natural waits never exceed the SLA
    approver = {a.approval_id: a.employee_id for a in stage1_dataset.approvals}
    top, n = Counter(approver[g.entity_id] for g in delayed).most_common(1)[0]
    assert n / len(delayed) >= 0.4


def test_oracle_detects_tampering(stage1_dataset: Stage1Dataset) -> None:
    labelled = {g.entity_id for g in stage1_dataset.planted_errors}
    clean = next(i for i in stage1_dataset.invoices
                 if i.invoice_id not in labelled and i.vat_rate > 0 and i.invoice_id not in
                 {r for g in stage1_dataset.planted_errors for r in g.related_entity_ids})
    bad_vat = clean.vat_amount + Decimal("1.00")
    tampered = clean.model_copy(update={"vat_amount": bad_vat, "gross_amount": clean.net_amount + bad_vat})
    invoices = [tampered if i.invoice_id == clean.invoice_id else i for i in stage1_dataset.invoices]
    problems = check_ground_truth(stage1_dataset.model_copy(update={"invoices": invoices}))
    assert any(clean.invoice_id in p and "incorrect_vat_amount" in p for p in problems)
    # removing a label is also caught
    fewer = stage1_dataset.planted_errors[1:]
    problems = check_ground_truth(stage1_dataset.model_copy(update={"planted_errors": fewer}))
    assert any("no ground-truth record" in p for p in problems)


def test_ground_truth_supports_precision_recall(stage1_dataset: Stage1Dataset) -> None:
    """A perfect detector (the oracle) scores precision = recall = 1 against the labels."""
    observed = observe_issues(stage1_dataset)
    for cat in ErrorCategory:
        truth = {g.entity_id for g in stage1_dataset.planted_errors if g.error_category is cat}
        tp = len(truth & observed[cat])
        assert tp == len(truth) == len(observed[cat])


# --- E. data quality ------------------------------------------------------------------------
def test_no_duplicate_primary_keys(stage1_dataset: Stage1Dataset) -> None:
    assert duplicate_keys(stage1_dataset) == {}


def test_no_unexpected_financial_errors(stage1_dataset: Stage1Dataset) -> None:
    unexpected, expected = check_financials(stage1_dataset)
    assert unexpected == []
    assert expected


def test_dates_are_consistent(stage1_dataset: Stage1Dataset) -> None:
    assert check_dates(stage1_dataset) == []


def test_quality_report_passes(stage1_dataset: Stage1Dataset) -> None:
    report = build_quality_report(stage1_dataset)
    assert report["status"] == "PASS", report["generator_defects"][:10]
    assert report["stage1_minimums"]["below_minimum"] == {}
    assert report["ground_truth"]["categories_represented"] == len(ErrorCategory)


def test_no_label_leakage(stage1_dataset: Stage1Dataset) -> None:
    assert check_leakage(stage1_dataset) == []


# --- reproducibility --------------------------------------------------------------------------
def test_same_seed_same_business_records(stage1_dataset: Stage1Dataset) -> None:
    again = generate_dataset(GenerationConfig())
    assert again.model_dump() == stage1_dataset.model_dump()


def test_different_seed_different_data(stage1_small: Stage1Dataset) -> None:
    other = generate_dataset(GenerationConfig(**{**SMALL_PROFILE, "seed": 43}))
    assert other.model_dump() != stage1_small.model_dump()
    assert [i.gross_amount for i in other.invoices] != [i.gross_amount for i in stage1_small.invoices]


@pytest.mark.parametrize("seed", [1, 7, 2026])
def test_quality_holds_across_seeds(seed: int) -> None:
    ds = generate_dataset(GenerationConfig(**{**SMALL_PROFILE, "seed": seed}))
    report = build_quality_report(ds, check_minimums=False)
    assert report["generator_defects"] == []
    assert {g.error_category for g in ds.planted_errors} == set(ErrorCategory)


def test_custom_sizes_are_respected() -> None:
    cfg = GenerationConfig(**{**SMALL_PROFILE, "suppliers": 40, "invoices": 200, "purchase_orders": 70,
                              "goods_receipts": 60})
    ds = generate_dataset(cfg)
    assert (len(ds.suppliers), len(ds.invoices), len(ds.purchase_orders), len(ds.goods_receipts)) == (40, 200, 70, 60)
    assert build_quality_report(ds, check_minimums=False)["generator_defects"] == []
