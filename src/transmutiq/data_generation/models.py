"""Pydantic models for NordWerk GmbH's (synthetic) accounts payable records.

The models enforce *structural* validity (types, formats, non-negative amounts,
checksums of identifiers, date ordering). They deliberately do **not** reject
*business* errors such as a wrong VAT rate or an invoice that exceeds its purchase
order: those errors are planted on purpose and must be detectable downstream.
Ground-truth labels live in a separate model and separate files.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

GERMAN_VAT_RATES: frozenset[Decimal] = frozenset({Decimal("0.19"), Decimal("0.07"), Decimal("0.00")})

_VAT_ID_RE = re.compile(r"^DE\d{9}$")
_IBAN_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")


# ---------------------------------------------------------------------------
# Identifier checksums
# ---------------------------------------------------------------------------
def iban_is_valid(iban: str) -> bool:
    """ISO 13616 mod-97 check."""
    iban = iban.replace(" ", "").upper()
    if not _IBAN_RE.match(iban):
        return False
    rearranged = iban[4:] + iban[:4]
    numeric = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(numeric) % 97 == 1


def german_vat_check_digit(first_eight: str) -> int:
    """Check digit for a German USt-IdNr (ISO 7064, MOD 11,10)."""
    product = 10
    for ch in first_eight:
        total = (int(ch) + product) % 10
        if total == 0:
            total = 10
        product = (2 * total) % 11
    check = 11 - product
    return 0 if check == 10 else check


def german_vat_id_is_valid(vat_id: str) -> bool:
    if not _VAT_ID_RE.match(vat_id):
        return False
    digits = vat_id[2:]
    return german_vat_check_digit(digits[:8]) == int(digits[8])


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------
class SupplierCategory(str, Enum):
    RAW_MATERIALS = "raw_materials"
    COMPONENTS = "components"
    MRO = "maintenance_repair_operations"
    LOGISTICS = "logistics"
    IT_SERVICES = "it_services"
    PACKAGING = "packaging"
    ENERGY = "energy"
    FACILITY_SERVICES = "facility_services"
    # Added in Stage 1 (Stage 0 does not use them):
    OFFICE_SUPPLIES = "office_supplies"
    CATERING = "catering"  # canteen food supplies -> reduced 7% VAT in Germany


class InvoiceFormat(str, Enum):
    XRECHNUNG = "xrechnung_xml"
    ZUGFERD = "zugferd_pdf"
    PDF = "pdf"
    SCAN = "scanned_pdf"


class ErrorType(str, Enum):
    DUPLICATE_INVOICE = "duplicate_invoice"
    INCORRECT_VAT = "incorrect_vat"
    MISSING_PO = "missing_purchase_order"
    AMOUNT_MISMATCH = "amount_mismatch"
    DELAYED_APPROVAL = "delayed_approval"


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


Money = Decimal  # kept as Decimal to avoid float rounding in financial checks


def _two_decimals(value: Decimal) -> Decimal:
    if value != value.quantize(Decimal("0.01")):
        raise ValueError("monetary amounts must have at most 2 decimal places")
    return value


# ---------------------------------------------------------------------------
# Operational records
# ---------------------------------------------------------------------------
class Supplier(_Record):
    supplier_id: str = Field(pattern=r"^SUP-\d{4}$")
    name: str = Field(min_length=2)
    legal_form: str
    street: str
    postal_code: str = Field(pattern=r"^\d{5}$")
    city: str
    country: str = Field(default="DE", pattern=r"^[A-Z]{2}$")
    vat_id: str
    iban: str
    category: SupplierCategory
    payment_terms_days: int = Field(ge=0, le=120)
    is_active: bool = True

    @field_validator("vat_id")
    @classmethod
    def _check_vat_id(cls, value: str) -> str:
        if not german_vat_id_is_valid(value):
            raise ValueError(f"invalid German VAT ID: {value}")
        return value

    @field_validator("iban")
    @classmethod
    def _check_iban(cls, value: str) -> str:
        if not iban_is_valid(value):
            raise ValueError("invalid IBAN checksum or format")
        return value


class PurchaseOrder(_Record):
    po_number: str = Field(pattern=r"^PO-\d{6}$")
    supplier_id: str = Field(pattern=r"^SUP-\d{4}$")
    order_date: date
    requester: str
    cost_center: str
    item_description: str
    quantity: Decimal = Field(gt=0)
    unit_price: Money = Field(gt=0)
    net_amount: Money = Field(gt=0)
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")

    _net_2dp = field_validator("net_amount", "unit_price")(_two_decimals)

    @model_validator(mode="after")
    def _net_matches_lines(self) -> PurchaseOrder:
        if (self.quantity * self.unit_price).quantize(Decimal("0.01")) != self.net_amount:
            raise ValueError("PO net_amount must equal quantity * unit_price")
        return self


class GoodsReceipt(_Record):
    gr_number: str = Field(pattern=r"^GR-\d{6}$")
    po_number: str = Field(pattern=r"^PO-\d{6}$")
    receipt_date: date
    quantity_received: Decimal = Field(ge=0)
    received_by: str


class Invoice(_Record):
    invoice_id: str = Field(pattern=r"^INV-\d{6}$", description="Internal document id (unique)")
    invoice_number: str = Field(min_length=1, description="Supplier's own invoice number")
    supplier_id: str = Field(pattern=r"^SUP-\d{4}$")
    po_number: str | None = Field(default=None, description="PO reference printed on the invoice")
    invoice_date: date
    due_date: date
    received_date: date
    invoice_format: InvoiceFormat
    item_description: str
    quantity: Decimal = Field(gt=0)
    unit_price: Money = Field(gt=0)
    net_amount: Money = Field(gt=0)
    vat_rate: Decimal = Field(ge=0, le=1)
    vat_amount: Money = Field(ge=0)
    gross_amount: Money = Field(gt=0)
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    iban: str

    _money_2dp = field_validator("net_amount", "vat_amount", "gross_amount", "unit_price")(_two_decimals)

    @field_validator("iban")
    @classmethod
    def _check_iban(cls, value: str) -> str:
        if not iban_is_valid(value):
            raise ValueError("invalid IBAN checksum or format")
        return value

    @model_validator(mode="after")
    def _structural_consistency(self) -> Invoice:
        if self.due_date < self.invoice_date:
            raise ValueError("due_date cannot be before invoice_date")
        if self.received_date < self.invoice_date:
            raise ValueError("received_date cannot be before invoice_date")
        # The document must add up as printed; *which* VAT rate/amount is correct is a
        # business question left to the controls (planted errors live there).
        if self.net_amount + self.vat_amount != self.gross_amount:
            raise ValueError("gross_amount must equal net_amount + vat_amount as printed")
        return self


class ProcessEvent(_Record):
    event_id: str = Field(pattern=r"^EV-\d{6}$")
    case_id: str = Field(pattern=r"^INV-\d{6}$", description="Invoice id the event belongs to")
    activity: str
    timestamp: datetime
    resource: str
    resource_role: str
    source_system: str


# ---------------------------------------------------------------------------
# Ground truth (kept separate from operational records)
# ---------------------------------------------------------------------------
class GroundTruthLabel(_Record):
    label_id: str = Field(pattern=r"^GT-\d{4}$")
    error_type: ErrorType
    invoice_id: str = Field(pattern=r"^INV-\d{6}$")
    related_id: str | None = Field(
        default=None, description="Original invoice (duplicates) or PO (mismatches)"
    )
    description: str
    expected_value: str | None = None
    actual_value: str | None = None


class SyntheticDataset(BaseModel):
    """In-memory container for one generated dataset."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    seed: int
    suppliers: list[Supplier]
    purchase_orders: list[PurchaseOrder]
    goods_receipts: list[GoodsReceipt]
    invoices: list[Invoice]
    process_events: list[ProcessEvent]
    ground_truth: list[GroundTruthLabel]

    def counts(self) -> dict[str, int]:
        return {
            "suppliers": len(self.suppliers),
            "purchase_orders": len(self.purchase_orders),
            "goods_receipts": len(self.goods_receipts),
            "invoices": len(self.invoices),
            "process_events": len(self.process_events),
            "ground_truth_labels": len(self.ground_truth),
        }
