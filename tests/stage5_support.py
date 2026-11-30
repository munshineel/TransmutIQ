"""Helpers shared by the Stage 5 (document intelligence) tests."""

from __future__ import annotations

import contextlib
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from transmutiq.document_intelligence.config import DocumentIntelligenceConfig
from transmutiq.document_intelligence.models import ExtractedInvoiceDocument
from transmutiq.document_intelligence.ocr import OcrAvailability, check_availability
from transmutiq.document_intelligence.processing_pipeline import BatchResult, DocumentProcessor, process_batch

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "invoices" / "stage5_samples"
STAGE1_SAMPLES = ROOT / "data" / "invoices" / "stage1_samples"
EXPECTATIONS = ROOT / "tests" / "fixtures" / "document_intelligence" / "sample_expectations.json"
REFERENCE_DATE = "2026-06-30"
NO_OCR = OcrAvailability(False, message="OCR disabled in this test")
OCR = check_availability()


def expectations() -> list[dict[str, Any]]:
    return json.loads(EXPECTATIONS.read_text(encoding="utf-8"))["samples"]


def expectation(file: str) -> dict[str, Any]:
    return next(e for e in expectations() if e["file"] == file)


def config(**overrides: Any) -> DocumentIntelligenceConfig:
    return DocumentIntelligenceConfig(reference_date=REFERENCE_DATE, write_duckdb=False, **overrides)


def processor(ocr: OcrAvailability | None = NO_OCR, **overrides: Any) -> DocumentProcessor:
    return DocumentProcessor(config(**overrides), ocr_availability=ocr)


def process_sample(file: str, **kwargs: Any) -> ExtractedInvoiceDocument:
    return processor(**kwargs).process_file(SAMPLES / file, root=SAMPLES)


def run_sample_batch() -> BatchResult:
    return process_batch(SAMPLES, DocumentProcessor(config(), ocr_availability=OCR))


def field_mismatches(doc: ExtractedInvoiceDocument, expected: dict[str, Any],
                     skip: tuple[str, ...] = ()) -> list[tuple[str, Any, Any]]:
    from decimal import Decimal

    out = []
    for key, value in expected.items():
        if key in skip or "." not in key or key.split(".")[0] not in ("invoice", "supplier", "customer"):
            continue
        got = doc.field(key).value
        if value is not None and got is not None and key.endswith("_amount"):
            ok = Decimal(got) == Decimal(value)
        else:
            ok = got == value
        if not ok:
            out.append((key, value, got))
    return out


@dataclass
class CliRun:
    exit_code: int
    stdout: str
    output_dir: Path
    db_path: Path


def run_cli(tmp: Path, *extra: str) -> CliRun:
    from transmutiq.document_intelligence.cli import main

    out, db = tmp / "out", tmp / "stage5.duckdb"
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(["--input-dir", str(SAMPLES), "--output-dir", str(out), "--db-path", str(db),
                     "--reference-date", REFERENCE_DATE, *extra])
    return CliRun(code, buffer.getvalue(), out, db)


def doc_dict(**overrides: Any) -> dict[str, Any]:
    """A small fictional invoice in the Stage 1 document shape (for XML fixtures)."""
    doc: dict[str, Any] = {
        "format": "xrechnung_xml", "language": "de", "invoice_number": "RE-TEST-0001", "invoice_date": "2026-03-02",
        "due_date": "2026-04-01", "currency": "EUR",
        "seller": {"name": "Musterteile Nord GmbH", "street": "Teststraße 1", "postal_code": "28195", "city": "Bremen",
                   "country": "DE", "vat_id": "DE192837463", "iban": "DE84990011220012345678", "bic": "TESTDEHH",
                   "bank": "Testbank (fiktiv)", "contact_email": "info@musterteile.example"},
        "buyer": {"name": "NordWerk GmbH", "street": "Hafenkante 27", "postal_code": "28217", "city": "Bremen",
                  "country": "DE", "vat_id": "DE293847560"},
        "purchase_order_reference": "4500099001", "delivery_note_reference": "LS-TEST-1",
        "payment_terms": "Zahlbar innerhalb von 30 Tagen",
        "lines": [
            {"position": 1, "description": "Lagerbuchse 20 mm", "quantity": "10", "unit": "Stk", "unit_price": "12.50",
             "net_amount": "125.00", "vat_rate": "0.19", "vat_amount": "23.75", "gross_amount": "148.75"},
            {"position": 2, "description": "Dichtungssatz", "quantity": "3", "unit": "Satz", "unit_price": "8.10",
             "net_amount": "24.30", "vat_rate": "0.19", "vat_amount": "4.62", "gross_amount": "28.92"},
        ],
        "totals": {"net_amount": "149.30", "vat_rate": "0.19", "vat_amount": "28.37", "gross_amount": "177.67"},
    }
    doc.update(overrides)
    return doc
