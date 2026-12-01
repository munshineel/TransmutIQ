"""Stage 1 generator: complete synthetic AP dataset for the FICTIONAL NordWerk GmbH.

Pipeline (each step uses its own named random stream, so changing one domain does
not reshuffle the others):

1. organisation  company profile, 5 departments, employees, approval matrix
2. suppliers     onboarding records + ERP vendor master records
3. purchasing    goods POs with (partial) deliveries, services framework POs
4. invoices      one invoice per delivery, periodic service invoices, non-PO invoices
5. duplicates    re-submitted copies of earlier invoices
6. planting      controlled errors on invoices / GRs / vendor master (+ ground truth)
7. simulation    the as-is AP process per invoice: events, approvals, payments,
                 holds, e-mails, support tickets (statuses as of the snapshot date)
8. outcomes      payment-reference duplicates, then exhaustive labelling of
                 delayed approvals, rework loops and overdue invoices
9. assembly      frozen, validated Pydantic records in a stable order

Same :class:`GenerationConfig` (incl. seed) -> identical logical dataset.
"""

from __future__ import annotations

import hashlib
import random
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from transmutiq.config.logging_config import get_logger
from transmutiq.data_generation.models import german_vat_check_digit, iban_is_valid
from transmutiq.data_generation.stage1 import reference as ref
from transmutiq.data_generation.stage1.communications import fmt_amount, fmt_date, render
from transmutiq.data_generation.stage1.config import GenerationConfig
from transmutiq.data_generation.stage1.identifiers import (
    corrupt_iban_checksum,
    make_bic,
    make_iban,
    make_vat_id,
)
from transmutiq.data_generation.stage1.models import (
    EU_COUNTRIES,
    Activity,
    Approval,
    ApprovalOutcome,
    CommunicationLink,
    CompanyProfile,
    Currency,
    Department,
    Email,
    EmailDirection,
    Employee,
    EmployeeRole,
    EntityType,
    ErrorCategory,
    EscalationStatus,
    EventOutcome,
    ExceptionCategory,
    GoodsReceipt,
    GoodsReceiptLineItem,
    GroundTruthRecord,
    InspectionStatus,
    Invoice,
    InvoiceApprovalStatus,
    InvoiceChannel,
    InvoiceFormat,
    InvoiceLineItem,
    InvoicePaymentStatus,
    Language,
    Payment,
    PaymentMethod,
    PaymentRecordStatus,
    POStatus,
    POType,
    ProcessEvent,
    ProcessingStatus,
    PurchaseOrder,
    PurchaseOrderLineItem,
    RiskClass,
    Severity,
    SourceSystem,
    Stage1Dataset,
    Supplier,
    SupplierCategory,
    SupplierMasterRecord,
    SupplierStatus,
    SupportTicket,
    TicketCategory,
    TicketChannel,
    TicketPriority,
    TicketStatus,
    money,
)
from transmutiq.data_generation.stage1.specs import CaughtIssue, DeliverySpec, InvoiceSpec, LineSpec

logger = get_logger("transmutiq.data_generation.stage1")

GENERATOR_VERSION = "1.0.0-stage1"
FX_TO_EUR = {"EUR": Decimal("1"), "CHF": Decimal("1.06"), "GBP": Decimal("1.17")}  # fixed, fictional
APPROVAL_L2_EUR = Decimal("10000")
APPROVAL_L3_EUR = Decimal("50000")
GOODS_APPROVAL_EUR = Decimal("25000")
ESCALATION_DAYS = 10
AP_MAILBOX = "rechnungseingang@nordwerk-gmbh.example"
AP_QUERIES = "kreditoren@nordwerk-gmbh.example"
MASTER_DATA_MAILBOX = "stammdaten@nordwerk-gmbh.example"
FOREIGN_VAT = {"AT": "0.20", "NL": "0.21", "FR": "0.20", "IT": "0.22", "PL": "0.23", "CZ": "0.21", "DK": "0.25"}

# Simulated as-is detection rates of the manual AP team (documented assumption).
BASELINE_CATCH_RATE: dict[ErrorCategory, float] = {
    ErrorCategory.DUPLICATE_INVOICE: 0.5,
    ErrorCategory.INCORRECT_VAT_RATE: 0.5,
    ErrorCategory.INCORRECT_VAT_AMOUNT: 0.35,
    ErrorCategory.MISSING_PURCHASE_ORDER: 1.0,
    ErrorCategory.GOODS_RECEIPT_DISCREPANCY: 0.6,
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH: 0.7,
    ErrorCategory.INVALID_IBAN: 0.4,
    ErrorCategory.INCORRECT_INVOICE_REFERENCE: 0.75,
    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION: 0.25,
    ErrorCategory.MISSING_GOODS_RECEIPT: 1.0,
    ErrorCategory.INCORRECT_LINE_ITEM_TOTALS: 0.3,
}
EXCEPTION_FOR: dict[ErrorCategory, ExceptionCategory] = {
    ErrorCategory.DUPLICATE_INVOICE: ExceptionCategory.DUPLICATE_SUSPECTED,
    ErrorCategory.INCORRECT_VAT_RATE: ExceptionCategory.VAT_ISSUE,
    ErrorCategory.INCORRECT_VAT_AMOUNT: ExceptionCategory.VAT_ISSUE,
    ErrorCategory.MISSING_PURCHASE_ORDER: ExceptionCategory.MISSING_PO,
    ErrorCategory.GOODS_RECEIPT_DISCREPANCY: ExceptionCategory.QUANTITY_VARIANCE,
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH: ExceptionCategory.PRICE_VARIANCE,
    ErrorCategory.INVALID_IBAN: ExceptionCategory.BANK_DETAILS_ISSUE,
    ErrorCategory.INCORRECT_INVOICE_REFERENCE: ExceptionCategory.PO_REFERENCE_INVALID,
    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION: ExceptionCategory.SUPPLIER_DATA_MISMATCH,
    ErrorCategory.MISSING_GOODS_RECEIPT: ExceptionCategory.MISSING_GOODS_RECEIPT,
    ErrorCategory.INCORRECT_LINE_ITEM_TOTALS: ExceptionCategory.CALCULATION_ERROR,
}
NEEDS_CORRECTION = {
    ErrorCategory.INCORRECT_VAT_RATE, ErrorCategory.INCORRECT_VAT_AMOUNT, ErrorCategory.GOODS_RECEIPT_DISCREPANCY,
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH, ErrorCategory.INVALID_IBAN, ErrorCategory.INCORRECT_INVOICE_REFERENCE,
    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION, ErrorCategory.INCORRECT_LINE_ITEM_TOTALS,
}
VARIANCE_NEEDS_APPROVAL = {
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH, ErrorCategory.GOODS_RECEIPT_DISCREPANCY,
    ErrorCategory.INCORRECT_LINE_ITEM_TOTALS, ErrorCategory.MISSING_GOODS_RECEIPT, ErrorCategory.MISSING_PURCHASE_ORDER,
}
SEVERITY: dict[ErrorCategory, Severity] = {
    ErrorCategory.DUPLICATE_INVOICE: Severity.HIGH,
    ErrorCategory.INCORRECT_VAT_RATE: Severity.HIGH,
    ErrorCategory.INCORRECT_VAT_AMOUNT: Severity.MEDIUM,
    ErrorCategory.MISSING_PURCHASE_ORDER: Severity.MEDIUM,
    ErrorCategory.GOODS_RECEIPT_DISCREPANCY: Severity.HIGH,
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH: Severity.MEDIUM,
    ErrorCategory.INVALID_IBAN: Severity.HIGH,
    ErrorCategory.MISSING_SUPPLIER_MASTER_DATA: Severity.MEDIUM,
    ErrorCategory.DELAYED_APPROVAL: Severity.MEDIUM,
    ErrorCategory.REWORK_LOOP: Severity.LOW,
    ErrorCategory.OVERDUE_INVOICE: Severity.MEDIUM,
    ErrorCategory.INCORRECT_INVOICE_REFERENCE: Severity.MEDIUM,
    ErrorCategory.DUPLICATE_PAYMENT_REFERENCE: Severity.HIGH,
    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION: Severity.HIGH,
    ErrorCategory.MISSING_GOODS_RECEIPT: Severity.HIGH,
    ErrorCategory.INCORRECT_LINE_ITEM_TOTALS: Severity.MEDIUM,
}
DETECTION_TARGET: dict[ErrorCategory, str] = {
    ErrorCategory.DUPLICATE_INVOICE: "stage6_exception_agent.duplicate_detection",
    ErrorCategory.INCORRECT_VAT_RATE: "stage6_exception_agent.vat_validation",
    ErrorCategory.INCORRECT_VAT_AMOUNT: "stage6_exception_agent.vat_validation",
    ErrorCategory.MISSING_PURCHASE_ORDER: "stage6_exception_agent.po_matching",
    ErrorCategory.GOODS_RECEIPT_DISCREPANCY: "stage6_exception_agent.goods_receipt_matching",
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH: "stage6_exception_agent.three_way_matching",
    ErrorCategory.INVALID_IBAN: "stage6_exception_agent.iban_validation",
    ErrorCategory.MISSING_SUPPLIER_MASTER_DATA: "stage2_silver.data_quality; stage6_exception_agent.supplier_master_check",
    ErrorCategory.DELAYED_APPROVAL: "stage3_process_discovery.approval_delays",
    ErrorCategory.REWORK_LOOP: "stage3_process_discovery.rework_loops",
    ErrorCategory.OVERDUE_INVOICE: "stage7_chatbot.overdue_invoices; stage4_prioritization.payment_kpis",
    ErrorCategory.INCORRECT_INVOICE_REFERENCE: "stage6_exception_agent.po_matching",
    ErrorCategory.DUPLICATE_PAYMENT_REFERENCE: "stage2_silver.uniqueness_checks; stage6_exception_agent.payment_controls",
    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION: "stage6_exception_agent.supplier_verification",
    ErrorCategory.MISSING_GOODS_RECEIPT: "stage6_exception_agent.goods_receipt_matching",
    ErrorCategory.INCORRECT_LINE_ITEM_TOTALS: "stage5_document_intelligence.arithmetic_check; stage6_exception_agent",
}
DETECTION_RULE: dict[ErrorCategory, str] = {
    ErrorCategory.DUPLICATE_INVOICE: "earlier invoice of same supplier with equal normalised invoice number, "
    "or equal gross amount and invoice date",
    ErrorCategory.INCORRECT_VAT_RATE: "vat_rate != expected rate (DE: 19%, DE catering: 7%, EU/non-EU foreign: 0%)",
    ErrorCategory.INCORRECT_VAT_AMOUNT: "vat_amount != round(net_amount * vat_rate, 2)",
    ErrorCategory.MISSING_PURCHASE_ORDER: "po_reference is empty",
    ErrorCategory.GOODS_RECEIPT_DISCREPANCY: "invoiced quantity > accepted quantity of the matched goods receipt line",
    ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH: "invoice unit price outside PO price +/- tolerance, or line without PO line",
    ErrorCategory.INVALID_IBAN: "IBAN fails ISO 13616 length/mod-97 validation",
    ErrorCategory.MISSING_SUPPLIER_MASTER_DATA: "vendor master lacks VAT ID, IBAN, payment terms or (foreign) BIC",
    ErrorCategory.DELAYED_APPROVAL: "approval step open longer than the approval SLA",
    ErrorCategory.REWORK_LOOP: "case contains 'Invoice validated' more than once",
    ErrorCategory.OVERDUE_INVOICE: "paid after due_date, or unpaid and due_date before snapshot_date",
    ErrorCategory.INCORRECT_INVOICE_REFERENCE: "po_reference not an existing PO of the same supplier",
    ErrorCategory.DUPLICATE_PAYMENT_REFERENCE: "payment_reference used by an earlier payment",
    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION: "invoice name/VAT ID/IBAN differs from vendor master, or vendor "
    "master IBAN differs from the supplier's registered IBAN",
    ErrorCategory.MISSING_GOODS_RECEIPT: "goods PO invoice whose delivery note has no goods receipt",
    ErrorCategory.INCORRECT_LINE_ITEM_TOTALS: "line net != round(quantity * unit_price, 2), or header net != sum of lines",
}

CATEGORY_COST_CENTERS: dict[SupplierCategory, list[str]] = {
    SupplierCategory.RAW_MATERIALS: ["CC-1100", "CC-1400"],
    SupplierCategory.COMPONENTS: ["CC-1100", "CC-1400", "CC-1300"],
    SupplierCategory.MRO: ["CC-1200"],
    SupplierCategory.PACKAGING: ["CC-2100"],
    SupplierCategory.OFFICE_SUPPLIES: ["CC-4000"],
    SupplierCategory.CATERING: ["CC-4000"],
    SupplierCategory.LOGISTICS: ["CC-2100"],
    SupplierCategory.IT_SERVICES: ["CC-4300"],
    SupplierCategory.ENERGY: ["CC-1100", "CC-1200"],
    SupplierCategory.FACILITY_SERVICES: ["CC-4000", "CC-1200"],
}
COST_CENTER_DEPARTMENT = {
    "CC-1100": "DEP-OPS", "CC-1200": "DEP-OPS", "CC-1300": "DEP-OPS", "CC-1400": "DEP-OPS",
    "CC-2100": "DEP-WH", "CC-4000": "DEP-FIN", "CC-4300": "DEP-FIN",
}
BOTTLENECK_COST_CENTER = "CC-1200"  # maintenance: the approver is rarely at a desk


class _Cutoff(Exception):
    """Raised when the simulation reaches the snapshot date."""


def ascii_fold(text: str) -> str:
    text = text.replace("ß", "ss").replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue")
    text = text.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", ascii_fold(text).lower()).strip("-")


