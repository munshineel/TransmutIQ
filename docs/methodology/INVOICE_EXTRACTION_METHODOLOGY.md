# Invoice extraction and validation methodology (Stage 5)

> All sample documents are synthetic and describe the fictional company NordWerk GmbH. No real company
> documents, real bank details or real tax identifiers are used. The IBANs and VAT IDs in the samples are
> generated, fictional values.

This document explains how Stage 5 reads invoice documents, how far each result can be trusted, and what
it does not do. Architecture and usage: [STAGE_5_DOCUMENT_INTELLIGENCE.md](../architecture/STAGE_5_DOCUMENT_INTELLIGENCE.md).

## 1. Principles

1. **Structured data first.** If a document carries invoice XML (stand-alone or embedded in a PDF), that XML
   is the primary source. Text and OCR are fallbacks or cross-checks.
2. **Content over extension.** The format is decided from the bytes. The extension is only compared, and a
   mismatch is reported.
3. **Provenance for every value.** Each field records its method, location (XPath, or page and bounding
   box), the evidence snippet, its confidence and alternatives.
4. **Flag, never correct.** Validation reports problems with the stated and computed values. It never
   changes an extracted value.
5. **Exact arithmetic.** All amounts are `decimal.Decimal`. Floats are never used for money.
6. **The LLM is optional and subordinate.** Off by default; it may fill a missing text field, marked
   `uncertain`, and may never override a deterministic or XML value.
7. **No decisions.** Stage 5 does not approve, reject, match or pay invoices.

## 2. Formats and profiles

| Detected format | How it is recognised | Extraction |
|---|---|---|
| `xrechnung_ubl`, `en16931_ubl` | XML root `Invoice` / `CreditNote` in the UBL 2.1 namespaces; XRechnung when the specification identifier (BT-24, `cbc:CustomizationID`) names XRechnung | XML mapper (UBL) |
| `xrechnung_cii`, `en16931_cii` | XML root `rsm:CrossIndustryInvoice` (CII D16B); BT-24 from `GuidelineSpecifiedDocumentContextParameter` | XML mapper (CII) |
| `zugferd_facturx_pdf` | PDF with an embedded CII invoice XML | embedded XML mapper, PDF text as cross-check |
| `digital_pdf` | PDF with a text layer of at least 40 characters per page | text rules on the pdfplumber text layer |
| `scanned_pdf`, `scanned_image` | PDF with (almost) no text layer; PNG, JPEG or TIFF | Tesseract OCR, then text rules |
| `unsupported` | ZIP/Office containers, OLE, GIF/BMP, plain text, XML that is not UBL or CII | none, with a reason |
| `unreadable` | empty, corrupt, encrypted with a password, malformed XML, XML with DOCTYPE/ENTITY | none, with a reason |

Profiles are read from BT-24 and the PDF's XMP `ConformanceLevel`: XRechnung (UBL and CII), EN 16931,
Factur-X/ZUGFeRD MINIMUM, BASIC WL, BASIC, EN 16931 (COMFORT), EXTENDED and Peppol BIS 3.0. MINIMUM and
BASIC WL files get the warning `profile_not_an_invoice`, because those profiles carry no line items and,
under German guidance (BMF letter, 2024), do not count as an e-invoice on their own. ZUGFeRD 1.0
attachments (`ZUGFeRD-invoice.xml` in the 2013 namespace) are recognised but not parsed; the visible PDF
content is used instead and a message says so.

## 3. Standards checks and what they do not prove

* **XSD validation.** XML is validated against the official schemas bundled with the `factur-x` package:
  OASIS UBL 2.1 Invoice / CreditNote, and the Factur-X 1.0 profile XSDs (subsets of UN/CEFACT CII D16B).
  XRechnung CII is checked against the Factur-X EN 16931 XSD, which covers the EN 16931 core. The tree that
  was already parsed securely is passed to the validator, so untrusted bytes are never parsed twice. The
  result is stored per document (`schema_validation`: `valid: …`, `invalid: …` or `not_available`). A
  failed XSD check lowers the confidence of XML-sourced fields (×0.90) but does not stop extraction.
