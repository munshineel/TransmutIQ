"""Processing limits, tolerances and switches for Stage 5 (all documented in the methodology)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LlmMode = Literal["off", "mock", "groq"]
OcrMode = Literal["auto", "off", "force"]

#: File extensions the pipeline discovers in an input directory (content is still sniffed).
DISCOVERABLE_EXTENSIONS: frozenset[str] = frozenset({
    ".xml", ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff",
    # discovered so that they are reported as unsupported instead of being silently ignored
    ".txt", ".csv", ".json", ".docx", ".xlsx", ".zip", ".html", ".htm", ".eml", ".p7m",
})


class DocumentIntelligenceConfig(BaseModel):
    """Run configuration. Defaults are conservative and documented in INVOICE_EXTRACTION_METHODOLOGY.md."""

    model_config = ConfigDict(extra="forbid")

    # --- Safety limits ---
    max_file_bytes: int = Field(default=20 * 1024 * 1024, gt=0)      # 20 MiB per input file
    max_xml_bytes: int = Field(default=10 * 1024 * 1024, gt=0)       # 10 MiB per XML (stand-alone or embedded)
    max_pdf_pages: int = Field(default=50, gt=0)                     # text extraction page limit
    max_attachments: int = Field(default=20, gt=0)                   # embedded files inspected per PDF
    max_xml_elements: int = Field(default=200_000, gt=0)             # element count guard after parsing
    max_line_items: int = Field(default=2_000, gt=0)

    # --- Digital vs scanned PDF ---
    min_text_chars_per_page: int = Field(default=40, ge=0)  # below this average a PDF counts as scanned

    # --- OCR ---
    ocr_mode: OcrMode = "auto"           # auto: OCR scanned input when Tesseract is available
    ocr_languages: str = "deu+eng"
    ocr_dpi: int = Field(default=300, ge=72, le=600)
    ocr_max_pages: int = Field(default=5, gt=0)
    ocr_timeout_seconds: float = Field(default=120.0, gt=0)
    ocr_low_confidence_threshold: float = Field(default=60.0, ge=0, le=100)
    tesseract_cmd: str | None = None     # overrides TESSERACT_CMD / PATH lookup

    # --- XML ---
    xsd_validation: bool = True          # validate against the official XSDs bundled with factur-x, if installed

    # --- Financial validation tolerances (Decimal, documented) ---
    amount_tolerance: Decimal = Decimal("0.01")         # document-level sums (net + VAT = gross, ...)
    line_tolerance: Decimal = Decimal("0.01")           # quantity x unit price vs line net (per line)
    tax_tolerance_per_rate: Decimal = Decimal("0.01")   # VAT amount vs taxable x rate, per breakdown row
    future_date_tolerance_days: int = Field(default=1, ge=0)
    max_invoice_age_days: int = Field(default=3 * 365, gt=0)
    max_payment_term_days: int = Field(default=180, gt=0)
    reference_date: str | None = None   # ISO date used for date plausibility (default: processing date)

    # --- LLM assistance (optional, off by default) ---
    llm_mode: LlmMode = "off"
    llm_max_chars: int = Field(default=6_000, gt=0)       # text sent per document, after redaction
    llm_max_documents: int | None = Field(default=None, gt=0)  # cap on LLM calls per batch
    llm_min_interval_seconds: float = Field(default=0.0, ge=0)
    llm_max_consecutive_errors: int = Field(default=3, gt=0)  # circuit breaker for the batch
    llm_validation_retries: int = Field(default=1, ge=0, le=3)

    # --- Outputs ---
    write_duckdb: bool = True
    db_path: Path | None = None
