"""Per-document processing and batch orchestration for Stage 5.

Order of operations for one file (see docs/architecture/STAGE_5_DOCUMENT_INTELLIGENCE.md):
safety check -> content identification -> structured XML (stand-alone or embedded) -> PDF text
layer -> OCR when the PDF/image has no usable text and Tesseract is available -> optional LLM
assistance for missing/uncertain text fields -> deterministic validation -> confidence ->
processing status. Every failure is contained in the document's result; a batch never stops
because one document is broken.

This module extracts and validates. It never approves, rejects, matches or pays invoices.
"""

from __future__ import annotations

import fnmatch
import hashlib
import io
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from transmutiq.config.data_access import assert_operational_path
from transmutiq.document_intelligence.config import DISCOVERABLE_EXTENSIONS, DocumentIntelligenceConfig
from transmutiq.document_intelligence.confidence import score_document
from transmutiq.document_intelligence.document_detector import Identification, check_file_safety, identify
from transmutiq.document_intelligence.extraction import TextLine, extract_from_text
from transmutiq.document_intelligence.llm_assist import LlmAssistant
from transmutiq.document_intelligence.models import (
    DocumentFormat,
    DocumentMetadata,
    ExtractedInvoiceDocument,
    ExtractionMethod,
    FieldStatus,
    OcrInfo,
    ProcessingStatus,
    Severity,
    ValidationFinding,
)
from transmutiq.document_intelligence.ocr import OcrAvailability, check_availability, render_pdf_pages, run_ocr
from transmutiq.document_intelligence.reconciliation import apply_text_extraction, reconcile_with_text
from transmutiq.document_intelligence.validation import REQUIRED_FIELDS, validate_document
from transmutiq.document_intelligence.xml_parser import extract_from_xml, xsd_validate
from transmutiq.integrations.llm_provider import LLMProvider

XML_FORMATS = {DocumentFormat.XRECHNUNG_UBL, DocumentFormat.XRECHNUNG_CII, DocumentFormat.EN16931_UBL,
               DocumentFormat.EN16931_CII}
SYNTHETIC_MARKERS = ("synthetic", "synthetisch", "fiktiv", "fictional")
MAX_IMAGE_PIXELS = 60_000_000


def document_id_for(data: bytes, relative_path: str) -> str:
    """Stable ID from the relative path and the content hash.

    Identical bytes under two names get two IDs (the shared ``sha256`` shows the duplicate file);
    re-processing the same file at the same path gives the same ID (idempotent DuckDB upsert).
    """
    digest = hashlib.sha256(data).hexdigest()
    key = f"{relative_path.replace(chr(92), '/')}\n{digest}".encode("utf-8")
    return "DOC-" + hashlib.sha256(key).hexdigest()[:16].upper()


@dataclass
class ProcessorStats:
    llm_calls: int = 0
    ocr_runs: int = 0