def normalise_invoice_number(number: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", number.upper())


def expected_vat_rate(country: str, category: SupplierCategory) -> Decimal:
    """German VAT logic used by the dataset (documented simplification)."""
    if country == "DE":
        return Decimal("0.07") if category is SupplierCategory.CATERING else Decimal("0.19")
    return Decimal("0.00")  # EU: reverse charge (§13b UStG); non-EU: import, no German VAT on invoice


def is_payment_run_day(d: date) -> bool:
    return d.weekday() in (1, 4)  # Tuesday and Friday


def payment_run_id(d: date) -> str:
    start = date(d.year, 1, 1)
    count = sum(1 for n in range((d - start).days + 1) if is_payment_run_day(start + timedelta(days=n)))
    return f"PR-{d.year}-{count:03d}"


@dataclass
class _Person:
    employee_id: str | None
    name: str
    address: str
    role_label: str
    department_id: str | None = None


@dataclass
class _ApprovalDraft:
    spec: InvoiceSpec
    employee: Employee
    level: int
    step: int
    assigned_at: datetime
    decided_at: datetime | None
    outcome: ApprovalOutcome
    comments: str | None
    escalation: EscalationStatus
    escalated_to: str | None = None
    planted_delay: bool = False
    approval_id: str = ""


@dataclass
class _PaymentDraft:
    spec: InvoiceSpec
    scheduled_date: date
    run_date: date
    amount: Decimal
    discount: Decimal
    status: PaymentRecordStatus
    iban_used: str
    payment_id: str = ""
    reference: str = ""


@dataclass
class _MailDraft:
    timestamp: datetime
    direction: EmailDirection
    sender: _Person
    recipient: _Person
    scenario: str
    category: Any
    subject: str
    body: str
    language: Language
    department_id: str | None
    supplier_id: str | None
    invoice_id: str | None
    true_supplier_id: str | None
    true_invoice_id: str | None
    thread_key: str
    attachment: str | None = None


@dataclass
class _TicketDraft:
    created_at: datetime
    category: TicketCategory
    priority: TicketPriority
    channel: TicketChannel
    requester_name: str
    subject: str
    description: str
    resolution: str | None
    resolve_after: timedelta | None
    department_id: str
    assigned_employee_id: str
    invoice_id: str | None
    supplier_id: str | None
    true_invoice_id: str | None
    true_supplier_id: str | None
    scenario: str
    open_status: TicketStatus = TicketStatus.IN_PROGRESS


@dataclass
class _SimResult:
    events: list[dict[str, Any]] = field(default_factory=list)
    processing_status: ProcessingStatus = ProcessingStatus.RECEIVED
    approval_status: InvoiceApprovalStatus = InvoiceApprovalStatus.NOT_REQUIRED
    payment_status: InvoicePaymentStatus = InvoicePaymentStatus.UNPAID
    hold_reason: ExceptionCategory | None = None
    posting_date: date | None = None
    payment_date: date | None = None
    on_hold_since: datetime | None = None


class Stage1Generator:
    """Reproducible generator of the complete Stage 1 NordWerk GmbH dataset."""

    def __init__(self, config: GenerationConfig | None = None) -> None:
        self.cfg = config or GenerationConfig()
        self.snapshot = self.cfg.snapshot_date
        self.snap_end = datetime.combine(self.snapshot, time(23, 59, 59))
        self._labels: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ utils
    def _rng(self, *names: object) -> random.Random:
        return random.Random("transmutiq-stage1:" + ":".join(str(n) for n in (self.cfg.seed, *names)))

    def _sample_date(self, rng: random.Random, start: date, end: date) -> date:
        """Date in [start, end] following the seasonal month weights."""
        if end <= start:
            return start
        days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        weights = [ref.MONTH_WEIGHTS[d.month - 1] for d in days]
        return rng.choices(days, weights=weights)[0]

    @staticmethod
    def _work_time(rng: random.Random, dt: datetime) -> datetime:
        """Move a human activity into business hours (Mon-Fri, 07:30-17:30)."""
        if dt.hour < 7 or (dt.hour == 7 and dt.minute < 30):
            dt = dt.replace(hour=rng.randint(7, 9), minute=rng.randint(30, 59) if dt.hour == 7 else rng.randint(0, 59))
        elif dt.hour >= 18 or (dt.hour == 17 and dt.minute > 30):
            dt = datetime.combine(dt.date() + timedelta(days=1), time(rng.randint(8, 9), rng.randint(0, 59)))
        while dt.weekday() >= 5:
            dt = datetime.combine(dt.date() + timedelta(days=1), time(rng.randint(8, 9), rng.randint(0, 59)))
        return dt

    @staticmethod
    def _shift_back(rng: random.Random, dt: datetime, floor: datetime) -> datetime:
        """Move a decision outside business hours back to the previous working afternoon (never before floor)."""
        cand = dt
        if cand.hour >= 18:
            cand = cand.replace(hour=rng.randint(15, 17), minute=rng.randint(0, 59))
        elif cand.hour < 7:
            cand = datetime.combine(cand.date() - timedelta(days=1), time(rng.randint(15, 17), rng.randint(0, 59)))
        while cand.weekday() >= 5:
            cand = datetime.combine(cand.date() - timedelta(days=1), time(rng.randint(14, 17), rng.randint(0, 59)))
        return cand if cand > floor + timedelta(minutes=10) else dt

    def _at(self, rng: random.Random, d: date, start: int = 8, end: int = 17) -> datetime:
        return datetime.combine(d, time(rng.randint(start, end - 1), rng.randint(0, 59)))

    @staticmethod
    def _distribute(rng: random.Random, total: int, n: int, minimum: int = 1, cap: int | None = None,
                    weights: list[float] | None = None) -> list[int]:
        counts = [minimum] * n
        remaining = total - minimum * n
        if remaining < 0:
            raise ValueError("cannot distribute: total smaller than minimum allocation")
        weights = weights or [1.0] * n
        while remaining > 0:
            eligible = [i for i in range(n) if cap is None or counts[i] < cap]
            if not eligible:
                raise ValueError("cannot distribute: all buckets at capacity")
            i = rng.choices(eligible, weights=[weights[j] for j in eligible])[0]
            counts[i] += 1
            remaining -= 1
        return counts

    def _label(self, category: ErrorCategory, entity_type: EntityType, entity_id: str, related: list[str],
               description: str, method: str, fields: list[str], *, planted: bool = True,
               expected: object = None, actual: object = None, severity: Severity | None = None,
               baseline: bool | None = None) -> dict[str, Any]:
        label = {
            "gt_id": f"GT-{len(self._labels) + 1:05d}",
            "error_category": category,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "related_entity_ids": related,
            "description": description,
            "expected_detection_target": DETECTION_TARGET[category],
            "detection_rule": DETECTION_RULE[category],
            "severity": severity or SEVERITY[category],
            "planted": planted,
            "injection_method": method,
            "relevant_fields": fields,
            "independently_detectable": True,
            "interacts_with": [],
            "expected_value": None if expected in (None, "") else str(expected),
            "actual_value": None if actual in (None, "") else str(actual),
            "baseline_detected": baseline,
        }
        self._labels.append(label)
        return label

    # ============================================================ generate
    def generate(self) -> Stage1Dataset:
        self._labels = []
        self._emails: list[_MailDraft] = []
        self._tickets: list[_TicketDraft] = []
        self._organisation()
        self._suppliers()
        self._purchasing_and_invoices()
        self._duplicates()
        self._assign_invoice_ids()
        self._plant_errors()
        self._simulate_all()
        dataset = self._assemble()
        logger.info("Generated Stage 1 dataset (seed=%d): %s", self.cfg.seed, dataset.operational_counts())
        return dataset

    # ======================================================= organisation
    def _organisation(self) -> None:
        rng = self._rng("organisation")
        c = ref.COMPANY
        first8 = c["vat_id_first8"]
        self.company = CompanyProfile(
            company_id=c["company_id"], legal_name=c["legal_name"], legal_form=c["legal_form"], street=c["street"],
            postal_code=c["postal_code"], city=c["city"], country=c["country"],
            vat_id=f"DE{first8}{german_vat_check_digit(first8)}", commercial_register=c["commercial_register"],
            industry_code=c["industry_code"], industry_description=c["industry_description"],
            founded_year=c["founded_year"], employees_total=c["employees_total"], base_currency=Currency.EUR,
            email_domain=c["email_domain"], data_period_start=self.cfg.period_start,
            data_period_end=self.cfg.period_end, snapshot_date=self.snapshot,
            disclaimer="Fictional company. All records are synthetic and do not describe a real business.",
        )
        R = EmployeeRole
        core: list[tuple[R, str, str]] = [
            (R.CFO, "DEP-FIN", "Kaufmännische Geschäftsführung (CFO)"),
            (R.HEAD_OF_FINANCE, "DEP-FIN", "Leitung Finanzen und Controlling"),
            (R.CONTROLLER, "DEP-FIN", "Controller/in"),
            (R.AP_TEAM_LEAD, "DEP-AP", "Teamleitung Kreditorenbuchhaltung"),
            (R.AP_CLERK, "DEP-AP", "Sachbearbeiter/in Kreditorenbuchhaltung"),
            (R.AP_CLERK, "DEP-AP", "Sachbearbeiter/in Kreditorenbuchhaltung"),
            (R.AP_CLERK, "DEP-AP", "Sachbearbeiter/in Kreditorenbuchhaltung"),
            (R.PROCUREMENT_MANAGER, "DEP-PRC", "Leitung Einkauf"),
            (R.BUYER, "DEP-PRC", "Einkäufer/in"),
            (R.BUYER, "DEP-PRC", "Einkäufer/in"),
            (R.WAREHOUSE_LEAD, "DEP-WH", "Leitung Wareneingang und Lager"),
            (R.WAREHOUSE_CLERK, "DEP-WH", "Lagerist/in Wareneingang"),
            (R.WAREHOUSE_CLERK, "DEP-WH", "Lagerist/in Wareneingang"),
            (R.PLANT_MANAGER, "DEP-OPS", "Werksleitung"),
            (R.COST_CENTER_MANAGER, "DEP-OPS", "Kostenstellenverantwortliche/r Produktion"),
            (R.COST_CENTER_MANAGER, "DEP-OPS", "Kostenstellenverantwortliche/r Instandhaltung"),
            (R.COST_CENTER_MANAGER, "DEP-OPS", "Kostenstellenverantwortliche/r Qualitätssicherung"),
            (R.PRODUCTION_PLANNER, "DEP-OPS", "Produktionsplaner/in"),
        ]
        extras: list[tuple[R, str, str]] = [
            (R.AP_CLERK, "DEP-AP", "Sachbearbeiter/in Kreditorenbuchhaltung"),
            (R.AP_CLERK, "DEP-AP", "Sachbearbeiter/in Kreditorenbuchhaltung"),
            (R.BUYER, "DEP-PRC", "Einkäufer/in"),
            (R.WAREHOUSE_CLERK, "DEP-WH", "Lagerist/in Wareneingang"),
            (R.COST_CENTER_MANAGER, "DEP-OPS", "Kostenstellenverantwortliche/r Montage"),
            (R.AP_CLERK, "DEP-AP", "Sachbearbeiter/in Kreditorenbuchhaltung"),
            (R.BUYER, "DEP-PRC", "Einkäufer/in"),
            (R.WAREHOUSE_CLERK, "DEP-WH", "Lagerist/in Wareneingang"),
            (R.PRODUCTION_PLANNER, "DEP-OPS", "Produktionsplaner/in"),
            (R.CONTROLLER, "DEP-FIN", "Controller/in"),
            (R.AP_CLERK, "DEP-AP", "Sachbearbeiter/in Kreditorenbuchhaltung"),
            (R.PRODUCTION_PLANNER, "DEP-OPS", "Produktionsplaner/in"),
        ]
        roles = list(core)
        i = 0
        while len(roles) < self.cfg.employees:
            roles.append(extras[i % len(extras)])
            i += 1
        names: set[tuple[str, str]] = set()
        drafts: list[dict[str, Any]] = []
        for n, (role, dep, title) in enumerate(roles):
            while True:
                pair = (rng.choice(ref.FIRST_NAMES), rng.choice(ref.LAST_NAMES))
                if pair not in names:
                    names.add(pair)
                    break
            drafts.append({"employee_id": f"EMP-{n + 1:04d}", "first_name": pair[0], "last_name": pair[1],
                           "role": role, "department_id": dep, "job_title": title})
        by_role: dict[R, list[dict[str, Any]]] = defaultdict(list)
        for d in drafts:
            by_role[d["role"]].append(d)
        first = {r: by_role[r][0]["employee_id"] for r in by_role}
        manager_of = {
            R.CFO: None, R.HEAD_OF_FINANCE: first[R.CFO], R.CONTROLLER: first[R.HEAD_OF_FINANCE],
            R.AP_TEAM_LEAD: first[R.HEAD_OF_FINANCE], R.AP_CLERK: first[R.AP_TEAM_LEAD],
            R.PROCUREMENT_MANAGER: first[R.CFO], R.BUYER: first[R.PROCUREMENT_MANAGER],
            R.WAREHOUSE_LEAD: first[R.PLANT_MANAGER], R.WAREHOUSE_CLERK: first[R.WAREHOUSE_LEAD],
            R.PLANT_MANAGER: first[R.CFO], R.COST_CENTER_MANAGER: first[R.PLANT_MANAGER],
            R.PRODUCTION_PLANNER: first[R.PLANT_MANAGER],
        }
        limits = {R.CFO: (3, "1000000.00"), R.HEAD_OF_FINANCE: (2, "50000.00"), R.PLANT_MANAGER: (1, "25000.00"),
                  R.COST_CENTER_MANAGER: (1, "10000.00"), R.WAREHOUSE_LEAD: (1, "10000.00"),
                  R.PROCUREMENT_MANAGER: (1, "10000.00")}
        self.employees: list[Employee] = []
        for n, d in enumerate(drafts):
            level, limit = limits.get(d["role"], (0, None))
            self.employees.append(Employee(
                **d,
                email=f"{slug(d['first_name']).replace('-', '')}.{slug(d['last_name']).replace('-', '')}@{c['email_domain']}",
                phone=f"+49 421 5550-{100 + n}",
                manager_id=manager_of[d["role"]] if manager_of[d["role"]] != d["employee_id"] else None,
                approval_level=level,
                approval_limit_eur=Decimal(limit) if limit else None,
                hire_date=date(rng.randint(2004, 2024), rng.randint(1, 12), rng.randint(1, 28)),
                is_active=True,
                location="Bremen",
            ))
        self.emp = {e.employee_id: e for e in self.employees}
        self.role_members: dict[R, list[Employee]] = defaultdict(list)
        for e in self.employees:
            self.role_members[e.role].append(e)
        ccms = self.role_members[R.COST_CENTER_MANAGER]
        self.cost_center_approver = {
            "CC-1100": ccms[0], "CC-1200": ccms[1 % len(ccms)], "CC-1300": ccms[2 % len(ccms)],
            "CC-1400": ccms[3] if len(ccms) > 3 else ccms[0],
            "CC-2100": self.role_members[R.WAREHOUSE_LEAD][0],
            "CC-4000": self.role_members[R.PROCUREMENT_MANAGER][0],
            "CC-4300": self.role_members[R.PROCUREMENT_MANAGER][0],
        }
        self.cost_center_requesters = {
            "CC-1100": [ccms[0]] + self.role_members[R.PRODUCTION_PLANNER],
            "CC-1200": [ccms[1 % len(ccms)]],
            "CC-1300": [ccms[2 % len(ccms)]],
            "CC-1400": [self.cost_center_approver["CC-1400"]] + self.role_members[R.PRODUCTION_PLANNER],
            "CC-2100": self.role_members[R.WAREHOUSE_LEAD] + self.role_members[R.WAREHOUSE_CLERK],
            "CC-4000": self.role_members[R.CONTROLLER] + self.role_members[R.PROCUREMENT_MANAGER],
            "CC-4300": self.role_members[R.CONTROLLER],
        }
        heads = {"DEP-AP": first[R.AP_TEAM_LEAD], "DEP-PRC": first[R.PROCUREMENT_MANAGER],
                 "DEP-WH": first[R.WAREHOUSE_LEAD], "DEP-FIN": first[R.HEAD_OF_FINANCE], "DEP-OPS": first[R.PLANT_MANAGER]}
        self.departments = [
            Department(department_id="DEP-AP", name="Accounts Payable", name_de="Kreditorenbuchhaltung",
                       cost_center="CC-4100", head_employee_id=heads["DEP-AP"], location="Bremen, Verwaltung"),
            Department(department_id="DEP-PRC", name="Procurement", name_de="Einkauf",
                       cost_center="CC-4200", head_employee_id=heads["DEP-PRC"], location="Bremen, Verwaltung"),
            Department(department_id="DEP-WH", name="Receiving and Warehouse", name_de="Wareneingang und Lager",
                       cost_center="CC-2100", head_employee_id=heads["DEP-WH"], location="Bremen, Halle 4"),
            Department(department_id="DEP-FIN", name="Finance Management", name_de="Finanzen und Controlling",
                       cost_center="CC-4000", head_employee_id=heads["DEP-FIN"], location="Bremen, Verwaltung"),
            Department(department_id="DEP-OPS", name="Operations", name_de="Produktion und Instandhaltung",
                       cost_center="CC-1100", head_employee_id=heads["DEP-OPS"], location="Bremen, Werk 1"),
        ]

    def _person(self, e: Employee) -> _Person:
        return _Person(e.employee_id, f"{e.first_name} {e.last_name}", e.email, e.job_title, e.department_id)

    # ========================================================== suppliers
    def _suppliers(self) -> None:
        rng = self._rng("suppliers")
        n = self.cfg.suppliers
        n_dom = round(n * self.cfg.domestic_supplier_share)
        foreign_countries = [c for c, _ in ref.FOREIGN_COUNTRY_WEIGHTS]
        foreign_weights = [w for _, w in ref.FOREIGN_COUNTRY_WEIGHTS]
        all_cats = list(ref.CATEGORY_WEIGHTS)
        cat_weights = [ref.CATEGORY_WEIGHTS[c] for c in all_cats]
        foreign_cats = [SupplierCategory.COMPONENTS, SupplierCategory.RAW_MATERIALS, SupplierCategory.LOGISTICS,
                        SupplierCategory.PACKAGING, SupplierCategory.MRO, SupplierCategory.IT_SERVICES]
        used_names: set[str] = set()
        used_ibans: set[str] = set()
        used_vats: set[str] = set()
        self.suppliers: list[Supplier] = []
        self.supplier_meta: dict[str, dict[str, Any]] = {}
        terms_codes = [t for t, _ in ref.PAYMENT_TERMS_WEIGHTS]
        terms_weights = [w for _, w in ref.PAYMENT_TERMS_WEIGHTS]
        for i in range(n):
            domestic = i < n_dom
            country = "DE" if domestic else rng.choices(foreign_countries, foreign_weights)[0]
            if domestic and i < len(all_cats):
                category = all_cats[i]  # every category has at least one domestic supplier
            elif domestic:
                category = rng.choices(all_cats, cat_weights)[0]
            else:
                category = rng.choice(foreign_cats)
            legal_form = rng.choice(ref.COUNTRY_LEGAL_FORMS[country])
            for _ in range(200):
                if domestic:
                    prefix = rng.choice(ref.NAME_PREFIXES)
                    stem = rng.choice(ref.SUPPLIER_STEMS[category])
                else:
                    prefix = rng.choice(ref.FOREIGN_PREFIXES)
                    stem = rng.choice(ref.FOREIGN_STEMS[country])
                base_name = f"{prefix} {stem}"
                if base_name not in used_names:
                    used_names.add(base_name)
                    break
            else:  # pragma: no cover - only with absurd supplier counts
                base_name = f"{prefix} {stem} {i}"
            legal_name = f"{base_name} {legal_form}"
            trading_name = prefix if domestic and rng.random() < 0.25 and "&" not in prefix else None
            city, plzs, streets = rng.choice(ref.CITIES[country])
            number = rng.randint(1, 180)
            street_name = rng.choice(streets)
            street = f"{number} {street_name}" if country in {"FR", "GB"} else f"{street_name} {number}"
            bank_name, bic_prefix = rng.choice(ref.BANKS[country])
            while True:
                iban = make_iban(rng, country, bic_prefix)
                if iban not in used_ibans:
                    used_ibans.add(iban)
                    break
            while True:
                vat_id = make_vat_id(rng, country)
                if vat_id not in used_vats:
                    used_vats.add(vat_id)
                    break
            if domestic:
                terms = rng.choices(terms_codes, terms_weights)[0]
            else:
                terms = rng.choice(["NET30", "NET45", "NET60"])
            _, _, days, pct, disc_days = ref.PAYMENT_TERMS[terms]
            if domestic:
                contact = f"{rng.choice(ref.FIRST_NAMES)} {rng.choice(ref.LAST_NAMES)}"
                risk = rng.choices(list(RiskClass), [72, 22, 6])[0]
            else:
                contact = rng.choice(ref.FOREIGN_CONTACT_NAMES[country])
                risk = rng.choices(list(RiskClass), [50, 35, 15])[0]
            domain = f"{slug(base_name)}.example"
            status = SupplierStatus.ACTIVE
            if i >= len(all_cats):
                status = rng.choices(list(SupplierStatus), [90, 6, 4])[0]
            if rng.random() < 0.12 and i >= len(all_cats):
                created = self.cfg.period_start + timedelta(days=rng.randint(0, 300))
            else:
                created = date(2012, 1, 1) + timedelta(days=rng.randint(0, (self.cfg.period_start - date(2012, 1, 1)).days - 1))
            lang = Language.DE if country in {"DE", "AT", "CH"} else Language.EN
            phone_cc = {"DE": "+49", "AT": "+43", "NL": "+31", "FR": "+33", "IT": "+39", "PL": "+48", "CZ": "+420",
                        "DK": "+45", "CH": "+41", "GB": "+44"}[country]
            supplier = Supplier(
                supplier_id=f"SUP-{i + 1:04d}", legal_name=legal_name, trading_name=trading_name,
                legal_form=legal_form, street=street, postal_code=rng.choice(plzs), city=city, country=country,
                is_domestic=domestic, vat_id=vat_id, iban=iban, bic=make_bic(rng, country, bic_prefix),
                bank_name=bank_name, currency=Currency(ref.COUNTRY_CURRENCY.get(country, "EUR")),
                payment_terms_code=terms, payment_terms_days=days, discount_percent=pct, discount_days=disc_days,
                category=category, status=status, risk_class=risk, created_date=created, contact_name=contact,
                contact_email=f"{slug(contact).replace('-', '.')}@{domain}",
                contact_phone=f"{phone_cc} {rng.randint(20, 899)} {rng.randint(100000, 999999)}",
                preferred_language=lang,
            )
            self.suppliers.append(supplier)
            fmt_pref = self._format_preference(rng, country)
            self.supplier_meta[supplier.supplier_id] = {
                "domain": domain,
                "billing_address": f"{'buchhaltung' if lang is Language.DE else 'accounts'}@{domain}",
                "format": fmt_pref,
                "number_style": rng.choice([0, 1, 2, 3]) if domestic else rng.choice([4, 5]),
                "seq": rng.randint(100, 900),
                "size": min(rng.paretovariate(1.4), 12.0),
                "clerk_index": rng.randint(0, 99),
                "dn_seq": rng.randint(1000, 8000),
            }
        self.sup = {s.supplier_id: s for s in self.suppliers}
        # master data overrides set by planting: supplier_id -> dict
        self.master_overrides: dict[str, dict[str, Any]] = defaultdict(dict)

    @staticmethod
    def _format_preference(rng: random.Random, country: str) -> InvoiceFormat:
        if country == "DE":
            return rng.choices(list(InvoiceFormat), [38, 20, 30, 12])[0]
        if country == "FR":
            return InvoiceFormat.ZUGFERD
        return rng.choices([InvoiceFormat.PDF, InvoiceFormat.SCAN, InvoiceFormat.ZUGFERD], [70, 15, 15])[0]

    # ========================================================= purchasing
    def _purchasing_and_invoices(self) -> None:
        cfg = self.cfg
        rng = self._rng("purchasing")
        active = [s for s in self.suppliers if s.status is SupplierStatus.ACTIVE]
        goods_pool = [s for s in active if s.category in ref.GOODS_CATEGORIES]
        service_pool = [s for s in active if s.category in ref.SERVICE_CATEGORIES]
        n_goods = cfg.n_goods_pos
        n_service = cfg.purchase_orders - n_goods
        n_missing_gr = cfg.n_planted(ErrorCategory.MISSING_GOODS_RECEIPT)
        n_missing_po = cfg.n_planted(ErrorCategory.MISSING_PURCHASE_ORDER)
        self.n_nopo_standalone = (n_missing_po + 1) // 2
        self.n_nopo_blanked = n_missing_po - self.n_nopo_standalone
        self.n_duplicates = cfg.n_planted(ErrorCategory.DUPLICATE_INVOICE)
        n_service_invoices = (cfg.invoices - cfg.goods_receipts - n_missing_gr - self.n_nopo_standalone
                              - self.n_duplicates)
        span = (self.snapshot - cfg.period_start).days

        deliveries_per_po = self._distribute(rng, cfg.goods_receipts, n_goods, 1, 4)
        missing_gr_pos = set(rng.sample(range(n_goods), min(n_missing_gr, n_goods)))
        cap = max(1, (span - 40) // 30)
        if n_service_invoices > cap * n_service:
            raise ValueError("too many service invoices for the date range; add purchase orders or reduce invoices")
        service_weights = []
        po_drafts: list[dict[str, Any]] = []
        for i in range(n_goods):
            k = deliveries_per_po[i] + (1 if i in missing_gr_pos else 0)
            po_drafts.append({"type": POType.GOODS, "k": k, "missing_gr": i in missing_gr_pos})
        service_suppliers = []
        for _ in range(n_service):
            s = rng.choices(service_pool, [self.supplier_meta[x.supplier_id]["size"] for x in service_pool])[0]
            service_suppliers.append(s)
            monthly = s.category in (SupplierCategory.ENERGY, SupplierCategory.FACILITY_SERVICES,
                                     SupplierCategory.IT_SERVICES)
            service_weights.append(3.0 if monthly else 1.0)
        service_counts = self._distribute(rng, n_service_invoices, n_service, 1, cap, service_weights)
        for s, k in zip(service_suppliers, service_counts, strict=True):
            po_drafts.append({"type": POType.SERVICES, "k": k, "supplier": s})

        # choose suppliers and dates: the first delivery / first service invoice follows the
        # seasonal month weights; the PO order date is derived backwards from it.
        for d in po_drafts:
            if d["type"] is POType.GOODS:
                latest = self.snapshot - timedelta(days=2 + 12 * (d["k"] - 1))
                for _ in range(500):
                    s = rng.choices(goods_pool, [self.supplier_meta[x.supplier_id]["size"] for x in goods_pool])[0]
                    earliest = max(cfg.period_start, s.created_date) + timedelta(days=8)
                    if earliest <= latest:
                        break
                d["supplier"] = s
                d["first_event"] = self._sample_date(rng, earliest, latest)
                lag = min(rng.randint(5, 20), (d["first_event"] - max(cfg.period_start, s.created_date)).days)
                d["order_date"] = d["first_event"] - timedelta(days=lag)
            else:
                s = d["supplier"]
                latest = self.snapshot - timedelta(days=1 + 30 * (d["k"] - 1))
                earliest = max(cfg.period_start, s.created_date) + timedelta(days=28)
                if earliest > latest:
                    earliest = min(cfg.period_start + timedelta(days=28), latest)
                d["first_event"] = self._sample_date(rng, earliest, latest)
                d["order_date"] = max(cfg.period_start, d["first_event"] - timedelta(days=28))
        po_drafts.sort(key=lambda d: (d["order_date"], d["supplier"].supplier_id))

        self.purchase_orders: list[PurchaseOrder] = []
        self.po_lines: dict[str, list[PurchaseOrderLineItem]] = {}
        self.deliveries: list[DeliverySpec] = []
        self.specs: list[InvoiceSpec] = []
        buyers = self.role_members[EmployeeRole.BUYER]
        material_numbers: dict[str, str] = {}
        po_number = 4500012000
        for idx, d in enumerate(po_drafts):
            s: Supplier = d["supplier"]
            po_id = f"PO-{idx + 1:06d}"
            po_number += rng.randint(3, 17)
            cost_center = rng.choice(CATEGORY_COST_CENTERS[s.category])
            requester = rng.choice(self.cost_center_requesters[cost_center])
            vat_rate = expected_vat_rate(s.country, s.category)
            catalog = ref.ITEM_CATALOG[s.category]
            n_lines = min(len(catalog), rng.choices([1, 2, 3, 4], [40, 30, 20, 10])[0])
            if d["type"] is POType.SERVICES:
                n_lines = min(n_lines, 2)
            items = rng.sample(catalog, n_lines)
            k = d["k"]
            per_invoice_qty: list[list[Decimal]] = []
            line_models: list[PurchaseOrderLineItem] = []
            for ln, (desc, unit, (plo, phi), (qlo, qhi)) in enumerate(items, start=1):
                price = Decimal(rng.randint(int(plo) * 100, int(phi) * 100)) / 100
                if d["type"] is POType.GOODS:
                    qty = Decimal(max(rng.randint(qlo, qhi), k))
                else:
                    if unit in ("Monat", "Pauschal"):
                        qtys = [Decimal(rng.randint(qlo, qhi))] * k
                    else:
                        qtys = [Decimal(rng.randint(qlo, qhi)) for _ in range(k)]
                    per_invoice_qty.append(qtys)
                    qty = sum(qtys, Decimal(0))
                net = money(qty * price)
                vat = money(net * vat_rate)
                mat = material_numbers.setdefault(desc, f"MAT-{10001 + len(material_numbers):05d}")
                line_models.append(PurchaseOrderLineItem(
                    po_line_id=f"{po_id}-L{ln:02d}", po_id=po_id, line_number=ln, material_number=mat,
                    description=desc, quantity=qty, unit=unit, unit_price=price, net_amount=net, vat_rate=vat_rate,
                    vat_amount=vat, gross_amount=net + vat,
                ))
            net_total = sum((ln_.net_amount for ln_ in line_models), Decimal(0))
            vat_total = sum((ln_.vat_amount for ln_ in line_models), Decimal(0))
            order_date: date = d["order_date"]
            first_desc = line_models[0].description
            po = PurchaseOrder(
                po_id=po_id, po_number=str(po_number), supplier_id=s.supplier_id, po_type=d["type"],
                order_date=order_date, expected_delivery_date=order_date + timedelta(days=rng.randint(5, 25)),
                currency=s.currency, net_amount=net_total, vat_amount=vat_total, gross_amount=net_total + vat_total,
                buyer_employee_id=rng.choice(buyers).employee_id, requester_employee_id=requester.employee_id,
                department_id=COST_CENTER_DEPARTMENT[cost_center], cost_center=cost_center,
                payment_terms_code=s.payment_terms_code, status=POStatus.OPEN,  # final status set in assembly
                description=(first_desc if n_lines == 1 else f"{first_desc} u. a.")
                if d["type"] is POType.GOODS else f"Rahmenbestellung {first_desc}",
            )
            self.purchase_orders.append(po)
            self.po_lines[po_id] = line_models
            if d["type"] is POType.GOODS:
                self._goods_deliveries(rng, po, line_models, k, d["missing_gr"], d["first_event"])
            else:
                self._service_invoices(rng, po, line_models, per_invoice_qty, d["first_event"])
        self.po_by_id = {p.po_id: p for p in self.purchase_orders}
        self.po_by_number = {p.po_number: p for p in self.purchase_orders}

        # planted standalone invoices without any purchase order (maverick buying)
        nopo_rng = self._rng("nopo")
        for _ in range(self.n_nopo_standalone):
            s = nopo_rng.choice([x for x in active if x.created_date < self.snapshot - timedelta(days=60)])
            inv_date = self._sample_date(nopo_rng, max(cfg.period_start, s.created_date), self.snapshot - timedelta(days=20))
            items = nopo_rng.sample(ref.ITEM_CATALOG[s.category], 1)
            rate = expected_vat_rate(s.country, s.category)
            lines = []
            for desc, unit, (plo, phi), (qlo, qhi) in items:
                lines.append(LineSpec(desc, unit, Decimal(max(1, nopo_rng.randint(qlo, max(qlo, qhi // 3)))),
                                      Decimal(nopo_rng.randint(int(plo) * 100, int(phi) * 100)) / 100, rate))
            spec = self._new_spec(nopo_rng, "nopo", s, None, None, inv_date, lines,
                                  nopo_rng.choice(CATEGORY_COST_CENTERS[s.category]))
            spec.special = "missing_po"
            self.specs.append(spec)

        # assign supplier invoice numbers chronologically per supplier
        by_supplier: dict[str, list[InvoiceSpec]] = defaultdict(list)
        for spec in self.specs:
            by_supplier[spec.supplier.supplier_id].append(spec)
        for sid in sorted(by_supplier):
            meta = self.supplier_meta[sid]
            for spec in sorted(by_supplier[sid], key=lambda x: (x.invoice_date, x.po.po_id if x.po else "",
                                                                 x.delivery_note_reference or "")):
                meta["seq"] += 1 + self._rng("numbers", sid, meta["seq"]).randint(0, 14)
                spec.number = self._invoice_number(meta["number_style"], spec.invoice_date, meta["seq"])

    @staticmethod
    def _invoice_number(style: int, d: date, seq: int) -> str:
        if style == 0:
            return f"RE-{d.year}-{seq:05d}"
        if style == 1:
            return f"{d.year}/{seq:04d}"
        if style == 2:
            return f"R{d.year % 100:02d}{seq:05d}"
        if style == 3:
            return f"{seq + 100000:06d}"
        if style == 4:
            return f"INV-{d.year}-{seq:04d}"
        return f"FA{d.year}-{seq:05d}"

    def _goods_deliveries(self, rng: random.Random, po: PurchaseOrder, lines: list[PurchaseOrderLineItem], k: int,
                          last_missing: bool, first_receipt: date) -> None:
        splits: dict[int, list[Decimal]] = {}
        for line in lines:
            q = int(line.quantity)
            if k == 1:
                splits[line.line_number] = [Decimal(q)]
            else:
                cuts = sorted(rng.sample(range(1, q), k - 1))
                bounds = [0, *cuts, q]
                splits[line.line_number] = [Decimal(bounds[j + 1] - bounds[j]) for j in range(k)]
        receipt = first_receipt
        meta = self.supplier_meta[po.supplier_id]
        for j in range(k):
            if j:
                receipt += timedelta(days=rng.randint(4, 12))
            receipt = min(receipt, self.snapshot - timedelta(days=1))
            r = rng.random()
            offset = 0 if r < 0.75 else 1 if r < 0.9 else rng.randint(3, 15)
            posting = min(receipt + timedelta(days=offset), self.snapshot)
            quantities = {ln: splits[ln][j] for ln in splits if splits[ln][j] > 0}
            rejected: dict[int, Decimal] = {}
            if rng.random() < 0.04:
                big = [ln for ln, q in quantities.items() if q >= 5]
                if big:
                    ln = rng.choice(big)
                    rejected[ln] = Decimal(max(1, int(quantities[ln]) // 20))
            meta["dn_seq"] += rng.randint(1, 9)
            delivery = DeliverySpec(
                po=po, po_lines=lines, quantities=quantities, rejected=rejected, receipt_date=receipt,
                posting_date=posting, delivery_note=f"LS-{receipt.year}-{meta['dn_seq']:05d}",
                gr_missing=last_missing and j == k - 1,
            )
            self.deliveries.append(delivery)
            inv_date = min(receipt + timedelta(days=rng.randint(0, 4)), self.snapshot)
            inv_lines = [
                LineSpec(line.description, line.unit, delivery.accepted(line.line_number), line.unit_price,
                         line.vat_rate, line.line_number)
                for line in lines if line.line_number in quantities
            ]
            spec = self._new_spec(rng, "goods", self.sup[po.supplier_id], po, delivery, inv_date, inv_lines,
                                  po.cost_center)
            if delivery.gr_missing:
                spec.special = "missing_gr"
            self.specs.append(spec)

    def _service_invoices(self, rng: random.Random, po: PurchaseOrder, lines: list[PurchaseOrderLineItem],
                          per_invoice_qty: list[list[Decimal]], first_invoice: date) -> None:
        k = len(per_invoice_qty[0])
        for j in range(k):
            inv_date = first_invoice + timedelta(days=30 * j + (rng.randint(-2, 2) if j else 0))
            inv_date = max(po.order_date, min(inv_date, self.snapshot))
            inv_lines = [
                LineSpec(line.description, line.unit, per_invoice_qty[n][j], line.unit_price, line.vat_rate,
                         line.line_number)
                for n, line in enumerate(lines)
            ]
            self.specs.append(self._new_spec(rng, "service", self.sup[po.supplier_id], po, None, inv_date, inv_lines,
                                             po.cost_center))

    def _new_spec(self, rng: random.Random, kind: str, s: Supplier, po: PurchaseOrder | None,
                  delivery: DeliverySpec | None, inv_date: date, lines: list[LineSpec],
                  cost_center: str | None) -> InvoiceSpec:
        meta = self.supplier_meta[s.supplier_id]
        fmt = meta["format"] if rng.random() < 0.85 else rng.choice(list(InvoiceFormat))
        if s.country != "DE" and fmt is InvoiceFormat.XRECHNUNG:
            fmt = InvoiceFormat.PDF
        channel = {
            InvoiceFormat.XRECHNUNG: InvoiceChannel.PEPPOL,
            InvoiceFormat.ZUGFERD: InvoiceChannel.EMAIL,
            InvoiceFormat.SCAN: InvoiceChannel.POST,
        }.get(fmt, InvoiceChannel.SUPPLIER_PORTAL if rng.random() < 0.15 else InvoiceChannel.EMAIL)
        delay = rng.randint(2, 5) if channel is InvoiceChannel.POST else rng.randint(0, 2)
        received = min(inv_date + timedelta(days=delay), self.snapshot)
        return InvoiceSpec(
            kind=kind, supplier=s, po=po, delivery=delivery, invoice_date=inv_date, received_date=received,
            lines=lines, vat_rate=expected_vat_rate(s.country, s.category), invoice_format=fmt, channel=channel,
            language=s.preferred_language, cost_center=cost_center, terms_code=s.payment_terms_code,
            po_reference=po.po_number if po else None,
            delivery_note_reference=delivery.delivery_note if delivery else None,
            name_on_invoice=s.legal_name, vat_id_on_invoice=s.vat_id, iban_on_invoice=s.iban,
        )

    # ========================================================= duplicates
    def _duplicates(self) -> None:
        rng = self._rng("duplicates")
        pool = [s for s in self.specs if s.special is None and s.received_date <= self.snapshot - timedelta(days=40)]
        originals = rng.sample(pool, min(self.n_duplicates, len(pool)))
        variants = ["exact_copy", "reformatted_number", "reissued_new_date", "new_number"]
        for n, orig in enumerate(originals):
            variant = variants[n % len(variants)]
            if variant == "reformatted_number" and normalise_invoice_number(orig.number) == orig.number:
                variant = "exact_copy"
            dup = orig.snapshot()
            dup.kind = "duplicate"
            dup.duplicate_of = orig
            dup.duplicate_variant = variant
            dup.special = None
            dup.received_date = min(orig.received_date + timedelta(days=rng.randint(7, 25)), self.snapshot)
            if variant == "exact_copy":
                dup.invoice_format, dup.channel = InvoiceFormat.PDF, InvoiceChannel.EMAIL
            elif variant == "reformatted_number":
                dup.number = normalise_invoice_number(orig.number)
                dup.invoice_format, dup.channel = InvoiceFormat.SCAN, InvoiceChannel.POST
            elif variant == "reissued_new_date":
                dup.invoice_date = max(orig.invoice_date + timedelta(days=1), dup.received_date - timedelta(days=1))
                dup.received_date = max(dup.received_date, dup.invoice_date)
                dup.invoice_format, dup.channel = InvoiceFormat.PDF, InvoiceChannel.EMAIL
            else:
                dup.number = f"{orig.number}/K"
            self.specs.append(dup)

    def _assign_invoice_ids(self) -> None:
        self.specs.sort(key=lambda s: (s.received_date, s.invoice_date, s.supplier.supplier_id, s.number))
        for n, spec in enumerate(self.specs, start=1):
            spec.invoice_id = f"INV-{n:06d}"
        self.spec_by_id = {s.invoice_id: s for s in self.specs}
        grs = sorted([d for d in self.deliveries if not d.gr_missing], key=lambda d: (d.receipt_date, d.po.po_id))
        for n, d in enumerate(grs, start=1):
            d.gr_id = f"GR-{n:06d}"
        self.gr_number = {d.gr_id: f"50{10000000 + n * 7:08d}"[-10:] for n, d in enumerate(grs, start=1)}

    # =========================================================== planting
    def _plant_errors(self) -> None:
        cfg = self.cfg
        rng = self._rng("planting")
        self._used: set[str] = set()
        clean_ids = {s.invoice_id for s in self.specs if s.special is None and s.kind != "duplicate"}
        self._dup_originals = {s.duplicate_of.invoice_id for s in self.specs if s.duplicate_of is not None}

        # --- invoices created as planted at generation time --------------------
        for spec in self.specs:
            if spec.special == "missing_po":
                lab = self._label(ErrorCategory.MISSING_PURCHASE_ORDER, EntityType.INVOICE, spec.invoice_id, [],
                                  "Invoice without any purchase order (goods/services ordered informally)",
                                  "standalone_invoice_without_po", ["po_reference"], actual="")
                spec.planted.append(lab["gt_id"])
                self._mark(spec)
            elif spec.special == "missing_gr":
                d = spec.delivery
                assert d is not None
                lab = self._label(ErrorCategory.MISSING_GOODS_RECEIPT, EntityType.INVOICE, spec.invoice_id,
                                  [d.po.po_id], f"Delivery {d.delivery_note} was invoiced but no goods receipt was posted",
                                  "goods_receipt_never_posted", ["delivery_note_reference", "po_reference"],
                                  expected="goods receipt for delivery note", actual="none")
                spec.planted.append(lab["gt_id"])
                self._mark(spec)
            elif spec.kind == "duplicate":
                orig = spec.duplicate_of
                assert orig is not None
                desc = {
                    "exact_copy": "Exact duplicate re-sent as payment reminder copy (same number, date and amount)",
                    "reformatted_number": "Duplicate with reformatted invoice number (separators removed), paper copy",
                    "reissued_new_date": "Duplicate re-issued with a new invoice date but the same invoice number",
                    "new_number": "Duplicate with modified invoice number, same date and amount",
                }[spec.duplicate_variant or "exact_copy"]
                lab = self._label(ErrorCategory.DUPLICATE_INVOICE, EntityType.INVOICE, spec.invoice_id,
                                  [orig.invoice_id], desc, f"duplicate:{spec.duplicate_variant}",
                                  ["invoice_number", "invoice_date", "gross_amount", "supplier_id"],
                                  expected=f"unique (original {orig.invoice_id})", actual=spec.number)
                spec.planted.append(lab["gt_id"])
                self._mark(spec)

        # --- supplier-level plantings first (their invoices are excluded below) -
        self._plant_supplier_level(rng)

        def pool(pred: Any = None) -> list[InvoiceSpec]:
            return [s for s in self.specs
                    if s.invoice_id in clean_ids and s.invoice_id not in self._used
                    and s.invoice_id not in self._dup_originals
                    and s.supplier.supplier_id not in self.master_overrides
                    and (pred is None or pred(s))]

        def pick(pred: Any = None) -> InvoiceSpec | None:
            candidates = pool(pred)
            if not candidates:
                return None
            spec = rng.choice(candidates)
            self._mark(spec)
            return spec

        n = cfg.n_planted
        po_backed = lambda s: s.po is not None  # noqa: E731
        de_or_eu = lambda s: s.supplier.country in EU_COUNTRIES  # noqa: E731

        for _ in range(self.n_nopo_blanked):
            spec = pick(po_backed)
            if spec:
                self._plant_missing_po(spec)
        n_master_iban = sum(1 for o in self.master_overrides.values() if o.get("kind") == "invalid_iban")
        n_bank_change = sum(1 for o in self.master_overrides.values() if o.get("kind") == "bank_change")
        plan: list[tuple[ErrorCategory, int, Any, Any]] = [
            (ErrorCategory.INCORRECT_VAT_RATE, n(ErrorCategory.INCORRECT_VAT_RATE), de_or_eu, self._plant_vat_rate),
            (ErrorCategory.INCORRECT_VAT_AMOUNT, n(ErrorCategory.INCORRECT_VAT_AMOUNT),
             lambda s: s.supplier.country == "DE", self._plant_vat_amount),
            (ErrorCategory.GOODS_RECEIPT_DISCREPANCY, n(ErrorCategory.GOODS_RECEIPT_DISCREPANCY),
             lambda s: s.kind == "goods" and any(ln.quantity >= 3 for ln in s.lines), self._plant_gr_discrepancy),
            (ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH, n(ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH), po_backed,
             self._plant_amount_mismatch),
            (ErrorCategory.INVALID_IBAN, max(1, n(ErrorCategory.INVALID_IBAN) - n_master_iban), None,
             self._plant_invalid_iban),
            (ErrorCategory.INCORRECT_INVOICE_REFERENCE, n(ErrorCategory.INCORRECT_INVOICE_REFERENCE), po_backed,
             self._plant_incorrect_reference),
            (ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION,
             max(1, n(ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION) - n_bank_change), None,
             self._plant_inconsistent_supplier),
            (ErrorCategory.INCORRECT_LINE_ITEM_TOTALS, n(ErrorCategory.INCORRECT_LINE_ITEM_TOTALS), None,
             self._plant_line_totals),
        ]
        for _category, count, pred, fn in plan:
            for i in range(count):
                spec = pick(pred)
                if spec is None:
                    break
                fn(spec, i)

        # --- deliberately interacting combinations on one invoice -----------
        combos = [
            (po_backed, [(self._plant_amount_mismatch, 0), (self._plant_vat_amount, 1)]),
            (lambda s: True, [(self._plant_line_totals, 0), (self._plant_invalid_iban, 0)]),
            (lambda s: s.supplier.country == "DE" and s.supplier.category is not SupplierCategory.CATERING,
             [(self._plant_vat_rate, 0), (self._plant_inconsistent_supplier, 1)]),
        ]
        for pred, steps in combos:
            spec = pick(pred)
            if spec is None:
                continue
            for fn, variant in steps:
                fn(spec, variant)

        # --- process-level plans -------------------------------------------
        prng = self._rng("process-plans")
        for _ in range(n(ErrorCategory.REWORK_LOOP)):
            spec = pick(lambda s: s.channel is not InvoiceChannel.PEPPOL)
            if spec:
                spec.data_entry_rework = True
        for _ in range(n(ErrorCategory.OVERDUE_INVOICE)):
            spec = pick(lambda s: s.received_date <= self.snapshot - timedelta(days=75)
                        and s.invoice_date + timedelta(days=self._terms_days(s)) <= self.snapshot - timedelta(days=15))
            if spec:
                due = spec.invoice_date + timedelta(days=self._terms_days(spec))
                spec.stall_days = max(0, (due - spec.received_date).days) + prng.randint(5, 20)
        delayed_target = n(ErrorCategory.DELAYED_APPROVAL)
        approvable = lambda s: s.kind == "service" and s.received_date <= self.snapshot - timedelta(days=50)  # noqa: E731
        recent = lambda s: (s.kind == "service"  # noqa: E731 - still waiting for approval at the snapshot
                            and self.snapshot - timedelta(days=15) <= s.received_date <= self.snapshot - timedelta(days=8))
        for i in range(delayed_target):
            if i % 4 == 3:
                spec = pick(recent) or pick(approvable)
            elif i % 4 < 2:
                spec = pick(lambda s: approvable(s) and s.cost_center == BOTTLENECK_COST_CENTER) or pick(approvable)
            else:
                spec = pick(approvable)
            if spec:
                spec.delayed_approval_days = round(prng.uniform(cfg.approval_sla_days + 1, cfg.approval_sla_days + 21), 2)
                if recent(spec):  # still open at the snapshot date
                    spec.delayed_approval_days = max(spec.delayed_approval_days,
                                                     (self.snapshot - spec.received_date).days + prng.uniform(3, 12))
        for spec in pool():
            if prng.random() < 0.03:
                spec.false_positive = True
        for spec in self.specs:
            if spec.channel is InvoiceChannel.PEPPOL and prng.random() < 0.05:
                spec.import_error = True

        # --- simulated as-is detection of invoice-level issues -------------
        crng = self._rng("baseline-detection")
        for label in self._labels:
            cat = label["error_category"]
            if cat not in BASELINE_CATCH_RATE:
                continue
            if label["entity_type"] is EntityType.SUPPLIER_MASTER_RECORD or not label["planted"]:
                continue
            inv_id = label["entity_id"] if label["entity_type"] is EntityType.INVOICE else next(
                r for r in label["related_entity_ids"] if r.startswith("INV-"))
            spec = self.spec_by_id[inv_id]
            rate = BASELINE_CATCH_RATE[cat]
            if cat is ErrorCategory.INCORRECT_INVOICE_REFERENCE and spec.po_reference not in self.po_by_number:
                rate = 1.0  # a PO number that does not exist cannot be matched at all
            caught = crng.random() < rate
            label["baseline_detected"] = caught
            if caught:
                spec.caught.append(CaughtIssue(cat, EXCEPTION_FOR[cat], cat in NEEDS_CORRECTION, label["gt_id"]))

    def _terms_days(self, spec: InvoiceSpec) -> int:
        return ref.PAYMENT_TERMS[spec.terms_code][2]

    def _mark(self, spec: InvoiceSpec) -> None:
        self._used.add(spec.invoice_id)
        if spec.corrected is None:
            spec.corrected = spec.snapshot()

    # --- individual planting functions ---------------------------------------
    def _plant_missing_po(self, spec: InvoiceSpec) -> None:
        assert spec.po is not None
        spec.po_reference = None
        lab = self._label(ErrorCategory.MISSING_PURCHASE_ORDER, EntityType.INVOICE, spec.invoice_id, [spec.po.po_id],
                          "PO exists but the supplier did not print the PO number on the invoice",
                          "po_reference_omitted", ["po_reference"], expected=spec.po.po_number, actual="")
        spec.planted.append(lab["gt_id"])

    def _plant_vat_rate(self, spec: InvoiceSpec, variant: int) -> None:
        s = spec.supplier
        correct = spec.vat_rate
        if s.country == "DE" and s.category is SupplierCategory.CATERING:
            wrong, method, desc = Decimal("0.19"), "standard_rate_on_reduced_goods", "19% VAT charged on food supplies that qualify for 7%"
        elif s.country == "DE":
            if variant % 2 == 0:
                wrong, method, desc = Decimal("0.16"), "outdated_16_percent", "Outdated 16% VAT rate charged instead of 19%"
            else:
                wrong, method, desc = Decimal("0.07"), "reduced_rate_on_standard_goods", "Reduced 7% VAT charged on standard-rated goods"
        else:
            wrong = Decimal(FOREIGN_VAT[s.country])
            method = "foreign_vat_instead_of_reverse_charge"
            desc = f"{s.country} VAT of {int(wrong * 100)}% charged although reverse charge (0%) applies"
        spec.vat_rate = wrong
        for line in spec.lines:
            line.vat_rate = wrong
        lab = self._label(ErrorCategory.INCORRECT_VAT_RATE, EntityType.INVOICE, spec.invoice_id, [], desc, method,
                          ["vat_rate", "vat_amount", "gross_amount", "invoice_line_items.vat_rate"],
                          expected=correct, actual=wrong)
        spec.planted.append(lab["gt_id"])

    def _plant_vat_amount(self, spec: InvoiceSpec, variant: int) -> None:
        _, net, correct_vat, _ = spec.amounts()
        rng = self._rng("vat-amount", spec.invoice_id)
        if variant % 3 == 0:
            wrong = correct_vat + Decimal(rng.randint(500, 30000)) / 100
            method, desc = "arithmetic_offset", "VAT amount does not equal net amount x VAT rate (calculation error)"
        elif variant % 3 == 1:
            wrong = money(net * (1 + spec.vat_rate) * spec.vat_rate)
            method, desc = "vat_computed_on_gross", "VAT computed on the gross instead of the net amount"
        else:
            digits = list(f"{correct_vat:.2f}".replace(".", ""))
            pos = next((p for p in range(len(digits) - 2, -1, -1) if digits[p] != digits[p + 1]), None)
            if pos is None:
                wrong = correct_vat + Decimal("9.00")
            else:
                digits[pos], digits[pos + 1] = digits[pos + 1], digits[pos]
                wrong = Decimal("".join(digits)) / 100
            method, desc = "transposed_digits", "Transposed digits in the VAT amount"
        if wrong == correct_vat:
            wrong = correct_vat + Decimal("1.00")
        spec.vat_override = wrong
        lab = self._label(ErrorCategory.INCORRECT_VAT_AMOUNT, EntityType.INVOICE, spec.invoice_id, [], desc, method,
                          ["vat_amount", "gross_amount"], expected=correct_vat, actual=wrong)
        spec.planted.append(lab["gt_id"])

    def _plant_gr_discrepancy(self, spec: InvoiceSpec, variant: int) -> None:
        d = spec.delivery
        assert d is not None and d.gr_id is not None and spec.corrected is not None
        rng = self._rng("gr-disc", spec.invoice_id)
        line = rng.choice([ln for ln in spec.lines if ln.quantity >= 3])
        no = line.po_line_number
        assert no is not None
        delivered = d.quantities[no]
        accepted = d.accepted(no)
        rejected = d.rejected.get(no, Decimal(0))
        delta = Decimal(max(1, int(accepted * Decimal(rng.uniform(0.1, 0.3)))))
        if variant % 2 == 0:
            d.override[no] = (delivered - delta, accepted - delta, rejected)
            method, desc = "short_delivery_billed_in_full", "Warehouse received fewer units than the supplier invoiced"
        else:
            d.override[no] = (delivered, accepted - delta, rejected + delta)
            method, desc = "rejected_units_billed", "Units rejected at incoming inspection were still invoiced"
        for c_line in spec.corrected.lines:
            if c_line.po_line_number == no:
                c_line.quantity = accepted - delta
        lab = self._label(ErrorCategory.GOODS_RECEIPT_DISCREPANCY, EntityType.GOODS_RECEIPT, d.gr_id,
                          [spec.invoice_id, d.po.po_id], desc, method,
                          ["goods_receipt_line_items.accepted_quantity", "invoice_line_items.quantity"],
                          expected=accepted - delta, actual=line.quantity)
        spec.planted.append(lab["gt_id"])

    def _plant_amount_mismatch(self, spec: InvoiceSpec, variant: int) -> None:
        assert spec.po is not None
        rng = self._rng("mismatch", spec.invoice_id)
        if variant % 2 == 0:
            line = rng.choice([ln for ln in spec.lines if ln.po_line_number is not None])
            factor = Decimal(str(round(rng.uniform(1.05, 1.12), 3)))
            old = line.unit_price
            line.unit_price = max(money(old * factor), old + Decimal("0.05"))
            method, desc = "unit_price_above_po", f"Unit price invoiced {((line.unit_price / old) - 1) * 100:.1f}% above the PO price"
            expected, actual, fields = old, line.unit_price, ["invoice_line_items.unit_price", "net_amount"]
        else:
            de = spec.language is Language.DE
            label_text = rng.choice(["Mindermengenzuschlag", "Energiekostenzuschlag", "Frachtkostenpauschale",
                                     "Verpackungspauschale"] if de else
                                    ["Small order surcharge", "Energy surcharge", "Freight charge", "Packaging charge"])
            price = Decimal(rng.randint(2500, 45000)) / 100
            spec.lines.append(LineSpec(label_text, "Pauschal", Decimal(1), price, spec.vat_rate, None))
            method, desc = "unordered_surcharge_line", f"Surcharge line '{label_text}' not covered by the purchase order"
            expected, actual, fields = "0.00", price, ["invoice_line_items.po_line_number", "net_amount"]
        lab = self._label(ErrorCategory.INVOICE_PO_AMOUNT_MISMATCH, EntityType.INVOICE, spec.invoice_id,
                          [spec.po.po_id], desc, method, fields, expected=expected, actual=actual)
        spec.planted.append(lab["gt_id"])

    def _plant_invalid_iban(self, spec: InvoiceSpec, variant: int) -> None:
        good = spec.supplier.iban
        if variant % 2 == 0:
            bad, method = corrupt_iban_checksum(good), "single_digit_typo"
        else:
            bad, method = good[:-1], "digit_missing"
        spec.iban_on_invoice = bad
        lab = self._label(ErrorCategory.INVALID_IBAN, EntityType.INVOICE, spec.invoice_id, [],
                          "IBAN printed on the invoice fails the ISO 13616 check", method,
                          ["supplier_iban_on_invoice"], expected=good, actual=bad)
        spec.planted.append(lab["gt_id"])

    def _plant_incorrect_reference(self, spec: InvoiceSpec, variant: int) -> None:
        assert spec.po is not None
        rng = self._rng("reference", spec.invoice_id)
        true_no = spec.po.po_number
        if variant % 2 == 0:
            digits = list(true_no)
            for _ in range(50):
                p = rng.randint(2, len(digits) - 2)
                cand = digits.copy()
                cand[p], cand[p + 1] = cand[p + 1], cand[p]
                wrong = "".join(cand)
                if wrong != true_no and wrong not in self.po_by_number:
                    break
            else:
                wrong = true_no[:-1] + str((int(true_no[-1]) + 5) % 10)
            method, desc = "transposed_digits_nonexistent_po", "PO number printed with transposed digits (no such PO)"
        else:
            others = [p for p in self.purchase_orders if p.supplier_id != spec.supplier.supplier_id]
            wrong = rng.choice(others).po_number
            method, desc = "other_suppliers_po", "Invoice quotes a PO number that belongs to another supplier"
        spec.po_reference = wrong
        lab = self._label(ErrorCategory.INCORRECT_INVOICE_REFERENCE, EntityType.INVOICE, spec.invoice_id,
                          [spec.po.po_id], desc, method, ["po_reference"], expected=true_no, actual=wrong)
        spec.planted.append(lab["gt_id"])

    def _plant_inconsistent_supplier(self, spec: InvoiceSpec, variant: int) -> None:
        s = spec.supplier
        rng = self._rng("inconsistent", spec.invoice_id)
        v = variant % 3
        if v == 0:
            other = make_vat_id(rng, s.country)
            spec.vat_id_on_invoice = other
            method, desc, fields, exp, act = ("vat_id_differs", "VAT ID on the invoice differs from the vendor master",
                                              ["supplier_vat_id_on_invoice"], s.vat_id, other)
        elif v == 1:
            new_form = "GmbH & Co. KG" if s.legal_form != "GmbH & Co. KG" else "GmbH"
            base = s.legal_name[: -len(s.legal_form)].strip()
            name = f"{base} {new_form}"
            spec.name_on_invoice = name
            method, desc, fields, exp, act = ("legal_name_differs",
                                              "Supplier name/legal form on the invoice differs from the vendor master",
                                              ["supplier_name_on_invoice"], s.legal_name, name)
        else:
            bank_name, prefix = rng.choice(ref.BANKS[s.country])
            other = make_iban(rng, s.country, prefix)
            spec.iban_on_invoice = other
            method, desc, fields, exp, act = ("iban_differs_from_master",
                                              "Valid IBAN on the invoice differs from the IBAN in the vendor master",
                                              ["supplier_iban_on_invoice"], s.iban, other)
        lab = self._label(ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION, EntityType.INVOICE, spec.invoice_id,
                          [s.supplier_id], desc, method, fields, expected=exp, actual=act)
        spec.planted.append(lab["gt_id"])

    def _plant_line_totals(self, spec: InvoiceSpec, variant: int) -> None:
        rng = self._rng("line-totals", spec.invoice_id)
        if variant % 2 == 0:
            idx = rng.randrange(len(spec.lines))
            line = spec.lines[idx]
            correct = line.net
            line.net_override = correct + Decimal(rng.randint(1000, 90000)) / 100
            lab = self._label(ErrorCategory.INCORRECT_LINE_ITEM_TOTALS, EntityType.INVOICE_LINE_ITEM,
                              f"{spec.invoice_id}-L{idx + 1:02d}", [spec.invoice_id],
                              "Line net amount does not equal quantity x unit price", "line_net_overstated",
                              ["invoice_line_items.net_amount"], expected=correct, actual=line.net_override)
        else:
            _, net, _, _ = spec.amounts()
            delta = Decimal(rng.randint(2000, 60000)) / 100
            spec.header_net_delta = delta
            lab = self._label(ErrorCategory.INCORRECT_LINE_ITEM_TOTALS, EntityType.INVOICE, spec.invoice_id, [],
                              "Invoice net total does not equal the sum of its line items", "header_total_not_sum_of_lines",
                              ["net_amount", "invoice_line_items.net_amount"], expected=net, actual=net + delta)
        spec.planted.append(lab["gt_id"])

    def _plant_supplier_level(self, rng: random.Random) -> None:
        cfg = self.cfg
        invoices_of: dict[str, list[InvoiceSpec]] = defaultdict(list)
        for s in self.specs:
            invoices_of[s.supplier.supplier_id].append(s)
        taken: set[str] = set()
        # invalid IBAN in the vendor master (payments bounce)
        n_invalid = max(1, cfg.n_planted(ErrorCategory.INVALID_IBAN) // 3)
        recent = lambda sid: sum(1 for x in invoices_of[sid]  # noqa: E731
                                 if x.received_date >= self.snapshot - timedelta(days=100)
                                 and x.kind != "duplicate" and x.invoice_id not in self._dup_originals)
        cands = sorted(sid for sid in invoices_of if recent(sid) >= 2 and self.sup[sid].currency is Currency.EUR
                       and not any(x.invoice_id in self._used for x in invoices_of[sid]))
        for n, sid in enumerate(rng.sample(cands, min(n_invalid, len(cands)))):
            taken.add(sid)
            s = self.sup[sid]
            bad = corrupt_iban_checksum(s.iban) if n % 2 == 0 else s.iban[:-1]
            change = self.snapshot - timedelta(days=rng.randint(25, 45))
            self.master_overrides[sid] = {"kind": "invalid_iban", "iban": bad, "changed": change}
            lab = self._label(ErrorCategory.INVALID_IBAN, EntityType.SUPPLIER_MASTER_RECORD, f"SMR-{sid[4:]}", [sid],
                              "IBAN keyed into the vendor master during a bank-data update fails validation",
                              "vendor_master_typo" if n % 2 == 0 else "vendor_master_digit_missing", ["iban"],
                              expected=s.iban, actual=bad, severity=Severity.CRITICAL)
            self.master_overrides[sid]["gt_id"] = lab["gt_id"]
        # bank change requested from a look-alike domain (vendor master != registered IBAN)
        n_bank = max(1, cfg.n_planted(ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION) // 4)
        cands = sorted(sid for sid in invoices_of if sid not in taken and 1 <= len(invoices_of[sid]) <= 4
                       and self.sup[sid].country == "DE"
                       and not any(x.invoice_id in self._used or x.invoice_id in self._dup_originals
                                   or x.kind == "duplicate" for x in invoices_of[sid]))
        for sid in rng.sample(cands, min(n_bank, len(cands))):
            taken.add(sid)
            s = self.sup[sid]
            bank_name, prefix = rng.choice(ref.BANKS["DE"])
            new_iban = make_iban(rng, "DE", prefix)
            change = self.snapshot - timedelta(days=rng.randint(30, 90))
            self.master_overrides[sid] = {"kind": "bank_change", "iban": new_iban, "changed": change,
                                          "bank_name": bank_name, "bic": make_bic(rng, "DE", prefix)}
            lab = self._label(ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION, EntityType.SUPPLIER_MASTER_RECORD,
                              f"SMR-{sid[4:]}", [sid],
                              "Vendor master bank account changed after an e-mail request from a look-alike domain; "
                              "differs from the supplier's registered IBAN", "unverified_bank_change_request",
                              ["iban", "bic", "bank_name", "last_changed_date"], expected=s.iban, actual=new_iban,
                              severity=Severity.CRITICAL, baseline=False)
            self.master_overrides[sid]["gt_id"] = lab["gt_id"]
            for spec in invoices_of[sid]:
                emergent = self._label(
                    ErrorCategory.INCONSISTENT_SUPPLIER_INFORMATION, EntityType.INVOICE, spec.invoice_id,
                    [sid, f"SMR-{sid[4:]}"],
                    "Invoice shows the supplier's genuine IBAN, which no longer matches the (changed) vendor master",
                    f"emergent:consequence_of_{lab['gt_id']}", ["supplier_iban_on_invoice"], planted=False,
                    expected=new_iban, actual=s.iban, baseline=False)
                spec.planted.append(emergent["gt_id"])
                self._mark(spec)
        # missing vendor master information
        n_missing = cfg.n_planted(ErrorCategory.MISSING_SUPPLIER_MASTER_DATA, base=cfg.suppliers)
        variants = ["vat_id_missing", "payment_terms_missing", "bic_missing", "iban_missing"]
        no_invoice = [sid for sid in sorted(self.sup) if not invoices_of[sid] and sid not in taken]
        others = [sid for sid in sorted(self.sup) if sid not in taken and invoices_of[sid]
                  and not any(x.invoice_id in self._used for x in invoices_of[sid])]
        for n in range(n_missing):
            variant = variants[n % len(variants)]
            if variant == "iban_missing":
                cands = [sid for sid in no_invoice if sid not in taken]
            elif variant == "bic_missing":
                cands = [sid for sid in others if sid not in taken and self.sup[sid].country != "DE"]
            else:
                cands = [sid for sid in others + no_invoice if sid not in taken]
            if not cands:
                variant = "vat_id_missing"
                cands = [sid for sid in others + no_invoice if sid not in taken]
            if not cands:
                break
            sid = rng.choice(cands)
            taken.add(sid)
            fld = {"vat_id_missing": "vat_id", "payment_terms_missing": "payment_terms_code", "bic_missing": "bic",
                   "iban_missing": "iban"}[variant]
            self.master_overrides[sid] = {"kind": "missing", "field": fld}
            if fld == "iban":
                self.master_overrides[sid]["also_none"] = ["bic", "bank_name"]
            lab = self._label(ErrorCategory.MISSING_SUPPLIER_MASTER_DATA, EntityType.SUPPLIER_MASTER_RECORD,
                              f"SMR-{sid[4:]}", [sid], f"Vendor master record lacks {fld.replace('_', ' ')}",
                              variant, [fld], expected="value present", actual="", baseline=False)
            self.master_overrides[sid]["gt_id"] = lab["gt_id"]

    # ========================================================= simulation
    def _master_iban_at(self, s: Supplier, d: date) -> str | None:
        o = self.master_overrides.get(s.supplier_id, {})
        if o.get("kind") in ("invalid_iban", "bank_change") and d >= o["changed"]:
            return o["iban"]
        if o.get("kind") == "missing" and o.get("field") == "iban":
            return None
        return s.iban

    def _clerk_for(self, spec: InvoiceSpec, rng: random.Random) -> Employee:
        clerks = self.role_members[EmployeeRole.AP_CLERK]
        idx = self.supplier_meta[spec.supplier.supplier_id]["clerk_index"] % len(clerks)
        return clerks[idx] if rng.random() < 0.8 else rng.choice(clerks)

    def _supplier_person(self, s: Supplier, lookalike: bool = False) -> _Person:
        meta = self.supplier_meta[s.supplier_id]
        addr = meta["billing_address"]
        if lookalike:
            addr = addr.replace(".example", "-zahlungen.example")
        return _Person(None, f"{s.contact_name} ({s.legal_name})", addr, "Supplier")

    def _ctx(self, spec: InvoiceSpec, clerk: Employee | None = None) -> dict[str, object]:
        lines, net, vat, gross = spec.amounts()
        s = spec.supplier
        terms = ref.PAYMENT_TERMS[spec.terms_code]
        due = spec.invoice_date + timedelta(days=terms[2])
        po_de = f" Sie bezieht sich auf Ihre Bestellung {spec.po_reference}." if spec.po_reference else ""
        po_en = f" It refers to your purchase order {spec.po_reference}." if spec.po_reference else ""
        return {
            "number": spec.number, "supplier": s.legal_name, "contact": s.contact_name,
            "invoice_date": fmt_date(spec.invoice_date), "invoice_date_en": fmt_date(spec.invoice_date, "en"),
            "amount": fmt_amount(gross, s.currency.value), "amount_en": fmt_amount(gross, s.currency.value, "en"),
            "po_ref": spec.po_reference or "–", "po_sentence_de": po_de, "po_sentence_en": po_en,
            "terms_de": terms[0], "terms_en": terms[1], "due_date": fmt_date(due), "due_date_en": fmt_date(due, "en"),
            "clerk": f"{clerk.first_name} {clerk.last_name}" if clerk else "Kreditorenbuchhaltung",
            "delivery_note": spec.delivery_note_reference or "–", "cost_center": spec.cost_center or "–",
            "iban_printed": spec.iban_on_invoice, "true_po": spec.po.po_number if spec.po else "–",
            "department": "Instandhaltung" if spec.cost_center == "CC-1200" else "Produktion",
            "subject_ref_de": "", "subject_ref_en": "",
        }

    def _mail(self, ts: datetime, scenario: str, spec: InvoiceSpec | None, sender: _Person, recipient: _Person,
              direction: EmailDirection, ctx: dict[str, object], *, lang: Language | None = None,
              invoice_visible: bool = True, supplier_visible: bool = True, thread: str | None = None,
              department: str = "DEP-AP", attachment: str | None = None, supplier: Supplier | None = None,
              category: Any = None) -> None:
        if ts > self.snap_end:
            return
        language = lang or (spec.language if spec else Language.DE)
        rendered_category, subject, body = render(scenario, language.value, ctx)
        category = category or rendered_category
        sup = supplier or (spec.supplier if spec else None)
        inv_id = spec.invoice_id if spec else None
        self._emails.append(_MailDraft(
            timestamp=ts, direction=direction, sender=sender, recipient=recipient, scenario=scenario,
            category=category, subject=subject, body=body, language=language, department_id=department,
            supplier_id=sup.supplier_id if (sup and supplier_visible) else None,
            invoice_id=inv_id if invoice_visible else None,
            true_supplier_id=sup.supplier_id if sup else None, true_invoice_id=inv_id,
            thread_key=thread or f"{scenario}:{inv_id}:{ts.isoformat()}", attachment=attachment,
        ))

    def _ticket(self, created: datetime, category: TicketCategory, priority: TicketPriority, channel: TicketChannel,
                requester: str, subject: str, description: str, resolution: str | None, resolve_after: timedelta | None,
                assignee: Employee, spec: InvoiceSpec | None, scenario: str, *, supplier: Supplier | None = None,
                invoice_visible: bool = True, department: str = "DEP-AP",
                open_status: TicketStatus = TicketStatus.IN_PROGRESS) -> None:
        if created > self.snap_end:
            return
        sup = supplier or (spec.supplier if spec else None)
        self._tickets.append(_TicketDraft(
            created_at=created, category=category, priority=priority, channel=channel, requester_name=requester,
            subject=subject, description=description, resolution=resolution, resolve_after=resolve_after,
            department_id=department, assigned_employee_id=assignee.employee_id,
            invoice_id=spec.invoice_id if (spec and invoice_visible) else None,
            supplier_id=sup.supplier_id if sup else None,
            true_invoice_id=spec.invoice_id if spec else None, true_supplier_id=sup.supplier_id if sup else None,
            scenario=scenario, open_status=open_status,
        ))

    def _natural_wait(self, rng: random.Random, assigned: datetime) -> timedelta:
        r = rng.random()
        hours = rng.uniform(1, 24) if r < 0.6 else rng.uniform(24, 72) if r < 0.9 else rng.uniform(72, 110)
        if assigned.month in (8, 12):
            hours *= 1.3
        cap = self.cfg.approval_sla_days * 24 - 4
        return timedelta(hours=round(min(hours, cap), 2))

    def _simulate_all(self) -> None:
        self._approvals: list[_ApprovalDraft] = []
        self._payments: list[_PaymentDraft] = []
        self._results: dict[str, _SimResult] = {}
        for spec in self.specs:
            self._results[spec.invoice_id] = self._simulate(spec)
        self._post_simulation_communication()

    def _simulate(self, spec: InvoiceSpec) -> _SimResult:  # noqa: C901 - one readable process script
        rng = self._rng("process", spec.invoice_id)
        res = _SimResult()
        s = spec.supplier
        clerk = self._clerk_for(spec, rng)
        clerk_p = self._person(clerk)
        sup_p = self._supplier_person(s)
        ap_box = _Person(None, "Kreditorenbuchhaltung NordWerk", AP_MAILBOX, "AP mailbox", "DEP-AP")
        ctx = self._ctx(spec, clerk)
        thread = f"inv:{spec.invoice_id}"
        _, net, vat, gross = spec.amounts()
        gross_eur = gross * FX_TO_EUR[s.currency.value]
        terms = ref.PAYMENT_TERMS[spec.terms_code]
        due = spec.invoice_date + timedelta(days=terms[2])
        attach = f"{re.sub(r'[^A-Za-z0-9_-]', '_', spec.number)}.{'xml' if spec.invoice_format is InvoiceFormat.XRECHNUNG else 'pdf'}"

        def ev(activity: Activity, ts: datetime, emp: Employee | None = None, outcome: EventOutcome = EventOutcome.COMPLETED,
               exc: ExceptionCategory | None = None, source: SourceSystem = SourceSystem.ERP, desc: str | None = None,
               role: str | None = None, dept: str | None = None) -> datetime:
            if ts > self.snap_end:
                raise _Cutoff
            res.events.append({
                "activity": activity, "timestamp": ts, "employee": emp, "outcome": outcome, "exc": exc,
                "source": source, "description": desc,
                "role": role or (emp.job_title if emp else "System"),
                "dept": dept or (emp.department_id if emp else "DEP-AP"),
            })
            return ts

        hours = lambda a, b: timedelta(minutes=rng.randint(int(a * 60), int(b * 60)))  # noqa: E731
        wt = lambda dt: self._work_time(rng, dt)  # noqa: E731
        try:
            # ---- receipt ------------------------------------------------------
            t = self._at(rng, spec.received_date, 6, 18)
            source = {InvoiceChannel.EMAIL: SourceSystem.EMAIL_INBOX, InvoiceChannel.PEPPOL: SourceSystem.E_INVOICE_GATEWAY,
                      InvoiceChannel.POST: SourceSystem.SCAN_SERVICE,
                      InvoiceChannel.SUPPLIER_PORTAL: SourceSystem.SUPPLIER_PORTAL}[spec.channel]
            ev(Activity.INVOICE_RECEIVED, t, source=source, desc=f"Rechnung {spec.number} eingegangen ({spec.channel.value})")
            res.processing_status = ProcessingStatus.RECEIVED
            if spec.channel is InvoiceChannel.EMAIL:
                scenario = "submission_copy" if spec.duplicate_variant == "exact_copy" else "submission"
                self._mail(t - timedelta(minutes=rng.randint(1, 30)), scenario, spec, sup_p, ap_box,
                           EmailDirection.INBOUND, ctx, thread=f"sub:{spec.invoice_id}", attachment=attach)
            # ---- registration -------------------------------------------------
            if spec.stall_days:
                t += timedelta(days=spec.stall_days)
                t = wt(t)
            if spec.channel is InvoiceChannel.PEPPOL:
                t += hours(0.1, 1.5)
                if spec.import_error:
                    ev(Activity.INVOICE_REGISTERED, t, outcome=EventOutcome.FAILED, source=SourceSystem.E_INVOICE_GATEWAY,
                       desc="XRechnung-Import fehlgeschlagen: Validierungsfehler (Schematron)")
                    lead = self.role_members[EmployeeRole.AP_TEAM_LEAD][0]
                    t_fix = wt(t + timedelta(hours=rng.randint(4, 60)))
                    self._ticket(wt(t + hours(0.2, 3)), TicketCategory.E_INVOICE_IMPORT_ERROR, TicketPriority.MEDIUM,
                                 TicketChannel.INTERNAL, f"{clerk.first_name} {clerk.last_name}",
                                 f"XRechnung {spec.number} lässt sich nicht importieren",
                                 f"Die E-Rechnung {spec.number} von {s.legal_name} wird vom Gateway mit einem "
                                 f"Validierungsfehler abgewiesen (Pflichtfeld BT-10 Leitweg-ID/Käuferreferenz fehlt).",
                                 "Rechnung manuell erfasst, Lieferant auf fehlende Käuferreferenz hingewiesen.",
                                 t_fix - t, lead, spec, "e_invoice_import_error")
                    t = ev(Activity.INVOICE_REGISTERED, t_fix, clerk, source=SourceSystem.ERP,
                           desc="Manuelle Erfassung nach Importfehler")
                else:
                    t = ev(Activity.INVOICE_REGISTERED, t, source=SourceSystem.E_INVOICE_GATEWAY,
                           desc="Strukturierte E-Rechnung automatisch importiert")
                t = ev(Activity.SUPPLIER_IDENTIFIED, t + hours(0.01, 0.1), source=SourceSystem.ERP,
                       desc=f"Kreditor über USt-IdNr. ermittelt ({s.supplier_id})")
            else:
                if spec.channel is InvoiceChannel.POST:
                    t = wt(t + timedelta(days=rng.randint(1, 3)))
                    desc = "Papierrechnung gescannt und manuell erfasst"
                else:
                    t = wt(t + hours(1, 30))
                    desc = "Rechnungsdaten manuell erfasst"
                t = ev(Activity.INVOICE_REGISTERED, t, clerk, desc=desc)
                t = ev(Activity.SUPPLIER_IDENTIFIED, t + hours(0.05, 0.4), clerk,
                       desc=f"Kreditor {s.supplier_id} zugeordnet")
            res.processing_status = ProcessingStatus.REGISTERED
            # ---- validation & exceptions -------------------------------------
            t = wt(t + hours(0.3, 20))
            res.processing_status = ProcessingStatus.IN_VALIDATION
            if spec.data_entry_rework:
                ev(Activity.INVOICE_VALIDATED, t, clerk, EventOutcome.FAILED, desc="Plausibilitätsprüfung fehlgeschlagen")
                ev(Activity.EXCEPTION_DETECTED, t + hours(0.01, 0.1), clerk, EventOutcome.ON_HOLD,
                   ExceptionCategory.DATA_ENTRY_ERROR, desc="Erfassungsfehler (Betrag/Datum vertauscht)")
                t = ev(Activity.INVOICE_CORRECTED, wt(t + hours(0.5, 26)), clerk, desc="Erfassung korrigiert")
                t = wt(t + hours(0.2, 4))
            caught = list(spec.caught)
            if any(c.category is ErrorCategory.DUPLICATE_INVOICE for c in caught):
                ev(Activity.INVOICE_VALIDATED, t, clerk, EventOutcome.FAILED, desc="Dublettenprüfung: Treffer")
                ev(Activity.EXCEPTION_DETECTED, t + hours(0.01, 0.2), clerk, EventOutcome.ON_HOLD,
                   ExceptionCategory.DUPLICATE_SUSPECTED, desc="Rechnung bereits erfasst")
                res.processing_status, res.hold_reason = ProcessingStatus.ON_HOLD, ExceptionCategory.DUPLICATE_SUSPECTED
                t = ev(Activity.INVOICE_REJECTED, wt(t + hours(0.5, 30)), clerk, EventOutcome.REJECTED,
                       desc="Als Dublette storniert")
                res.processing_status, res.hold_reason = ProcessingStatus.REJECTED, None
                res.payment_status = InvoicePaymentStatus.NOT_PAYABLE
                self._mail(t + hours(0.1, 2), "duplicate_notice", spec, clerk_p, sup_p, EmailDirection.OUTBOUND, ctx,
                           thread=thread)
                return res
            if caught or spec.false_positive:
                ev(Activity.INVOICE_VALIDATED, t, clerk, EventOutcome.FAILED, desc="Prüfung mit Abweichungen")
                issues = caught or [CaughtIssue(ErrorCategory.REWORK_LOOP, ExceptionCategory.CLARIFICATION_NEEDED, False, "")]
                for c in issues:
                    ev(Activity.EXCEPTION_DETECTED, t + hours(0.01, 0.3), clerk, EventOutcome.ON_HOLD, c.exception,
                       desc=f"Rechnung angehalten: {c.exception.value}")
                primary = issues[0]
                res.processing_status, res.hold_reason = ProcessingStatus.ON_HOLD, primary.exception
                res.on_hold_since = t
                t = wt(t + hours(0.3, 26))
                internal = primary.exception in (ExceptionCategory.MISSING_GOODS_RECEIPT, ExceptionCategory.MISSING_PO)
                if primary.exception is ExceptionCategory.MISSING_GOODS_RECEIPT:
                    wh = rng.choice(self.role_members[EmployeeRole.WAREHOUSE_CLERK] + self.role_members[EmployeeRole.WAREHOUSE_LEAD])
                    t = ev(Activity.INTERNAL_CLARIFICATION_REQUESTED, t, clerk, EventOutcome.ON_HOLD,
                           desc=f"Wareneingang bei Lager angefragt ({wh.employee_id})")
                    c2 = dict(ctx, recipient_first=wh.first_name, sender_name=f"{wh.first_name} {wh.last_name}")
                    self._mail(t, "missing_gr_internal", spec, clerk_p, self._person(wh), EmailDirection.INTERNAL, c2,
                               lang=Language.DE, thread=thread)
                    if rng.random() < 0.5:
                        self._ticket(t + hours(0.1, 1), TicketCategory.MISSING_GOODS_RECEIPT, TicketPriority.MEDIUM,
                                     TicketChannel.INTERNAL, f"{clerk.first_name} {clerk.last_name}",
                                     f"Wareneingang fehlt – Bestellung {spec.po_reference}",
                                     f"Zur Rechnung {spec.number} (Lieferschein {spec.delivery_note_reference}) ist kein "
                                     f"Wareneingang gebucht. Bitte prüfen.",
                                     "Lieferung lt. Lagerbuch erhalten; Bestätigung per E-Mail, Freigabe über Besteller.",
                                     timedelta(days=rng.randint(1, 6)), self.role_members[EmployeeRole.WAREHOUSE_LEAD][0],
                                     spec, "missing_goods_receipt", department="DEP-WH")
                    t_resp = wt(t + timedelta(hours=rng.randint(20, 140)))
                    ev(Activity.CLARIFICATION_RECEIVED, t_resp, wh, desc="Lager bestätigt Lieferung ohne GR-Buchung")
                    self._mail(t_resp, "missing_gr_reply", spec, self._person(wh), clerk_p, EmailDirection.INTERNAL, c2,
                               lang=Language.DE, thread=thread, department="DEP-WH")
                    t = t_resp
                else:
                    scenario = {
                        ExceptionCategory.MISSING_PO: "missing_po_request",
                        ExceptionCategory.PO_REFERENCE_INVALID: "reference_query",
                        ExceptionCategory.VAT_ISSUE: "vat_query",
                        ExceptionCategory.PRICE_VARIANCE: "amount_query",
                        ExceptionCategory.QUANTITY_VARIANCE: "amount_query",
                        ExceptionCategory.CALCULATION_ERROR: "amount_query",
                        ExceptionCategory.BANK_DETAILS_ISSUE: "bank_query",
                        ExceptionCategory.SUPPLIER_DATA_MISMATCH: "supplier_data_query",
                        ExceptionCategory.CLARIFICATION_NEEDED: "general_query",
                    }[primary.exception]
                    detail = {
                        ExceptionCategory.PRICE_VARIANCE: ("Preisabweichung", "price variance"),
                        ExceptionCategory.QUANTITY_VARIANCE: ("Mengenabweichung zum Wareneingang", "quantity variance against goods receipt"),
                        ExceptionCategory.CALCULATION_ERROR: ("Rechenfehler in den Positionen", "calculation error in the line items"),
                    }.get(primary.exception, ("", ""))
                    vat_text = f"{(spec.vat_rate * 100).normalize()} %, {fmt_amount(vat, s.currency.value)}"
                    c2 = dict(ctx, detail_de=detail[0], detail_en=detail[1], vat_text=vat_text)
                    t = ev(Activity.SUPPLIER_CONTACTED, t, clerk, EventOutcome.ON_HOLD, source=SourceSystem.EMAIL_INBOX,
                           desc=f"Rückfrage an Lieferanten ({scenario})")
                    self._mail(t, scenario, spec, clerk_p, sup_p, EmailDirection.OUTBOUND, c2, thread=thread)
                    lag = rng.randint(2, 12) + (3 if not s.is_domestic else 0)
                    t_resp = self._at(rng, (t + timedelta(days=lag)).date(), 8, 17)
                    t_resp = max(t_resp, t + timedelta(hours=4))
                    reply = {"missing_po_request": "missing_po_reply", "reference_query": "reference_reply",
                             "general_query": "general_reply"}.get(scenario, "correction_reply")
                    ev(Activity.CLARIFICATION_RECEIVED, t_resp, None, source=SourceSystem.EMAIL_INBOX, role="Supplier",
                       desc="Antwort des Lieferanten eingegangen")
                    c3 = dict(c2, contact=s.contact_name)
                    self._mail(t_resp, reply, spec, sup_p, clerk_p, EmailDirection.INBOUND, c3, thread=thread,
                               category=render(scenario, spec.language.value, c2)[0])
                    t = t_resp
                if any(c.needs_correction for c in issues) or primary.exception is ExceptionCategory.PO_REFERENCE_INVALID:
                    t = ev(Activity.INVOICE_CORRECTED, wt(t + hours(0.5, 30)), clerk,
                           desc="Gutschrift/korrigierte Rechnung bzw. korrigierte Referenz erfasst")
                elif internal and primary.exception is ExceptionCategory.MISSING_PO:
                    t = wt(t + hours(1, 48))
                res.processing_status, res.hold_reason, res.on_hold_since = ProcessingStatus.IN_VALIDATION, None, None
                t = ev(Activity.INVOICE_VALIDATED, wt(t + hours(0.2, 6)), clerk, desc="Erneute Prüfung ohne Befund")
            else:
                t = ev(Activity.INVOICE_VALIDATED, t, clerk, desc="Formale und rechnerische Prüfung ohne Befund")
            # ---- matching -------------------------------------------------------
            if spec.po is not None and spec.po_reference is not None:
                auto = spec.channel is InvoiceChannel.PEPPOL
                t = ev(Activity.PO_MATCHED, t + hours(0.05, 0.5) if auto else wt(t + hours(0.2, 8)),
                       None if auto else clerk, desc=f"Bestellung {spec.po.po_number} zugeordnet")
                if spec.kind in ("goods", "duplicate") and spec.delivery is not None and not spec.delivery.gr_missing:
                    gr_dt = datetime.combine(spec.delivery.posting_date, time(rng.randint(9, 15), rng.randint(0, 59)))
                    t_gr = max(t + hours(0.05, 2), gr_dt + hours(0.5, 4))
                    t = ev(Activity.GOODS_RECEIPT_MATCHED, t_gr, None if auto else clerk,
                           desc=f"Wareneingang {self.gr_number[spec.delivery.gr_id]} zugeordnet")
            # ---- approval -------------------------------------------------------
            needs = (spec.kind == "service" or (spec.kind == "duplicate" and spec.po is not None
                                                and spec.po.po_type is POType.SERVICES)
                     or spec.po is None or spec.po_reference is None or gross_eur >= GOODS_APPROVAL_EUR
                     or any(c.category in VARIANCE_NEEDS_APPROVAL for c in caught) or spec.false_positive)
            if needs:
                res.approval_status = InvoiceApprovalStatus.NOT_YET_REQUESTED
                levels = [1] + ([2] if gross_eur >= APPROVAL_L2_EUR else []) + ([3] if gross_eur >= APPROVAL_L3_EUR else [])
                step = 0
                for level in levels:
                    step += 1
                    approver = (self.cost_center_approver.get(spec.cost_center or "CC-4000")
                                if level == 1 else self.role_members[EmployeeRole.HEAD_OF_FINANCE][0]
                                if level == 2 else self.role_members[EmployeeRole.CFO][0])
                    assert approver is not None
                    assigned = t + hours(0.05, 1)
                    ev(Activity.APPROVAL_REQUESTED, assigned, None, source=SourceSystem.APPROVAL_WORKFLOW,
                       desc=f"Freigabe Stufe {level} angefordert bei {approver.employee_id}", dept="DEP-AP")
                    res.processing_status = ProcessingStatus.AWAITING_APPROVAL
                    res.approval_status = InvoiceApprovalStatus.PENDING
                    planted = level == 1 and spec.delayed_approval_days is not None
                    wait = timedelta(days=spec.delayed_approval_days) if planted else self._natural_wait(rng, assigned)
                    sla = timedelta(days=self.cfg.approval_sla_days)
                    escalation = EscalationStatus.NONE
                    if wait > sla:
                        escalation = EscalationStatus.REMINDER_SENT
                        t_rem = assigned + sla
                        if t_rem <= self.snap_end:
                            ev(Activity.APPROVAL_REMINDER_SENT, t_rem, clerk, desc=f"Erinnerung an {approver.employee_id}")
                            c2 = dict(ctx, recipient_first=approver.first_name, assigned_date=fmt_date(assigned.date()))
                            self._mail(t_rem, "approval_reminder", spec, clerk_p, self._person(approver),
                                       EmailDirection.INTERNAL, c2, lang=Language.DE, thread=f"apr:{spec.invoice_id}")
                    manager = self.emp.get(approver.manager_id) if approver.manager_id else None
                    if wait > timedelta(days=ESCALATION_DAYS) and manager is not None:
                        t_esc = assigned + timedelta(days=ESCALATION_DAYS)
                        if t_esc > self.snap_end:
                            self._approvals.append(_ApprovalDraft(spec, approver, level, step, assigned, None,
                                                                  ApprovalOutcome.PENDING, None, escalation,
                                                                  planted_delay=planted))
                            raise _Cutoff
                        self._approvals.append(_ApprovalDraft(
                            spec, approver, level, step, assigned, t_esc, ApprovalOutcome.ESCALATED,
                            f"Keine Reaktion innerhalb von {ESCALATION_DAYS} Tagen – eskaliert an {manager.employee_id}",
                            EscalationStatus.ESCALATED, manager.employee_id, planted_delay=planted))
                        ev(Activity.APPROVAL_ESCALATED, t_esc, None, source=SourceSystem.APPROVAL_WORKFLOW,
                           desc=f"Eskalation an {manager.employee_id}")
                        c2 = dict(ctx, recipient_first=manager.first_name, assigned_date=fmt_date(assigned.date()),
                                  approver=f"{approver.first_name} {approver.last_name}")
                        self._mail(t_esc + timedelta(minutes=5), "approval_escalation", spec, clerk_p,
                                   self._person(manager), EmailDirection.INTERNAL, c2, lang=Language.DE,
                                   thread=f"apr:{spec.invoice_id}")
                        if rng.random() < 0.5:
                            self._ticket(t_esc + hours(0.5, 6), TicketCategory.APPROVAL_WORKFLOW, TicketPriority.MEDIUM,
                                         TicketChannel.INTERNAL, f"{clerk.first_name} {clerk.last_name}",
                                         f"Freigabe Rechnung {spec.number} hängt",
                                         f"Die Freigabe für Rechnung {spec.number} ({s.legal_name}) ist seit "
                                         f"{fmt_date(assigned.date())} offen; Vertretungsregelung im Workflow fehlt.",
                                         "Freigabe an Vorgesetzte/n umgeleitet; Vertretung im Workflow hinterlegt.",
                                         timedelta(days=rng.randint(1, 4)),
                                         self.role_members[EmployeeRole.AP_TEAM_LEAD][0], spec, "approval_escalated")
                        step += 1
                        approver, assigned = manager, t_esc + timedelta(minutes=1)
                        wait = self._natural_wait(rng, assigned)
                        planted, escalation = False, EscalationStatus.NONE
                    decided = assigned + wait
                    if not planted:
                        decided = self._shift_back(rng, decided, assigned)
                    if decided > self.snap_end:
                        self._approvals.append(_ApprovalDraft(spec, approver, level, step, assigned, None,
                                                              ApprovalOutcome.PENDING, None, escalation,
                                                              planted_delay=planted))
                        raise _Cutoff
                    reject = (level == 1 and spec.kind == "service" and not spec.planted and rng.random() < 0.012)
                    outcome = ApprovalOutcome.REJECTED if reject else ApprovalOutcome.APPROVED
                    if reject:
                        comment = "Leistung nicht vollständig erbracht – bitte Rücksprache mit Lieferant."
                    elif escalation is EscalationStatus.REMINDER_SENT:
                        comment = rng.choice(["Verspätet bearbeitet (Urlaub).", "Nach Rücksprache mit der Werkstatt freigegeben.",
                                              "Freigegeben, Leistung erst jetzt bestätigt."])
                    else:
                        comment = rng.choice([None, None, "Sachlich richtig.", "OK", "Leistung erbracht."])
                    self._approvals.append(_ApprovalDraft(spec, approver, level, step, assigned, decided, outcome,
                                                          comment, escalation, planted_delay=planted))
                    t = ev(Activity.APPROVAL_COMPLETED, decided, approver,
                           EventOutcome.REJECTED if reject else EventOutcome.APPROVED, source=SourceSystem.APPROVAL_WORKFLOW,
                           desc=f"Freigabe Stufe {level}: {outcome.value}")
                    if reject:
                        res.approval_status = InvoiceApprovalStatus.REJECTED
                        res.processing_status = ProcessingStatus.REJECTED
                        res.payment_status = InvoicePaymentStatus.NOT_PAYABLE
                        t = ev(Activity.INVOICE_REJECTED, wt(t + hours(0.5, 24)), clerk, EventOutcome.REJECTED,
                               desc="Rechnung nach abgelehnter Freigabe zurückgewiesen")
                        return res
                res.approval_status = InvoiceApprovalStatus.APPROVED
                res.processing_status = ProcessingStatus.APPROVED
            # ---- posting --------------------------------------------------------
            t = wt(t + hours(0.3, 22))
            ev(Activity.INVOICE_POSTED, t, clerk, desc="Rechnung gebucht")
            res.processing_status, res.posting_date = ProcessingStatus.POSTED, t.date()
            # ---- payment --------------------------------------------------------
            t_sched = t + hours(0.5, 6)
            target = due
            if terms[3] > 0 and spec.invoice_date + timedelta(days=terms[4]) >= t_sched.date() + timedelta(days=1):
                target = spec.invoice_date + timedelta(days=terms[4])
            earliest = t_sched.date() + timedelta(days=1)
            run = None
            d = target
            while d >= earliest:
                if is_payment_run_day(d):
                    run = d
                    break
                d -= timedelta(days=1)
            if run is None:
                d = earliest
                while not is_payment_run_day(d):
                    d += timedelta(days=1)
                run = d
            fin = self.role_members[EmployeeRole.HEAD_OF_FINANCE][0]
            ev(Activity.PAYMENT_SCHEDULED, t_sched, None, source=SourceSystem.ERP, dept="DEP-FIN",
               desc=f"Zahlung für Zahllauf {payment_run_id(run)} vorgesehen ({fmt_date(run)})")
            res.payment_status = InvoicePaymentStatus.SCHEDULED
            correct = any(c.needs_correction for c in caught) and spec.corrected is not None
            amount = spec.corrected.gross if correct and spec.corrected is not None else gross
            discount = Decimal("0.00")
            if terms[3] > 0 and run <= spec.invoice_date + timedelta(days=terms[4]):
                discount = money(amount * terms[3])
            iban_used = self._master_iban_at(s, run) or s.iban
            t_pay = datetime.combine(run, time(10, rng.randint(0, 45)))
            if t_pay > self.snap_end:
                self._payments.append(_PaymentDraft(spec, t_sched.date(), run, amount - discount, discount,
                                                    PaymentRecordStatus.SCHEDULED, iban_used))
                raise _Cutoff
            if not iban_is_valid(iban_used):
                self._payments.append(_PaymentDraft(spec, t_sched.date(), run, amount - discount, discount,
                                                    PaymentRecordStatus.RETURNED, iban_used))
                ev(Activity.PAYMENT_FAILED, t_pay + timedelta(hours=rng.randint(2, 30)), None, EventOutcome.FAILED,
                   source=SourceSystem.BANKING_SIMULATED, dept="DEP-FIN", desc="Rücklastschrift: Konto ungültig (simuliert)")
                res.payment_status = InvoicePaymentStatus.PAYMENT_FAILED
                t = wt(t_pay + timedelta(days=1))
                ev(Activity.SUPPLIER_CONTACTED, t, clerk, EventOutcome.ON_HOLD, source=SourceSystem.EMAIL_INBOX,
                   desc="Bankverbindung beim Lieferanten angefragt")
                res.processing_status, res.hold_reason = ProcessingStatus.ON_HOLD, ExceptionCategory.BANK_DETAILS_ISSUE
                res.on_hold_since = t
                self._mail(t, "payment_returned", spec, clerk_p, sup_p, EmailDirection.OUTBOUND, ctx, thread=thread)
                self._ticket(t + hours(0.1, 2), TicketCategory.PAYMENT_RETURNED, TicketPriority.HIGH,
                             TicketChannel.INTERNAL, f"{fin.first_name} {fin.last_name}",
                             f"Zahlung zurückgegeben – {s.legal_name}",
                             f"Die Zahlung zu Rechnung {spec.number} wurde von der Bank zurückgegeben (Konto ungültig). "
                             f"Stammdaten des Kreditors {s.supplier_id} prüfen.", None, None,
                             self.role_members[EmployeeRole.AP_TEAM_LEAD][0], spec, "payment_returned",
                             open_status=TicketStatus.WAITING_FOR_REPLY)
                return res
            self._payments.append(_PaymentDraft(spec, t_sched.date(), run, amount - discount, discount,
                                                PaymentRecordStatus.EXECUTED, iban_used))
            ev(Activity.PAYMENT_COMPLETED, t_pay, None, source=SourceSystem.BANKING_SIMULATED, dept="DEP-FIN",
               desc=f"Überweisung ausgeführt (simuliert), {fmt_amount(amount - discount, s.currency.value)}")
            res.processing_status, res.payment_status, res.payment_date = ProcessingStatus.PAID, InvoicePaymentStatus.PAID, run
        except _Cutoff:
            pass
        return res

    # --------------------------------------------------- communication pass
    def _post_simulation_communication(self) -> None:
        rng = self._rng("communication")
        ap_queries = _Person(None, "Kreditorenbuchhaltung NordWerk", AP_QUERIES, "AP queries", "DEP-AP")
        master_box = _Person(None, "Stammdatenpflege NordWerk", MASTER_DATA_MAILBOX, "Master data", "DEP-AP")
        lead = self.role_members[EmployeeRole.AP_TEAM_LEAD][0]
        clerks = self.role_members[EmployeeRole.AP_CLERK]
        for spec in self.specs:
            res = self._results[spec.invoice_id]
            s = spec.supplier
            terms = ref.PAYMENT_TERMS[spec.terms_code]
            due = spec.invoice_date + timedelta(days=terms[2])
            clerk = self._clerk_for(spec, self._rng("process", spec.invoice_id))
            ctx = self._ctx(spec, clerk)
            sup_p = self._supplier_person(s)
            paid_dt = datetime.combine(res.payment_date, time(10)) if res.payment_date else None
            # overdue reminders from suppliers (e-mail or phone ticket)
            if res.payment_status is not InvoicePaymentStatus.NOT_PAYABLE:
                t_rem = self._at(rng, due + timedelta(days=rng.randint(6, 14)))
                if t_rem <= self.snap_end and (paid_dt is None or t_rem < paid_dt):
                    show = rng.random() < 0.6
                    c2 = dict(ctx, subject_ref_de=f" – Rechnung {spec.number}" if show else "",
                              subject_ref_en=f" – invoice {spec.number}" if show else "")
                    if rng.random() < 0.65:
                        self._mail(t_rem, "overdue_enquiry", spec, sup_p, ap_queries, EmailDirection.INBOUND, c2,
                                   invoice_visible=show, thread=f"overdue:{spec.invoice_id}")
                    else:
                        status_de = res.processing_status.value
                        self._ticket(t_rem, TicketCategory.PAYMENT_STATUS, TicketPriority.HIGH, TicketChannel.PHONE,
                                     f"{s.contact_name} ({s.legal_name})", f"Mahnung Rechnung {spec.number}",
                                     f"Lieferant ruft an: Rechnung {spec.number} vom {fmt_date(spec.invoice_date)} über "
                                     f"{ctx['amount']} war am {fmt_date(due)} fällig und ist noch nicht bezahlt.",
                                     f"Status geprüft ({status_de}); Lieferant über voraussichtlichen Zahltermin informiert.",
                                     timedelta(hours=rng.randint(2, 72)), clerk, spec, "overdue_phone_call")
            # payment status enquiries for invoices on hold or waiting long
            if res.on_hold_since is not None and rng.random() < 0.6:
                t_q = self._at(rng, (res.on_hold_since + timedelta(days=rng.randint(8, 20))).date())
                if t_q <= self.snap_end:
                    show = rng.random() < 0.6
                    c2 = dict(ctx, subject_ref_de=f" Rechnung {spec.number}" if show else "",
                              subject_ref_en=f" invoice {spec.number}" if show else "",
                              status_de="Klärung offen", status_en="clarification pending")
                    c2["subject_ref_de"] = (" – " + c2["subject_ref_de"].strip()) if show else ""
                    c2["subject_ref_en"] = (" – " + c2["subject_ref_en"].strip()) if show else ""
                    self._mail(t_q, "payment_status_enquiry", spec, sup_p, ap_queries, EmailDirection.INBOUND, c2,
                               invoice_visible=show, thread=f"status:{spec.invoice_id}")
                    reply_t = self._work_time(rng, t_q + timedelta(hours=rng.randint(3, 40)))
                    self._mail(reply_t, "payment_status_reply", spec, self._person(clerk), sup_p, EmailDirection.OUTBOUND,
                               c2, thread=f"status:{spec.invoice_id}")
                if res.processing_status is ProcessingStatus.ON_HOLD and rng.random() < 0.5 and spec.po is not None:
                    req = self.emp[spec.po.requester_employee_id]
                    t_b = self._at(rng, (res.on_hold_since + timedelta(days=rng.randint(3, 10))).date())
                    self._ticket(t_b, TicketCategory.BLOCKED_INVOICE, TicketPriority.MEDIUM, TicketChannel.PORTAL,
                                 f"{req.first_name} {req.last_name}", f"Warum ist Rechnung {spec.number} gesperrt?",
                                 f"Der Lieferant {s.legal_name} fragt nach der Zahlung von Rechnung {spec.number}. "
                                 f"Warum ist die Rechnung gesperrt?", None, None, clerk, spec, "blocked_invoice_question",
                                 department=req.department_id, open_status=TicketStatus.WAITING_FOR_REPLY)
        # vendor-master related correspondence
        for sid in sorted(self.master_overrides):
            o = self.master_overrides[sid]
            s = self.sup[sid]
            if o.get("kind") == "bank_change":
                t = self._at(rng, o["changed"] - timedelta(days=rng.randint(1, 4)))
                c2 = {"new_iban": o["iban"], "contact": s.contact_name, "supplier": s.legal_name}
                self._mail(t, "master_data_bank", None, self._supplier_person(s, lookalike=True), master_box,
                           EmailDirection.INBOUND, c2, lang=s.preferred_language, supplier=s, supplier_visible=False,
                           thread=f"md:{sid}")
                self._ticket(t + timedelta(hours=2), TicketCategory.MASTER_DATA_CHANGE, TicketPriority.MEDIUM,
                             TicketChannel.EMAIL, f"{s.contact_name} ({s.legal_name})",
                             f"Bankverbindung ändern – {s.legal_name}",
                             "Lieferant teilt per E-Mail eine neue Bankverbindung mit und bittet um Aktualisierung.",
                             "Bankverbindung im Kreditorenstamm geändert.",
                             timedelta(days=max(0, (o["changed"] - t.date()).days), hours=3),
                             rng.choice(clerks), None, "bank_change_request", supplier=s)
            elif o.get("kind") == "invalid_iban":
                t = self._at(rng, o["changed"] - timedelta(days=rng.randint(1, 3)))
                c2 = {"new_iban": s.iban, "contact": s.contact_name, "supplier": s.legal_name}
                self._mail(t, "master_data_bank", None, self._supplier_person(s), master_box, EmailDirection.INBOUND,
                           c2, lang=s.preferred_language, supplier=s, thread=f"md:{sid}")
        # address-change notifications (master data maintenance noise)
        for s in rng.sample(self.suppliers, max(3, len(self.suppliers) // 15)):
            city, plzs, streets = rng.choice(ref.CITIES[s.country])
            c2 = {"new_address": f"{rng.choice(streets)} {rng.randint(1, 120)}, {rng.choice(plzs)} {city}",
                  "contact": s.contact_name, "supplier": s.legal_name}
            t = self._at(rng, self._sample_date(rng, self.cfg.period_start, self.snapshot - timedelta(days=2)))
            self._mail(t, "master_data_address", None, self._supplier_person(s), master_box, EmailDirection.INBOUND, c2,
                       lang=s.preferred_language, supplier=s, thread=f"addr:{s.supplier_id}")
        # fill e-mails / tickets up to their targets with realistic routine traffic
        self._fill_communication(rng, lead)

    def _fill_communication(self, rng: random.Random, lead: Employee) -> None:
        clerks = self.role_members[EmployeeRole.AP_CLERK]
        # routine payment-status questions answered quickly (paid invoices)
        paid = [s for s in self.specs if self._results[s.invoice_id].payment_status is InvoicePaymentStatus.PAID]
        rng.shuffle(paid)
        ap_queries = _Person(None, "Kreditorenbuchhaltung NordWerk", AP_QUERIES, "AP queries", "DEP-AP")
        i = 0
        min_enquiries = round(self.cfg.emails * 0.08)
        made = 0
        while (len(self._emails) < self.cfg.emails or made < min_enquiries) and i < len(paid):
            spec = paid[i]
            i += 1
            res = self._results[spec.invoice_id]
            assert res.payment_date is not None
            q_day = res.payment_date - timedelta(days=rng.randint(1, 10))
            if q_day <= spec.received_date:
                continue
            clerk = self._clerk_for(spec, rng)
            show = rng.random() < 0.7
            c2 = dict(self._ctx(spec, clerk), subject_ref_de=f" – Rechnung {spec.number}" if show else "",
                      subject_ref_en=f" – invoice {spec.number}" if show else "",
                      status_de=f"Zahlung für den {fmt_date(res.payment_date)} vorgesehen",
                      status_en=f"payment planned for {fmt_date(res.payment_date, 'en')}")
            t_q = self._at(rng, q_day)
            self._mail(t_q, "payment_status_enquiry", spec, self._supplier_person(spec.supplier), ap_queries,
                       EmailDirection.INBOUND, c2, invoice_visible=show, thread=f"status:{spec.invoice_id}")
            self._mail(self._work_time(rng, t_q + timedelta(hours=rng.randint(2, 30))), "payment_status_reply", spec,
                       self._person(clerk), self._supplier_person(spec.supplier), EmailDirection.OUTBOUND, c2,
                       thread=f"status:{spec.invoice_id}")
            made += 1
        # tickets: recurring helpdesk topics
        topics = [
            (TicketCategory.ACCESS_REQUEST, TicketPriority.LOW, "Zugriff auf Freigabe-Workflow",
             "Neue Kostenstellenvertretung benötigt Zugriff auf den Freigabe-Workflow.",
             "Berechtigung eingerichtet."),
            (TicketCategory.VAT_QUESTION, TicketPriority.LOW, "Frage zum Reverse-Charge-Verfahren",
             "Lieferant fragt, ob für Leistungen an NordWerk das Reverse-Charge-Verfahren anzuwenden ist.",
             "Hinweis auf §13b UStG und Angabe der USt-IdNr. von NordWerk gegeben."),
            (TicketCategory.PAYMENT_STATUS, TicketPriority.MEDIUM, "Zahlungsavis gewünscht",
             "Lieferant bittet um ein Zahlungsavis für die letzte Überweisung.", "Zahlungsavis per E-Mail versendet."),
            (TicketCategory.MASTER_DATA_CHANGE, TicketPriority.LOW, "Ansprechpartner aktualisieren",
             "Lieferant meldet einen neuen Ansprechpartner für die Buchhaltung.", "Kontaktdaten aktualisiert."),
            (TicketCategory.E_INVOICE_IMPORT_ERROR, TicketPriority.MEDIUM, "Peppol-Zustellung schlägt fehl",
             "Lieferant meldet eine fehlgeschlagene Peppol-Zustellung an NordWerk.",
             "Peppol-ID von NordWerk erneut mitgeteilt; Zustellung erfolgreich wiederholt."),
        ]
        n = 0
        while len(self._tickets) < self.cfg.support_tickets:
            cat, prio, subject, desc, resolution = topics[n % len(topics)]
            n += 1
            s = rng.choice(self.suppliers)
            created = self._at(rng, self._sample_date(rng, self.cfg.period_start, self.snapshot))
            internal = cat is TicketCategory.ACCESS_REQUEST
            self._ticket(created, cat, prio, TicketChannel.INTERNAL if internal else rng.choice(
                [TicketChannel.EMAIL, TicketChannel.PHONE, TicketChannel.PORTAL]),
                rng.choice(self.employees).last_name if internal else f"{s.contact_name} ({s.legal_name})",
                subject, desc, resolution, timedelta(hours=rng.randint(1, 96)),
                lead if internal else rng.choice(clerks), None, f"routine:{cat.value}",
                supplier=None if internal else s)

    # ============================================================ assembly
    def _assemble(self) -> Stage1Dataset:
        cfg = self.cfg
        # ---- suppliers / vendor master ---------------------------------
        clerks = self.role_members[EmployeeRole.AP_CLERK] + self.role_members[EmployeeRole.AP_TEAM_LEAD]
        mrng = self._rng("master")
        masters: list[SupplierMasterRecord] = []
        for s in self.suppliers:
            o = self.master_overrides.get(s.supplier_id, {})
            changed = min(s.created_date + timedelta(days=mrng.randint(0, 900)), self.snapshot)
            data: dict[str, Any] = {
                "master_record_id": f"SMR-{s.supplier_id[4:]}", "supplier_id": s.supplier_id,
                "vendor_account": f"7{int(s.supplier_id[4:]):04d}", "company_code": "NW01",
                "reconciliation_account": "160000", "legal_name": s.legal_name, "street": s.street,
                "postal_code": s.postal_code, "city": s.city, "country": s.country, "vat_id": s.vat_id,
                "iban": s.iban, "bic": s.bic, "bank_name": s.bank_name, "currency": s.currency,
                "payment_terms_code": s.payment_terms_code,
                "payment_method": PaymentMethod.SEPA_CREDIT_TRANSFER if s.currency is Currency.EUR
                else PaymentMethod.INTERNATIONAL_TRANSFER,
                "payment_block": s.status is SupplierStatus.BLOCKED, "created_date": s.created_date,
                "last_changed_date": changed, "last_changed_by": mrng.choice(clerks).employee_id,
            }
            if o.get("kind") in ("invalid_iban", "bank_change"):
                data["iban"] = o["iban"]
                data["last_changed_date"] = max(o["changed"], s.created_date)
                if o.get("kind") == "bank_change":
                    data["bic"], data["bank_name"] = o["bic"], o["bank_name"]
            elif o.get("kind") == "missing":
                data[o["field"]] = None
                for extra in o.get("also_none", []):
                    data[extra] = None
            masters.append(SupplierMasterRecord(**data))

        # ---- goods receipts --------------------------------------------
        goods_receipts: list[GoodsReceipt] = []
        gr_lines: list[GoodsReceiptLineItem] = []
        receivers = self.role_members[EmployeeRole.WAREHOUSE_CLERK] + self.role_members[EmployeeRole.WAREHOUSE_LEAD]
        grng = self._rng("goods-receipts")
        received_per_line: dict[str, Decimal] = defaultdict(Decimal)
        for d in sorted([d for d in self.deliveries if not d.gr_missing], key=lambda d: d.gr_id or ""):
            assert d.gr_id is not None
            totals = [Decimal(0), Decimal(0), Decimal(0)]
            line_items = []
            for n, line in enumerate([ln for ln in d.po_lines if ln.line_number in d.quantities], start=1):
                no = line.line_number
                rec, acc, rej = d.override.get(no, (d.quantities[no], d.accepted(no), d.rejected.get(no, Decimal(0))))
                totals = [totals[0] + rec, totals[1] + acc, totals[2] + rej]
                received_per_line[line.po_line_id] += rec
                line_items.append(GoodsReceiptLineItem(
                    gr_line_id=f"{d.gr_id}-L{n:02d}", gr_id=d.gr_id, po_line_id=line.po_line_id, line_number=n,
                    unit=line.unit, received_quantity=rec, accepted_quantity=acc, rejected_quantity=rej))
            s = self.sup[d.po.supplier_id]
            wh = (ref.WAREHOUSES[1] if s.category is SupplierCategory.RAW_MATERIALS else
                  ref.WAREHOUSES[2] if s.category is SupplierCategory.MRO else ref.WAREHOUSES[0])
            any_rej = totals[2] > 0
            status = InspectionStatus.PARTIALLY_REJECTED if any_rej else (
                InspectionStatus.PASSED_WITH_REMARKS if grng.random() < 0.06 else InspectionStatus.PASSED)
            goods_receipts.append(GoodsReceipt(
                gr_id=d.gr_id, gr_number=self.gr_number[d.gr_id], po_id=d.po.po_id, supplier_id=d.po.supplier_id,
                delivery_note_number=d.delivery_note, receipt_date=d.receipt_date, posting_date=d.posting_date,
                receiving_employee_id=grng.choice(receivers).employee_id, warehouse=wh, inspection_status=status,
                total_received_quantity=totals[0], total_accepted_quantity=totals[1], total_rejected_quantity=totals[2]))
            gr_lines.extend(line_items)

        # ---- purchase orders (final status) ----------------------------
        last_invoice: dict[str, date] = {}
        for spec in self.specs:
            if spec.po is not None:
                last_invoice[spec.po.po_id] = max(last_invoice.get(spec.po.po_id, spec.invoice_date), spec.invoice_date)
        purchase_orders = []
        for po in self.purchase_orders:
            if po.po_type is POType.GOODS:
                lines = self.po_lines[po.po_id]
                got = [received_per_line[ln.po_line_id] for ln in lines]
                if all(g >= ln.quantity for g, ln in zip(got, lines, strict=True)):
                    status = POStatus.FULLY_RECEIVED
                elif any(g > 0 for g in got):
                    status = POStatus.PARTIALLY_RECEIVED
                else:
                    status = POStatus.OPEN
            else:
                status = POStatus.CLOSED if last_invoice.get(po.po_id, po.order_date) < self.snapshot - timedelta(days=60) \
                    else POStatus.OPEN
            purchase_orders.append(po.model_copy(update={"status": status}))
        po_lines = [ln for po in self.purchase_orders for ln in self.po_lines[po.po_id]]

        # ---- invoices ----------------------------------------------------
        invoices: list[Invoice] = []
        inv_lines: list[InvoiceLineItem] = []
        for spec in self.specs:
            res = self._results[spec.invoice_id]
            lines, net, vat, gross = spec.amounts()
            terms = ref.PAYMENT_TERMS[spec.terms_code]
            first_desc = spec.lines[0].description
            de = spec.language is Language.DE
            if spec.kind in ("goods",) or (spec.kind == "duplicate" and spec.delivery is not None):
                desc = (f"Lieferung {spec.delivery_note_reference}: {first_desc}" if de
                        else f"Delivery {spec.delivery_note_reference}: {first_desc}")
            elif spec.po is not None:
                period = (spec.invoice_date.replace(day=1) - timedelta(days=1)).strftime("%m/%Y")
                desc = f"{first_desc} – Leistungszeitraum {period}" if de else f"{first_desc} – service period {period}"
            else:
                desc = first_desc
            if len(spec.lines) > 1:
                desc += " u. a." if de else " et al."
            invoices.append(Invoice(
                invoice_id=spec.invoice_id, invoice_number=spec.number, supplier_id=spec.supplier.supplier_id,
                invoice_date=spec.invoice_date, received_date=spec.received_date,
                due_date=spec.invoice_date + timedelta(days=terms[2]), currency=spec.supplier.currency,
                net_amount=net, vat_rate=spec.vat_rate, vat_amount=vat, gross_amount=gross,
                po_reference=spec.po_reference, delivery_note_reference=spec.delivery_note_reference,
                supplier_name_on_invoice=spec.name_on_invoice, supplier_vat_id_on_invoice=spec.vat_id_on_invoice,
                supplier_iban_on_invoice=spec.iban_on_invoice, payment_terms_code=spec.terms_code,
                payment_terms_text=terms[0] if de else terms[1], description=desc,
                invoice_format=spec.invoice_format, channel=spec.channel, language=spec.language,
                cost_center=spec.cost_center, processing_status=res.processing_status,
                approval_status=res.approval_status, payment_status=res.payment_status, hold_reason=res.hold_reason,
                posting_date=res.posting_date, payment_date=res.payment_date,
            ))
            for n, (line, (l_net, l_vat, l_gross)) in enumerate(zip(spec.lines, lines, strict=True), start=1):
                inv_lines.append(InvoiceLineItem(
                    line_id=f"{spec.invoice_id}-L{n:02d}", invoice_id=spec.invoice_id, line_number=n,
                    po_line_number=line.po_line_number, description=line.description, quantity=line.quantity,
                    unit=line.unit, unit_price=line.unit_price, net_amount=l_net, vat_rate=line.vat_rate,
                    vat_amount=l_vat, gross_amount=l_gross))

        # ---- approvals ---------------------------------------------------
        self._approvals.sort(key=lambda a: (a.assigned_at, a.spec.invoice_id, a.step))
        approvals = []
        for n, a in enumerate(self._approvals, start=1):
            a.approval_id = f"APR-{n:06d}"
            approvals.append(Approval(
                approval_id=a.approval_id, invoice_id=a.spec.invoice_id, employee_id=a.employee.employee_id,
                approval_role=a.employee.role, approval_level=a.level, step_number=a.step, assigned_at=a.assigned_at,
                decided_at=a.decided_at, outcome=a.outcome, comments=a.comments, escalation_status=a.escalation,
                escalated_to_employee_id=a.escalated_to))

        # ---- payments (+ planted duplicate payment references) ----------
        self._payments.sort(key=lambda p: (p.scheduled_date, p.run_date, p.spec.invoice_id))
        for n, p in enumerate(self._payments, start=1):
            p.payment_id = f"PAY-{n:06d}"
            p.reference = f"NW-ZL-{p.run_date.year}-{n:06d}"
        self._plant_duplicate_payment_references()
        payments = []
        for p in self._payments:
            s = p.spec.supplier
            de = p.spec.language is Language.DE
            payments.append(Payment(
                payment_id=p.payment_id, invoice_id=p.spec.invoice_id, supplier_id=s.supplier_id,
                payment_run_id=payment_run_id(p.run_date), payment_reference=p.reference,
                remittance_information=(f"Rechnung {p.spec.number} vom {fmt_date(p.spec.invoice_date)}" if de
                                        else f"Invoice {p.spec.number} dated {fmt_date(p.spec.invoice_date, 'en')}"),
                scheduled_date=p.scheduled_date, payment_date=p.run_date, amount=p.amount, discount_amount=p.discount,
                currency=s.currency, status=p.status,
                method=PaymentMethod.SEPA_CREDIT_TRANSFER if s.currency is Currency.EUR
                else PaymentMethod.INTERNATIONAL_TRANSFER,
                iban_used=p.iban_used,
                simulated_bank_reference="SIM-" + hashlib.sha256(
                    f"{cfg.seed}:{p.payment_id}".encode()).hexdigest()[:16].upper()))

        # ---- process events ---------------------------------------------
        flat = []
        for spec in self.specs:
            for k, e in enumerate(self._results[spec.invoice_id].events):
                flat.append((e["timestamp"], spec.invoice_id, k, spec, e))
        flat.sort(key=lambda x: (x[0], x[1], x[2]))
        events = []
        for n, (_ts, inv_id, _k, spec, e) in enumerate(flat, start=1):
            emp: Employee | None = e["employee"]
            events.append(ProcessEvent(
                event_id=f"EV-{n:07d}", case_id=f"CASE-{inv_id[4:]}", invoice_id=inv_id, activity=e["activity"],
                timestamp=e["timestamp"], department_id=e["dept"], employee_id=emp.employee_id if emp else None,
                role=e["role"], outcome=e["outcome"], supplier_id=spec.supplier.supplier_id,
                exception_category=e["exc"], source_system=e["source"], description=e["description"]))

        # ---- e-mails and tickets ------------------------------------------
        self._emails.sort(key=lambda m: (m.timestamp, m.thread_key, m.scenario))
        threads: dict[str, str] = {}
        emails, links = [], []
        for n, m in enumerate(self._emails, start=1):
            thread_id = threads.setdefault(m.thread_key, f"THR-{len(threads) + 1:06d}")
            email_id = f"EML-{n:06d}"
            emails.append(Email(
                email_id=email_id, thread_id=thread_id, timestamp=m.timestamp, direction=m.direction,
                sender_name=m.sender.name, sender_address=m.sender.address, recipient_name=m.recipient.name,
                recipient_address=m.recipient.address, subject=m.subject, body=m.body, language=m.language,
                department_id=m.department_id, related_supplier_id=m.supplier_id, related_invoice_id=m.invoice_id,
                category=m.category, attachment_name=m.attachment))
            links.append((m.timestamp, "email", email_id, m.true_supplier_id, m.true_invoice_id, m.scenario))
        self._tickets.sort(key=lambda t: (t.created_at, t.scenario, t.true_invoice_id or "", t.subject))
        tickets = []
        for n, tk in enumerate(self._tickets, start=1):
            ticket_id = f"TCK-{n:06d}"
            closed = None
            if tk.resolution is not None and tk.resolve_after is not None:
                closed = tk.created_at + tk.resolve_after
                if closed > self.snap_end:
                    closed = None
            status = (TicketStatus.CLOSED if closed is not None and closed < self.snap_end - timedelta(days=2)
                      else TicketStatus.RESOLVED if closed is not None else tk.open_status)
            tickets.append(SupportTicket(
                ticket_id=ticket_id, created_at=tk.created_at, closed_at=closed, category=tk.category,
                priority=tk.priority, status=status, channel=tk.channel, requester_name=tk.requester_name,
                subject=tk.subject, description=tk.description, resolution=tk.resolution if closed else None,
                department_id=tk.department_id, assigned_employee_id=tk.assigned_employee_id,
                related_invoice_id=tk.invoice_id, related_supplier_id=tk.supplier_id))
            links.append((tk.created_at, "support_ticket", ticket_id, tk.true_supplier_id, tk.true_invoice_id,
                          tk.scenario))
        comm_links = [
            CommunicationLink(link_id=f"CL-{n:06d}", record_type=rt, record_id=rid, true_supplier_id=sid,
                              true_invoice_id=iid, scenario=sc)
            for n, (_, rt, rid, sid, iid, sc) in enumerate(links, start=1)
        ]

        # ---- outcome labels (exhaustive) and interactions ----------------
        self._label_outcomes(invoices, approvals, events)
        self._link_interactions()
        planted_errors = [GroundTruthRecord(**lab) for lab in self._labels]

        return Stage1Dataset(
            company=[self.company], departments=self.departments, employees=self.employees,
            suppliers=self.suppliers, supplier_master_records=masters, purchase_orders=purchase_orders,
            purchase_order_line_items=po_lines, goods_receipts=goods_receipts, goods_receipt_line_items=gr_lines,
            invoices=invoices, invoice_line_items=inv_lines, approvals=approvals, payments=payments, emails=emails,
            support_tickets=tickets, process_events=events, planted_errors=planted_errors,
            communication_links=comm_links,
        )

    def _plant_duplicate_payment_references(self) -> None:
        rng = self._rng("payment-references")
        count = self.cfg.n_planted(ErrorCategory.DUPLICATE_PAYMENT_REFERENCE, base=len(self._payments))
        by_run: dict[date, list[_PaymentDraft]] = defaultdict(list)
        for p in self._payments:
            by_run[p.run_date].append(p)
        used: set[str] = set()
        eligible = [p for p in self._payments if p.status is not PaymentRecordStatus.RETURNED]
        for n in range(count):
            if n % 2 == 0:  # re-keyed reference within the same payment run
                runs = [ps for ps in by_run.values() if sum(1 for x in ps if x.payment_id not in used) >= 2]
                if not runs:
                    continue
                run = rng.choice(sorted(runs, key=lambda ps: ps[0].run_date))
                free = [x for x in run if x.payment_id not in used and x.status is not PaymentRecordStatus.RETURNED]
                if len(free) < 2:
                    continue
                first, later = free[0], rng.choice(free[1:])
                method, desc = "reference_rekeyed_in_same_run", "Payment reference re-used for a second payment in the same run"
            else:  # reference of an older payment reused later
                free = [x for x in eligible if x.payment_id not in used]
                if len(free) < 10:
                    continue
                later = rng.choice(free[len(free) // 2:])
                first = rng.choice([x for x in free if x.run_date < later.run_date] or free[:1])
                if first is later:
                    continue
                method, desc = "old_reference_reused", "Payment reference of an earlier payment re-used in a later run"
            used.update({first.payment_id, later.payment_id})
            old = later.reference
            later.reference = first.reference
            self._label(ErrorCategory.DUPLICATE_PAYMENT_REFERENCE, EntityType.PAYMENT, later.payment_id,
                        [first.payment_id, later.spec.invoice_id], desc, method, ["payment_reference"],
                        expected=old, actual=first.reference, baseline=False)

    def _label_outcomes(self, invoices: list[Invoice], approvals: list[Approval], events: list[ProcessEvent]) -> None:
        sla = timedelta(days=self.cfg.approval_sla_days)
        drafts = {a.approval_id: a for a in self._approvals}
        for a in approvals:
            waited = (a.decided_at or self.snap_end) - a.assigned_at
            if waited > sla:
                d = drafts[a.approval_id]
                bottleneck = d.spec.cost_center == BOTTLENECK_COST_CENTER
                self._label(ErrorCategory.DELAYED_APPROVAL, EntityType.APPROVAL, a.approval_id, [a.invoice_id],
                            f"Approval step waited {waited.total_seconds() / 86400:.1f} days "
                            f"(SLA {self.cfg.approval_sla_days} days)",
                            ("approver_inactivity" + ("_bottleneck_approver" if bottleneck else "")) if d.planted_delay
                            else "emergent:unexpected_wait", ["assigned_at", "decided_at", "escalation_status"],
                            planted=d.planted_delay, expected=f"<= {self.cfg.approval_sla_days} days",
                            actual=f"{waited.total_seconds() / 86400:.1f} days",
                            severity=Severity.HIGH if waited > timedelta(days=ESCALATION_DAYS) else Severity.MEDIUM,
                            baseline=True)
        validated: dict[str, int] = defaultdict(int)
        for e in events:
            if e.activity is Activity.INVOICE_VALIDATED:
                validated[e.invoice_id] += 1
        for inv_id in sorted(validated):
            if validated[inv_id] > 1:
                spec = self.spec_by_id[inv_id]
                if spec.data_entry_rework:
                    method, planted = "data_entry_error_rework", True
                elif spec.caught:
                    method, planted = "emergent:revalidation_after_exception_" + spec.caught[0].exception.value, False
                elif spec.false_positive:
                    method, planted = "emergent:revalidation_after_unnecessary_clarification", False
                else:
                    method, planted = "emergent:unexplained", False
                self._label(ErrorCategory.REWORK_LOOP, EntityType.PROCESS_CASE, f"CASE-{inv_id[4:]}", [inv_id],
                            f"Invoice validated {validated[inv_id]} times before release", method,
                            ["process_events.activity"], planted=planted, expected="1 validation",
                            actual=f"{validated[inv_id]} validations", baseline=True)
        for inv in invoices:
            late = inv.payment_date is not None and inv.payment_date > inv.due_date
            open_overdue = (inv.payment_status not in (InvoicePaymentStatus.PAID, InvoicePaymentStatus.NOT_PAYABLE)
                            and inv.due_date < self.snapshot)
            if not (late or open_overdue):
                continue
            spec = self.spec_by_id[inv.invoice_id]
            days = ((inv.payment_date or self.snapshot) - inv.due_date).days
            if spec.stall_days:
                method, planted = "invoice_stalled_in_inbox", True
            elif spec.caught or spec.delayed_approval_days or spec.false_positive or spec.planted:
                method, planted = "emergent:consequence_of_exception_or_approval_delay", False
            elif any(p.spec is spec and p.status is PaymentRecordStatus.RETURNED for p in self._payments):
                method, planted = "emergent:payment_returned", False
            else:
                method, planted = "emergent:process_cycle_time_exceeds_payment_terms", False
            self._label(ErrorCategory.OVERDUE_INVOICE, EntityType.INVOICE, inv.invoice_id, [],
                        f"{'Paid' if late else 'Still unpaid'} {days} days after the due date",
                        method, ["due_date", "payment_date", "payment_status"], planted=planted,
                        expected=f"paid by {inv.due_date.isoformat()}",
                        actual=inv.payment_date.isoformat() if inv.payment_date else "unpaid",
                        severity=Severity.HIGH if days > 30 else Severity.MEDIUM)

    def _link_interactions(self) -> None:
        keys: dict[str, set[str]] = {}
        index: dict[str, list[str]] = defaultdict(list)
        for lab in self._labels:
            k = {lab["entity_id"]} | {r for r in lab["related_entity_ids"]
                                      if r.split("-")[0] in ("INV", "SMR", "PAY", "APR", "CASE", "GR")}
            k |= {f"INV-{x[5:11]}" for x in k if x.startswith("CASE-")}
            k |= {x[:10] for x in k if x.startswith("INV-") and "-L" in x}
            keys[lab["gt_id"]] = k
            for key in k:
                index[key].append(lab["gt_id"])
        for lab in self._labels:
            others = {g for key in keys[lab["gt_id"]] for g in index[key]} - {lab["gt_id"]}
            lab["interacts_with"] = sorted(others)


def generate_dataset(config: GenerationConfig | None = None) -> Stage1Dataset:
    return Stage1Generator(config).generate()
