"""Pydantic models of the Stage 3 Discover layer.

Three levels, kept separate on purpose:

* :class:`SourceRecord` - one operational communication (e-mail or support ticket)
  as read from Silver. Never modified.
* :class:`EventCandidate` / :class:`CommunicationExtraction` - what an extractor
  (the Groq LLM or the deterministic rules) says a record contains. This is the
  structured-output schema sent to Groq, so every field is required and nullable
  values are explicit (Groq strict mode). Candidates carry no identifiers the
  extractor could not see: case, invoice and timestamp are resolved afterwards.
* :class:`ExtractedEvent` - a candidate resolved against operational records
  (case link, timestamp, employee) with full provenance and validation status.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from transmutiq.discovery.vocabulary import COMMUNICATION_ACTIVITIES, EXCEPTION_CATEGORIES, OUTCOMES

ActivityName = Literal[COMMUNICATION_ACTIVITIES]  # type: ignore[valid-type]
OutcomeName = Literal[OUTCOMES]  # type: ignore[valid-type]
ExceptionName = Literal[EXCEPTION_CATEGORIES]  # type: ignore[valid-type]


class SourceType(str, Enum):
    PROCESS_EVENT = "process_event"
    EMAIL = "email"
    SUPPORT_TICKET = "support_ticket"


class ExtractionMethod(str, Enum):
    OPERATIONAL_RECORD = "operational_record"     # recorded by an operational system, not extracted
    DETERMINISTIC_RULES = "deterministic_rules"   # mock / offline mode: rule-based extraction
    GROQ_LLM = "groq_llm"                         # extracted by a Groq-hosted LLM


class TimestampQuality(str, Enum):
    """How the event time is known. Only the first three are precise enough for process mining."""

    RECORDED = "recorded"                    # system timestamp of an operational event
    SOURCE_RECORD = "source_record"          # the event *is* the communication (e-mail sent, ticket opened)
    EXPLICIT_DATETIME = "explicit_datetime"  # date and time stated in the text
    EXPLICIT_DATE = "explicit_date"          # only a calendar date stated in the text
    UPPER_BOUND = "upper_bound"              # happened at or before a known time (e.g. ticket closure)
    UNKNOWN = "unknown"                      # not established


MINEABLE_TIMESTAMP_QUALITIES: frozenset[TimestampQuality] = frozenset(
    {TimestampQuality.RECORDED, TimestampQuality.SOURCE_RECORD, TimestampQuality.EXPLICIT_DATETIME}
)


class ValidationStatus(str, Enum):
    ACCEPTED = "accepted"
    ACCEPTED_WITH_WARNINGS = "accepted_with_warnings"
    REJECTED = "rejected"
    DUPLICATE_CANDIDATE = "duplicate_candidate"


class CaseLinkMethod(str, Enum):
    OPERATIONAL = "operational_record"       # the event comes from the case's own event log
    SOURCE_LINK = "source_link"              # the e-mail / ticket system linked the record to the invoice
    TEXT_INVOICE_NUMBER = "text_invoice_number"  # invoice number quoted in the text, resolved deterministically
    NONE = "none"


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------
class SourceRecord(BaseModel):
    """One e-mail or support ticket, exactly as stored in Silver (text is never altered)."""

    model_config = ConfigDict(frozen=True)

    source_type: SourceType
    source_record_id: str
    record_timestamp: datetime | None          # e-mail sent_at / ticket created_at
    closed_at: datetime | None = None          # tickets only
    direction: str | None = None               # inbound / outbound / internal (e-mails)
    channel: str | None = None                 # ticket channel
    sender_name: str | None = None
    recipient_name: str | None = None
    subject: str | None = None
    body: str | None = None                    # e-mail body / ticket description
    resolution: str | None = None              # ticket resolution text
    language: str | None = None
    department_id: str | None = None
    assigned_employee_id: str | None = None
    related_invoice_id: str | None = None      # link set by the mail / ticket system (may be missing)
    related_supplier_id: str | None = None
    status: str | None = None                  # ticket status

    @property
    def text(self) -> str:
        """All free text of the record (used for evidence verification)."""
        return "\n".join(p for p in (self.subject, self.body, self.resolution) if p)


# ---------------------------------------------------------------------------
# Extractor output (Groq structured-output schema)
# ---------------------------------------------------------------------------
TimestampBasis = Literal["communication_time", "resolution_recorded", "stated_in_text", "not_stated"]


class EventCandidate(BaseModel):
    """One business event that the text supports. All fields required; use null when unknown."""

    model_config = ConfigDict(extra="forbid")

    activity: ActivityName = Field(description="Canonical activity name from the closed list.")
    timestamp_basis: TimestampBasis = Field(
        description="communication_time: the event IS this message being sent / this ticket being opened. "
                    "resolution_recorded: the event is the documented ticket resolution (exact time unknown). "
                    "stated_in_text: the text states when the event happened. not_stated: no time is given.")
    stated_date: str | None = Field(description="Only for stated_in_text: event date as YYYY-MM-DD, else null.")
    stated_time: str | None = Field(description="Only if the text states a time of day: HH:MM, else null.")
    invoice_number: str | None = Field(description="Supplier invoice number exactly as written, else null.")
    purchase_order_number: str | None = Field(description="Purchase order number exactly as written, else null.")
    outcome: OutcomeName
    exception_category: ExceptionName | None = Field(description="Problem category if the text states one.")
    confidence: float = Field(ge=0.0, le=1.0, description="0-1: how clearly the text supports this event.")
    evidence: str = Field(min_length=1, description="Verbatim quote from the text that supports the event.")

    @field_validator("stated_date")
    @classmethod
    def _iso_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)  # raises ValueError -> validation error
        return value

    @field_validator("stated_time")
    @classmethod
    def _hh_mm(cls, value: str | None) -> str | None:
        if value is not None:
            datetime.strptime(value, "%H:%M")
        return value

    @model_validator(mode="after")
    def _basis_consistency(self) -> EventCandidate:
        if self.timestamp_basis == "stated_in_text" and self.stated_date is None:
            raise ValueError("timestamp_basis 'stated_in_text' requires stated_date")
        if self.timestamp_basis != "stated_in_text" and (self.stated_date or self.stated_time):
            raise ValueError("stated_date/stated_time are only allowed with timestamp_basis 'stated_in_text'")
        return self


class CommunicationExtraction(BaseModel):
    """All events one communication supports (an empty list is a valid answer)."""

    model_config = ConfigDict(extra="forbid")

    events: list[EventCandidate]


# ---------------------------------------------------------------------------
# Resolved event
# ---------------------------------------------------------------------------
class ExtractedEvent(BaseModel):
    """A communication event resolved against operational records, with provenance."""

    event_id: str
    case_id: str | None
    invoice_id: str | None
    supplier_id: str | None
    activity: str
    event_timestamp: datetime | None
    event_date: date | None = None
    timestamp_quality: TimestampQuality
    timestamp_upper_bound: datetime | None = None
    department_id: str | None
    employee_id: str | None
    employee_role: str | None
    outcome: str
    exception_category: str | None
    confidence: float = Field(ge=0.0, le=1.0)
    source_type: SourceType
    source_record_id: str
    extraction_method: ExtractionMethod
    extraction_model: str | None
    prompt_version: str | None
    extraction_timestamp: datetime
    evidence: str = Field(min_length=1)
    case_link_method: CaseLinkMethod
    invoice_number_mentioned: str | None = None
    validation_status: ValidationStatus = ValidationStatus.ACCEPTED
    validation_messages: list[str] = Field(default_factory=list)
    duplicate_of_event_id: str | None = None

    @model_validator(mode="after")
    def _timestamp_consistency(self) -> ExtractedEvent:
        q = self.timestamp_quality
        if q in MINEABLE_TIMESTAMP_QUALITIES and self.event_timestamp is None:
            raise ValueError(f"timestamp_quality {q.value} requires event_timestamp")
        if q not in MINEABLE_TIMESTAMP_QUALITIES and self.event_timestamp is not None:
            raise ValueError(f"timestamp_quality {q.value} must not carry a precise event_timestamp")
        if q is TimestampQuality.EXPLICIT_DATE and self.event_date is None:
            raise ValueError("timestamp_quality explicit_date requires event_date")
        if q is TimestampQuality.UPPER_BOUND and self.timestamp_upper_bound is None:
            raise ValueError("timestamp_quality upper_bound requires timestamp_upper_bound")
        if self.case_id is not None and self.case_link_method is CaseLinkMethod.NONE:
            raise ValueError("a case-linked event needs a case_link_method")
        return self


class RecordExtractionLog(BaseModel):
    """What happened to one source record. Every examined record gets exactly one entry."""

    source_type: SourceType
    source_record_id: str
    content_sha256: str
    extraction_method: ExtractionMethod
    extraction_model: str | None
    prompt_version: str | None
    status: Literal["extracted", "no_events", "failed", "skipped"]
    candidate_count: int = 0
    event_count: int = 0
    attempts: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    from_cache: bool = False
    error: str | None = None
    extracted_at: datetime
