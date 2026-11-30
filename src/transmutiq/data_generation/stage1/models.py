"""Pydantic models for the Stage 1 NordWerk GmbH (fictional) accounts payable dataset.

Design principles (see DECISIONS.md, ADR-013 to ADR-018):

* The models enforce **structural** validity: identifier formats, ISO currency
  codes, two-decimal money, non-negative quantities, date ordering, and documents
  whose printed totals add up (``gross = net + vat``).
* They deliberately **accept business errors** (wrong VAT rate, invoice price
  above PO price, IBAN with a bad checksum *printed on an invoice*, missing PO
  reference, ...). Those errors are planted on purpose and must be detectable by
  later stages, so rejecting them here would make the dataset useless.
* Records that NordWerk itself controls and that are never planted with errors
  (company, departments, employees, PO line arithmetic, the supplier onboarding
  record) are validated strictly, including IBAN and German VAT-ID checksums.
* Ground-truth models live at the bottom of this module and are written to a
  separate directory. No operational model has a label field.

Reuses the Stage 0 base record, checksum helpers and enums from
``transmutiq.data_generation.models``.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from transmutiq.data_generation.models import (
    InvoiceFormat,
    SupplierCategory,
    _Record,
    _two_decimals,
    german_vat_id_is_valid,
    iban_is_valid,
)

CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    """Round a Decimal to cents (commercial rounding, ROUND_HALF_UP)."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# Identifier formats
# ---------------------------------------------------------------------------
EU_VAT_PATTERNS: dict[str, re.Pattern[str]] = {
    "DE": re.compile(r"^DE\d{9}$"),
    "AT": re.compile(r"^ATU\d{8}$"),
    "NL": re.compile(r"^NL\d{9}B\d{2}$"),
    "FR": re.compile(r"^FR[0-9A-Z]{2}\d{9}$"),
    "IT": re.compile(r"^IT\d{11}$"),
    "PL": re.compile(r"^PL\d{10}$"),
    "CZ": re.compile(r"^CZ\d{8,10}$"),
    "DK": re.compile(r"^DK\d{8}$"),
    "CH": re.compile(r"^CHE-\d{3}\.\d{3}\.\d{3} MWST$"),
    "GB": re.compile(r"^GB\d{9}$"),
}
POSTAL_CODE_PATTERNS: dict[str, re.Pattern[str]] = {
    "DE": re.compile(r"^\d{5}$"),
    "AT": re.compile(r"^\d{4}$"),
    "NL": re.compile(r"^\d{4} [A-Z]{2}$"),
    "FR": re.compile(r"^\d{5}$"),
    "IT": re.compile(r"^\d{5}$"),
    "PL": re.compile(r"^\d{2}-\d{3}$"),
    "CZ": re.compile(r"^\d{3} \d{2}$"),
    "DK": re.compile(r"^\d{4}$"),
    "CH": re.compile(r"^\d{4}$"),
    "GB": re.compile(r"^[A-Z]{1,2}\d{1,2}[A-Z]? \d[A-Z]{2}$"),
}
EU_COUNTRIES: frozenset[str] = frozenset({"DE", "AT", "NL", "FR", "IT", "PL", "CZ", "DK"})
BIC_RE = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")
# Loose IBAN shape used where *planted* invalid IBANs must remain representable.
LOOSE_IBAN_RE = re.compile(r"^[A-Z]{2}[0-9A-Z]{2,32}$")


def vat_id_format_is_valid(vat_id: str, country: str) -> bool:
    """Format check per country; German IDs additionally get the MOD 11,10 checksum."""
    pattern = EU_VAT_PATTERNS.get(country)
    if pattern is None or not pattern.match(vat_id):
        return False
    if country == "DE":
        return german_vat_id_is_valid(vat_id)
    return True


# ---------------------------------------------------------------------------
# Reusable annotated field types
# ---------------------------------------------------------------------------
def _split_list(value: Any) -> Any:
    """Lists are stored as ';'-separated strings in CSV/Parquet."""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        return [part for part in value.split(";") if part]
    return value


StrList = Annotated[list[str], BeforeValidator(_split_list)]
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Rate = Annotated[Decimal, Field(ge=0, le=1, max_digits=6, decimal_places=4)]
Quantity = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]

