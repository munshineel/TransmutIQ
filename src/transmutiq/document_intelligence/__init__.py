"""Stage 5 - German invoice document intelligence.

Identifies invoice documents by content (XRechnung UBL/CII, ZUGFeRD/Factur-X PDFs with embedded XML,
digital PDFs, scanned PDFs/images via optional Tesseract OCR), extracts header, party, tax and line fields
deterministically with provenance and confidence, validates them with Decimal arithmetic and writes
JSON/CSV/DuckDB results. Optional LLM assistance (mock or Groq) only fills missing text fields and never
overrides validated values. Extraction and validation only: no invoice is approved, rejected or paid.

Entry points: ``scripts/process_invoice_documents.py`` (``cli.main``) and
``processing_pipeline.DocumentProcessor`` / ``process_batch``.
"""
