"""Combine text-based extraction with a document, and compare it with structured XML values.

* Text-only documents (digital PDF, OCR): the text extraction becomes the document's values.
* ZUGFeRD / Factur-X: the embedded XML is the primary source. The PDF text layer is extracted
  independently and compared field by field. Where they disagree, the field becomes
  ``conflicting``, the text value is kept in ``alternatives`` and a :class:`Discrepancy` is
  recorded; the XML value is not silently replaced and the text value is not silently dropped.
  Fields the XML does not contain (e.g. MINIMUM / BASIC WL profiles) are filled from the text
  with an explicit note.
"""

from __future__ import annotations

from decimal import Decimal

from transmutiq.document_intelligence.extraction import TextExtraction
from transmutiq.document_intelligence.models import (
    Discrepancy,
    ExtractedInvoiceDocument,
    FieldCandidate,
    FieldStatus,
    Severity,
)

COMPARED_FIELDS = (
    "invoice.invoice_number", "invoice.invoice_date", "invoice.due_date", "invoice.purchase_order_reference",
    "invoice.currency", "invoice.net_amount", "invoice.vat_amount", "invoice.gross_amount",
    "supplier.vat_id", "supplier.iban", "customer.vat_id", "supplier.name", "customer.name",
)
#: Heuristically found text values: disagreement is reported at INFO level only.
HEURISTIC_FIELDS = {"supplier.name", "customer.name"}


def values_equal(kind: str, a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a == b
    if kind == "decimal":
        return Decimal(a) == Decimal(b)
    if kind == "code":
        return a.replace(" ", "").upper() == b.replace(" ", "").upper()
    if kind == "text":
        return " ".join(a.casefold().split()) == " ".join(b.casefold().split())
    return a == b


def apply_text_extraction(doc: ExtractedInvoiceDocument, te: TextExtraction) -> None:
    for name, fv in te.fields.items():
        target = doc.field(name)
        target.value = fv.value
        target.method, target.status, target.confidence = fv.method, fv.status, fv.confidence
        target.evidence, target.notes = list(fv.evidence), list(fv.notes)
    doc.line_items = list(te.line_items)
    doc.tax_breakdown = list(te.tax_breakdown)


def reconcile_with_text(doc: ExtractedInvoiceDocument, te: TextExtraction) -> list[Discrepancy]:
    """Compare XML-sourced values in ``doc`` with values found in the PDF text layer."""
    found: list[Discrepancy] = []
    for name in COMPARED_FIELDS:
        text_fv = te.fields.get(name)
        if text_fv is None or not text_fv.is_present:
            continue
        fv = doc.field(name)
        candidate = FieldCandidate(value=text_fv.value, method=text_fv.method, confidence=text_fv.confidence,
                                   evidence=list(text_fv.evidence))
        if not fv.is_present:
            fv.value = text_fv.value
            fv.method, fv.status, fv.confidence = text_fv.method, text_fv.status, text_fv.confidence
            fv.evidence = list(text_fv.evidence)
            fv.notes.append("not present in the embedded XML; taken from the PDF text layer")
            continue
        if values_equal(fv.value_type, fv.value, text_fv.value):
            fv.notes.append(f"confirmed by {text_fv.method.value}")
            continue
        heuristic = name in HEURISTIC_FIELDS or text_fv.status is not FieldStatus.EXTRACTED
        candidate.note = "disagrees with the embedded XML"
        fv.alternatives.append(candidate)
        if not heuristic:
            fv.status = FieldStatus.CONFLICTING
        found.append(Discrepancy(
            field=name, primary_method=fv.method, primary_value=fv.value, other_method=text_fv.method,
            other_value=text_fv.value, severity=Severity.INFO if heuristic else Severity.WARNING,
            message=(f"{name}: embedded XML says {fv.value!r}, the visible PDF text says {text_fv.value!r}"
                     + (" (text value found heuristically)" if heuristic else ""))))
    if not doc.line_items and te.line_items:
        doc.line_items = list(te.line_items)
    if not doc.tax_breakdown and te.tax_breakdown:
        doc.tax_breakdown = list(te.tax_breakdown)
    doc.discrepancies.extend(found)
    return found