SupplierId = Annotated[str, Field(pattern=r"^SUP-\d{4}$")]
EmployeeId = Annotated[str, Field(pattern=r"^EMP-\d{4}$")]
DepartmentId = Annotated[str, Field(pattern=r"^DEP-[A-Z]{2,4}$")]
InvoiceId = Annotated[str, Field(pattern=r"^INV-\d{6}$")]
PoId = Annotated[str, Field(pattern=r"^PO-\d{6}$")]
GrId = Annotated[str, Field(pattern=r"^GR-\d{6}$")]
CostCenter = Annotated[str, Field(pattern=r"^CC-\d{4}$")]
CountryCode = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
class Currency(str, Enum):
    EUR = "EUR"
    CHF = "CHF"
    GBP = "GBP"


class Language(str, Enum):
    DE = "de"
    EN = "en"


class EmployeeRole(str, Enum):
    AP_CLERK = "ap_clerk"
    AP_TEAM_LEAD = "ap_team_lead"
    BUYER = "buyer"
    PROCUREMENT_MANAGER = "procurement_manager"
    WAREHOUSE_CLERK = "warehouse_clerk"
    WAREHOUSE_LEAD = "warehouse_lead"
    CONTROLLER = "controller"
    HEAD_OF_FINANCE = "head_of_finance"
    CFO = "cfo"
    PLANT_MANAGER = "plant_manager"
    COST_CENTER_MANAGER = "cost_center_manager"
    PRODUCTION_PLANNER = "production_planner"


class SupplierStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    BLOCKED = "blocked"


