"""Rule-based confidence scores (documented, not statistically calibrated).

Field confidence = method prior (set at extraction) x validation / status adjustments, capped
per method and per status, so that inferred, uncertain or LLM-sourced values can never look as
reliable as validated structured XML:

==========================  =====================================================
Method prior                XML/embedded XML 0.95, PDF text labelled 0.85,
                            PDF text heuristic 0.65, PDF table row 0.80,
                            OCR = text prior x mean OCR word confidence,
                            LLM 0.40, derived = source confidence x 0.9
Validation valid            +0.03 (up to the method cap)
Validation warning          x 0.85
Validation invalid          x 0.50
Status conflicting          x 0.60
Status cap                  inferred 0.70, uncertain 0.50, missing 0
Method cap                  XML 0.99, PDF text 0.92, OCR 0.85, derived 0.90, LLM 0.50
XSD validation failed       x 0.90 for XML-sourced fields
==========================  =====================================================

Document confidence = mean confidence of the seven required fields (missing = 0), minus
0.05 per validation error (at most 0.30) and 0.05 per warning-level discrepancy (at most 0.20).
Labels: high >= 0.85, medium >= 0.60, low > 0, none = nothing extracted.
"""

from __future__ import annotations

from transmutiq.document_intelligence.models import (
    DocumentConfidence,
    ExtractedInvoiceDocument,
    ExtractionMethod,
    FieldStatus,
    FieldValue,
    Severity,
    ValidationStatus,
)
from transmutiq.document_intelligence.validation import REQUIRED_FIELDS

METHOD_CAP = {
    ExtractionMethod.XML: 0.99, ExtractionMethod.EMBEDDED_XML: 0.99, ExtractionMethod.PDF_TEXT: 0.92,
    ExtractionMethod.OCR: 0.85, ExtractionMethod.DERIVED: 0.90, ExtractionMethod.LLM: 0.50, ExtractionMethod.NONE: 0.0,
}
STATUS_CAP = {FieldStatus.INFERRED: 0.70, FieldStatus.UNCERTAIN: 0.50, FieldStatus.MISSING: 0.0}
VALID_BONUS = 0.03
WARNING_FACTOR = 0.85
INVALID_FACTOR = 0.50
CONFLICT_FACTOR = 0.60
XSD_INVALID_FACTOR = 0.90


def adjust_field(fv: FieldValue, *, xsd_invalid: bool = False) -> None:
    if not fv.is_present:
        fv.confidence = 0.0
        if fv.status is not FieldStatus.INVALID:
            fv.status = FieldStatus.MISSING
        return
    conf = fv.confidence
    if fv.validation_status is ValidationStatus.VALID:
        conf += VALID_BONUS
    elif fv.validation_status is ValidationStatus.WARNING:
        conf *= WARNING_FACTOR
    elif fv.validation_status is ValidationStatus.INVALID:
        conf *= INVALID_FACTOR
    if fv.status is FieldStatus.CONFLICTING:
        conf *= CONFLICT_FACTOR
    if xsd_invalid and fv.method in (ExtractionMethod.XML, ExtractionMethod.EMBEDDED_XML):
        conf *= XSD_INVALID_FACTOR
    conf = min(conf, METHOD_CAP.get(fv.method, 0.5), STATUS_CAP.get(fv.status, 1.0))
    fv.confidence = round(max(conf, 0.0), 4)


def score_document(doc: ExtractedInvoiceDocument) -> DocumentConfidence:
    xsd_invalid = (doc.metadata.schema_validation or "").startswith("invalid")
    for _, fv in doc.header_fields():
        adjust_field(fv, xsd_invalid=xsd_invalid)
    required = [doc.field(name) for name in REQUIRED_FIELDS]
    present = sum(1 for fv in required if fv.is_present)
    errors = sum(1 for f in doc.validation_findings if f.severity is Severity.ERROR)
    warnings = sum(1 for f in doc.validation_findings if f.severity is Severity.WARNING)
    conflicts = sum(1 for d in doc.discrepancies if d.severity is not Severity.INFO)
    if present == 0:
        return DocumentConfidence(score=0.0, label="none", required_fields_present=0,
                                  required_fields_total=len(required), errors=errors, warnings=warnings,
                                  conflicts=conflicts, explanation="no required field was extracted")
    mean = sum(fv.confidence for fv in required) / len(required)
    score = max(0.0, mean - min(0.05 * errors, 0.30) - min(0.05 * conflicts, 0.20))
    label = "high" if score >= 0.85 else "medium" if score >= 0.60 else "low"
    explanation = (f"mean of {len(required)} required-field confidences {mean:.3f} ({present} present), "
                   f"{errors} validation error(s), {conflicts} discrepanc(ies)")
    return DocumentConfidence(score=round(score, 4), label=label, required_fields_present=present,
                              required_fields_total=len(required), errors=errors, warnings=warnings,
                              conflicts=conflicts, explanation=explanation)
