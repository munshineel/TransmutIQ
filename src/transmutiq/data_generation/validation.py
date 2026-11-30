"""Dataset-level validation for generated synthetic data.

* :func:`check_integrity` – referential integrity and uniqueness across tables.
* :func:`check_ground_truth` – every label is actually true in the operational
  data, and no *unlabelled* invoice exhibits a planted error pattern.

These checks verify the *generator*. They are reference oracles with full knowledge
of the planting rules and are not the Stage 6 detection engine.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from transmutiq.data_generation.models import (
    GERMAN_VAT_RATES,
    ErrorType,
    Invoice,
    SyntheticDataset,
)

DELAYED_APPROVAL_THRESHOLD = timedelta(days=5)
AMOUNT_TOLERANCE = Decimal("0.01")


def _duplicates(values: list[str]) -> list[str]:
    return [v for v, n in Counter(values).items() if n > 1]


def check_integrity(ds: SyntheticDataset) -> list[str]:
    problems: list[str] = []
    for name, ids in {
        "supplier_id": [s.supplier_id for s in ds.suppliers],
        "po_number": [p.po_number for p in ds.purchase_orders],
        "gr_number": [g.gr_number for g in ds.goods_receipts],
        "invoice_id": [i.invoice_id for i in ds.invoices],
        "event_id": [e.event_id for e in ds.process_events],
        "label_id": [g.label_id for g in ds.ground_truth],
        "vat_id": [s.vat_id for s in ds.suppliers],
        "iban": [s.iban for s in ds.suppliers],
    }.items():
        for dup in _duplicates(ids):
            problems.append(f"duplicate {name}: {dup}")

    suppliers = {s.supplier_id: s for s in ds.suppliers}
    po_numbers = {p.po_number for p in ds.purchase_orders}
    invoice_ids = {i.invoice_id for i in ds.invoices}

    for po in ds.purchase_orders:
        if po.supplier_id not in suppliers:
            problems.append(f"{po.po_number}: unknown supplier {po.supplier_id}")
    for gr in ds.goods_receipts:
        if gr.po_number not in po_numbers:
            problems.append(f"{gr.gr_number}: unknown PO {gr.po_number}")
    for inv in ds.invoices:
        supplier = suppliers.get(inv.supplier_id)
        if supplier is None:
            problems.append(f"{inv.invoice_id}: unknown supplier {inv.supplier_id}")
        elif inv.iban != supplier.iban:
            problems.append(f"{inv.invoice_id}: IBAN differs from supplier master (not planted in Stage 0)")
    for ev in ds.process_events:
        if ev.case_id not in invoice_ids:
            problems.append(f"{ev.event_id}: unknown case {ev.case_id}")
    for case_id in invoice_ids:
        times = [e.timestamp for e in ds.process_events if e.case_id == case_id]
        if not times:
            problems.append(f"{case_id}: no process events")
        elif times != sorted(times):
            problems.append(f"{case_id}: events not in chronological order")
    for label in ds.ground_truth:
        if label.invoice_id not in invoice_ids:
            problems.append(f"{label.label_id}: unknown invoice {label.invoice_id}")
    return problems


# --- planted-error predicates (oracles) -------------------------------------
def has_incorrect_vat(inv: Invoice) -> bool:
    expected = (inv.net_amount * inv.vat_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return inv.vat_rate not in GERMAN_VAT_RATES or expected != inv.vat_amount


def has_missing_po(inv: Invoice, po_numbers: set[str]) -> bool:
    return inv.po_number is None or inv.po_number not in po_numbers


def has_amount_mismatch(inv: Invoice, ds: SyntheticDataset) -> bool:
    po = next((p for p in ds.purchase_orders if p.po_number == inv.po_number), None)
    if po is None:
        return False
    received = sum(
        (g.quantity_received for g in ds.goods_receipts if g.po_number == po.po_number), Decimal(0)
    )
    price_variance = abs(inv.unit_price - po.unit_price) > AMOUNT_TOLERANCE
    quantity_variance = inv.quantity > received
    return price_variance or quantity_variance or abs(inv.net_amount - po.net_amount) > AMOUNT_TOLERANCE


def approval_wait(case_id: str, ds: SyntheticDataset) -> timedelta | None:
    events = {e.activity: e.timestamp for e in ds.process_events if e.case_id == case_id}
    if "Request Approval" in events and "Approve Invoice" in events:
        return events["Approve Invoice"] - events["Request Approval"]
    return None


def _normalize_number(number: str) -> str:
    return "".join(ch for ch in number.upper() if ch.isalnum())


def duplicate_of(inv: Invoice, earlier: list[Invoice]) -> Invoice | None:
    for other in earlier:
        if (
            other.supplier_id == inv.supplier_id
            and other.gross_amount == inv.gross_amount
            and _normalize_number(other.invoice_number) == _normalize_number(inv.invoice_number)
        ):
            return other
    return None


def check_ground_truth(ds: SyntheticDataset) -> list[str]:
    problems: list[str] = []
    po_numbers = {p.po_number for p in ds.purchase_orders}
    by_id = {i.invoice_id: i for i in ds.invoices}
    labelled: dict[ErrorType, set[str]] = {e: set() for e in ErrorType}
    for label in ds.ground_truth:
        labelled[label.error_type].add(label.invoice_id)

    observed: dict[ErrorType, set[str]] = {e: set() for e in ErrorType}
    for idx, inv in enumerate(ds.invoices):
        if has_incorrect_vat(inv):
            observed[ErrorType.INCORRECT_VAT].add(inv.invoice_id)
        if has_missing_po(inv, po_numbers):
            observed[ErrorType.MISSING_PO].add(inv.invoice_id)
        if has_amount_mismatch(inv, ds):
            observed[ErrorType.AMOUNT_MISMATCH].add(inv.invoice_id)
        wait = approval_wait(inv.invoice_id, ds)
        if wait is not None and wait > DELAYED_APPROVAL_THRESHOLD:
            observed[ErrorType.DELAYED_APPROVAL].add(inv.invoice_id)
        if duplicate_of(inv, ds.invoices[:idx]) is not None:
            observed[ErrorType.DUPLICATE_INVOICE].add(inv.invoice_id)

    # Duplicates inherit their original's errors; only count errors on originals.
    duplicate_ids = labelled[ErrorType.DUPLICATE_INVOICE]
    for error in ErrorType:
        obs = observed[error] if error is ErrorType.DUPLICATE_INVOICE else observed[error] - duplicate_ids
        for missing in sorted(labelled[error] - obs):
            problems.append(f"label {error.value} on {missing} is not observable in the data")
        for unlabelled in sorted(obs - labelled[error]):
            problems.append(f"{unlabelled} shows {error.value} but has no ground-truth label")

    for label in ds.ground_truth:
        if label.error_type is ErrorType.DUPLICATE_INVOICE:
            original = by_id.get(label.related_id or "")
            if original is None:
                problems.append(f"{label.label_id}: duplicate without valid original")
    return problems
