"""Pydantic schemas of the Stage 6 exception agent: input, findings, matching results, decisions, reviews.

Money and quantities are ``Decimal`` throughout; VAT rates are percentages (19 = 19 %), as in Stage 5.
Input values are never replaced: every field keeps the value that was extracted, its state
(extracted / inferred / missing / invalid / uncertain / conflicting) and its provenance.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from transmutiq.agents.config import FindingSeverity

SYNTHETIC_NOTICE = ("Synthetic demonstration data (fictional NordWerk GmbH). All decisions are simulated: "
                    "no payment is initiated and no e-mail is sent.")


class ValueState(str, Enum):
    EXTRACTED = "extracted"
    INFERRED = "inferred"
    MISSING = "missing"
    INVALID = "invalid"
    UNCERTAIN = "uncertain"
    CONFLICTING = "conflicting"


class InputSource(str, Enum):
    STAGE5_DOCUMENT = "stage5_document"        # Stage 5 ExtractedInvoiceDocument (JSON or in memory)
    OPERATIONAL_RECORD = "operational_record"  # invoice record already captured in the ERP (silver.invoices)


class AgentField(BaseModel):
    """One input value with its provenance. ``value`` is the text exactly as received."""

    model_config = ConfigDict(extra="forbid")

    name: str
    value: str | None = None
    state: ValueState = ValueState.MISSING
    method: str = "none"
    confidence: float | None = Field(default=None, ge=0, le=1)
    source: str | None = None
    notes: list[str] = Field(default_factory=list)

    @property
    def present(self) -> bool:
        return self.value is not None and self.value.strip() != "" and self.state is not ValueState.MISSING

    def decimal(self) -> Decimal | None:
        if not self.present:
            return None
        try:
            return Decimal(str(self.value).strip())
        except (InvalidOperation, ValueError):
            return None

    def as_date(self) -> date | None:
        if not self.present:
            return None
        try:
            return date.fromisoformat(str(self.value).strip()[:10])
        except ValueError:
            return None

    def text(self) -> str | None:
        return str(self.value).strip() if self.present else None


def field(name: str, value: Any = None, *, state: ValueState | None = None, method: str = "none",
          confidence: float | None = None, source: str | None = None) -> AgentField:
    text = None if value is None else str(value)
    if state is None:
        state = ValueState.MISSING if text is None or text.strip() == "" else ValueState.EXTRACTED
    return AgentField(name=name, value=text, state=state, method=method, confidence=confidence, source=source)


class InvoiceLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_number: int
    description: str | None = None
    po_line_number: int | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    net_amount: Decimal | None = None
    vat_rate: Decimal | None = None  # percent
    vat_amount: Decimal | None = None
    gross_amount: Decimal | None = None
    derived_fields: list[str] = Field(default_factory=list)
    confidence: float | None = None


class AgentInvoiceInput(BaseModel):
    """The invoice the agent assesses: Stage 5 extraction output or an operational invoice record."""

    model_config = ConfigDict(extra="forbid")

    invoice_key: str = Field(description="Stable key: the operational invoice_id or the Stage 5 document_id")
    source: InputSource
    source_document_id: str | None = None
    source_reference: str | None = Field(default=None, description="File name or table reference of the source")
    document_fingerprint: str | None = Field(default=None, description="SHA-256 of the source document bytes")
    recorded_invoice_id: str | None = Field(default=None, description="Operational invoice id, if already recorded")
    supplier_id: AgentField = Field(default_factory=lambda: field("supplier_id"))
    supplier_name: AgentField = Field(default_factory=lambda: field("supplier_name"))
    supplier_vat_id: AgentField = Field(default_factory=lambda: field("supplier_vat_id"))
    supplier_iban: AgentField = Field(default_factory=lambda: field("supplier_iban"))
    supplier_bic: AgentField = Field(default_factory=lambda: field("supplier_bic"))
    supplier_address: AgentField = Field(default_factory=lambda: field("supplier_address"))
    supplier_country: AgentField = Field(default_factory=lambda: field("supplier_country"))
    invoice_number: AgentField = Field(default_factory=lambda: field("invoice_number"))
    invoice_date: AgentField = Field(default_factory=lambda: field("invoice_date"))
    received_date: AgentField = Field(default_factory=lambda: field("received_date"))
    due_date: AgentField = Field(default_factory=lambda: field("due_date"))
    currency: AgentField = Field(default_factory=lambda: field("currency"))
    net_amount: AgentField = Field(default_factory=lambda: field("net_amount"))
    vat_rate: AgentField = Field(default_factory=lambda: field("vat_rate"))
    vat_amount: AgentField = Field(default_factory=lambda: field("vat_amount"))
    gross_amount: AgentField = Field(default_factory=lambda: field("gross_amount"))
    po_reference: AgentField = Field(default_factory=lambda: field("po_reference"))
    delivery_note_reference: AgentField = Field(default_factory=lambda: field("delivery_note_reference"))
    payment_terms_code: AgentField = Field(default_factory=lambda: field("payment_terms_code"))
    language: str | None = None
    line_items: list[InvoiceLine] = Field(default_factory=list)
    extraction_confidence: float | None = Field(default=None, ge=0, le=1)
    extraction_confidence_label: str | None = None
    extraction_status: str | None = None
    extraction_warnings: list[str] = Field(default_factory=list)
    extraction_conflicts: list[str] = Field(default_factory=list)

    def fields(self) -> list[AgentField]:
        return [getattr(self, n) for n in type(self).model_fields if isinstance(getattr(self, n), AgentField)]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(description="Table, document or computation the evidence comes from")
    reference: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class Finding(BaseModel):
    """One deterministic finding. Expected/observed are text renderings of the compared values."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    invoice_key: str
    rule: str
    check: str
    title: str
    severity: FindingSeverity
    expected_value: str | None = None
    observed_value: str | None = None
    explanation: str
    evidence: list[Evidence] = Field(default_factory=list)
    recommended_action: str
    risk_points: int
    blocks_approval: bool
    critical_control: bool
    hard_reject: bool
    rejectable: bool
    field_name: str | None = None
    line_number: int | None = None
    related_records: list[str] = Field(default_factory=list)


class CheckStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    WARNING = "warning"
    NOT_APPLICABLE = "not_applicable"
    NOT_EVALUABLE = "not_evaluable"


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check: str
    status: CheckStatus
    detail: str
    finding_ids: list[str] = Field(default_factory=list)


class MatchStatus(str, Enum):
    MATCHED = "matched"
    PARTIALLY_MATCHED = "partially_matched"   # within limits, e.g. partial invoicing of a PO
    MISMATCH = "mismatch"
    INCOMPLETE_EVIDENCE = "incomplete_evidence"
    NOT_REQUIRED = "not_required"             # e.g. goods receipt for a service PO
    NOT_EVALUABLE = "not_evaluable"


class LineMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_number: int
    po_line_id: str | None = None
    invoice_quantity: Decimal | None = None
    invoice_unit_price: Decimal | None = None
    invoice_net_amount: Decimal | None = None
    po_quantity: Decimal | None = None
    po_open_quantity: Decimal | None = None
    po_unit_price: Decimal | None = None
    received_quantity: Decimal | None = None
    accepted_quantity: Decimal | None = None
    rejected_quantity: Decimal | None = None
    available_quantity: Decimal | None = None
    matched_quantity: Decimal | None = None
    unmatched_quantity: Decimal | None = None
    matched_amount: Decimal | None = None
    amount_discrepancy: Decimal | None = None
    status: MatchStatus
    note: str | None = None


class MatchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_type: str  # purchase_order | goods_receipt | three_way
    status: MatchStatus
    po_id: str | None = None
    po_number: str | None = None
    gr_ids: list[str] = Field(default_factory=list)
    matched_quantity: Decimal | None = None
    unmatched_quantity: Decimal | None = None
    matched_amount: Decimal | None = None
    invoice_amount: Decimal | None = None
    amount_discrepancy: Decimal | None = None
    missing_records: list[str] = Field(default_factory=list)
    lines: list[LineMatch] = Field(default_factory=list)
    explanation: str
    finding_ids: list[str] = Field(default_factory=list)


class RiskContribution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: str
    points: int
    severity: FindingSeverity
    finding_ids: list[str]
    reason: str


class RiskAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0, le=100)
    raw_points: int
    band: str
    contributions: list[RiskContribution]
    explanation: str


class Decision(str, Enum):
    APPROVE_SIMULATED = "APPROVE_SIMULATED"
    FLAG_FOR_REVIEW = "FLAG_FOR_REVIEW"
    REJECT_SIMULATED = "REJECT_SIMULATED"
    ESCALATE_TO_HUMAN = "ESCALATE_TO_HUMAN"


class DecisionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Decision
    decision_rule: str
    reasons: list[str]
    requires_human_review: bool
    review_priority: str  # none | normal | high | urgent
    explanation_en: str
    explanation_de: str


class EmailDraft(BaseModel):
    """A supplier e-mail draft. Never sent by the system: status is always 'draft_not_sent'."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str
    invoice_key: str
    template: str
    language: str = "de"
    recipient_name: str | None = None
    recipient_email: str | None = None
    subject: str
    body: str
    english_explanation: str
    finding_ids: list[str]
    generated_by: str = "template"
    status: str = "draft_not_sent"
    editable: bool = True


class LlmNarrative(BaseModel):
    """Optional LLM text. Advisory only: produced after the decision and never fed back into it."""

    model_config = ConfigDict(extra="forbid")

    mode: str = "off"
    provider: str | None = None
    model: str | None = None
    summary_en: str | None = None
    reviewer_notes_en: str | None = None
    characters_sent: int = 0
    redactions: int = 0
    error: str | None = None
    advisory_only: bool = True


class InvoiceAssessment(BaseModel):
    """Complete result for one invoice: the content of one audit record."""

    model_config = ConfigDict(extra="forbid")

    audit_id: str
    run_id: str
    invoice_key: str
    source: InputSource
    source_document_id: str | None
    source_reference: str | None
    recorded_invoice_id: str | None
    supplier_id: str | None
    supplier_name: str | None
    invoice_number: str | None
    currency: str | None
    gross_amount: Decimal | None
    processed_at: datetime
    agent_version: str
    config_hash: str
    checks: list[CheckResult]
    findings: list[Finding]
    matches: list[MatchResult]
    risk: RiskAssessment
    decision: DecisionResult
    email_drafts: list[EmailDraft] = Field(default_factory=list)
    narrative: LlmNarrative = Field(default_factory=LlmNarrative)
    input_snapshot: dict[str, Any] = Field(default_factory=dict)
    synthetic_notice: str = SYNTHETIC_NOTICE


class ReviewRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: str
    audit_id: str
    invoice_key: str
    reviewer_id: str
    reviewer_name: str | None = None
    reviewed_at: datetime
    original_decision: Decision
    human_decision: Decision
    is_override: bool
    override_reason: str | None = None
    comments: str | None = None
    open_critical_findings: list[str] = Field(default_factory=list)
    final_status: str
