"""Pydantic schema of an extracted invoice document (Stage 5).

Design rules (see DECISIONS.md ADR-046/047):

* Every header field is a :class:`FieldValue` that carries its value together with its
  provenance: extraction method, evidence (XPath, page, bounding box, text snippet),
  confidence, field status and validation status. Values of other methods that
  disagree are kept in ``alternatives``; they are never discarded.
* Values are stored in a canonical string form (``Decimal`` as plain string, ISO dates)
  with a declared ``value_type``; financial code converts them with :func:`as_decimal`.
  Binary floating point is never used for money.
* VAT rates are percentages (``19`` means 19 %), as in EN 16931 (BT-119/BT-152).
  The Stage 1 operational tables store fractions (0.19); convert when comparing.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "stage5.v1"


class DocumentFormat(str, Enum):
    """Detected document format (content-based, never from the extension alone)."""

    XRECHNUNG_UBL = "xrechnung_ubl"          # UBL 2.1 Invoice/CreditNote with an XRechnung customization ID
    XRECHNUNG_CII = "xrechnung_cii"          # UN/CEFACT CII D16B with an XRechnung guideline ID
    EN16931_UBL = "en16931_ubl"              # other UBL 2.1 invoice (EN 16931, Peppol, ...)
    EN16931_CII = "en16931_cii"              # other CII invoice (e.g. a stand-alone Factur-X XML)
    ZUGFERD_FACTURX_PDF = "zugferd_facturx_pdf"  # PDF with an embedded CII/UBL invoice XML
    DIGITAL_PDF = "digital_pdf"              # PDF with a text layer, no embedded invoice XML
    SCANNED_PDF = "scanned_pdf"              # PDF without a usable text layer (image only)
    SCANNED_IMAGE = "scanned_image"          # PNG / JPEG / TIFF image of an invoice
    UNSUPPORTED = "unsupported"              # recognised, but not an invoice format handled here
    UNREADABLE = "unreadable"                # empty, corrupt, encrypted, oversized or unsafe


class XmlSyntax(str, Enum):
    UBL = "ubl"
    CII = "cii"
    ZUGFERD_1 = "zugferd_1"  # legacy ZUGFeRD 1.0 CrossIndustryDocument (detected, not parsed)
    NONE = "none"


class ExtractionMethod(str, Enum):
    XML = "xml"                      # stand-alone XML file (UBL or CII), namespace-aware XPath
    EMBEDDED_XML = "embedded_xml"    # XML attached to a PDF (ZUGFeRD / Factur-X)
    PDF_TEXT = "pdf_text"            # pdfplumber text layer + deterministic rules
    OCR = "ocr"                      # Tesseract text + the same deterministic rules
    LLM = "llm"                      # optional Groq (or mock) suggestion, grounded in the text
    DERIVED = "derived"              # computed from other extracted values (e.g. rate from breakdown)
    NONE = "none"                    # nothing was extracted


class FieldStatus(str, Enum):
    EXTRACTED = "extracted"      # read directly from a labelled/structured source
    INFERRED = "inferred"        # derived by heuristics or from other values
    MISSING = "missing"          # not found
    INVALID = "invalid"          # found but failed a deterministic validation
    UNCERTAIN = "uncertain"      # found, but ambiguous or from an unverified source (e.g. LLM)
    CONFLICTING = "conflicting"  # two extraction methods disagree; both values are kept


class ValidationStatus(str, Enum):
    NOT_CHECKED = "not_checked"
    VALID = "valid"
    WARNING = "warning"
    INVALID = "invalid"


class ProcessingStatus(str, Enum):
    COMPLETED = "completed"                            # extracted, no validation errors or conflicts
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"  # extracted; warnings, errors or conflicts found
    PARTIAL = "partial"                                # required fields are missing
    OCR_UNAVAILABLE = "ocr_unavailable"                # scanned input, Tesseract not available
    REJECTED = "rejected"                              # unsafe/unreadable input (empty, corrupt, encrypted, ...)
    UNSUPPORTED = "unsupported"                        # format not handled
    FAILED = "failed"                                  # unexpected processing error
    VALIDATED_ONLY = "validated_only"                  # validation-only run (no field extraction)


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


ValueType = Literal["text", "decimal", "date", "code"]


class Evidence(BaseModel):
    """Where a value came from. ``location`` is an XPath for XML and ``page N`` for PDFs."""

    model_config = ConfigDict(extra="forbid")

    source: ExtractionMethod
    location: str | None = None
    page: int | None = None
    bbox: tuple[float, float, float, float] | None = None  # x0, top, x1, bottom in PDF points / image pixels
    snippet: str | None = Field(default=None, max_length=300)
    ocr_confidence: float | None = Field(default=None, ge=0, le=100)


class FieldCandidate(BaseModel):
    """A value proposed by one extraction method (kept when methods disagree)."""

    model_config = ConfigDict(extra="forbid")

    value: str | None
    method: ExtractionMethod
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence] = Field(default_factory=list)
    note: str | None = None


class FieldValue(BaseModel):
    """One extracted header field with full provenance."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    name: str
    value_type: ValueType = "text"
    value: str | None = None
    method: ExtractionMethod = ExtractionMethod.NONE
    status: FieldStatus = FieldStatus.MISSING
    confidence: float = Field(default=0.0, ge=0, le=1)
    validation_status: ValidationStatus = ValidationStatus.NOT_CHECKED
    evidence: list[Evidence] = Field(default_factory=list)
    alternatives: list[FieldCandidate] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @field_validator("value")
    @classmethod
    def _canonical(cls, value: str | None, info) -> str | None:  # type: ignore[no-untyped-def]
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        kind = info.data.get("value_type", "text")
        if kind == "decimal":
            try:
                parsed = Decimal(value)
            except InvalidOperation as exc:
                raise ValueError(f"not a decimal: {value!r}") from exc
            if not parsed.is_finite():
                raise ValueError(f"not a finite decimal: {value!r}")
        elif kind == "date":
            date.fromisoformat(value)
        return value

    @property
    def is_present(self) -> bool:
        return self.value is not None

    def as_decimal(self) -> Decimal | None:
        return as_decimal(self.value)

    def as_date(self) -> date | None:
        return date.fromisoformat(self.value) if self.value else None


