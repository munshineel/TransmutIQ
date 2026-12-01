"""Stage 5 document intelligence for the application (upload and sample processing).

Uploaded bytes are processed in memory by the existing :class:`DocumentProcessor` with its security limits
(file size, XML size, page and attachment limits, no external entities, no execution of content). Uploads are not
written to the repository or the warehouse; results are returned for display and download only. LLM assistance is
off unless explicitly requested (``llm_mode='mock'`` for offline demonstration). Nothing is approved or paid.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

from transmutiq.document_intelligence.config import DocumentIntelligenceConfig
from transmutiq.document_intelligence.models import ExtractedInvoiceDocument
from transmutiq.document_intelligence.ocr import check_availability
from transmutiq.document_intelligence.processing_pipeline import DocumentProcessor

ALLOWED_EXTENSIONS = (".xml", ".pdf")
SAMPLES_DIR = Path("data") / "invoices" / "stage5_samples"


class UploadRejected(ValueError):
    pass


def default_config(**overrides: Any) -> DocumentIntelligenceConfig:
    return DocumentIntelligenceConfig(**overrides)


def validate_upload(filename: str, data: bytes, cfg: DocumentIntelligenceConfig | None = None) -> None:
    cfg = cfg or default_config()
    name = Path(filename).name
    if not name or "/" in filename or "\\" in filename or name.startswith(".") or len(name) > 200:
        raise UploadRejected("invalid file name")
    if Path(name).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise UploadRejected(f"unsupported file type {Path(name).suffix or '(none)'}; upload XML or PDF invoices")
    if not data:
        raise UploadRejected("the file is empty")
    if len(data) > cfg.max_file_bytes:
        raise UploadRejected(f"the file is larger than the limit of {cfg.max_file_bytes // (1024 * 1024)} MiB")


def process_upload(filename: str, data: bytes, *, ocr_mode: str = "auto",
                   cfg: DocumentIntelligenceConfig | None = None) -> ExtractedInvoiceDocument:
    """Validate and process one uploaded file in memory (type, size and content checks are always applied)."""
    cfg = cfg or default_config(ocr_mode=ocr_mode)
    validate_upload(filename, data, cfg)
    processor = DocumentProcessor(cfg, ocr_availability=check_availability(cfg.ocr_languages, cfg.tesseract_cmd))
    return processor.process_bytes(data, Path(filename).name, f"upload/{Path(filename).name}")


def list_samples(project_root: Path) -> list[Path]:
    root = project_root / SAMPLES_DIR
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir() if p.suffix.lower() in ALLOWED_EXTENSIONS)


_IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2})((?:[ ]?[A-Z0-9]){10,30})\b")


def mask_ibans(text: object) -> object:
    """Display masking: keep country code, check digits and the last four characters of every IBAN-like token."""
    if not isinstance(text, str):
        return text

    def _mask(m: re.Match[str]) -> str:
        body = m.group(2).replace(" ", "")
        return m.group(1) + "*" * (len(body) - 4) + body[-4:]

    return _IBAN_RE.sub(_mask, text)


def fields_frame(doc: ExtractedInvoiceDocument) -> pd.DataFrame:
    """Header fields for display. IBANs are masked in the value AND the evidence column (display only; the
    JSON download is the user's own extraction result and stays complete)."""
    rows = []
    for name, fv in doc.header_fields():
        value = fv.value
        if value and name.endswith(".iban") and len(value) > 8:
            value = value[:4] + "*" * (len(value) - 8) + value[-4:]
        ev = fv.evidence[0] if fv.evidence else None
        evidence = (getattr(ev, "snippet", None) or getattr(ev, "location", None)) if ev else None
        rows.append({"field": name, "value": mask_ibans(value), "status": fv.status.value, "method": fv.method.value,
                     "confidence": round(fv.confidence, 2), "validation": fv.validation_status.value,
                     "evidence": mask_ibans(evidence)})
    return pd.DataFrame(rows)


def findings_frame(doc: ExtractedInvoiceDocument) -> pd.DataFrame:
    return pd.DataFrame([{"code": f.code, "severity": f.severity.value, "field": f.field, "message": mask_ibans(f.message),
                          "stated": mask_ibans(f.stated_value), "computed": mask_ibans(f.computed_value), "tolerance": f.tolerance}
                         for f in doc.validation_findings])


def discrepancies_frame(doc: ExtractedInvoiceDocument) -> pd.DataFrame:
    return pd.DataFrame([{"field": d.field, "primary_method": d.primary_method.value, "primary_value": d.primary_value,
                          "other_method": d.other_method.value, "other_value": d.other_value,
                          "severity": d.severity.value} for d in doc.discrepancies])


def line_items_frame(doc: ExtractedInvoiceDocument) -> pd.DataFrame:
    return pd.DataFrame([li.model_dump(mode="json") for li in doc.line_items])


def to_json(doc: ExtractedInvoiceDocument) -> str:
    return json.dumps(doc.model_dump(mode="json"), indent=2, ensure_ascii=False)
