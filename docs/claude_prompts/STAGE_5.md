# Stage 5 — Invoice document intelligence for XRechnung, ZUGFeRD, PDF and scans

> **Status of this file: FINAL.** The detailed Stage 5 prompt was provided by
> the project owner on 2026-11-30 and is reproduced verbatim below, followed by
> the owner's Stage 4 preservation instructions that were sent with it.

## Stage 4 preservation instructions (verbatim)

```text
STAGE 4 PRESERVATION — MANDATORY
Stage 4 is reported complete at commit `5fdf4e5`.
Before making any changes:

1. Verify `HEAD` and `origin/main`.
2. Read `BUILD_STATUS.md`, `PROJECT_BRIEF.md` and `DECISIONS.md`.
3. Run the existing full test suite and record actual results.
4. Preserve all Stage 4 scoring models, SQL transformations, ROI calculations, exports and regression tests.
5. Do not modify previous-stage functionality unnecessarily.
6. Implement Stage 5 only.
7. Commit and push all completed work to the existing GitHub repository.
```

## Detailed prompt (verbatim)

```text
TRANSMUTIQ — STAGE 5
GERMAN INVOICE DOCUMENT INTELLIGENCE

Stage: 5 of 10
Company: NordWerk GmbH
Repository: https://github.com/munshineel/TransmutIQ
Branch: main
Execution: Fully autonomous.

1. Initial inspection

Before implementation:

Read PROJECT_BRIEF.md and BUILD_STATUS.md.
Read DECISIONS.md and README.md.
Read the Stage 4 completion documentation.
Inspect existing document-related modules.
Inspect Stage 1 synthetic invoice data.
Inspect the existing Pydantic architecture.
Inspect Groq integration and configuration.
Inspect existing tests and dependencies.
Verify the actual Git branch, commit and working-tree state.
Run the existing test suite.

Preserve all previous stages.

Do not start Stage 6.

2. Objective

Implement a reliable German invoice document intelligence component.

Support:

XRechnung XML.
ZUGFeRD / Factur-X PDF with embedded XML.
Ordinary PDF invoices.
Scanned PDF invoices.

Use deterministic parsing wherever possible.

Use Groq only as an optional extraction assistant for unstructured information.

Never allow an LLM to silently override validated structured financial information.

3. Architecture

Implement within:

src/transmutiq/document_intelligence/

Suggested modules:

document_detector.py
xml_parser.py
embedded_xml.py
pdf_parser.py
ocr.py
extraction.py
models.py
validation.py
confidence.py
processing_pipeline.py

Adapt to existing project conventions.

4. Document identification

Identify document formats using:

File extension.
File signature.
MIME characteristics where available.
XML document structure.
Embedded PDF attachments.

Do not trust file extensions alone.

Handle:

Unsupported formats.
Corrupt files.
Empty files.
Encrypted PDFs.
Oversized files.
Invalid XML.
Multiple embedded attachments.
Missing embedded invoice XML.

Never execute document content.

Apply sensible file-size and processing limits.

5. XRechnung and XML processing

Use lxml.

Support relevant UBL and UN/CEFACT CII structures.

Extract available invoice information from supported XML formats.

Implement namespace-aware parsing.

Validate document structure.

Use applicable official schemas where available and licensing permits.

Document the exact supported syntax and profiles.

Do not claim complete XRechnung standards compliance without comprehensive conformance testing.

6. ZUGFeRD / Factur-X

Identify PDF files containing embedded invoice XML.

Extract the embedded XML directly.

Identify the available Factur-X/ZUGFeRD profile where possible.

Support relevant embedded XML formats and versions where practical.

Do not rely on PDF text extraction when structured embedded XML is available.

If PDF text and embedded XML disagree, preserve both values and generate a discrepancy warning.

Do not silently choose an unverified value.

7. Ordinary PDF processing

Use pdfplumber.

Extract text and relevant invoice fields from ordinary digital PDFs.

Implement deterministic field extraction for:

Invoice number.
Invoice date.
Due date.
Supplier information.
VAT ID.
IBAN.
Net amount.
VAT information.
Gross amount.
Currency.
PO reference.
Line items.

Support German and English invoice terminology where practical.

Do not assume every supplier uses identical invoice layouts.

8. OCR

Integrate Tesseract as an optional OCR engine.

Support scanned PDF processing where Tesseract and the necessary PDF rendering dependencies are available.

Check availability at runtime.

If OCR is unavailable:

Keep XML and digital PDF processing functional.
Report OCR as unavailable.
Provide actionable configuration instructions.
Do not silently return fabricated extraction results.

Record OCR execution and confidence information.

9. Invoice extraction schema

Create Pydantic models for extracted invoice documents.

Include:

Document metadata

Document ID.
Filename.
Detected format.
Processing timestamp.
Extraction method.
Processing status.

Supplier information

Supplier name.
VAT ID.
IBAN.
Address where available.

Customer information

Customer name.
VAT ID.
Address where available.

Invoice information

Invoice number.
Invoice date.
Due date.
Purchase order reference.
Currency.
Net amount.
VAT rate.
VAT amount.
Gross amount.

Line items

Description.
Quantity.
Unit.
Unit price.
Net amount.
VAT rate.
VAT amount.
Gross amount.

Support multiple VAT rates and tax breakdowns.

Use Decimal for monetary calculations.

Do not use binary floating-point arithmetic for financial validation.

10. Field provenance and confidence

Every extracted field should carry information about:

Extracted value.
Extraction method.
Source location or evidence where available.
Confidence.
Validation status.

Distinguish:

Extracted.
Inferred.
Missing.
Invalid.
Uncertain.
Conflicting.

Do not assign artificially high confidence to inferred information.

Preserve discrepancies between extraction methods.

11. Financial and business validation

Implement deterministic validation for:

Required fields.
Invoice dates.
Due dates.
Currency.
VAT identifiers.
IBAN structure and checksum where applicable.
Net amount.
VAT amount.
Gross amount.
Line-item calculations.
VAT breakdowns.
Invoice totals.

Allow documented rounding tolerances.

Do not assume all European invoices use German VAT rates.

Do not automatically correct financial discrepancies.

Return validation findings with explanations.

12. Groq assistance

Reuse the existing Groq provider.

Use it only where deterministic extraction is insufficient.

Requirements:

Structured Pydantic outputs.
Bounded retries.
Rate-limit handling.
Error handling.
Configurable model.
Deterministic mock mode where applicable.
Extraction provenance.

Never allow Groq to override validated XML values without explicitly identifying the discrepancy.

Do not send unnecessary sensitive document information to external services.

Document which document content may be transmitted to Groq and provide a configurable way to disable LLM assistance.

13. Synthetic invoice samples

Create a collection of fictional invoice documents for testing.

Include representative examples of:

XRechnung XML.
ZUGFeRD/Factur-X PDF with embedded XML.
Ordinary digital PDF.
Scanned-style PDF where practical.

Use only fictional NordWerk suppliers and data.

Do not use real company documents or real bank details.

Keep sample documents clearly identified as synthetic.

Avoid unnecessarily large generated files.

14. Processing pipeline

Create an executable script:

scripts/process_invoice_documents.py

Support:

Input directory.
Output directory.
Document selection.
Mock mode.
Optional Groq mode.
OCR configuration.
Validation-only processing.

The pipeline should:

Discover input documents.
Validate file safety and size.
Identify document format.
Extract structured XML where available.
Extract embedded XML where available.
Process digital PDFs.
Run OCR when appropriate and available.
Apply optional LLM assistance.
Validate extracted fields.
Generate confidence and provenance information.
Save structured results.
Generate processing reports.

Handle individual document failures without unnecessarily stopping the entire batch.

15. Outputs

Generate structured JSON and CSV results.

Where appropriate, integrate document extraction outputs with the existing DuckDB architecture using dedicated tables.

Preserve Stage 2 and Stage 3 Gold datasets.

Do not automatically approve, reject or pay invoices.

Do not implement Stage 6 exception decision-making.

16. Testing

Preserve all existing tests.

Add tests for:

XRechnung parsing.
UBL and CII structures.
Embedded XML extraction.
Factur-X/ZUGFeRD identification.
Digital PDF extraction.
OCR availability and fallback.
Missing fields.
Invalid XML.
Corrupt PDFs.
Unsupported formats.
Encrypted documents.
Decimal calculations.
Multiple VAT rates.
Rounding tolerances.
Conflicting extraction results.
Pydantic validation.
Groq mock mode.
Batch processing.
Ground-truth exclusion.

Use deterministic fixtures.

Run the complete test suite.

Test Python 3.11 and 3.13 where available.

Report actual results only.

17. Dependencies

Inspect existing dependencies before installing anything.

Potential dependencies:

lxml.
pdfplumber.
Tesseract executable.
Appropriate PDF rendering dependency if justified.
Existing Pydantic and Groq integration.

Install only what is required.

Document third-party licensing and optional system dependencies.

Do not install unrelated Stage 6 dependencies.

18. Documentation

Create:

docs/architecture/STAGE_5_DOCUMENT_INTELLIGENCE.md

Create:

docs/methodology/INVOICE_EXTRACTION_METHODOLOGY.md

Document:

Supported formats.
XML parsing.
Embedded XML extraction.
PDF processing.
OCR requirements.
Extraction provenance.
Confidence methodology.
Financial validation.
Groq integration.
Security limitations.
Standards compatibility.
Known limitations.

Update README.md, BUILD_STATUS.md and DECISIONS.md.

19. Scope control

Do not implement:

Intelligent exception decisions.
Supplier risk scoring.
Three-way matching.
Automated approvals.
Supplier email sending.
Invoice-status chatbot.
Before/after simulation.
Integrated dashboard.

These belong to later stages.

20. Git and completion

Preserve existing history.

Create meaningful commits.

Push to the existing GitHub repository.

Verify remote main and final commit hashes.

Never commit credentials, private documents, .env files or temporary files.

Update BUILD_STATUS.md with:

Starting and final commits.
Supported formats actually tested.
Extraction results.
Validation results.
OCR availability.
Groq integration status.
Dependencies.
Tests and actual results.
Known limitations.
Next stage.

Do not mark Stage 5 complete until critical acceptance criteria are met.

21. Final response

Report:

Completion status.
Repository and commit hashes.
Supported document formats.
Actual document extraction test results.
XML parsing results.
PDF extraction results.
OCR availability.
Groq integration status.
Validation and financial consistency results.
Synthetic samples generated.
Dependencies and licensing.
Full pytest results.
Known limitations.
GitHub push verification.
Exact next steps.

Do not claim complete standards compliance without evidence.

Do not claim OCR works if Tesseract was unavailable.

Do not begin Stage 6.

NEXT SESSION: STAGE 6 — INTELLIGENT AP EXCEPTION AGENT.
```