* **No Schematron.** The EN 16931 and XRechnung business rules (BR-…, BR-DE-…) are **not** executed, and
  the KoSIT validator is not used. The financial checks in section 7 overlap with some business rules
  (totals, VAT breakdown), but Stage 5 makes **no claim of XRechnung or EN 16931 conformance**. A file
  marked `valid` is valid against the XSD only.
* **Factur-X PDF/A-3.** The PDF/A-3 conformance of input PDFs is not checked.

## 4. Security of untrusted input

| Risk | Measure |
|---|---|
| XXE, entity expansion ("billion laughs"), external DTDs | DOCTYPE and ENTITY declarations are rejected before parsing; the lxml parser runs with `resolve_entities=False`, `no_network=True`, `load_dtd=False`, `huge_tree=False`; comments and processing instructions are removed |
| Oversized input | 20 MiB per file, 10 MiB per XML (stand-alone or embedded), 200,000 XML elements, 20 attachments, 50 pages for text, 5 pages for OCR, 2,000 line items |
| Symbolic links, special files | refused before reading |
| Encrypted PDFs | only an empty user password is tried (common for "copy-protected" PDFs); otherwise rejected |
| Active PDF content | JavaScript, launch, open and submit-form actions and rich media are detected and reported; nothing is executed or rendered except page images for OCR |
| Archives | ZIP files are never unpacked |
| OCR | Tesseract runs as a separate process with a timeout, on rendered images only |
| Evaluation labels | paths inside the label folder or other protected folders are refused |

Limitation: active-content markers are searched in the PDF object structure; markers hidden inside
compressed object streams may not be seen. They are never executed in either case.

## 5. Embedded XML selection (Factur-X / ZUGFeRD)

All attachments are listed (name, size, MIME type, `AFRelationship`). Each candidate is parsed with the same
hardened parser. A candidate counts as invoice XML if its root is a CII or UBL invoice. When there are
several, the selection rule is:

1. a conventional name: `factur-x.xml`, `zugferd-invoice.xml`, `xrechnung.xml` (case-insensitive);
2. then `AFRelationship` `/Alternative`, `/Data` or `/Source`;
3. then the first in document order.

Every attachment is recorded in `doc_attachments` with the selected one marked. Several invoice XMLs give a
warning. A PDF with attachments but no invoice XML is processed from its text, with a message.

For Factur-X documents, the selected XML is primary. The visible text is extracted too and compared field
by field (`reconciliation.py`). On a disagreement the XML value stays, the field status becomes
`conflicting`, the text value is kept as an alternative and a discrepancy is recorded (warning for amounts,
dates, numbers and identifiers; info for names and addresses, which are often formatted differently).
Fields missing from the XML but found in the text are filled from the text, with a note.

## 6. Text and OCR extraction

**Text layer.** pdfplumber returns words with positions, grouped into lines (page, bounding box). The rules
are label-driven, in German and English (`Rechnungsnummer` / `Invoice number`, `Rechnungsdatum` /
`Invoice date`, `Fällig` / `Due`, `Bestellnummer` / `PO`, `Nettobetrag` / `Net`, `USt` / `VAT`,
`Bruttobetrag` / `Total`, `USt-IdNr.` / `VAT ID`, `IBAN`, …). Amounts accept German (`1.234,56`) and
English (`1,234.56`) notation. Dates accept ISO, German (`02.03.2026`) and English month names; slash dates
are read day-first and flagged as ambiguous (confidence ×0.6). Parties are found from legal forms
(GmbH, AG, KG, UG, e.K., Ltd, SAS, Sp. z o.o., …) and position (supplier first, buyer after
`Rechnungsempfänger` / `Bill to`). Line rows are accepted only with a position number, or when
quantity × unit price agrees with the line amount. Tax rows are read from the VAT summary.

**OCR.** Pages are rendered with pypdfium2 at 300 dpi (no Poppler needed) and passed to Tesseract
(`deu+eng`, TSV output). Word confidences are averaged per line and per document, and each OCR field's
confidence is scaled by its line confidence. Words below 60 are counted as low-confidence. The same text
rules then run on the OCR lines.

**When Tesseract is missing**, scanned documents get the status `ocr_unavailable` with installation
instructions; nothing is guessed. `--check-ocr` reports the executable, version, installed languages and
renderer.

