# Stage 5 document intelligence (XRechnung, ZUGFeRD/Factur-X, PDF, scans)

> Every sample document describes the fictional company NordWerk GmbH and is synthetic. Results describe
> what the extractors found in these synthetic documents, not results from a real business.

Stage 5 turns German supplier invoice documents into structured, validated data with provenance. It
identifies each file from its bytes, reads structured XML wherever it exists, falls back to the PDF text
layer and, for scans, to Tesseract OCR. Every field records where it came from and how much it can be
trusted. It then checks the arithmetic with `Decimal` and writes JSON, CSV and DuckDB results.

Stage 5 does extraction and validation only. It does not approve, reject, match or pay invoices. Those
decisions belong to Stage 6.

Methodology, tolerances and limitations are in
[INVOICE_EXTRACTION_METHODOLOGY.md](../methodology/INVOICE_EXTRACTION_METHODOLOGY.md).

## Run it

```bash
python scripts/process_invoice_documents.py                     # committed samples, LLM off, OCR auto
python scripts/process_invoice_documents.py --check-ocr         # is Tesseract available?
python scripts/process_invoice_documents.py --mock              # with the deterministic mock LLM
python scripts/process_invoice_documents.py --groq --llm-limit 5 --llm-min-interval 5   # live Groq (optional)
python scripts/process_invoice_documents.py --input-dir my_invoices --select "*.xml" "scans/*"
python scripts/process_invoice_documents.py --validate-only     # format, safety, XML and XSD checks only
python scripts/generate_invoice_samples.py                      # regenerate the synthetic samples
```

The same CLI is available as `python -m transmutiq.document_intelligence.cli` and as the
`transmutiq-documents` console script.

| Option | Meaning |
|---|---|
| `--input-dir`, `--output-dir` | documents to process (default `data/invoices/stage5_samples/`) and result folder (default `exports/document_intelligence/`, not committed) |
| `--select GLOB …`, `--no-recursive` | process only matching names or relative paths; do not descend into sub-folders |
| `--llm off\|mock\|groq`, `--mock`, `--groq` | optional LLM assistance for missing text fields (default off) |
| `--llm-limit`, `--llm-min-interval`, `--llm-max-chars` | at most N documents sent; seconds between calls; redacted characters sent per document (6,000) |
| `--ocr auto\|off\|force` | auto: OCR for scans when Tesseract is available; off: never; force: also for digital PDFs |
| `--ocr-languages`, `--ocr-dpi`, `--tesseract-cmd` | `deu+eng`, 300 dpi, explicit executable (else `TESSERACT_CMD`, `PATH`, Windows default folders) |
| `--no-xsd`, `--reference-date`, `--max-file-mb` | skip XSD checks; date used for plausibility checks; file size limit (20 MiB) |
| `--no-db`, `--db-path` | skip the DuckDB tables; DuckDB file (default `DUCKDB_PATH` or `data/transmutiq.duckdb`) |

Exit codes: `0` the batch was processed (individual documents may still be rejected), `2` invalid
arguments, configuration or input folder, `3` pipeline error.

Stage 5 does not depend on the Stage 2 to 4 warehouse tables. It writes its own schema
`document_intelligence` into the same DuckDB file, so it can run before or after the other stages.

## Processing flow

```
file ──► check_file_safety ──► identify (content sniffing) ──┬─ XML (UBL / CII) ─► secure parse ─► XSD ─► XML mapper
         (symlink, empty,       %PDF / PNG / JPEG / TIFF /    │
          size limit)           ZIP / OLE / XML / text        ├─ PDF with invoice XML ─► embedded XML mapper ─┐
                                                              │                         + PDF text ──────────┴► reconcile
                                                              ├─ digital PDF ─► pdfplumber text ─► text rules
                                                              ├─ scanned PDF / image ─► pypdfium2 render ─► Tesseract ─► text rules
                                                              └─ unsupported / unreadable ─► rejected with a reason
                     ──► optional LLM assist (text only, missing fields only) ──► derived values ──► validation
                     ──► confidence ──► processing status ──► JSON / CSV / DuckDB / Markdown report
```