def as_decimal(value: str | Decimal | None) -> Decimal | None:
    if value is None or value == "":
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _field(name: str, kind: ValueType = "text") -> FieldValue:
    return FieldValue(name=name, value_type=kind)


class SupplierInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: FieldValue = Field(default_factory=lambda: _field("supplier_name"))
    vat_id: FieldValue = Field(default_factory=lambda: _field("supplier_vat_id", "code"))
    iban: FieldValue = Field(default_factory=lambda: _field("supplier_iban", "code"))
    address: FieldValue = Field(default_factory=lambda: _field("supplier_address"))
    country: FieldValue = Field(default_factory=lambda: _field("supplier_country", "code"))


class CustomerInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: FieldValue = Field(default_factory=lambda: _field("customer_name"))
    vat_id: FieldValue = Field(default_factory=lambda: _field("customer_vat_id", "code"))
    address: FieldValue = Field(default_factory=lambda: _field("customer_address"))


class InvoiceInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_number: FieldValue = Field(default_factory=lambda: _field("invoice_number", "code"))
    invoice_date: FieldValue = Field(default_factory=lambda: _field("invoice_date", "date"))
    due_date: FieldValue = Field(default_factory=lambda: _field("due_date", "date"))
    purchase_order_reference: FieldValue = Field(default_factory=lambda: _field("purchase_order_reference", "code"))
    currency: FieldValue = Field(default_factory=lambda: _field("currency", "code"))
    net_amount: FieldValue = Field(default_factory=lambda: _field("net_amount", "decimal"))
    vat_rate: FieldValue = Field(default_factory=lambda: _field("vat_rate", "decimal"))
    vat_amount: FieldValue = Field(default_factory=lambda: _field("vat_amount", "decimal"))
    gross_amount: FieldValue = Field(default_factory=lambda: _field("gross_amount", "decimal"))
    payable_amount: FieldValue = Field(default_factory=lambda: _field("payable_amount", "decimal"))
    line_total_amount: FieldValue = Field(default_factory=lambda: _field("line_total_amount", "decimal"))
    invoice_type_code: FieldValue = Field(default_factory=lambda: _field("invoice_type_code", "code"))


class LineItem(BaseModel):
    """One invoice line. Provenance is kept per line (not per cell)."""

    model_config = ConfigDict(extra="forbid")

    position: str | None = None
    description: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    net_amount: Decimal | None = None
    vat_rate: Decimal | None = None      # percent
    vat_amount: Decimal | None = None    # stated, or derived (flagged in ``derived_fields``)
    gross_amount: Decimal | None = None  # stated, or derived (flagged in ``derived_fields``)
    vat_category: str | None = None
    derived_fields: list[str] = Field(default_factory=list)
    method: ExtractionMethod = ExtractionMethod.NONE
    confidence: float = Field(default=0.0, ge=0, le=1)
    evidence: list[Evidence] = Field(default_factory=list)


