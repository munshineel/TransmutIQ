"""Mutable working structures used while a dataset is being generated.

The generator first builds plain dataclass "specs" (so that errors can be planted
and the process simulated), then converts everything into frozen, validated
Pydantic records. Specs never leave the generator.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from transmutiq.data_generation.stage1.models import (
    ErrorCategory,
    ExceptionCategory,
    InvoiceChannel,
    InvoiceFormat,
    Language,
    PurchaseOrder,
    PurchaseOrderLineItem,
    Supplier,
    money,
)


@dataclass
class LineSpec:
    description: str
    unit: str
    quantity: Decimal
    unit_price: Decimal
    vat_rate: Decimal
    po_line_number: int | None = None
    net_override: Decimal | None = None  # planted line-total errors only

    @property
    def net(self) -> Decimal:
        return self.net_override if self.net_override is not None else money(self.quantity * self.unit_price)


@dataclass
class DeliverySpec:
    po: PurchaseOrder
    po_lines: list[PurchaseOrderLineItem]
    quantities: dict[int, Decimal]  # po line number -> delivered quantity
    rejected: dict[int, Decimal]  # po line number -> rejected on inspection
    receipt_date: date
    posting_date: date
    delivery_note: str = ""
    gr_missing: bool = False  # planted: goods delivered, receipt never posted
    gr_id: str | None = None
    # planted GR discrepancy adjustments: po line -> (received, accepted, rejected)
    override: dict[int, tuple[Decimal, Decimal, Decimal]] = field(default_factory=dict)

    def accepted(self, line_no: int) -> Decimal:
        return self.quantities[line_no] - self.rejected.get(line_no, Decimal(0))


@dataclass
class CaughtIssue:
    category: ErrorCategory
    exception: ExceptionCategory
    needs_correction: bool
    gt_id: str


@dataclass
class InvoiceSpec:
    kind: str  # goods | service | nopo | duplicate
    supplier: Supplier
    po: PurchaseOrder | None
    delivery: DeliverySpec | None
    invoice_date: date
    received_date: date
    lines: list[LineSpec]
    vat_rate: Decimal
    invoice_format: InvoiceFormat
    channel: InvoiceChannel
    language: Language
    cost_center: str | None
    terms_code: str
    po_reference: str | None = None
    delivery_note_reference: str | None = None
    number: str = ""
    name_on_invoice: str = ""
    vat_id_on_invoice: str | None = None
    iban_on_invoice: str = ""
    header_net_delta: Decimal = Decimal(0)
    vat_override: Decimal | None = None
    duplicate_of: InvoiceSpec | None = None
    duplicate_variant: str | None = None
    invoice_id: str = ""
    # planting / simulation flags
    planted: list[str] = field(default_factory=list)  # gt ids directly on this invoice
    caught: list[CaughtIssue] = field(default_factory=list)
    corrected: InvoiceSpec | None = None  # what the invoice should have been
    stall_days: int = 0
    data_entry_rework: bool = False
    false_positive: bool = False
    import_error: bool = False
    delayed_approval_days: float | None = None
    special: str | None = None  # missing_po | missing_gr (planted at creation)

    def amounts(self) -> tuple[list[tuple[Decimal, Decimal, Decimal]], Decimal, Decimal, Decimal]:
        """(per-line (net, vat, gross)), header net, header vat, header gross."""
        lines = []
        for line in self.lines:
            net = line.net
            vat = money(net * line.vat_rate)
            lines.append((net, vat, net + vat))
        net_total = sum((n for n, _, _ in lines), Decimal(0)) + self.header_net_delta
        vat_total = self.vat_override if self.vat_override is not None else money(net_total * self.vat_rate)
        return lines, net_total, vat_total, net_total + vat_total

    @property
    def gross(self) -> Decimal:
        return self.amounts()[3]

    def snapshot(self) -> InvoiceSpec:
        clone = copy.copy(self)
        clone.lines = [copy.copy(line) for line in self.lines]
        clone.planted = []
        clone.caught = []
        clone.corrected = None
        return clone
