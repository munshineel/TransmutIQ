"""Data quality report and ground-truth oracle for the Stage 1 dataset.

This module verifies the *generator*, not a detection engine:

* :func:`observe_issues` re-derives every error category **from the operational
  tables only**, using simple, documented reference rules.
* :func:`check_ground_truth` compares those observations with the ground-truth
  records: every label must be observable and every observation must be labelled.
  Anything else is an accidental generator defect.
* :func:`build_quality_report` adds record counts, missing values, duplicate keys,
  referential integrity, date and financial checks, separating *expected*
  (planted, explained by ground truth) findings from *unexpected* defects.

These rules are reference oracles with knowledge of how errors were planted. They
are intentionally not the Stage 6 exception agent.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any

from transmutiq.data_generation.models import iban_is_valid
from transmutiq.data_generation.stage1.models import (
    GROUND_TRUTH_ENTITIES,
    OPERATIONAL_ENTITIES,
    PRIMARY_KEYS,
    Activity,
    EntityType,
    ErrorCategory,
    InvoicePaymentStatus,
    POType,
    Stage1Dataset,
    SupplierCategory,
    money,
)

STAGE1_MINIMUMS: dict[str, int] = {
    "suppliers": 100,
    "supplier_master_records": 100,
    "employees": 25,
    "departments": 5,
    "invoices": 500,
    "purchase_orders": 200,
    "goods_receipts": 200,
    "process_events": 2000,
    "emails": 200,
    "support_tickets": 100,
    "approvals": 200,
    "payments": 200,
}
LEAK_WORDS = re.compile(r"ground[ _-]?truth|planted|injected|\bGT-\d{5}\b|error_category|synthetic error", re.I)
LABEL_COLUMNS = {"error_category", "error_type", "is_error", "label", "ground_truth", "planted", "gt_id",
                 "injection_method", "anomaly", "is_anomaly", "expected_detection_target"}


def expected_vat_rate(country: str, category: SupplierCategory) -> Decimal:
    if country == "DE":
        return Decimal("0.07") if category is SupplierCategory.CATERING else Decimal("0.19")
    return Decimal("0.00")


def normalise_invoice_number(number: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", number.upper())


# ---------------------------------------------------------------------------
# Oracle: observe every category from operational data only
# ---------------------------------------------------------------------------
def observe_issues(ds: Stage1Dataset, sla_days: int = 5, price_tolerance: Decimal = Decimal("0.02")
                   ) -> dict[ErrorCategory, set[str]]:
    obs: dict[ErrorCategory, set[str]] = {c: set() for c in ErrorCategory}
    snapshot = ds.company[0].snapshot_date
    snap_end = datetime.combine(snapshot, time(23, 59, 59))
    sup = {s.supplier_id: s for s in ds.suppliers}
    master = {m.supplier_id: m for m in ds.supplier_master_records}
    po_by_no = {p.po_number: p for p in ds.purchase_orders}
    po_lines = {ln.po_line_id: ln for ln in ds.purchase_order_line_items}
    lines_of: dict[str, list[Any]] = defaultdict(list)
    for ln in ds.invoice_line_items:
        lines_of[ln.invoice_id].append(ln)
    gr_by_dn = {(g.po_id, g.delivery_note_number): g for g in ds.goods_receipts}
    gr_line = {(gl.gr_id, gl.po_line_id): gl for gl in ds.goods_receipt_line_items}

    seen_numbers: dict[tuple[str, str], str] = {}
    seen_amounts: dict[tuple[str, Decimal, Any], str] = {}
    for inv in sorted(ds.invoices, key=lambda i: (i.received_date, i.invoice_id)):
        s, m = sup[inv.supplier_id], master[inv.supplier_id]
        # duplicates
        k1 = (inv.supplier_id, normalise_invoice_number(inv.invoice_number))
        k2 = (inv.supplier_id, inv.gross_amount, inv.invoice_date)
        if k1 in seen_numbers or k2 in seen_amounts:
            obs[ErrorCategory.DUPLICATE_INVOICE].add(inv.invoice_id)
        seen_numbers.setdefault(k1, inv.invoice_id)
        seen_amounts.setdefault(k2, inv.invoice_id)
        # VAT
        exp_rate = expected_vat_rate(s.country, s.category)
        if inv.vat_rate != exp_rate or any(ln.vat_rate != exp_rate for ln in lines_of[inv.invoice_id]):
            obs[ErrorCategory.INCORRECT_VAT_RATE].add(inv.invoice_id)
        if inv.vat_amount != money(inv.net_amount * inv.vat_rate):
            obs[ErrorCategory.INCORRECT_VAT_AMOUNT].add(inv.invoice_id)
        # line totals
        for ln in lines_of[inv.invoice_id]:
            if ln.net_amount != money(ln.quantity * ln.unit_price):
                obs[ErrorCategory.INCORRECT_LINE_ITEM_TOTALS].add(ln.line_id)
        if inv.net_amount != sum((ln.net_amount for ln in lines_of[inv.invoice_id]), Decimal(0)):
            obs[ErrorCategory.INCORRECT_LINE_ITEM_TOTALS].add(inv.invoice_id)
        # PO reference / matching
        if inv.po_reference is None:
            obs[ErrorCategory.MISSING_PURCHASE_ORDER].add(inv.invoice_id)
        else:
            po = po_by_no.get(inv.po_reference)
            if po is None or po.supplier_id != inv.supplier_id:
                obs[ErrorCategory.INCORRECT_INVOICE_REFERENCE].add(inv.invoice_id)
            else:
                for ln in lines_of[inv.invoice_id]:
                    pol = po_lines.get(f"{po.po_id}-L{ln.po_line_number:02d}") if ln.po_line_number else None
                    if pol is None:
                        obs[ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH].add(inv.invoice_id)
                    elif abs(ln.unit_price - pol.unit_price) > pol.unit_price * price_tolerance:
                        obs[ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH].add(inv.invoice_id)
                if po.po_type is POType.GOODS:
                    gr = gr_by_dn.get((po.po_id, inv.delivery_note_reference or ""))
                    if gr is None:
                        obs[ErrorCategory.MISSING_GOODS_RECEIPT].add(inv.invoice_id)
                    else:
                        for ln in lines_of[inv.invoice_id]:
                            if ln.po_line_number is None:
                                continue
                            gl = gr_line.get((gr.gr_id, f"{po.po_id}-L{ln.po_line_number:02d}"))
                            if gl is None or ln.quantity > gl.accepted_quantity:
                                obs[ErrorCategory.GOODS_RECEIPT_DISCREPANCY].add(gr.gr_id)
        # bank and supplier data
        if not iban_is_valid(inv.supplier_iban_on_invoice):
            obs[ErrorCategory.INVALID_IBAN].add(inv.invoice_id)
        master_iban_ok = m.iban is not None and iban_is_valid(m.iban)
        if (inv.supplier_vat_id_on_invoice and m.vat_id and inv.supplier_vat_id_on_invoice != m.vat_id) or (
            inv.supplier_name_on_invoice != m.legal_name
        ) or (master_iban_ok and iban_is_valid(inv.supplier_iban_on_invoice) and inv.supplier_iban_on_invoice != m.iban):
            obs[ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION].add(inv.invoice_id)
        # overdue
        late = inv.payment_date is not None and inv.payment_date > inv.due_date
        open_overdue = (inv.payment_status not in (InvoicePaymentStatus.PAID, InvoicePaymentStatus.NOT_PAYABLE)
                        and inv.due_date < snapshot)
        if late or open_overdue:
            obs[ErrorCategory.OVERDUE_INVOICE].add(inv.invoice_id)

    for m in ds.supplier_master_records:
        s = sup[m.supplier_id]
        if m.iban is not None and not iban_is_valid(m.iban):
            obs[ErrorCategory.INVALID_IBAN].add(m.master_record_id)
        if m.vat_id is None or m.iban is None or m.payment_terms_code is None or (s.country != "DE" and m.bic is None):
            obs[ErrorCategory.MISSING_SUPPLIER_MASTER_DATA].add(m.master_record_id)
        if m.iban is not None and iban_is_valid(m.iban) and m.iban != s.iban:
            obs[ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION].add(m.master_record_id)

    sla = timedelta(days=sla_days)
    for a in ds.approvals:
        if (a.decided_at or snap_end) - a.assigned_at > sla:
            obs[ErrorCategory.DELAYED_APPROVAL].add(a.approval_id)

    refs: set[str] = set()
    for p in sorted(ds.payments, key=lambda p: p.payment_id):
        if p.payment_reference in refs:
            obs[ErrorCategory.DUPLICATE_PAYMENT_REFERENCE].add(p.payment_id)
        refs.add(p.payment_reference)

    validated = Counter(e.case_id for e in ds.process_events if e.activity is Activity.INVOICE_VALIDATED)
    obs[ErrorCategory.REWORK_LOOP] = {case for case, n in validated.items() if n > 1}
    return obs


def check_ground_truth(ds: Stage1Dataset, sla_days: int = 5,
                       price_tolerance: Decimal = Decimal("0.02")) -> list[str]:
    """Labels must equal observations, and reference existing entities."""
    problems: list[str] = []
    observed = observe_issues(ds, sla_days, price_tolerance)
    labelled: dict[ErrorCategory, set[str]] = {c: set() for c in ErrorCategory}
    for lab in ds.planted_errors:
        if lab.entity_id in labelled[lab.error_category]:
            problems.append(f"{lab.gt_id}: second label for {lab.error_category.value} on {lab.entity_id}")
        labelled[lab.error_category].add(lab.entity_id)
    for cat in ErrorCategory:
        for missing in sorted(labelled[cat] - observed[cat]):
            problems.append(f"label {cat.value} on {missing} is not observable in operational data")
        for unlabelled in sorted(observed[cat] - labelled[cat]):
            problems.append(f"{unlabelled} shows {cat.value} but has no ground-truth record")
    problems.extend(_ground_truth_references(ds))
    return problems


def _ground_truth_references(ds: Stage1Dataset) -> list[str]:
    ids = {
        EntityType.INVOICE: {i.invoice_id for i in ds.invoices},
        EntityType.INVOICE_LINE_ITEM: {ln.line_id for ln in ds.invoice_line_items},
        EntityType.GOODS_RECEIPT: {g.gr_id for g in ds.goods_receipts},
        EntityType.SUPPLIER_MASTER_RECORD: {m.master_record_id for m in ds.supplier_master_records},
        EntityType.APPROVAL: {a.approval_id for a in ds.approvals},
        EntityType.PAYMENT: {p.payment_id for p in ds.payments},
        EntityType.PROCESS_CASE: {e.case_id for e in ds.process_events},
    }
    any_id = set().union(*ids.values()) | {p.po_id for p in ds.purchase_orders} | {s.supplier_id for s in ds.suppliers}
    gt_ids = {lab.gt_id for lab in ds.planted_errors}
    problems = []
    for lab in ds.planted_errors:
        if lab.entity_id not in ids[lab.entity_type]:
            problems.append(f"{lab.gt_id}: entity {lab.entity_id} ({lab.entity_type.value}) does not exist")
        for rel in lab.related_entity_ids:
            if rel not in any_id:
                problems.append(f"{lab.gt_id}: related entity {rel} does not exist")
        for other in lab.interacts_with:
            if other not in gt_ids:
                problems.append(f"{lab.gt_id}: interacts_with unknown {other}")
    for link in ds.communication_links:
        if link.true_invoice_id and link.true_invoice_id not in ids[EntityType.INVOICE]:
            problems.append(f"{link.link_id}: unknown invoice {link.true_invoice_id}")
    return problems


# ---------------------------------------------------------------------------
# Leakage
# ---------------------------------------------------------------------------
def check_leakage(ds: Stage1Dataset) -> list[str]:
    """Operational tables must not contain label columns, GT ids or label vocabulary."""
    problems = []
    for name, model in OPERATIONAL_ENTITIES.items():
        bad = set(model.model_fields) & LABEL_COLUMNS
        if bad:
            problems.append(f"{name}: label-like columns {sorted(bad)}")
        for rec in getattr(ds, name):
            for field, value in rec.model_dump(mode="json").items():
                if isinstance(value, str) and LEAK_WORDS.search(value):
                    problems.append(f"{name}.{field} of {getattr(rec, PRIMARY_KEYS[name])} contains label vocabulary")
    return problems


# ---------------------------------------------------------------------------
# Integrity, dates, financials
# ---------------------------------------------------------------------------
def _expected_ids(ds: Stage1Dataset) -> dict[ErrorCategory, set[str]]:
    out: dict[ErrorCategory, set[str]] = defaultdict(set)
    for lab in ds.planted_errors:
        out[lab.error_category].add(lab.entity_id)
    return out


def check_integrity(ds: Stage1Dataset) -> tuple[list[str], list[str]]:
    """Return (unexpected violations, expected violations explained by ground truth)."""
    unexpected: list[str] = []
    expected: list[str] = []
    gt = _expected_ids(ds)
    emp = {e.employee_id for e in ds.employees}
    deps = {d.department_id for d in ds.departments}
    sup = {s.supplier_id for s in ds.suppliers}
    pos = {p.po_id: p for p in ds.purchase_orders}
    po_by_no = {p.po_number: p for p in ds.purchase_orders}
    po_line_ids = {ln.po_line_id: ln for ln in ds.purchase_order_line_items}
    grs = {g.gr_id: g for g in ds.goods_receipts}
    invs = {i.invoice_id: i for i in ds.invoices}

    def need(cond: bool, msg: str) -> None:
        if not cond:
            unexpected.append(msg)

    for d in ds.departments:
        need(d.head_employee_id in emp, f"department {d.department_id}: unknown head {d.head_employee_id}")
    for e in ds.employees:
        need(e.department_id in deps, f"employee {e.employee_id}: unknown department")
        need(e.manager_id is None or e.manager_id in emp, f"employee {e.employee_id}: unknown manager")
    masters = Counter(m.supplier_id for m in ds.supplier_master_records)
    need(set(masters) == sup and all(n == 1 for n in masters.values()), "vendor master is not 1:1 with suppliers")
    for m in ds.supplier_master_records:
        need(m.last_changed_by in emp, f"{m.master_record_id}: unknown last_changed_by")
    for p in ds.purchase_orders:
        need(p.supplier_id in sup, f"{p.po_id}: unknown supplier")
        need(p.buyer_employee_id in emp and p.requester_employee_id in emp, f"{p.po_id}: unknown employee")
        need(p.department_id in deps, f"{p.po_id}: unknown department")
    lines_by_po: dict[str, list[Any]] = defaultdict(list)
    for ln in ds.purchase_order_line_items:
        need(ln.po_id in pos, f"{ln.po_line_id}: unknown PO")
        lines_by_po[ln.po_id].append(ln)
    for p in ds.purchase_orders:
        need(bool(lines_by_po[p.po_id]), f"{p.po_id}: no line items")
    for g in ds.goods_receipts:
        po = pos.get(g.po_id)
        need(po is not None, f"{g.gr_id}: unknown PO")
        if po:
            need(po.supplier_id == g.supplier_id, f"{g.gr_id}: supplier differs from PO")
            need(po.po_type is POType.GOODS, f"{g.gr_id}: goods receipt for a services PO")
            need(g.receipt_date >= po.order_date, f"{g.gr_id}: received before the PO was placed")
        need(g.receiving_employee_id in emp, f"{g.gr_id}: unknown receiving employee")
    for gl in ds.goods_receipt_line_items:
        g = grs.get(gl.gr_id)
        pol = po_line_ids.get(gl.po_line_id)
        need(g is not None and pol is not None, f"{gl.gr_line_id}: unknown GR or PO line")
        if g and pol:
            need(pol.po_id == g.po_id, f"{gl.gr_line_id}: PO line belongs to another PO")
    for inv in ds.invoices:
        need(inv.supplier_id in sup, f"{inv.invoice_id}: unknown supplier")
        if inv.po_reference is not None:
            po = po_by_no.get(inv.po_reference)
            ok = po is not None and po.supplier_id == inv.supplier_id
            msg = f"{inv.invoice_id}: po_reference {inv.po_reference} does not resolve to a PO of the supplier"
            if not ok:
                (expected if inv.invoice_id in gt[ErrorCategory.INCORRECT_INVOICE_REFERENCE] else unexpected).append(msg)
            elif po is not None and po.po_type is POType.GOODS:
                has_gr = any(g.po_id == po.po_id and g.delivery_note_number == inv.delivery_note_reference
                             for g in ds.goods_receipts)
                if not has_gr:
                    msg = f"{inv.invoice_id}: delivery note {inv.delivery_note_reference} has no goods receipt"
                    (expected if inv.invoice_id in gt[ErrorCategory.MISSING_GOODS_RECEIPT] else unexpected).append(msg)
    for ln in ds.invoice_line_items:
        need(ln.invoice_id in invs, f"{ln.line_id}: unknown invoice")
    for a in ds.approvals:
        need(a.invoice_id in invs, f"{a.approval_id}: unknown invoice")
        need(a.employee_id in emp, f"{a.approval_id}: unknown employee")
        need(a.escalated_to_employee_id is None or a.escalated_to_employee_id in emp, f"{a.approval_id}: bad escalation")
    for p in ds.payments:
        inv = invs.get(p.invoice_id)
        need(inv is not None, f"{p.payment_id}: unknown invoice")
        if inv:
            need(inv.supplier_id == p.supplier_id, f"{p.payment_id}: supplier differs from invoice")
            need(inv.currency == p.currency, f"{p.payment_id}: currency differs from invoice")
    for m in ds.emails:
        need(m.related_invoice_id is None or m.related_invoice_id in invs, f"{m.email_id}: unknown invoice")
        need(m.related_supplier_id is None or m.related_supplier_id in sup, f"{m.email_id}: unknown supplier")
        need(m.department_id is None or m.department_id in deps, f"{m.email_id}: unknown department")
    for t in ds.support_tickets:
        need(t.related_invoice_id is None or t.related_invoice_id in invs, f"{t.ticket_id}: unknown invoice")
        need(t.related_supplier_id is None or t.related_supplier_id in sup, f"{t.ticket_id}: unknown supplier")
        need(t.assigned_employee_id in emp, f"{t.ticket_id}: unknown assignee")
        need(t.department_id in deps, f"{t.ticket_id}: unknown department")
    for e in ds.process_events:
        inv = invs.get(e.invoice_id)
        need(inv is not None, f"{e.event_id}: unknown invoice")
        need(e.case_id == f"CASE-{e.invoice_id[4:]}", f"{e.event_id}: case id does not match invoice")
        need(e.employee_id is None or e.employee_id in emp, f"{e.event_id}: unknown employee")
        need(e.department_id is None or e.department_id in deps, f"{e.event_id}: unknown department")
        if inv:
            need(e.supplier_id == inv.supplier_id, f"{e.event_id}: supplier differs from invoice")
    return unexpected, expected


def check_dates(ds: Stage1Dataset) -> list[str]:
    problems = []
    c = ds.company[0]
    start = datetime.combine(c.data_period_start, time(0))
    snap_end = datetime.combine(c.snapshot_date, time(23, 59, 59))
    last: dict[str, datetime] = {}
    for e in ds.process_events:
        if not start <= e.timestamp <= snap_end:
            problems.append(f"{e.event_id}: timestamp outside the data period")
    for e in sorted(ds.process_events, key=lambda e: e.event_id):
        if e.case_id in last and e.timestamp < last[e.case_id]:
            problems.append(f"{e.event_id}: events of {e.case_id} out of chronological order")
        last[e.case_id] = e.timestamp
    for inv in ds.invoices:
        if inv.received_date > c.snapshot_date:
            problems.append(f"{inv.invoice_id}: received after the snapshot date")
    for p in ds.payments:
        if p.status.value == "executed" and p.payment_date > c.snapshot_date:
            problems.append(f"{p.payment_id}: executed after the snapshot date")
    for m in ds.emails:
        if not start - timedelta(days=1) <= m.timestamp <= snap_end:
            problems.append(f"{m.email_id}: timestamp outside the data period")
    for t in ds.support_tickets:
        if t.created_at > snap_end:
            problems.append(f"{t.ticket_id}: created after the snapshot")
    return problems


def check_financials(ds: Stage1Dataset) -> tuple[list[str], list[str]]:
    """Return (unexpected calculation errors, expected planted calculation anomalies)."""
    unexpected: list[str] = []
    expected: list[str] = []
    gt = _expected_ids(ds)
    for ln in ds.invoice_line_items:
        if ln.vat_amount != money(ln.net_amount * ln.vat_rate):
            unexpected.append(f"{ln.line_id}: line VAT != net x rate")
        if ln.net_amount != money(ln.quantity * ln.unit_price):
            (expected if ln.line_id in gt[ErrorCategory.INCORRECT_LINE_ITEM_TOTALS] else unexpected).append(
                f"{ln.line_id}: line net != quantity x unit price")
    sums: dict[str, Decimal] = defaultdict(Decimal)
    for ln in ds.invoice_line_items:
        sums[ln.invoice_id] += ln.net_amount
    for inv in ds.invoices:
        if inv.net_amount != sums[inv.invoice_id]:
            (expected if inv.invoice_id in gt[ErrorCategory.INCORRECT_LINE_ITEM_TOTALS] else unexpected).append(
                f"{inv.invoice_id}: header net != sum of lines")
        if inv.vat_amount != money(inv.net_amount * inv.vat_rate):
            (expected if inv.invoice_id in gt[ErrorCategory.INCORRECT_VAT_AMOUNT] else unexpected).append(
                f"{inv.invoice_id}: header VAT != net x rate")
    po_sums: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for ln in ds.purchase_order_line_items:
        po_sums[ln.po_id][0] += ln.net_amount
        po_sums[ln.po_id][1] += ln.vat_amount
    for p in ds.purchase_orders:
        if [p.net_amount, p.vat_amount] != po_sums[p.po_id]:
            unexpected.append(f"{p.po_id}: PO header does not equal the sum of its lines")
    for p in ds.payments:
        if p.amount <= 0:
            unexpected.append(f"{p.payment_id}: non-positive payment amount")
    return unexpected, expected


def duplicate_keys(ds: Stage1Dataset) -> dict[str, list[str]]:
    out = {}
    for name, pk in PRIMARY_KEYS.items():
        dup = sorted(k for k, n in Counter(getattr(r, pk) for r in getattr(ds, name)).items() if n > 1)
        if dup:
            out[name] = dup
    return out


def missing_values(ds: Stage1Dataset) -> dict[str, dict[str, int]]:
    """Null counts per optional column (mandatory columns are enforced by Pydantic)."""
    out: dict[str, dict[str, int]] = {}
    for name in list(OPERATIONAL_ENTITIES) + list(GROUND_TRUTH_ENTITIES):
        counts: Counter[str] = Counter()
        for rec in getattr(ds, name):
            for field, value in rec:
                if value is None or value == []:
                    counts[field] += 1
        if counts:
            out[name] = dict(sorted(counts.items()))
    return out


def build_quality_report(ds: Stage1Dataset, sla_days: int = 5, price_tolerance: Decimal = Decimal("0.02"),
                         check_minimums: bool = True) -> dict[str, Any]:
    counts = ds.operational_counts()
    integ_unexpected, integ_expected = check_integrity(ds)
    fin_unexpected, fin_expected = check_financials(ds)
    date_problems = check_dates(ds)
    gt_problems = check_ground_truth(ds, sla_days, price_tolerance)
    leak = check_leakage(ds)
    dups = duplicate_keys(ds)
    below = {k: {"minimum": v, "actual": counts[k]} for k, v in STAGE1_MINIMUMS.items() if counts[k] < v}
    by_cat = Counter(lab.error_category.value for lab in ds.planted_errors)
    planted = Counter(lab.error_category.value for lab in ds.planted_errors if lab.planted)
    defects = (integ_unexpected + fin_unexpected + date_problems + gt_problems + leak
               + [f"duplicate primary keys in {k}" for k in dups])
    return {
        "dataset": "NordWerk GmbH Stage 1 (synthetic)",
        "status": "PASS" if not defects and (not check_minimums or not below) else "FAIL",
        "record_counts": counts,
        "ground_truth_counts": ds.ground_truth_counts(),
        "stage1_minimums": {"checked": check_minimums, "below_minimum": below},
        "duplicate_identifiers": dups,
        "missing_values": missing_values(ds),
        "referential_integrity": {"unexpected_violations": integ_unexpected,
                                  "expected_violations_explained_by_ground_truth": len(integ_expected)},
        "invalid_dates": date_problems,
        "financial_calculations": {"unexpected_errors": fin_unexpected,
                                   "expected_planted_anomalies": len(fin_expected)},
        "ground_truth": {
            "records_by_category": dict(sorted(by_cat.items())),
            "planted_by_category": dict(sorted(planted.items())),
            "emergent_by_category": {k: by_cat[k] - planted.get(k, 0) for k in sorted(by_cat) if by_cat[k] - planted.get(k, 0)},
            "categories_represented": len(by_cat),
            "categories_total": len(ErrorCategory),
            "oracle_disagreements": gt_problems,
            "baseline_detected": sum(1 for lab in ds.planted_errors if lab.baseline_detected),
        },
        "leakage_findings": leak,
        "generator_defects": defects,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Stage 1 data quality report — NordWerk GmbH (synthetic)",
        "",
        "> Generated by `transmutiq.data_generation.stage1.quality`. All data is fictional.",
        "",
        f"**Status:** {report['status']}  ",
        f"**Generator defects:** {len(report['generator_defects'])}",
        "",
        "## Record counts",
        "",
        "| Table | Records | Stage 1 minimum |",
        "|---|---:|---:|",
    ]
    for name, n in report["record_counts"].items():
        lines.append(f"| {name} | {n:,} | {STAGE1_MINIMUMS.get(name, '–')} |")
    for name, n in report["ground_truth_counts"].items():
        lines.append(f"| ground_truth/{name} | {n:,} | – |")
    gt = report["ground_truth"]
    lines += ["", "## Ground truth by category", "", "| Category | Records | Planted | Emergent |", "|---|---:|---:|---:|"]
    for cat, n in gt["records_by_category"].items():
        lines.append(f"| {cat} | {n} | {gt['planted_by_category'].get(cat, 0)} | {gt['emergent_by_category'].get(cat, 0)} |")
    lines += [
        "",
        f"Categories represented: {gt['categories_represented']} of {gt['categories_total']}. "
        f"Oracle disagreements: {len(gt['oracle_disagreements'])}. "
        f"Issues noticed by the simulated as-is AP team: {gt['baseline_detected']}.",
        "",
        "## Checks",
        "",
        "| Check | Unexpected (defects) | Expected (planted) |",
        "|---|---:|---:|",
        f"| Duplicate primary keys | {sum(len(v) for v in report['duplicate_identifiers'].values())} | – |",
        f"| Referential integrity | {len(report['referential_integrity']['unexpected_violations'])} | "
        f"{report['referential_integrity']['expected_violations_explained_by_ground_truth']} |",
        f"| Invalid dates | {len(report['invalid_dates'])} | – |",
        f"| Financial calculations | {len(report['financial_calculations']['unexpected_errors'])} | "
        f"{report['financial_calculations']['expected_planted_anomalies']} |",
        f"| Ground-truth leakage | {len(report['leakage_findings'])} | – |",
        "",
        "## Missing values (optional columns)",
        "",
        "| Table | Column | Null count |",
        "|---|---|---:|",
    ]
    for table, cols in report["missing_values"].items():
        for col, n in cols.items():
            lines.append(f"| {table} | {col} | {n} |")
    if report["generator_defects"]:
        lines += ["", "## Generator defects", ""] + [f"- {d}" for d in report["generator_defects"][:200]]
    return "\n".join(lines) + "\n"