1. **Safety.** Symbolic links, non-regular files, empty files and files over the size limit are refused
   before any content is read. Paths inside the evaluation-label folder or another protected folder are
   refused (`assert_operational_path`).
2. **Identification** decides the format from the content. The extension is only compared with it, and a
   mismatch is reported. For example, `xrechnung_saved_as.pdf` is processed as XRechnung UBL with a note.
3. **Structured XML first.** UBL 2.1 and CII D16B invoices are parsed with a hardened lxml parser and mapped
   with namespace-aware XPath. In a PDF, the embedded invoice XML is selected and read directly.
4. **Text fallback.** Digital PDFs use the pdfplumber text layer with line positions. Scans are rendered at
   300 dpi and read by Tesseract (TSV output with word confidences). Label-driven German and English rules
   extract the fields.
5. **Reconciliation.** For Factur-X, the embedded XML is primary and the visible text is compared with it.
   Disagreements make the field `conflicting`, keep both values and create a discrepancy record.
6. **Optional LLM assistance** runs only for text documents with missing eligible fields. Its values fill
   gaps only, as `uncertain`, and it never overrides a deterministic value.
7. **Validation** checks required fields, dates, currency, VAT ID, IBAN, totals, lines and the VAT
   breakdown. It flags problems and never corrects them.
8. **Confidence and status.** Rule-based field and document confidence; a processing status per document.

## Modules (`src/transmutiq/document_intelligence/`)

| Module | Responsibility |
|---|---|
| `models.py` | Pydantic schema: `ExtractedInvoiceDocument` with metadata, supplier, customer, invoice header, line items, tax breakdown, findings, discrepancies, OCR/LLM info and confidence. Each `FieldValue` carries value, type, method, status, confidence, validation status, evidence and alternatives. |
| `config.py` | `DocumentIntelligenceConfig`: limits, OCR, LLM and validation tolerances (validated). |
| `document_detector.py` | Signature sniffing, file-safety checks, format identification. |
| `xml_parser.py` | Hardened XML parsing, syntax and profile identification, XSD validation, UBL and CII field mapping. |
| `pdf_parser.py` | pypdf inspection (encryption, pages, attachments, XMP conformance level, active-content markers) and pdfplumber text lines with positions. |
| `embedded_xml.py` | Choosing the invoice XML among PDF attachments. |
| `extraction.py` | Text rules: amounts, dates, labels, parties, line rows, tax rows, language. |
| `ocr.py` | Finding Tesseract, availability report, page rendering (pypdfium2) and OCR. |
| `reconciliation.py` | Comparing XML and text values; discrepancy records. |
| `llm_assist.py` | Optional grounded LLM suggestions with redaction, limits and a circuit breaker. |
| `validation.py` | Decimal financial checks and identifier checks. |
| `confidence.py` | Field and document confidence. |
| `processing_pipeline.py` | `DocumentProcessor`, document discovery, `process_batch`. |
| `outputs.py` | JSON, CSV, Markdown report and DuckDB tables. |
| `samples.py` | Synthetic sample generation from the Stage 1 operational data. |
| `cli.py` | Command-line interface. |

## Outputs

`exports/document_intelligence/` (ignored by Git):

| File | Content |
|---|---|
| `documents/<document_id>.json` | full extraction per document, including evidence and alternatives |
| `extraction_results.json` | all documents of the run |
| `csv/doc_*.csv` | the seven tables below (UTF-8, LF line endings) |
| `processing_summary.json` | run information and counts |
| `processing_report.md` | readable report: formats, statuses, findings, discrepancies, rejected files |

DuckDB schema `document_intelligence` (rows are upserted by `document_id`, so re-running a folder
replaces its rows):