class DocumentProcessor:
    """Processes single documents with a shared configuration, OCR probe and LLM assistant."""

    def __init__(self, config: DocumentIntelligenceConfig | None = None, *, llm_provider: LLMProvider | None = None,
                 ocr_availability: OcrAvailability | None = None, protected_dirs: tuple[Path, ...] = (),
                 validate_only: bool = False) -> None:
        self.cfg = config or DocumentIntelligenceConfig()
        self.protected_dirs = protected_dirs
        self.validate_only = validate_only
        if ocr_availability is None and self.cfg.ocr_mode != "off" and not validate_only:
            ocr_availability = check_availability(self.cfg.ocr_languages, self.cfg.tesseract_cmd)
        self.ocr_availability = ocr_availability or OcrAvailability(False, message="OCR disabled by configuration")
        self.llm: LlmAssistant | None = None
        if self.cfg.llm_mode != "off" and llm_provider is not None and not validate_only:
            self.llm = LlmAssistant(llm_provider, self.cfg)
        self.stats = ProcessorStats()

    # ------------------------------------------------------------------
    def process_file(self, path: Path, *, root: Path | None = None) -> ExtractedInvoiceDocument:
        assert_operational_path(path, self.protected_dirs)
        relative = str(path.relative_to(root)) if root and path.is_relative_to(root) else path.name
        problem = check_file_safety(path, self.cfg)
        if problem:
            doc = self._new_doc(b"", path.name, relative, size=path.stat().st_size if path.exists() else 0)
            doc.metadata.processing_status = ProcessingStatus.REJECTED
            doc.metadata.messages.append(problem)
            return doc
        return self.process_bytes(path.read_bytes(), path.name, relative)

    def _new_doc(self, data: bytes, filename: str, relative: str, size: int | None = None) -> ExtractedInvoiceDocument:
        return ExtractedInvoiceDocument(metadata=DocumentMetadata(
            document_id=document_id_for(data, relative),
            filename=filename, relative_path=relative.replace("\\", "/"), file_extension=Path(filename).suffix.lower(),
            size_bytes=len(data) if size is None else size, sha256=hashlib.sha256(data).hexdigest(),
            detected_format=DocumentFormat.UNREADABLE, processing_timestamp=datetime.now(timezone.utc)))

    def process_bytes(self, data: bytes, filename: str, relative: str | None = None) -> ExtractedInvoiceDocument:
        started = time.perf_counter()
        doc = self._new_doc(data, filename, relative or filename)
        try:
            self._process(doc, data, filename)
        except Exception as exc:  # contain every unexpected error in the document result
            doc.metadata.processing_status = ProcessingStatus.FAILED
            frame = traceback.extract_tb(exc.__traceback__)[-1] if exc.__traceback__ else None
            where = f" at {Path(frame.filename).name}:{frame.lineno}" if frame else ""
            doc.metadata.messages.append(f"processing error {type(exc).__name__}: {str(exc)[:300]}{where}")
        doc.metadata.processing_ms = round((time.perf_counter() - started) * 1000, 1)
        return doc

    # ------------------------------------------------------------------
    def _process(self, doc: ExtractedInvoiceDocument, data: bytes, filename: str) -> None:
        meta = doc.metadata
        ident = identify(data, filename, self.cfg)
        meta.detected_format = ident.document_format
        meta.detected_mime_type = ident.sniff.mime
        meta.messages.extend(ident.messages)
        if ident.pdf:
            meta.page_count = ident.pdf.page_count
            meta.security_flags = list(ident.pdf.security_flags)
        if ident.pdf_text:
            meta.text_characters = ident.pdf_text.characters
        if ident.embedded:
            meta.embedded_attachments = ident.embedded.attachments
        if ident.xml_identity:
            meta.xml_syntax = ident.xml_identity.syntax
            meta.profile = ident.xml_identity.profile
            meta.specification_id = ident.xml_identity.specification_id
        if ident.status is not None:
            meta.processing_status = ident.status
            return

        if self.validate_only:
            self._validate_only(doc, ident)
            return

        text_lines: list[TextLine] = []
        fmt = ident.document_format
        structural: list[ValidationFinding] = []
        if fmt in XML_FORMATS:
            meta.extraction_method = ExtractionMethod.XML
            structural = extract_from_xml(doc, ident.xml_root, ident.xml_identity, method=ExtractionMethod.XML,
                                          max_line_items=self.cfg.max_line_items)  # type: ignore[arg-type]
            meta.schema_validation = xsd_validate(ident.xml_root, ident.xml_identity) if self.cfg.xsd_validation \
                else "not_checked: disabled"  # type: ignore[arg-type]
            self._mark_synthetic(doc, " ".join(ident.xml_root.itertext())[:20000])
        elif fmt is DocumentFormat.ZUGFERD_FACTURX_PDF:
            structural = self._process_embedded(doc, ident)
            text_lines = ident.pdf_text.lines if ident.pdf_text else []
        elif fmt is DocumentFormat.DIGITAL_PDF and self.cfg.ocr_mode != "force":
            meta.extraction_method = ExtractionMethod.PDF_TEXT
            text_lines = ident.pdf_text.lines if ident.pdf_text else []
            te = extract_from_text(text_lines, ExtractionMethod.PDF_TEXT)
            apply_text_extraction(doc, te)
            meta.language = te.language
        elif fmt in (DocumentFormat.SCANNED_PDF, DocumentFormat.SCANNED_IMAGE, DocumentFormat.DIGITAL_PDF):
            text_lines = self._process_ocr(doc, data, ident)
            if meta.processing_status is ProcessingStatus.OCR_UNAVAILABLE:
                return
        if text_lines:
            self._mark_synthetic(doc, "\n".join(line.text for line in text_lines))

        self._derive_header_rate(doc)
        if self.llm is not None:
            doc.llm = self.llm.assist(doc, text_lines)
            self.stats.llm_calls = self.llm.calls
        elif self.cfg.llm_mode != "off":
            doc.llm.mode = self.cfg.llm_mode
            doc.llm.skipped_reason = "no LLM provider configured"
        else:
            doc.llm.skipped_reason = "LLM assistance disabled (llm_mode=off)"
        doc.validation_findings.extend(structural)
        if (meta.schema_validation or "").startswith("invalid"):
            doc.validation_findings.append(ValidationFinding(
                code="xsd_invalid", severity=Severity.ERROR, field="metadata.schema_validation",
                message=meta.schema_validation or ""))
        validate_document(doc, self.cfg)
        doc.confidence = score_document(doc)
        meta.processing_status = self._status(doc)

    def _validate_only(self, doc: ExtractedInvoiceDocument, ident: Identification) -> None:
        meta = doc.metadata
        if ident.xml_root is not None and ident.xml_identity is not None:
            meta.schema_validation = xsd_validate(ident.xml_root, ident.xml_identity)
        elif ident.embedded and ident.embedded.selected:
            sel = ident.embedded.selected
            meta.xml_syntax, meta.profile = sel.identity.syntax, sel.identity.profile
            meta.specification_id = sel.identity.specification_id
            meta.schema_validation = xsd_validate(sel.root, sel.identity)
        else:
            meta.schema_validation = "not_applicable"
        if meta.detected_format in (DocumentFormat.SCANNED_PDF, DocumentFormat.SCANNED_IMAGE):
            meta.messages.append("scanned document: OCR would be required for extraction")
        meta.processing_status = ProcessingStatus.VALIDATED_ONLY
        if meta.schema_validation.startswith("invalid"):
            doc.validation_findings.append(ValidationFinding(code="xsd_invalid", severity=Severity.ERROR,
                                                             field="metadata.schema_validation",
                                                             message=meta.schema_validation))

    def _process_embedded(self, doc: ExtractedInvoiceDocument, ident: Identification) -> list[ValidationFinding]:
        meta = doc.metadata
        sel = ident.embedded.selected  # type: ignore[union-attr]
        assert sel is not None
        meta.extraction_method = ExtractionMethod.EMBEDDED_XML
        meta.xml_syntax, meta.profile = sel.identity.syntax, sel.identity.profile
        meta.specification_id = sel.identity.specification_id
        if ident.pdf and ident.pdf.xmp_conformance_level:
            xmp = ident.pdf.xmp_conformance_level.upper().replace(" ", "")
            prof = (sel.identity.profile or "").upper().replace(" ", "")
            meta.messages.append(f"XMP metadata declares conformance level {ident.pdf.xmp_conformance_level}")
            if xmp not in prof and not ("EN16931" in xmp and "EN16931" in prof) and xmp != "XRECHNUNG":
                meta.messages.append("XMP conformance level and embedded XML profile differ; the XML profile is reported")
        structural = extract_from_xml(doc, sel.root, sel.identity, method=ExtractionMethod.EMBEDDED_XML,
                                      source_label=sel.attachment.filename, max_line_items=self.cfg.max_line_items)
        meta.schema_validation = xsd_validate(sel.root, sel.identity) if self.cfg.xsd_validation \
            else "not_checked: disabled"
        self._mark_synthetic(doc, " ".join(sel.root.itertext())[:20000])
        if ident.pdf_text and ident.pdf_text.characters:
            te = extract_from_text(ident.pdf_text.lines, ExtractionMethod.PDF_TEXT)
            meta.language = te.language
            reconcile_with_text(doc, te)
        else:
            meta.messages.append("no PDF text layer to cross-check the embedded XML against")
        return structural

    def _process_ocr(self, doc: ExtractedInvoiceDocument, data: bytes, ident: Identification) -> list[TextLine]:
        meta = doc.metadata
        avail = self.ocr_availability
        doc.ocr = OcrInfo(attempted=False, available=avail.available, engine="tesseract" if avail.command else None,
                          engine_version=avail.version, languages=self.cfg.ocr_languages.split("+"),
                          message=avail.message)
        if self.cfg.ocr_mode == "off" or not avail.available:
            meta.processing_status = ProcessingStatus.OCR_UNAVAILABLE
            meta.extraction_method = ExtractionMethod.NONE
            reason = "OCR disabled by configuration (--ocr off)" if self.cfg.ocr_mode == "off" else avail.message
            doc.ocr.message = reason
            meta.messages.append(f"scanned document not extracted: {reason}")
            doc.llm.skipped_reason = "no text available (OCR not run)"
            return []
        if ident.document_format is DocumentFormat.SCANNED_IMAGE:
            from PIL import Image  # noqa: PLC0415

            Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
            with Image.open(io.BytesIO(data)) as img:
                images = [img.convert("L")]
                dpi = int(img.info.get("dpi", (self.cfg.ocr_dpi,))[0] or self.cfg.ocr_dpi)
        else:
            images, total = render_pdf_pages(data, dpi=self.cfg.ocr_dpi, max_pages=self.cfg.ocr_max_pages)
            dpi = self.cfg.ocr_dpi
            if total > self.cfg.ocr_max_pages:
                meta.messages.append(f"{total} pages; OCR limited to the first {self.cfg.ocr_max_pages}")
        result = run_ocr(images, avail, languages=self.cfg.ocr_languages, timeout=self.cfg.ocr_timeout_seconds,
                         dpi=dpi, low_threshold=self.cfg.ocr_low_confidence_threshold)
        self.stats.ocr_runs += 1
        doc.ocr.attempted = True
        doc.ocr.pages_processed = result.pages_processed
        doc.ocr.mean_word_confidence = result.mean_confidence
        doc.ocr.low_confidence_words = result.low_confidence_words
        doc.ocr.words = result.words
        doc.ocr.dpi = result.dpi
        doc.ocr.duration_ms = result.duration_ms
        doc.ocr.message = "; ".join(result.messages) or "OCR completed"
        meta.messages.extend(result.messages)
        meta.extraction_method = ExtractionMethod.OCR
        meta.text_characters = sum(len(line.text) for line in result.lines)
        te = extract_from_text(result.lines, ExtractionMethod.OCR)
        apply_text_extraction(doc, te)
        meta.language = te.language
        return result.lines

    @staticmethod
    def _mark_synthetic(doc: ExtractedInvoiceDocument, text: str) -> None:
        lower = text.lower()
        for marker in SYNTHETIC_MARKERS:
            pos = lower.find(marker)
            if pos >= 0:
                start = max(0, lower.rfind("\n", 0, pos) + 1)
                end = lower.find("\n", pos)
                doc.metadata.synthetic_notice = text[start: end if end > 0 else pos + 120].strip()[:200]
                return

    @staticmethod
    def _derive_header_rate(doc: ExtractedInvoiceDocument) -> None:
        fv = doc.invoice.vat_rate
        if fv.is_present:
            return
        rates = sorted({r.rate.normalize() for r in doc.tax_breakdown if r.rate is not None})
        if len(rates) == 1:
            source = next(r for r in doc.tax_breakdown if r.rate is not None)
            rate = rates[0]
            fv.value = str(rate if rate != rate.to_integral() else rate.quantize(Decimal(1)))
            fv.method = ExtractionMethod.DERIVED if source.method in (ExtractionMethod.XML,
                                                                      ExtractionMethod.EMBEDDED_XML) else source.method
            fv.status = FieldStatus.EXTRACTED if fv.method is not ExtractionMethod.DERIVED else FieldStatus.INFERRED
            fv.confidence = round(source.confidence * (0.9 if fv.method is ExtractionMethod.DERIVED else 1.0), 4)
            fv.evidence = list(source.evidence)
            fv.notes.append("single VAT rate of the tax breakdown")
        elif len(rates) > 1:
            fv.notes.append("several VAT rates (" + ", ".join(str(r) for r in rates) + " %); see the tax breakdown")

    @staticmethod
    def _status(doc: ExtractedInvoiceDocument) -> ProcessingStatus:
        if any(not doc.field(name).is_present for name in REQUIRED_FIELDS):
            return ProcessingStatus.PARTIAL
        if any(f.severity in (Severity.ERROR, Severity.WARNING) for f in doc.validation_findings) or \
                any(d.severity is not Severity.INFO for d in doc.discrepancies):
            return ProcessingStatus.COMPLETED_WITH_WARNINGS
        return ProcessingStatus.COMPLETED


