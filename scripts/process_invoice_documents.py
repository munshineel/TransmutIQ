"""Run the Stage 5 invoice document intelligence pipeline (XRechnung, ZUGFeRD/Factur-X, PDF, scans).

Usage:  python scripts/process_invoice_documents.py [--input-dir DIR] [--output-dir DIR] [--select GLOB ...]
                                                   [--mock | --groq] [--ocr auto|off|force] [--validate-only]
Run with --help for all options. Equivalent to:  python -m transmutiq.document_intelligence.cli
OCR needs the Tesseract program (optional); check with --check-ocr.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from transmutiq.document_intelligence.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
