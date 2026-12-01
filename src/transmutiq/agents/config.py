"""Stage 6 exception-agent configuration: tolerances, VAT rules, the rule catalogue and decision thresholds.

Everything that influences a finding, a risk score or a decision is configured here and published with each
run (``config_hash`` in the audit trail), so a decision can always be traced back to the exact rule set that
produced it. The defaults are documented in docs/methodology/EXCEPTION_DETECTION_METHODOLOGY.md.

A JSON file can override any field (``--config``); ``--write-default-config`` writes the defaults.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

AGENT_VERSION = "6.0.0"


class FindingSeverity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


SEVERITY_ORDER = {s: i for i, s in enumerate(FindingSeverity)}


class EmailTemplate(str, Enum):
    """Supplier-facing correspondence types (German drafts with English explanations)."""

    MISSING_PURCHASE_ORDER = "missing_purchase_order"
    INCORRECT_INVOICE_AMOUNT = "incorrect_invoice_amount"
    VAT_DISCREPANCY = "vat_discrepancy"
    MISSING_GOODS_RECEIPT = "missing_goods_receipt"
    DUPLICATE_INVOICE = "duplicate_invoice"
    INVALID_INVOICE_DETAILS = "invalid_invoice_details"
    SUPPLIER_MASTER_DATA_CLARIFICATION = "supplier_master_data_clarification"


class RuleSpec(BaseModel):
    """One deterministic control: its severity, risk points and what it does to the decision."""

    model_config = ConfigDict(extra="forbid")

    code: str
    check: str = Field(description="Agent check that raises it (supplier_verification, invoice_validation, ...)")
    title: str
    severity: FindingSeverity
    points: int = Field(ge=0, le=100, description="Risk-score contribution (counted once per rule and invoice)")
    blocks_approval: bool = Field(description="A finding of this rule makes APPROVE_SIMULATED impossible")
    critical_control: bool = Field(default=False, description="Failed critical control: always ESCALATE_TO_HUMAN")
    hard_reject: bool = Field(default=False, description="Deterministic REJECT_SIMULATED (e.g. exact duplicate)")
    rejectable: bool = Field(default=False, description="Supplier must correct: counts toward the reject threshold")
    email_template: EmailTemplate | None = None
    recommended_action: str


def _r(code: str, check: str, title: str, severity: str, points: int, blocks: bool, action: str, *,
       critical: bool = False, hard_reject: bool = False, rejectable: bool = False,
       email: EmailTemplate | None = None) -> RuleSpec:
    return RuleSpec(code=code, check=check, title=title, severity=FindingSeverity(severity), points=points,
                    blocks_approval=blocks, critical_control=critical, hard_reject=hard_reject,
                    rejectable=rejectable, email_template=email, recommended_action=action)


E = EmailTemplate
DEFAULT_RULES: list[RuleSpec] = [
    # --- input and extraction quality -------------------------------------------------------------------
    _r("INPUT_DOCUMENT_UNREADABLE", "input_quality", "Source document could not be processed", "high", 40, True,
       "Return the document to the sender and request a readable invoice.", hard_reject=True,
       email=E.INVALID_INVOICE_DETAILS),
    _r("INPUT_REQUIRED_FIELD_MISSING", "input_quality", "Mandatory invoice field missing", "high", 30, True,
       "Request a corrected invoice that contains every mandatory field.", rejectable=True,
       email=E.INVALID_INVOICE_DETAILS),
    _r("INPUT_FIELD_INVALID", "input_quality", "Extracted value failed a format check", "high", 25, True,
       "Verify the value against the source document; do not correct it silently."),
    _r("INPUT_EXTRACTION_CONFLICT", "input_quality", "Extraction methods disagree on a value", "high", 25, True,
       "Compare both values with the source document and decide which one is binding."),
    _r("INPUT_EXTRACTION_UNCERTAIN", "input_quality", "Value is inferred or uncertain", "medium", 15, True,
       "Confirm the inferred value against the source document."),
    _r("INPUT_LOW_EXTRACTION_CONFIDENCE", "input_quality", "Low document extraction confidence", "medium", 15, True,
       "Review the extracted fields against the source document before processing."),
    _r("INPUT_EXTRACTION_WARNING", "input_quality", "Warning carried over from document extraction", "info", 0,
       False, "No action needed unless another finding refers to it."),
    # --- supplier verification ----------------------------------------------------------------------------
    _r("SUPPLIER_UNKNOWN", "supplier_verification", "Supplier not found in the supplier master", "critical", 50,
       True, "Do not process. Verify the supplier through procurement before any onboarding.", critical=True),
    _r("SUPPLIER_IDENTITY_CONFLICT", "supplier_verification", "Identifiers point to different suppliers",
       "critical", 45, True, "Escalate: VAT ID, IBAN and name identify different suppliers.", critical=True),
    _r("SUPPLIER_IDENTITY_UNCERTAIN", "supplier_verification", "Supplier identified by name similarity only",
       "high", 30, True, "Confirm the supplier identity with a unique identifier (VAT ID or IBAN)."),
    _r("SUPPLIER_BLOCKED", "supplier_verification", "Supplier is blocked", "critical", 45, True,
       "Escalate to procurement/compliance; no payment while the supplier is blocked.", critical=True),
    _r("SUPPLIER_INACTIVE", "supplier_verification", "Supplier is inactive", "high", 30, True,
       "Confirm with procurement whether the supplier relationship is still valid."),
    _r("SUPPLIER_PAYMENT_BLOCK", "supplier_verification", "Vendor master has a payment block", "high", 25, True,
       "Clarify the reason for the payment block before releasing the invoice."),
    _r("SUPPLIER_MASTER_RECORD_MISSING", "supplier_verification", "No vendor master record", "high", 30, True,
       "Ask master-data management to create and verify the vendor master record."),
    _r("SUPPLIER_MASTER_DATA_INCOMPLETE", "supplier_verification", "Vendor master record incomplete", "medium", 15,
       True, "Complete the vendor master record (four-eyes principle) before payment.",
       email=E.SUPPLIER_MASTER_DATA_CLARIFICATION),
    _r("SUPPLIER_MASTER_IBAN_INVALID", "supplier_verification", "Vendor master IBAN fails the checksum", "critical",
       40, True, "Escalate: correct the vendor master IBAN through a verified bank-data change.", critical=True),
    _r("SUPPLIER_BANK_DETAILS_CHANGED", "supplier_verification",
       "Vendor master IBAN differs from the registered IBAN", "critical", 45, True,
       "Escalate: verify the bank-data change by call-back to a known supplier contact.", critical=True),
    _r("SUPPLIER_NAME_MISMATCH", "supplier_verification", "Supplier name differs from the vendor master", "medium",
       15, True, "Clarify the legal entity with the supplier; do not change master data automatically.",
       email=E.SUPPLIER_MASTER_DATA_CLARIFICATION),
    _r("SUPPLIER_VAT_ID_MISMATCH", "supplier_verification", "VAT ID differs from the vendor master", "high", 25,
       True, "Clarify the VAT ID with the supplier; verify it (e.g. VIES) before master-data changes.",
       email=E.SUPPLIER_MASTER_DATA_CLARIFICATION),
    _r("SUPPLIER_VAT_ID_MISSING", "supplier_verification", "Invoice shows no supplier VAT ID", "medium", 10, True,
       "Request a corrected invoice with the supplier's VAT ID (§ 14 UStG).", rejectable=True,
       email=E.INVALID_INVOICE_DETAILS),
    _r("SUPPLIER_VAT_ID_FORMAT_INVALID", "supplier_verification", "VAT ID has an invalid format", "medium", 15,
       True, "Request a corrected invoice with a valid VAT ID.", rejectable=True, email=E.INVALID_INVOICE_DETAILS),
    _r("SUPPLIER_VAT_ID_COUNTRY_MISMATCH", "supplier_verification", "VAT ID country differs from supplier country",
       "medium", 10, True, "Clarify which legal entity issued the invoice.",
       email=E.SUPPLIER_MASTER_DATA_CLARIFICATION),
    _r("INVOICE_IBAN_INVALID", "supplier_verification", "IBAN on the invoice fails the ISO 13616 check", "high", 35,
       True, "Do not pay to this IBAN. Request a corrected invoice.", rejectable=True,
       email=E.INVALID_INVOICE_DETAILS),
    _r("INVOICE_IBAN_MISMATCH", "supplier_verification", "IBAN on the invoice differs from the vendor master",
       "critical", 45, True, "Escalate: possible payment fraud. Verify by call-back; never pay to the new IBAN "
       "before a verified master-data change.", critical=True, email=E.SUPPLIER_MASTER_DATA_CLARIFICATION),
    _r("INVOICE_IBAN_MISSING", "supplier_verification", "Invoice shows no IBAN", "low", 3, False,
       "Payment would use the verified vendor master IBAN."),
    _r("SUPPLIER_BIC_INCONSISTENT", "supplier_verification", "BIC inconsistent with the IBAN country", "medium", 10,
       True, "Verify the bank details in the vendor master."),
    _r("SUPPLIER_ADDRESS_MISMATCH", "supplier_verification", "Supplier address differs from the vendor master",
       "low", 5, False, "Check whether the supplier moved; update master data only through the change process."),
    _r("SUPPLIER_CURRENCY_MISMATCH", "supplier_verification", "Invoice currency differs from the supplier currency",
       "medium", 10, True, "Confirm the agreed invoicing currency."),
    # --- financial validation -----------------------------------------------------------------------------
    _r("FIN_CURRENCY_INVALID", "invoice_validation", "Currency code missing or not ISO 4217", "high", 25, True,
       "Request a corrected invoice with a valid currency.", rejectable=True, email=E.INVALID_INVOICE_DETAILS),
    _r("FIN_NON_POSITIVE_AMOUNT", "invoice_validation", "Net or gross amount is not positive", "medium", 15, True,
       "Route credit notes and zero invoices to the credit-note process."),
    _r("FIN_VAT_RATE_UNEXPECTED", "invoice_validation", "VAT rate differs from the expected rate", "high", 25, True,
       "Request a corrected invoice with the correct VAT rate (input-tax deduction at risk).", rejectable=True,
       email=E.VAT_DISCREPANCY),
    _r("FIN_VAT_AMOUNT_MISMATCH", "invoice_validation", "VAT amount differs from net amount x VAT rate", "high", 25,
       True, "Request a corrected invoice; do not adjust the VAT amount yourself.", rejectable=True,
       email=E.VAT_DISCREPANCY),
    _r("FIN_GROSS_AMOUNT_MISMATCH", "invoice_validation", "Gross amount differs from net + VAT", "high", 25, True,
       "Request a corrected invoice.", rejectable=True, email=E.INCORRECT_INVOICE_AMOUNT),
    _r("FIN_LINE_ARITHMETIC_ERROR", "invoice_validation", "Line net amount differs from quantity x unit price",
       "medium", 20, True, "Request a corrected invoice.", rejectable=True, email=E.INCORRECT_INVOICE_AMOUNT),
    _r("FIN_LINE_TOTAL_MISMATCH", "invoice_validation", "Invoice net amount differs from the sum of its lines",
       "medium", 20, True, "Request a corrected invoice.", rejectable=True, email=E.INCORRECT_INVOICE_AMOUNT),
    _r("FIN_INVOICE_DATE_IN_FUTURE", "invoice_validation", "Invoice date lies after the receipt/processing date",
       "high", 20, True, "Request a corrected invoice date.", rejectable=True, email=E.INVALID_INVOICE_DETAILS),
    _r("FIN_DUE_BEFORE_INVOICE_DATE", "invoice_validation", "Due date lies before the invoice date", "medium", 10,
       True, "Clarify the due date with the supplier.", email=E.INVALID_INVOICE_DETAILS),
    _r("FIN_DUE_DATE_TERMS_MISMATCH", "invoice_validation", "Due date does not follow the payment terms", "low", 5,
       False, "Pay according to the agreed terms, not the printed due date."),
    _r("FIN_PAYMENT_TERMS_DIFFER", "invoice_validation", "Payment terms differ from the PO / vendor master", "low",
       5, False, "Apply the contractually agreed payment terms."),
    _r("FIN_RECEIVED_BEFORE_INVOICE_DATE", "invoice_validation", "Invoice received before its invoice date", "low",
       3, False, "Check the invoice date."),
    _r("FIN_INVOICE_DATE_OLD", "invoice_validation", "Invoice date is unusually old", "low", 5, False,
       "Check for a late or re-sent invoice."),
    # --- duplicates ------------------------------------------------------------------------------------------
    _r("DUP_SAME_DOCUMENT", "duplicate_detection", "Same source document already processed", "high", 50, True,
       "Do not process the document again.", hard_reject=True),
    _r("DUP_EXACT_DUPLICATE", "duplicate_detection", "Exact duplicate of an existing invoice", "high", 50, True,
       "Reject (simulated) as duplicate and inform the supplier.", hard_reject=True, email=E.DUPLICATE_INVOICE),
    _r("DUP_POTENTIAL_DUPLICATE", "duplicate_detection", "Potential duplicate of an existing invoice", "high", 35,
       True, "Compare both invoices; ask the supplier to confirm before any payment.", email=E.DUPLICATE_INVOICE),
    # --- purchase order matching -----------------------------------------------------------------------------
    _r("PO_REFERENCE_MISSING", "purchase_order_matching", "Invoice has no purchase order reference", "medium", 20,
       True, "Ask the supplier for the PO number or the requester for a retrospective PO.",
       email=E.MISSING_PURCHASE_ORDER),
    _r("PO_NOT_FOUND", "purchase_order_matching", "Referenced purchase order does not exist", "high", 25, True,
       "Ask the supplier for the correct PO number.", email=E.MISSING_PURCHASE_ORDER),
    _r("PO_SUPPLIER_MISMATCH", "purchase_order_matching", "Purchase order belongs to another supplier", "high", 30,
       True, "Ask the supplier for its own PO number; check for misdirected invoices.",
       email=E.MISSING_PURCHASE_ORDER),
    _r("PO_CURRENCY_MISMATCH", "purchase_order_matching", "Invoice currency differs from the PO currency", "high",
       20, True, "Clarify the currency with purchasing and the supplier.", email=E.INCORRECT_INVOICE_AMOUNT),
    _r("PO_PRICE_VARIANCE", "purchase_order_matching", "Unit price outside the PO price tolerance", "medium", 20,
       True, "Ask purchasing to confirm the price or the supplier to correct the invoice.",
       email=E.INCORRECT_INVOICE_AMOUNT),
    _r("PO_LINE_NOT_ORDERED", "purchase_order_matching", "Invoice line not covered by the purchase order", "medium",
       20, True, "Ask purchasing whether the charge was agreed; otherwise request a correction.",
       email=E.INCORRECT_INVOICE_AMOUNT),
    _r("PO_QUANTITY_EXCEEDED", "purchase_order_matching", "Invoiced quantity exceeds the open PO quantity",
       "medium", 15, True, "Check earlier invoices against the PO line; possible duplicate billing."),
    _r("PO_AMOUNT_EXHAUSTED", "purchase_order_matching", "Invoice exceeds the remaining PO value", "high", 25, True,
       "Check earlier invoices against the PO; ask purchasing for a PO change if justified.",
       email=E.INCORRECT_INVOICE_AMOUNT),
    # --- goods receipt matching ----------------------------------------------------------------------------
    _r("GR_MISSING", "goods_receipt_matching", "No goods receipt for the billed delivery", "high", 30, True,
       "Ask the warehouse to post the goods receipt or the supplier for the delivery note.",
       email=E.MISSING_GOODS_RECEIPT),
    _r("GR_QUANTITY_EXCEEDS_ACCEPTED", "goods_receipt_matching", "Invoiced quantity exceeds the accepted quantity",
       "high", 30, True, "Pay only accepted quantities; request a credit note for the difference.",
       email=E.INCORRECT_INVOICE_AMOUNT),
    _r("GR_SUPPLIER_MISMATCH", "goods_receipt_matching", "Goods receipt posted for another supplier", "medium", 15,
       True, "Check the goods receipt posting with the warehouse."),
    _r("GR_INVOICE_BEFORE_DELIVERY", "goods_receipt_matching", "Invoice dated before the goods were received",
       "low", 3, False, "No action unless prepayment terms are disputed."),
    # --- payment history -----------------------------------------------------------------------------------
    _r("PAY_ALREADY_EXECUTED", "payment_controls", "A payment for this invoice was already executed", "high", 30,
       True, "Do not pay again; check for a re-sent invoice."),
    _r("PAY_REFERENCE_REUSED", "payment_controls", "Payment reference re-used from an earlier payment", "medium",
       15, True, "Investigate the payment run; a re-used reference may hide a duplicate payment."),
    _r("PAY_IBAN_DIFFERS_FROM_MASTER", "payment_controls", "Payment sent to an IBAN other than the vendor master",
       "high", 25, True, "Investigate the payment destination with treasury."),
    _r("PAY_AMOUNT_MISMATCH", "payment_controls", "Executed payment differs from the invoice amount", "medium", 10,
       False, "Reconcile the payment with the invoice."),
    # --- statistical / behavioural indicators (never decisive on their own) ----------------------------------
    _r("ANOM_AMOUNT_UNUSUAL", "anomaly_detection", "Amount unusual for this supplier", "low", 8, False,
       "Plausibility check by the reviewer."),
    _r("ANOM_FREQUENCY_SPIKE", "anomaly_detection", "Unusually many invoices from this supplier", "low", 5, False,
       "Check for split or repeated billing."),
    _r("ANOM_FIRST_INVOICE", "anomaly_detection", "First invoice from this supplier", "info", 3, False,
       "Pay attention to identity and bank details for new suppliers."),
    _r("ANOM_ROUND_AMOUNT", "anomaly_detection", "Gross amount is a round figure", "info", 2, False,
       "Plausibility check (round amounts are typical of advance or estimated billing)."),
    _r("ANOM_WEEKEND_INVOICE_DATE", "anomaly_detection", "Invoice dated on a weekend", "info", 0, False,
       "Context only (0 points): weekend dates are common for automated billing."),
    # --- evidence ------------------------------------------------------------------------------------------
    _r("EVIDENCE_MISSING", "evidence", "A required check could not be performed", "medium", 10, True,
       "Provide the missing evidence before the invoice can be approved."),
]


class DecisionThresholds(BaseModel):
    """Score thresholds (inclusive lower bounds); see decision_engine.py for the precedence of rules."""

    model_config = ConfigDict(extra="forbid")

    approve_below: int = Field(default=20, ge=0, le=100,
                               description="APPROVE_SIMULATED only if score < approve_below and nothing blocks")
    escalate_at: int = Field(default=60, ge=0, le=100, description="score >= escalate_at -> ESCALATE_TO_HUMAN")
    reject_at: int = Field(default=80, ge=0, le=100,
                           description="score >= reject_at with a supplier-correctable finding -> REJECT_SIMULATED")

    @model_validator(mode="after")
    def _ordered(self) -> DecisionThresholds:
        if not self.approve_below <= self.escalate_at <= self.reject_at:
            raise ValueError("thresholds must satisfy approve_below <= escalate_at <= reject_at")
        return self


class AnomalyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_history: int = Field(default=5, ge=2, description="Earlier invoices needed before amount statistics apply")
    robust_z_threshold: float = Field(default=3.5, gt=0, description="|modified z| on log(gross) above this flags")
    frequency_window_days: int = Field(default=7, ge=1)
    frequency_min_count: int = Field(default=4, ge=2, description="Invoices in the window needed to flag a spike")
    round_amount_unit: Decimal = Field(default=Decimal("1000"), gt=0)
    round_amount_minimum: Decimal = Field(default=Decimal("5000"), ge=0)


class AgentConfig(BaseModel):
    """Complete, serialisable Stage 6 agent configuration."""

    model_config = ConfigDict(extra="forbid")

    agent_version: str = AGENT_VERSION
    amount_tolerance: Decimal = Field(default=Decimal("0.02"), ge=0,
                                      description="Absolute tolerance for VAT/gross/line arithmetic (rounding)")
    line_rounding_allowance: Decimal = Field(default=Decimal("0.005"), ge=0,
                                             description="Extra VAT tolerance per line (line-wise VAT rounding)")
    price_tolerance: Decimal = Field(default=Decimal("0.02"), ge=0,
                                     description="Relative unit-price tolerance against the PO (Stage 2 default)")
    po_amount_tolerance: Decimal = Field(default=Decimal("0.02"), ge=0,
                                         description="Relative tolerance on the cumulative invoiced PO value")
    quantity_tolerance: Decimal = Field(default=Decimal("0"), ge=0, description="Absolute quantity tolerance")
    po_required: bool = Field(default=True, description="NordWerk policy: every supplier invoice needs a PO")
    domestic_country: str = "DE"
    domestic_vat_rate: Decimal = Decimal("19")
    domestic_vat_rate_by_category: dict[str, Decimal] = Field(default_factory=lambda: {"catering": Decimal("7")})
    foreign_vat_rate: Decimal = Field(default=Decimal("0"),
                                      description="Reverse charge (EU) / not taxable in DE (non-EU): 0 % on invoice")
    payment_history_checks: bool = Field(default=True,
                                         description="Review payments already recorded for the invoice")
    min_extraction_confidence: float = Field(default=0.6, ge=0, le=1)
    max_invoice_age_days: int = Field(default=365, ge=1)
    document_link_policy: Literal["link_exact_match", "treat_as_new"] = Field(
        default="link_exact_match",
        description="A Stage 5 document that matches one recorded invoice on all five duplicate signals is treated "
                    "as that record's source document (link_exact_match) or as a new submission (treat_as_new)")
    name_similarity_threshold: float = Field(default=0.88, ge=0, le=1,
                                             description="Name-only supplier match needs this similarity (review)")
    thresholds: DecisionThresholds = Field(default_factory=DecisionThresholds)
    anomaly: AnomalyConfig = Field(default_factory=AnomalyConfig)
    rules: list[RuleSpec] = Field(default_factory=lambda: [r.model_copy() for r in DEFAULT_RULES])
    _rule_index: dict[str, RuleSpec] | None = PrivateAttr(default=None)

    @field_validator("rules")
    @classmethod
    def _unique(cls, rules: list[RuleSpec]) -> list[RuleSpec]:
        codes = [r.code for r in rules]
        dupes = sorted({c for c in codes if codes.count(c) > 1})
        if dupes:
            raise ValueError(f"duplicate rule codes: {dupes}")
        missing = sorted({r.code for r in DEFAULT_RULES} - set(codes))
        if missing:
            raise ValueError(f"rules missing from the configuration: {missing}")
        for r in rules:
            if r.critical_control and r.severity is not FindingSeverity.CRITICAL:
                raise ValueError(f"{r.code}: a critical control must have severity 'critical'")
            if r.critical_control and not r.blocks_approval:
                raise ValueError(f"{r.code}: a critical control must block approval")
        return rules

    def rule(self, code: str) -> RuleSpec:
        try:
            return self._index()[code]
        except KeyError:
            raise KeyError(f"unknown rule code {code!r}") from None

    def _index(self) -> dict[str, RuleSpec]:
        if self._rule_index is None:
            self._rule_index = {r.code: r for r in self.rules}
        return self._rule_index

    def config_hash(self) -> str:
        payload = self.model_dump_json(exclude={"agent_version"})
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    @classmethod
    def load(cls, path: Path | None) -> AgentConfig:
        if path is None:
            return cls()
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))

    def write(self, path: Path) -> None:
        Path(path).write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")