class TaxBreakdown(BaseModel):
    """One VAT breakdown row (EN 16931 BG-23): category, rate, taxable amount, tax amount."""

    model_config = ConfigDict(extra="forbid")

    category_code: str | None = None
    rate: Decimal | None = None  # percent
    taxable_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    exemption_reason: str | None = None
    method: ExtractionMethod = ExtractionMethod.NONE
    confidence: float = Field(default=0.0, ge=0, le=1)
    evidence: list[Evidence] = Field(default_factory=list)


class ValidationFinding(BaseModel):
    """Result of one deterministic check. Findings explain; they never correct values."""

    model_config = ConfigDict(extra="forbid")

    code: str
    severity: Severity
    field: str | None = None
    message: str
    stated_value: str | None = None
    computed_value: str | None = None
    tolerance: str | None = None


class Discrepancy(BaseModel):
    """Two extraction methods disagree on a field. Both values are preserved; nothing is chosen silently."""

    model_config = ConfigDict(extra="forbid")

    field: str
    primary_method: ExtractionMethod
    primary_value: str | None
    other_method: ExtractionMethod
    other_value: str | None
    severity: Severity = Severity.WARNING
    message: str
    resolution: str = "unresolved: both values preserved for human review"


class OcrInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempted: bool = False
    available: bool = False
    engine: str | None = None
    engine_version: str | None = None
    languages: list[str] = Field(default_factory=list)
    pages_processed: int = 0
    mean_word_confidence: float | None = None
    low_confidence_words: int = 0
    words: int = 0
    dpi: int | None = None
    duration_ms: float | None = None
    message: str | None = None


class LlmInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["off", "mock", "groq"] = "off"
    called: bool = False
    provider: str | None = None
    model: str | None = None
    fields_requested: list[str] = Field(default_factory=list)
    suggestions_accepted: list[str] = Field(default_factory=list)
    suggestions_rejected: list[str] = Field(default_factory=list)
    characters_sent: int = 0
    redactions: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    attempts: int = 0
    error: str | None = None
    skipped_reason: str | None = None


class EmbeddedAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str
    size_bytes: int
    mime_type: str | None = None
    relationship: str | None = None  # /AFRelationship (Data, Alternative, Source, ...)
    is_invoice_xml: bool = False
    selected: bool = False
    note: str | None = None


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    filename: str
    relative_path: str
    file_extension: str
    size_bytes: int
    sha256: str
    detected_format: DocumentFormat
    detected_mime_type: str | None = None
    xml_syntax: XmlSyntax = XmlSyntax.NONE
    profile: str | None = None
    specification_id: str | None = None
    schema_validation: str | None = None  # "valid: <schema>", "invalid: ...", "not_available", "not_applicable"
    language: str | None = None
    page_count: int | None = None
    text_characters: int | None = None
    extraction_method: ExtractionMethod = ExtractionMethod.NONE
    processing_status: ProcessingStatus = ProcessingStatus.FAILED
    processing_timestamp: datetime
    processing_ms: float | None = None
    embedded_attachments: list[EmbeddedAttachment] = Field(default_factory=list)
    security_flags: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)
    synthetic_notice: str | None = None


class DocumentConfidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float = Field(ge=0, le=1)
    label: Literal["high", "medium", "low", "none"]
    required_fields_present: int
    required_fields_total: int
    errors: int
    warnings: int
    conflicts: int
    explanation: str


class ExtractedInvoiceDocument(BaseModel):
    """Complete, serialisable result for one input document."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION
    metadata: DocumentMetadata
    supplier: SupplierInfo = Field(default_factory=SupplierInfo)
    customer: CustomerInfo = Field(default_factory=CustomerInfo)
    invoice: InvoiceInfo = Field(default_factory=InvoiceInfo)
    line_items: list[LineItem] = Field(default_factory=list)
    tax_breakdown: list[TaxBreakdown] = Field(default_factory=list)
    validation_findings: list[ValidationFinding] = Field(default_factory=list)
    discrepancies: list[Discrepancy] = Field(default_factory=list)
    confidence: DocumentConfidence | None = None
    ocr: OcrInfo = Field(default_factory=OcrInfo)
    llm: LlmInfo = Field(default_factory=LlmInfo)

    def header_fields(self) -> list[tuple[str, FieldValue]]:
        """All header fields as (group.field, FieldValue), in a stable order."""
        out: list[tuple[str, FieldValue]] = []
        for group_name in ("supplier", "customer", "invoice"):
            group = getattr(self, group_name)
            for attr in type(group).model_fields:
                out.append((f"{group_name}.{attr}", getattr(group, attr)))
        return out

    def field(self, dotted: str) -> FieldValue:
        group, attr = dotted.split(".", 1)
        return getattr(getattr(self, group), attr)
