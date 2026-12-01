"""Input adapters: Stage 5 extraction results and operational invoice records -> AgentInvoiceInput.

Values are copied, never repaired. A Stage 5 field keeps its status (extracted, inferred, missing, invalid,
uncertain, conflicting), method and confidence; Stage 5 warnings and XML/text conflicts are carried over.
The only unit conversion is the operational VAT rate (stored as a fraction in Silver) to a percentage, the
unit Stage 5 and the agent use; the original fraction is kept in the field notes.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path

from transmutiq.agents.repository import ReferenceData
from transmutiq.agents.schemas import AgentField, AgentInvoiceInput, InputSource, InvoiceLine, ValueState, field
from transmutiq.config.data_access import assert_operational_path
from transmutiq.document_intelligence.models import ExtractedInvoiceDocument, FieldValue

ERP = "erp_record"
UNREADABLE_STATUSES = {"rejected", "unsupported", "failed", "ocr_unavailable"}


def _pct(fraction: Decimal | None) -> Decimal | None:
    if fraction is None:
        return None
    return (Decimal(fraction) * 100).quantize(Decimal("0.01"))


def _erp(name: str, value: object, table: str) -> AgentField:
    return field(name, value, method=ERP, source=table)


def from_operational(ref: ReferenceData, invoice_id: str) -> AgentInvoiceInput:
    """Build the agent input from a recorded invoice (silver.invoices + silver.invoice_line_items)."""
    inv = ref.invoices_by_id[invoice_id]
    src = f"silver.invoices/{invoice_id}"
    rate = _erp("vat_rate", _pct(inv["vat_rate"]), src)
    if inv["vat_rate"] is not None:
        rate.notes.append(f"stored as fraction {inv['vat_rate']}")
    lines = [
        InvoiceLine(line_number=int(r["line_number"]), description=r["description"],
                    po_line_number=None if r["po_line_number"] is None else int(r["po_line_number"]),
                    quantity=r["quantity"], unit=r["unit"], unit_price=r["unit_price"], net_amount=r["net_amount"],
                    vat_rate=_pct(r["vat_rate"]), vat_amount=r["vat_amount"], gross_amount=r["gross_amount"])
        for r in ref.invoice_lines.get(invoice_id, [])
    ]
    return AgentInvoiceInput(
        invoice_key=invoice_id, source=InputSource.OPERATIONAL_RECORD, source_reference=src,
        recorded_invoice_id=invoice_id,
        supplier_id=_erp("supplier_id", inv["supplier_id"], src),
        supplier_name=_erp("supplier_name", inv["supplier_name_on_invoice"], src),
        supplier_vat_id=_erp("supplier_vat_id", inv["supplier_vat_id_on_invoice"], src),
        supplier_iban=_erp("supplier_iban", inv["supplier_iban_on_invoice"], src),
        invoice_number=_erp("invoice_number", inv["invoice_number"], src),
        invoice_date=_erp("invoice_date", inv["invoice_date"], src),
        received_date=_erp("received_date", inv["received_date"], src),
        due_date=_erp("due_date", inv["due_date"], src),
        currency=_erp("currency", inv["currency"], src),
        net_amount=_erp("net_amount", inv["net_amount"], src),
        vat_rate=rate,
        vat_amount=_erp("vat_amount", inv["vat_amount"], src),
        gross_amount=_erp("gross_amount", inv["gross_amount"], src),
        po_reference=_erp("po_reference", inv["po_reference"], src),
        delivery_note_reference=_erp("delivery_note_reference", inv["delivery_note_reference"], src),
        payment_terms_code=_erp("payment_terms_code", inv["payment_terms_code"], src),
        language=inv.get("language"),
        line_items=lines,
    )


def _from_fv(name: str, fv: FieldValue, source: str) -> AgentField:
    state = ValueState(fv.status.value)
    value = fv.value
    if state is ValueState.MISSING:
        value = None
    out = AgentField(name=name, value=value, state=state, method=fv.method.value,
                     confidence=fv.confidence if value is not None else None, source=source)
    out.notes.extend(fv.notes[:3])
    return out


def from_extracted_document(doc: ExtractedInvoiceDocument) -> AgentInvoiceInput:
    """Build the agent input from a Stage 5 ExtractedInvoiceDocument (no value is changed)."""
    m = doc.metadata
    src = m.relative_path
    lines: list[InvoiceLine] = []
    for idx, li in enumerate(doc.line_items, start=1):
        try:
            number = int(str(li.position).strip()) if li.position else idx
        except ValueError:
            number = idx
        lines.append(InvoiceLine(line_number=number, description=li.description, quantity=li.quantity,
                                 unit=li.unit, unit_price=li.unit_price, net_amount=li.net_amount,
                                 vat_rate=li.vat_rate, vat_amount=li.vat_amount, gross_amount=li.gross_amount,
                                 derived_fields=list(li.derived_fields), confidence=li.confidence))
    inv, sup = doc.invoice, doc.supplier
    warnings = [f"{f.code} ({f.severity.value}): {f.message}" for f in doc.validation_findings
                if f.severity.value in ("error", "warning")]
    conflicts = [f"{d.field}: {d.primary_method.value}={d.primary_value!r} vs {d.other_method.value}="
                 f"{d.other_value!r}" for d in doc.discrepancies]
    conf = doc.confidence
    return AgentInvoiceInput(
        invoice_key=m.document_id, source=InputSource.STAGE5_DOCUMENT, source_document_id=m.document_id,
        source_reference=src, document_fingerprint=m.sha256,
        supplier_name=_from_fv("supplier_name", sup.name, src),
        supplier_vat_id=_from_fv("supplier_vat_id", sup.vat_id, src),
        supplier_iban=_from_fv("supplier_iban", sup.iban, src),
        supplier_address=_from_fv("supplier_address", sup.address, src),
        supplier_country=_from_fv("supplier_country", sup.country, src),
        invoice_number=_from_fv("invoice_number", inv.invoice_number, src),
        invoice_date=_from_fv("invoice_date", inv.invoice_date, src),
        due_date=_from_fv("due_date", inv.due_date, src),
        currency=_from_fv("currency", inv.currency, src),
        net_amount=_from_fv("net_amount", inv.net_amount, src),
        vat_rate=_from_fv("vat_rate", inv.vat_rate, src),
        vat_amount=_from_fv("vat_amount", inv.vat_amount, src),
        gross_amount=_from_fv("gross_amount", inv.gross_amount, src),
        po_reference=_from_fv("po_reference", inv.purchase_order_reference, src),
        language=m.language,
        line_items=lines,
        extraction_confidence=conf.score if conf else None,
        extraction_confidence_label=conf.label if conf else None,
        extraction_status=m.processing_status.value,
        extraction_warnings=warnings,
        extraction_conflicts=conflicts,
    )


def load_stage5_documents(paths: Iterable[Path], protected_dirs: Iterable[Path] = ()) -> list[ExtractedInvoiceDocument]:
    """Load Stage 5 per-document JSON files (``exports/document_intelligence/documents/*.json``)."""
    protected = list(protected_dirs)
    files: list[Path] = []
    for p in paths:
        p = Path(p)
        assert_operational_path(p, protected)
        files.extend(sorted(p.glob("*.json")) if p.is_dir() else [p])
    docs = []
    for f in files:
        assert_operational_path(f, protected)
        docs.append(ExtractedInvoiceDocument.model_validate_json(f.read_text(encoding="utf-8")))
    return sorted(docs, key=lambda d: d.metadata.relative_path)