# ---------------------------------------------------------------------------
# Batch
# ---------------------------------------------------------------------------
def discover_documents(input_dir: Path, *, select: list[str] | None = None, recursive: bool = True,
                       protected_dirs: tuple[Path, ...] = ()) -> list[Path]:
    """Files under ``input_dir`` with a discoverable extension, sorted; ``select`` filters by glob/name."""
    input_dir = Path(input_dir)
    assert_operational_path(input_dir, protected_dirs)
    if not input_dir.is_dir():
        raise FileNotFoundError(f"input directory not found: {input_dir}")
    pattern = "**/*" if recursive else "*"
    found = []
    for path in sorted(input_dir.glob(pattern)):
        if path.is_dir() or path.name.startswith("."):
            continue
        if path.suffix.lower() not in DISCOVERABLE_EXTENSIONS:
            continue
        rel = path.relative_to(input_dir).as_posix()
        if select and not any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(path.name, pat) for pat in select):
            continue
        found.append(path)
    return found


@dataclass
class BatchResult:
    documents: list[ExtractedInvoiceDocument]
    started_at: datetime
    finished_at: datetime
    input_dir: str
    ocr: OcrAvailability
    llm_mode: str
    llm_calls: int
    validate_only: bool
    notes: list[str] = field(default_factory=list)


def process_batch(input_dir: Path, processor: DocumentProcessor, *, select: list[str] | None = None,
                  recursive: bool = True) -> BatchResult:
    started = datetime.now(timezone.utc)
    paths = discover_documents(input_dir, select=select, recursive=recursive, protected_dirs=processor.protected_dirs)
    docs = [processor.process_file(path, root=Path(input_dir)) for path in paths]
    return BatchResult(documents=docs, started_at=started, finished_at=datetime.now(timezone.utc),
                       input_dir=str(input_dir), ocr=processor.ocr_availability, llm_mode=processor.cfg.llm_mode,
                       llm_calls=processor.stats.llm_calls, validate_only=processor.validate_only)
