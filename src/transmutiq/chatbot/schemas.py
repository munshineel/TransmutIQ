"""Pydantic models of the Stage 7 chatbot: languages, intents, entities, query results and responses.

Every classification is validated here before it is routed, and every response carries the facts it was built
from, the query templates that produced them and flags that separate known, missing, estimated and simulated
information. Nothing in a response is allowed to come from anywhere else.
"""

from __future__ import annotations

import re
from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Identifier formats used by the synthetic NordWerk data (Stage 1).
INVOICE_ID_RE = re.compile(r"^INV-\d{6}$")
SUPPLIER_ID_RE = re.compile(r"^SUP-\d{4}$")
#: Invoice numbers printed by suppliers: letters, digits and the separators - / . _ (Stage 1 formats).
INVOICE_NUMBER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/._-]{2,39}$")

MAX_MESSAGE_CHARS = 500
MAX_LIST_ROWS = 25


class Language(str, Enum):
    DE = "de"
    EN = "en"


class Intent(str, Enum):
    INVOICE_STATUS = "invoice_status"
    INVOICE_PAYMENT_DATE = "invoice_payment_date"
    INVOICE_BLOCK_REASON = "invoice_block_reason"
    OVERDUE_INVOICES = "overdue_invoices"
    PENDING_APPROVALS = "pending_approvals"
    INVOICE_STATISTICS = "invoice_statistics"
    SUPPLIER_EXCEPTIONS = "supplier_exceptions"
    SUPPLIER_LOOKUP = "supplier_lookup"
    INVOICE_LOOKUP = "invoice_lookup"
    PAYMENT_STATUS = "payment_status"
    EXCEPTION_SUMMARY = "exception_summary"
    PROCESSING_STATISTICS = "processing_statistics"
    UNKNOWN_INTENT = "unknown_intent"


#: Intents that need one specific invoice.
INVOICE_INTENTS = frozenset({
    Intent.INVOICE_STATUS, Intent.INVOICE_PAYMENT_DATE, Intent.INVOICE_BLOCK_REASON,
    Intent.INVOICE_LOOKUP, Intent.PAYMENT_STATUS,
})
#: Intents that need one specific supplier.
SUPPLIER_INTENTS = frozenset({Intent.SUPPLIER_LOOKUP})


class ClassificationMethod(str, Enum):
    RULES = "rules"
    CONTEXT = "context"
    LLM = "llm"
    COMMAND = "command"


class Entities(BaseModel):
    """References found in a message. Only values that literally occur in the message (or in validated
    conversation context) are kept; nothing is completed or guessed."""

    model_config = ConfigDict(extra="forbid")

    invoice_ids: list[str] = Field(default_factory=list)
    invoice_numbers: list[str] = Field(default_factory=list)
    supplier_ids: list[str] = Field(default_factory=list)
    supplier_name: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    status: str | None = None

    @field_validator("invoice_ids")
    @classmethod
    def _invoice_ids(cls, v: list[str]) -> list[str]:
        for item in v:
            if not INVOICE_ID_RE.match(item):
                raise ValueError(f"invalid invoice id {item!r}")
        return v

    @field_validator("supplier_ids")
    @classmethod
    def _supplier_ids(cls, v: list[str]) -> list[str]:
        for item in v:
            if not SUPPLIER_ID_RE.match(item):
                raise ValueError(f"invalid supplier id {item!r}")
        return v

    @field_validator("invoice_numbers")
    @classmethod
    def _invoice_numbers(cls, v: list[str]) -> list[str]:
        for item in v:
            if not INVOICE_NUMBER_RE.match(item):
                raise ValueError(f"invalid invoice number {item!r}")
        return v

    @model_validator(mode="after")
    def _date_range(self) -> Entities:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from is after date_to")
        return self

    @property
    def has_invoice_reference(self) -> bool:
        return bool(self.invoice_ids or self.invoice_numbers)

    @property
    def has_supplier_reference(self) -> bool:
        return bool(self.supplier_ids or self.supplier_name)


class ClassifiedIntent(BaseModel):
    """The validated result of intent classification."""

    model_config = ConfigDict(extra="forbid")

    intent: Intent
    confidence: float = Field(ge=0.0, le=1.0)
    method: ClassificationMethod = ClassificationMethod.RULES
    matched_terms: list[str] = Field(default_factory=list)
    entities: Entities = Field(default_factory=Entities)
    used_context: bool = False


class QueryResult(BaseModel):
    """Rows returned by one whitelisted query template."""

    template: str
    rows: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False


class ResponseKind(str, Enum):
    ANSWER = "answer"
    CLARIFICATION = "clarification"
    NOT_FOUND = "not_found"
    UNSUPPORTED = "unsupported"
    REFUSED = "refused"
    ERROR = "error"
    SYSTEM = "system"


class ChatResponse(BaseModel):
    """What the chatbot returns for one user message."""

    text: str
    language: Language
    kind: ResponseKind
    intent: Intent = Intent.UNKNOWN_INTENT
    classification_method: ClassificationMethod | None = None
    templates_used: list[str] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    table: list[dict[str, Any]] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    contains_simulated_decision: bool = False
    contains_estimate: bool = False
    reference_date: date | None = None
    llm_mode: str = "off"
    llm_used_for: list[str] = Field(default_factory=list)
    llm_rejected: list[str] = Field(default_factory=list)
    context_invoice_id: str | None = None
    context_supplier_id: str | None = None