| Table / view | Grain |
|---|---|
| `doc_processing_runs` | one row per run |
| `doc_documents` | one row per document: format, profile, XSD result, status, confidence, header values |
| `doc_fields` | one row per header field: value, method, status, confidence, evidence location / page / bounding box / snippet, alternatives |
| `doc_line_items` | one row per invoice line (derived values listed) |
| `doc_tax_breakdown` | one row per VAT category and rate |
| `doc_validation_findings` | one row per finding: code, severity, field, stated and computed value, tolerance |
| `doc_discrepancies` | one row per disagreement between extraction methods (both values kept) |
| `doc_attachments` | one row per PDF attachment, with the selected invoice XML marked |
| `doc_extraction_summary`, `doc_field_coverage`, `doc_validation_summary` | SQL views (`sql/document_intelligence/`) |

`document_id` is `DOC-` plus the first 16 hex characters of SHA-256(relative path + content hash). The same
file at the same path always gets the same id.

## Reference run (committed samples, 2026-11-30)

24 files in `data/invoices/stage5_samples/`, `--reference-date 2026-06-30`, Tesseract 5.3.4 available:

| Group | Files | Result |
|---|---:|---|
| XRechnung XML (UBL DE, UBL foreign supplier, CII DE) | 3 | completed; all valid against the official XSDs; the CII sample has one warning (16 % VAT for DE, carried over from the operational data) |
| ZUGFeRD / Factur-X (EN 16931 DE, BASIC EN, discrepancy, multiple XML) | 4 | embedded XML read; the discrepancy sample keeps both gross amounts (XML 385.77, visible text 475.77) |
| Digital PDF (DE classic, EN modern, DE multi-VAT, encrypted with empty password, no invoice XML) | 5 | every expected field matched |
| Scanned PDF (DE, EN) | 2 | OCR mean word confidence about 94 and 90; every expected field matched except one supplier name ("Sp. z o.o." read as "Sp. z 0.0.") |
| Edge cases | 10 | 5 rejected (empty, corrupt, password-encrypted, invalid XML, XXE attempt), 3 unsupported (non-invoice XML, ZIP, text); XRechnung saved as `.pdf` identified by content; the error sample shows the IBAN checksum, totals and line errors |

Totals: 13 completed, 3 completed with warnings, 5 rejected, 3 unsupported; 3 errors and 3 warnings, all in
the samples that were built to contain them. With `--mock`, one document (the English scan) reached the LLM
step. A bounded live Groq run on the two scans made one call and accepted one grounded value (a supplier
address, marked `uncertain`).

## Dependencies and licences

| Package | Use | Licence |
|---|---|---|
| lxml | XML parsing, XPath, XSD | BSD-3-Clause |
| pdfplumber (with pdfminer.six) | PDF text with positions | MIT |
| pypdf | PDF structure, attachments, encryption, XMP | BSD-3-Clause |
| pypdfium2 | page rendering for OCR (no Poppler needed) | Apache-2.0 / BSD-3-Clause (PDFium) |
| factur-x | bundled official Factur-X and UBL 2.1 XSDs, sample PDF/A-3 creation | BSD; its dependencies python-stdnum (LGPL-2.1+), iso4217 and requests (Apache-2.0) |
| Pillow | images for OCR and sample scans | MIT-CMU (HPND) |
| reportlab (dev extra only) | drawing the synthetic sample PDFs | BSD |
| Tesseract OCR (system program, optional) | OCR, called as a separate process | Apache-2.0 |

All are used unmodified as libraries or as a separate program. python-stdnum is LGPL and is only imported
by factur-x, unmodified, which the LGPL allows.

## Tests

`tests/test_stage5_*.py`: XML (UBL, CII, profiles, XSD, security), PDF and Factur-X (attachments, selection,
encryption, corrupt files, text and layout rules), OCR (availability, real OCR of the scans when Tesseract is
installed, graceful degradation when it is not), validation (each check code, tolerances, VAT rates by
country), models and confidence, LLM assistance (redaction, grounding, no override, limits, circuit breaker),
the pipeline and CLI (outputs, DuckDB, idempotent upsert, exit codes) and ground-truth protection.
Details and counts: [BUILD_STATUS.md](../../BUILD_STATUS.md).