### Installing Tesseract

* **Windows:** install the UB Mannheim build (https://github.com/UB-Mannheim/tesseract/wiki) and tick the
  German language data during installation, or run `winget install --id UB-Mannheim.TesseractOCR` and add
  `deu.traineddata` to the `tessdata` folder. The default folders `C:\Program Files\Tesseract-OCR` and
  `C:\Program Files (x86)\Tesseract-OCR` are found automatically; otherwise set `TESSERACT_CMD` or pass
  `--tesseract-cmd`.
* **Debian/Ubuntu:** `sudo apt install tesseract-ocr tesseract-ocr-deu`
* **macOS:** `brew install tesseract tesseract-lang`

## 7. Validation (Decimal, documented tolerances)

Validation flags; it never corrects. Each finding stores the code, severity, field, stated value, computed
value and the tolerance used.

| Check | Rule | Tolerance | Severity |
|---|---|---|---|
| Required fields | invoice number, invoice date, supplier name, currency, net, VAT and gross amounts | – | error |
| Recommended fields | supplier VAT ID, buyer name (warning); supplier address, due date, IBAN, PO reference (info) | – | warning / info |
| Totals | net + VAT = gross | 0.01 | error |
| Payable | payable amount = gross (else prepayment or rounding) | 0.01 | warning |
| Lines | quantity × unit price = line net, per line | 0.01 | error |
| Line sum | Σ line net = document net (line-total amount where present) | 0.01 | error for XML, warning for text |
| VAT breakdown | Σ breakdown taxable = net, Σ breakdown VAT = VAT, taxable × rate = VAT per row, lines per rate agree | 0.01 per rate | warning / error |
| VAT amount | net × rate = VAT for single-rate documents | 0.01 | warning |
| VAT rate | rate is in the supplier country's list (below) | exact | warning |
| Zero rate | 0 % domestic (DE→DE) warning; 0 % cross-border reported as info (reverse charge or intra-EU supply is plausible) | – | warning / info |
| Negative totals | gross < 0 on a document that is not a credit note (type codes 381, 396 excepted) | – | warning |
| Dates | invoice date not more than 1 day in the future and not older than 3 years; due date not before the invoice date; payment term at most 180 days | days | warning / error |
| Currency | ISO 4217 format and an active code | – | error / warning |
| VAT ID | country format for EU/GB/CH/NO; German check digit (ISO 7064 MOD 11,10) | – | error |
| IBAN | country length table and ISO 13616 mod-97 checksum | – | error |

**VAT rates are never assumed to be German.** The allowed rates depend on the supplier country, taken from
the extracted address or VAT ID:

| Country | Rates (%) |
|---|---|
| DE | 19, 7, 0 (16 and 5 only for supplies from 2020-07-01 to 2020-12-31) |
| AT | 20, 13, 10, 0 |
| FR | 20, 10, 5.5, 2.1, 0 |
| NL | 21, 9, 0 |
| PL | 23, 8, 5, 0 |
| other EU, GB, CH, NO | lists in `validation.py` (`VAT_RATES`), compiled for this project and not legally verified |

Countries without a list get an info finding instead of a guess. Rates change; the table must be maintained.

Supplier and buyer names cannot be checked against master data in Stage 5 and stay `not_checked`.
Matching against purchase orders and vendor master data belongs to Stage 6.

## 8. Field status, provenance and confidence

| Status | Meaning |
|---|---|
| `extracted` | read directly from XML or a labelled text value |
| `inferred` | found by a heuristic (position, legal form) or derived from other values |
| `uncertain` | ambiguous text (e.g. slash date), low OCR confidence, or an LLM suggestion |
| `conflicting` | two methods disagree; the primary value is kept, the other is an alternative |
| `invalid` | present but failed validation (e.g. IBAN checksum) |
| `missing` | not found |

Confidence is rule-based and **not statistically calibrated**. It ranks values by how they were obtained:

| Factor | Value |
|---|---|
| Method prior | XML / embedded XML 0.95; PDF text labelled 0.85, heuristic 0.65, table row 0.80; OCR 0.80 / 0.55 / 0.70 × line OCR confidence; LLM 0.40; derived = source × 0.9 |
| Validation | valid +0.03; warning ×0.85; invalid ×0.50; XSD failed ×0.90 |
| Status | conflicting ×0.60; caps: inferred 0.70, uncertain 0.50, missing 0 |
| Method cap | XML 0.99, PDF text 0.92, OCR 0.85, derived 0.90, LLM 0.50 |

Document confidence is the mean confidence of the seven required fields (missing counts as 0), minus 0.05
per validation error (at most 0.30) and 0.05 per warning-level discrepancy (at most 0.20). Labels:
high ≥ 0.85, medium ≥ 0.60, low above 0.

Processing status: `partial` when a required field is missing; `completed_with_warnings` when there are
validation errors or warnings or warning-level discrepancies; `completed` otherwise; `rejected`,
`unsupported`, `ocr_unavailable`, `failed` and `validated_only` (from `--validate-only`) explain why no full
extraction happened. The status describes processing, never whether the invoice should be paid.

## 9. Optional LLM assistance (Groq) and data protection

* **Off by default.** Enabled only with `--mock`, `--groq` or `--llm`. `--llm-limit` caps the number of
  documents sent, `--llm-min-interval` paces calls, and a circuit breaker stops after 3 consecutive errors.
* **When it runs.** Only for documents read from text (digital PDF or OCR), and only when eligible fields
  (names, addresses, invoice number, dates, PO reference, currency, amounts) are missing or uncertain.
  XML-sourced documents never go to the LLM. IBAN and VAT ID are never eligible.
* **What is sent.** The document's own text lines, truncated to 6,000 characters, after redaction: IBANs,
  VAT IDs, e-mail addresses and phone numbers are replaced by placeholders. File names, paths, hashes and
  other documents are never sent.
* **How answers are used.** The response must match a strict JSON schema. Each suggestion must quote its
  evidence verbatim from the text that was sent, and the value must appear in that quote; otherwise it is
  rejected. Accepted values fill missing fields only, with method `llm`, status `uncertain` and confidence
  at most 0.5. A suggestion that disagrees with a deterministic value is kept as an alternative with an info
  discrepancy; the deterministic value stays. The LLM never changes validation results.
* **Recorded per document:** mode, provider, model, fields requested, suggestions accepted and rejected (with
  reasons), characters sent, number of redactions and token counts.

Groq's terms apply to data sent in `--groq` mode. For real invoices, check with the data protection officer
before enabling it; the mock mode sends nothing.

## 10. Synthetic samples

`scripts/generate_invoice_samples.py` builds the samples in `data/invoices/stage5_samples/` from the Stage 1
operational tables in `data/raw/` (never from the label folder), reusing the Stage 1 UBL renderer. Factur-X
PDFs are created with the `factur-x` package; scans are rendered at 200 dpi with slight rotation, noise and
JPEG compression. Every visible sample says it is synthetic, and the PDFs carry a synthetic marker in their
metadata. Edge cases are constructed on purpose (corrupt, empty, encrypted, XXE attempt, mismatched
extension, multiple XML attachments, deliberate arithmetic and IBAN errors). Expected field values for the
tests are in `tests/fixtures/document_intelligence/sample_expectations.json`; the pipeline never reads them.

## 11. Known limitations

* Line descriptions are read from a single text line; wrapped descriptions in PDFs are cut.
* Party names and addresses from text are heuristic; they rely on legal forms and layout position.
* OCR errors are reported, not repaired; on the sample scan, "Sp. z o.o." is read as "Sp. z 0.0.".
* ZUGFeRD 1.0 XML is recognised but not parsed.
* Document-level allowances and charges are not extracted and not evaluated in the totals checks.
* Unit prices are kept to the precision printed (up to 6 decimals in XML, usually 2–3 in text).
* No Schematron or KoSIT validation; no PDF/A-3 conformance check (section 3).
* Active-content markers inside compressed object streams may be missed (section 4).
* Confidence is rule-based, not calibrated on labelled real documents.
* The text rules are tuned on the synthetic layouts; real supplier layouts will need more rules or the
  LLM fallback.
* OCR was tested with Tesseract 5.3.4 (`deu`, `eng`) installed in the Linux build container; the Windows
  installation steps above were not executed in this environment.