class RiskClass(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class PaymentMethod(str, Enum):
    SEPA_CREDIT_TRANSFER = "sepa_credit_transfer"
    INTERNATIONAL_TRANSFER = "international_transfer"


class POType(str, Enum):
    GOODS = "goods"
    SERVICES = "services"  # framework order, invoiced periodically, no goods receipt


class POStatus(str, Enum):
    OPEN = "open"
    PARTIALLY_RECEIVED = "partially_received"
    FULLY_RECEIVED = "fully_received"
    CLOSED = "closed"


class InspectionStatus(str, Enum):
    PASSED = "passed"
    PASSED_WITH_REMARKS = "passed_with_remarks"
    PARTIALLY_REJECTED = "partially_rejected"


class InvoiceChannel(str, Enum):
    EMAIL = "email"
    PEPPOL = "peppol"
    POST = "post"
    SUPPLIER_PORTAL = "supplier_portal"


class InvoicePaymentStatus(str, Enum):
    UNPAID = "unpaid"
    SCHEDULED = "scheduled"
    PAID = "paid"
    PAYMENT_FAILED = "payment_failed"
    NOT_PAYABLE = "not_payable"  # rejected invoices


class InvoiceApprovalStatus(str, Enum):
    NOT_REQUIRED = "not_required"
    NOT_YET_REQUESTED = "not_yet_requested"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ProcessingStatus(str, Enum):
    RECEIVED = "received"
    REGISTERED = "registered"
    IN_VALIDATION = "in_validation"
    ON_HOLD = "on_hold"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    POSTED = "posted"
    PAID = "paid"
    REJECTED = "rejected"


class ApprovalOutcome(str, Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    ESCALATED = "escalated"
    PENDING = "pending"


class EscalationStatus(str, Enum):
    NONE = "none"
    REMINDER_SENT = "reminder_sent"
    ESCALATED = "escalated"


class PaymentRecordStatus(str, Enum):
    SCHEDULED = "scheduled"
    EXECUTED = "executed"
    RETURNED = "returned"


class EmailDirection(str, Enum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"
    INTERNAL = "internal"


class CommunicationCategory(str, Enum):
    INVOICE_SUBMISSION = "invoice_submission"
    MISSING_PO_CLARIFICATION = "missing_po_clarification"
    PAYMENT_STATUS_ENQUIRY = "payment_status_enquiry"
    VAT_DISCREPANCY = "vat_discrepancy"
    AMOUNT_DISCREPANCY = "amount_discrepancy"
    MISSING_GOODS_RECEIPT = "missing_goods_receipt"
    DUPLICATE_INVOICE_NOTIFICATION = "duplicate_invoice_notification"
    APPROVAL_REMINDER = "approval_reminder"
    MASTER_DATA_UPDATE = "master_data_update"
    OVERDUE_PAYMENT_ENQUIRY = "overdue_payment_enquiry"
    BANK_DETAILS_QUERY = "bank_details_query"
    GENERAL_CLARIFICATION = "general_clarification"


class TicketCategory(str, Enum):
    PAYMENT_STATUS = "payment_status"
    BLOCKED_INVOICE = "blocked_invoice"
    MASTER_DATA_CHANGE = "master_data_change"
    MISSING_GOODS_RECEIPT = "missing_goods_receipt"
    APPROVAL_WORKFLOW = "approval_workflow"
    E_INVOICE_IMPORT_ERROR = "e_invoice_import_error"
    VAT_QUESTION = "vat_question"
    PAYMENT_RETURNED = "payment_returned"
    ACCESS_REQUEST = "access_request"


class TicketPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class TicketStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    WAITING_FOR_REPLY = "waiting_for_reply"
    RESOLVED = "resolved"
    CLOSED = "closed"


class TicketChannel(str, Enum):
    PHONE = "phone"
    EMAIL = "email"
    PORTAL = "portal"
    INTERNAL = "internal"


class Activity(str, Enum):
    """Consistent activity vocabulary of the synthetic AP event log."""

    INVOICE_RECEIVED = "Invoice received"
    INVOICE_REGISTERED = "Invoice registered"
    SUPPLIER_IDENTIFIED = "Supplier identified"
    INVOICE_VALIDATED = "Invoice validated"
    PO_MATCHED = "PO matched"
    GOODS_RECEIPT_MATCHED = "Goods receipt matched"
    EXCEPTION_DETECTED = "Exception detected"
    SUPPLIER_CONTACTED = "Supplier contacted"
    CLARIFICATION_RECEIVED = "Clarification received"
    INVOICE_CORRECTED = "Invoice corrected"
    INTERNAL_CLARIFICATION_REQUESTED = "Internal clarification requested"
    APPROVAL_REQUESTED = "Approval requested"
    APPROVAL_REMINDER_SENT = "Approval reminder sent"
    APPROVAL_ESCALATED = "Approval escalated"
    APPROVAL_COMPLETED = "Approval completed"
    INVOICE_POSTED = "Invoice posted"
    PAYMENT_SCHEDULED = "Payment scheduled"
    PAYMENT_COMPLETED = "Payment completed"
    PAYMENT_FAILED = "Payment failed"
    INVOICE_REJECTED = "Invoice rejected"


class EventOutcome(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    ON_HOLD = "on_hold"
    APPROVED = "approved"
    REJECTED = "rejected"


class ExceptionCategory(str, Enum):
    """What the (simulated, as-is) AP team *observed* — not the ground truth."""

    MISSING_PO = "missing_po"
    PO_REFERENCE_INVALID = "po_reference_invalid"
    PRICE_VARIANCE = "price_variance"
    QUANTITY_VARIANCE = "quantity_variance"
    MISSING_GOODS_RECEIPT = "missing_goods_receipt"
    VAT_ISSUE = "vat_issue"
    CALCULATION_ERROR = "calculation_error"
    BANK_DETAILS_ISSUE = "bank_details_issue"
    SUPPLIER_DATA_MISMATCH = "supplier_data_mismatch"
    DUPLICATE_SUSPECTED = "duplicate_suspected"
    CLARIFICATION_NEEDED = "clarification_needed"
    DATA_ENTRY_ERROR = "data_entry_error"


class SourceSystem(str, Enum):
    EMAIL_INBOX = "AP Email Inbox"
    E_INVOICE_GATEWAY = "E-Invoice Gateway"
    SCAN_SERVICE = "Scan Service"
    SUPPLIER_PORTAL = "Supplier Portal"
    ERP = "ERP"
    APPROVAL_WORKFLOW = "Approval Workflow"
    BANKING_SIMULATED = "Banking Interface (simulated)"


# ---------------------------------------------------------------------------
# Organisation
# ---------------------------------------------------------------------------
class CompanyProfile(_Record):
    company_id: str = Field(pattern=r"^NW\d{2}$")
    legal_name: str
    legal_form: str
    street: str
    postal_code: str = Field(pattern=r"^\d{5}$")
    city: str
    country: CountryCode
    vat_id: str
    commercial_register: str
    industry_code: str
    industry_description: str
    founded_year: int = Field(ge=1800, le=2100)
    employees_total: int = Field(gt=0)
    base_currency: Currency
    email_domain: str
    data_period_start: date
    data_period_end: date
    snapshot_date: date
    disclaimer: str

    @field_validator("vat_id")
    @classmethod
    def _vat(cls, value: str) -> str:
        if not german_vat_id_is_valid(value):
            raise ValueError(f"invalid German VAT ID: {value}")
        return value

    @model_validator(mode="after")
    def _period(self) -> CompanyProfile:
        if not self.data_period_start <= self.snapshot_date <= self.data_period_end:
            raise ValueError("snapshot_date must lie inside the data period")
        return self


class Department(_Record):
    department_id: DepartmentId
    name: str
    name_de: str
    cost_center: CostCenter
    head_employee_id: EmployeeId
    location: str


class Employee(_Record):
    employee_id: EmployeeId
    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    email: str = Field(pattern=r"^[a-z0-9.\-]+@[a-z0-9.\-]+\.example$")
    phone: str
    department_id: DepartmentId
    role: EmployeeRole
    job_title: str
    manager_id: EmployeeId | None = None
    approval_level: int = Field(ge=0, le=3, description="0 = no invoice approval authority")
    approval_limit_eur: Money | None = None
    hire_date: date
    is_active: bool
    location: str

    @model_validator(mode="after")
    def _approval(self) -> Employee:
        if (self.approval_level == 0) != (self.approval_limit_eur is None):
            raise ValueError("approval_limit_eur must be set exactly when approval_level > 0")
        if self.manager_id == self.employee_id:
            raise ValueError("an employee cannot be their own manager")
        return self


# ---------------------------------------------------------------------------
# Suppliers
# ---------------------------------------------------------------------------
class _Address(_Record):
    street: str
    postal_code: str
    city: str
    country: CountryCode

    @model_validator(mode="after")
    def _postal(self) -> _Address:
        pattern = POSTAL_CODE_PATTERNS.get(self.country)
        if pattern is None:
            raise ValueError(f"unsupported country: {self.country}")
        if not pattern.match(self.postal_code):
            raise ValueError(f"postal code {self.postal_code!r} invalid for {self.country}")
        return self


class Supplier(_Address):
    """Supplier as registered at onboarding (identity, contact, bank declaration)."""

    supplier_id: SupplierId
    legal_name: str = Field(min_length=2)
    trading_name: str | None = None
    legal_form: str
    is_domestic: bool
    vat_id: str
    iban: str
    bic: str
    bank_name: str
    currency: Currency
    payment_terms_code: str
    payment_terms_days: int = Field(ge=0, le=120)
    discount_percent: Rate
    discount_days: int = Field(ge=0, le=60)
    category: SupplierCategory
    status: SupplierStatus
    risk_class: RiskClass
    created_date: date
    contact_name: str
    contact_email: str = Field(pattern=r"^[a-z0-9.\-]+@[a-z0-9.\-]+\.example$")
    contact_phone: str
    preferred_language: Language

    @model_validator(mode="after")
    def _identifiers(self) -> Supplier:
        if not vat_id_format_is_valid(self.vat_id, self.country):
            raise ValueError(f"invalid VAT ID {self.vat_id!r} for country {self.country}")
        if not iban_is_valid(self.iban):
            raise ValueError("invalid IBAN checksum or format")
        if not BIC_RE.match(self.bic):
            raise ValueError(f"invalid BIC {self.bic!r}")
        if self.is_domestic != (self.country == "DE"):
            raise ValueError("is_domestic must be True exactly for German suppliers")
        if self.discount_days > self.payment_terms_days:
            raise ValueError("discount_days cannot exceed payment_terms_days")
        return self


class SupplierMasterRecord(_Address):
    """ERP vendor master (company code NW01). May contain planted gaps/inconsistencies."""

    master_record_id: str = Field(pattern=r"^SMR-\d{4}$")
    supplier_id: SupplierId
    vendor_account: str = Field(pattern=r"^7\d{4}$")
    company_code: str = Field(pattern=r"^NW\d{2}$")
    reconciliation_account: str = Field(pattern=r"^\d{6}$")
    legal_name: str
    vat_id: str | None = None
    iban: str | None = None
    bic: str | None = None
    bank_name: str | None = None
    currency: Currency
    payment_terms_code: str | None = None
    payment_method: PaymentMethod
    payment_block: bool
    created_date: date
    last_changed_date: date
    last_changed_by: EmployeeId

    @field_validator("iban")
    @classmethod
    def _iban_shape(cls, value: str | None) -> str | None:
        if value is not None and not LOOSE_IBAN_RE.match(value):
            raise ValueError("IBAN must be letters/digits starting with a country code")
        return value

    @model_validator(mode="after")
    def _dates(self) -> SupplierMasterRecord:
        if self.last_changed_date < self.created_date:
            raise ValueError("last_changed_date cannot precede created_date")
        return self


# ---------------------------------------------------------------------------
# Shared line arithmetic
# ---------------------------------------------------------------------------
class _Line(_Record):
    line_number: int = Field(ge=1)
    description: str = Field(min_length=1)
    quantity: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
    unit: str
    unit_price: PositiveMoney
    net_amount: Money
    vat_rate: Rate
    vat_amount: Money
    gross_amount: Money

    _money_2dp = field_validator("unit_price", "net_amount", "vat_amount", "gross_amount")(_two_decimals)

    @model_validator(mode="after")
    def _printed_totals(self) -> _Line:
        if self.net_amount + self.vat_amount != self.gross_amount:
            raise ValueError("line gross_amount must equal net_amount + vat_amount")
        return self

    @property
    def expected_net(self) -> Decimal:
        return money(self.quantity * self.unit_price)


class _Document(_Record):
    currency: Currency
    net_amount: Money
    vat_amount: Money
    gross_amount: Money

    _money_2dp = field_validator("net_amount", "vat_amount", "gross_amount")(_two_decimals)

    @model_validator(mode="after")
    def _printed_totals(self) -> _Document:
        if self.net_amount + self.vat_amount != self.gross_amount:
            raise ValueError("gross_amount must equal net_amount + vat_amount")
        return self


# ---------------------------------------------------------------------------
# Purchasing and receiving
# ---------------------------------------------------------------------------
class PurchaseOrder(_Document):
    po_id: PoId
    po_number: str = Field(pattern=r"^45\d{8}$")
    supplier_id: SupplierId
    po_type: POType
    order_date: date
    expected_delivery_date: date
    buyer_employee_id: EmployeeId
    requester_employee_id: EmployeeId
    department_id: DepartmentId
    cost_center: CostCenter
    payment_terms_code: str
    status: POStatus
    description: str

    @model_validator(mode="after")
    def _dates(self) -> PurchaseOrder:
        if self.expected_delivery_date < self.order_date:
            raise ValueError("expected_delivery_date cannot precede order_date")
        return self


class PurchaseOrderLineItem(_Line):
    po_line_id: str = Field(pattern=r"^PO-\d{6}-L\d{2}$")
    po_id: PoId
    material_number: str = Field(pattern=r"^MAT-\d{5}$")

    @model_validator(mode="after")
    def _po_arithmetic(self) -> PurchaseOrderLineItem:
        # NordWerk's own documents are never planted with arithmetic errors.
        if self.expected_net != self.net_amount:
            raise ValueError("PO line net_amount must equal quantity * unit_price")
        if money(self.net_amount * self.vat_rate) != self.vat_amount:
            raise ValueError("PO line vat_amount must equal net_amount * vat_rate")
        return self


class GoodsReceipt(_Record):
    gr_id: GrId
    gr_number: str = Field(pattern=r"^50\d{8}$")
    po_id: PoId
    supplier_id: SupplierId
    delivery_note_number: str
    receipt_date: date
    posting_date: date
    receiving_employee_id: EmployeeId
    warehouse: str
    inspection_status: InspectionStatus
    total_received_quantity: Quantity
    total_accepted_quantity: Quantity
    total_rejected_quantity: Quantity

    @model_validator(mode="after")
    def _consistency(self) -> GoodsReceipt:
        if self.posting_date < self.receipt_date:
            raise ValueError("posting_date cannot precede receipt_date")
        if self.total_accepted_quantity + self.total_rejected_quantity != self.total_received_quantity:
            raise ValueError("accepted + rejected must equal received")
        return self


class GoodsReceiptLineItem(_Record):
    gr_line_id: str = Field(pattern=r"^GR-\d{6}-L\d{2}$")
    gr_id: GrId
    po_line_id: str = Field(pattern=r"^PO-\d{6}-L\d{2}$")
    line_number: int = Field(ge=1)
    unit: str
    received_quantity: Quantity
    accepted_quantity: Quantity
    rejected_quantity: Quantity

    @model_validator(mode="after")
    def _consistency(self) -> GoodsReceiptLineItem:
        if self.accepted_quantity + self.rejected_quantity != self.received_quantity:
            raise ValueError("accepted + rejected must equal received")
        return self


# ---------------------------------------------------------------------------
# Invoices
# ---------------------------------------------------------------------------
class Invoice(_Document):
    invoice_id: InvoiceId
    invoice_number: str = Field(min_length=1)
    supplier_id: SupplierId
    invoice_date: date
    received_date: date
    due_date: date
    vat_rate: Rate
    po_reference: str | None = Field(default=None, description="PO number as printed on the invoice")
    delivery_note_reference: str | None = None
    supplier_name_on_invoice: str
    supplier_vat_id_on_invoice: str | None = None
    supplier_iban_on_invoice: str
    payment_terms_code: str
    payment_terms_text: str
    description: str
    invoice_format: InvoiceFormat
    channel: InvoiceChannel
    language: Language
    cost_center: CostCenter | None = None
    processing_status: ProcessingStatus
    approval_status: InvoiceApprovalStatus
    payment_status: InvoicePaymentStatus
    hold_reason: ExceptionCategory | None = Field(
        default=None, description="Current hold reason set by the AP team, if on hold"
    )
    posting_date: date | None = None
    payment_date: date | None = None

    @field_validator("supplier_iban_on_invoice")
    @classmethod
    def _iban_shape(cls, value: str) -> str:
        if not LOOSE_IBAN_RE.match(value):
            raise ValueError("IBAN must be letters/digits starting with a country code")
        return value

    @model_validator(mode="after")
    def _dates_and_status(self) -> Invoice:
        if self.received_date < self.invoice_date:
            raise ValueError("received_date cannot precede invoice_date")
        if self.due_date < self.invoice_date:
            raise ValueError("due_date cannot precede invoice_date")
        if self.posting_date is not None and self.posting_date < self.received_date:
            raise ValueError("posting_date cannot precede received_date")
        if (self.payment_date is not None) != (self.payment_status is InvoicePaymentStatus.PAID):
            raise ValueError("payment_date must be set exactly when payment_status is 'paid'")
        if self.payment_date is not None and self.payment_date < self.received_date:
            raise ValueError("payment_date cannot precede received_date")
        if (self.hold_reason is not None) != (self.processing_status is ProcessingStatus.ON_HOLD):
            raise ValueError("hold_reason must be set exactly when processing_status is 'on_hold'")
        return self


class InvoiceLineItem(_Line):
    line_id: str = Field(pattern=r"^INV-\d{6}-L\d{2}$")
    invoice_id: InvoiceId
    po_line_number: int | None = Field(default=None, ge=1)


# ---------------------------------------------------------------------------
# Approvals and payments
# ---------------------------------------------------------------------------
class Approval(_Record):
    approval_id: str = Field(pattern=r"^APR-\d{6}$")
    invoice_id: InvoiceId
    employee_id: EmployeeId
    approval_role: EmployeeRole
    approval_level: int = Field(ge=1, le=3)
    step_number: int = Field(ge=1)
    assigned_at: datetime
    decided_at: datetime | None = None
    outcome: ApprovalOutcome
    comments: str | None = None
    escalation_status: EscalationStatus
    escalated_to_employee_id: EmployeeId | None = None

    @model_validator(mode="after")
    def _consistency(self) -> Approval:
        if (self.outcome is ApprovalOutcome.PENDING) != (self.decided_at is None):
            raise ValueError("decided_at must be empty exactly when outcome is 'pending'")
        if self.decided_at is not None and self.decided_at < self.assigned_at:
            raise ValueError("decided_at cannot precede assigned_at")
        if (self.outcome is ApprovalOutcome.ESCALATED) != (self.escalated_to_employee_id is not None):
            raise ValueError("escalated_to_employee_id must be set exactly for escalated steps")
        return self


class Payment(_Record):
    payment_id: str = Field(pattern=r"^PAY-\d{6}$")
    invoice_id: InvoiceId
    supplier_id: SupplierId
    payment_run_id: str = Field(pattern=r"^PR-\d{4}-\d{3}$")
    payment_reference: str = Field(min_length=1)
    remittance_information: str
    scheduled_date: date
    payment_date: date = Field(description="Execution (value) date; planned date while scheduled")
    amount: PositiveMoney
    discount_amount: Money
    currency: Currency
    status: PaymentRecordStatus
    method: PaymentMethod
    iban_used: str
    simulated_bank_reference: str = Field(pattern=r"^SIM-[A-Z0-9-]+$")

    _money_2dp = field_validator("amount", "discount_amount")(_two_decimals)

    @model_validator(mode="after")
    def _dates(self) -> Payment:
        if self.payment_date < self.scheduled_date:
            raise ValueError("payment_date cannot precede scheduled_date")
        return self


# ---------------------------------------------------------------------------
# Communication
# ---------------------------------------------------------------------------
class Email(_Record):
    email_id: str = Field(pattern=r"^EML-\d{6}$")
    thread_id: str = Field(pattern=r"^THR-\d{6}$")
    timestamp: datetime
    direction: EmailDirection
    sender_name: str
    sender_address: str = Field(pattern=r"^[a-z0-9.\-]+@[a-z0-9.\-]+\.example$")
    recipient_name: str
    recipient_address: str = Field(pattern=r"^[a-z0-9.\-]+@[a-z0-9.\-]+\.example$")
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)
    language: Language
    department_id: DepartmentId | None = None
    related_supplier_id: SupplierId | None = None
    related_invoice_id: InvoiceId | None = None
    category: CommunicationCategory
    attachment_name: str | None = None


class SupportTicket(_Record):
    ticket_id: str = Field(pattern=r"^TCK-\d{6}$")
    created_at: datetime
    closed_at: datetime | None = None
    category: TicketCategory
    priority: TicketPriority
    status: TicketStatus
    channel: TicketChannel
    requester_name: str
    subject: str
    description: str = Field(min_length=1)
    resolution: str | None = None
    department_id: DepartmentId
    assigned_employee_id: EmployeeId
    related_invoice_id: InvoiceId | None = None
    related_supplier_id: SupplierId | None = None

    @model_validator(mode="after")
    def _consistency(self) -> SupportTicket:
        closed_states = {TicketStatus.RESOLVED, TicketStatus.CLOSED}
        if (self.status in closed_states) != (self.closed_at is not None):
            raise ValueError("closed_at must be set exactly for resolved/closed tickets")
        if self.closed_at is not None and self.closed_at < self.created_at:
            raise ValueError("closed_at cannot precede created_at")
        if (self.status in closed_states) != (self.resolution is not None):
            raise ValueError("resolution must be set exactly for resolved/closed tickets")
        return self


class ProcessEvent(_Record):
    event_id: str = Field(pattern=r"^EV-\d{7}$")
    case_id: str = Field(pattern=r"^CASE-\d{6}$")
    invoice_id: InvoiceId
    activity: Activity
    timestamp: datetime
    department_id: DepartmentId | None = None
    employee_id: EmployeeId | None = None
    role: str
    outcome: EventOutcome
    supplier_id: SupplierId
    exception_category: ExceptionCategory | None = None
    source_system: SourceSystem
    description: str | None = None

    @model_validator(mode="after")
    def _exception(self) -> ProcessEvent:
        if (self.activity is Activity.EXCEPTION_DETECTED) and self.exception_category is None:
            raise ValueError("'Exception detected' events need an exception_category")
        return self


# ---------------------------------------------------------------------------
# Ground truth (separate files under data/ground_truth/, never joined in)
# ---------------------------------------------------------------------------
class ErrorCategory(str, Enum):
    DUPLICATE_INVOICE = "duplicate_invoice"
    INCORRECT_VAT_RATE = "incorrect_vat_rate"
    INCORRECT_VAT_AMOUNT = "incorrect_vat_amount"
    MISSING_PURCHASE_ORDER = "missing_purchase_order"
    GOODS_RECEIPT_DISCREPANCY = "goods_receipt_discrepancy"
    INVOICE_PO_AMOUNT_MISMATCH = "invoice_po_amount_mismatch"
    INVALID_IBAN = "invalid_iban"
    MISSING_SUPPLIER_MASTER_DATA = "missing_supplier_master_data"
    DELAYED_APPROVAL = "delayed_approval"
    REWORK_LOOP = "rework_loop"
    OVERDUE_INVOICE = "overdue_invoice"
    INCORRECT_INVOICE_REFERENCE = "incorrect_invoice_reference"
    DUPLICATE_PAYMENT_REFERENCE = "duplicate_payment_reference"
    INCONSISTENT_SUPPLIER_INFORMATION = "inconsistent_supplier_information"
    MISSING_GOODS_RECEIPT = "missing_goods_receipt"
    INCORRECT_LINE_ITEM_TOTALS = "incorrect_line_item_totals"


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EntityType(str, Enum):
    INVOICE = "invoice"
    INVOICE_LINE_ITEM = "invoice_line_item"
    GOODS_RECEIPT = "goods_receipt"
    SUPPLIER_MASTER_RECORD = "supplier_master_record"
    APPROVAL = "approval"
    PAYMENT = "payment"
    PROCESS_CASE = "process_case"


class GroundTruthRecord(_Record):
    gt_id: str = Field(pattern=r"^GT-\d{5}$")
    error_category: ErrorCategory
    entity_type: EntityType
    entity_id: str
    related_entity_ids: StrList = Field(default_factory=list)
    description: str
    expected_detection_target: str
    detection_rule: str
    severity: Severity
    planted: bool = Field(description="True = injected on purpose; False = emergent consequence")
    injection_method: str
    relevant_fields: StrList = Field(default_factory=list)
    independently_detectable: bool
    interacts_with: StrList = Field(default_factory=list, description="Other gt_ids on related records")
    expected_value: str | None = None
    actual_value: str | None = None
    baseline_detected: bool | None = Field(
        default=None,
        description="Whether the simulated as-is AP team noticed it (empty = not applicable, e.g. KPIs)",
    )


class CommunicationLink(_Record):
    """True relationship of an email/ticket to an invoice/supplier (for extraction evaluation)."""

    link_id: str = Field(pattern=r"^CL-\d{6}$")
    record_type: str = Field(pattern=r"^(email|support_ticket)$")
    record_id: str
    true_supplier_id: SupplierId | None = None
    true_invoice_id: InvoiceId | None = None
    scenario: str


class Stage1Dataset(BaseModel):
    """In-memory container for one generated Stage 1 dataset."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    company: list[CompanyProfile]
    departments: list[Department]
    employees: list[Employee]
    suppliers: list[Supplier]
    supplier_master_records: list[SupplierMasterRecord]
    purchase_orders: list[PurchaseOrder]
    purchase_order_line_items: list[PurchaseOrderLineItem]
    goods_receipts: list[GoodsReceipt]
    goods_receipt_line_items: list[GoodsReceiptLineItem]
    invoices: list[Invoice]
    invoice_line_items: list[InvoiceLineItem]
    approvals: list[Approval]
    payments: list[Payment]
    emails: list[Email]
    support_tickets: list[SupportTicket]
    process_events: list[ProcessEvent]
    # ground truth (never written next to the operational tables)
    planted_errors: list[GroundTruthRecord]
    communication_links: list[CommunicationLink]

    def operational_counts(self) -> dict[str, int]:
        return {name: len(getattr(self, name)) for name in OPERATIONAL_ENTITIES}

    def ground_truth_counts(self) -> dict[str, int]:
        return {name: len(getattr(self, name)) for name in GROUND_TRUTH_ENTITIES}


# Table name -> model. Order defines output order.
OPERATIONAL_ENTITIES: dict[str, type[_Record]] = {
    "company": CompanyProfile,
    "departments": Department,
    "employees": Employee,
    "suppliers": Supplier,
    "supplier_master_records": SupplierMasterRecord,
    "purchase_orders": PurchaseOrder,
    "purchase_order_line_items": PurchaseOrderLineItem,
    "goods_receipts": GoodsReceipt,
    "goods_receipt_line_items": GoodsReceiptLineItem,
    "invoices": Invoice,
    "invoice_line_items": InvoiceLineItem,
    "approvals": Approval,
    "payments": Payment,
    "emails": Email,
    "support_tickets": SupportTicket,
    "process_events": ProcessEvent,
}
GROUND_TRUTH_ENTITIES: dict[str, type[_Record]] = {
    "planted_errors": GroundTruthRecord,
    "communication_links": CommunicationLink,
}
PRIMARY_KEYS: dict[str, str] = {
    "company": "company_id",
    "departments": "department_id",
    "employees": "employee_id",
    "suppliers": "supplier_id",
    "supplier_master_records": "master_record_id",
    "purchase_orders": "po_id",
    "purchase_order_line_items": "po_line_id",
    "goods_receipts": "gr_id",
    "goods_receipt_line_items": "gr_line_id",
    "invoices": "invoice_id",
    "invoice_line_items": "line_id",
    "approvals": "approval_id",
    "payments": "payment_id",
    "emails": "email_id",
    "support_tickets": "ticket_id",
    "process_events": "event_id",
    "planted_errors": "gt_id",
    "communication_links": "link_id",
}
