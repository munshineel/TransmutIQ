# Stage 5 synthetic invoice samples

**All documents in this folder are synthetic.** They describe the fictional company
NordWerk GmbH and fictional suppliers. Names, addresses, VAT IDs and IBANs are generated
(checksum-valid but fictional); no real company document or bank detail is used. Every
document carries a visible "synthetic / fictional" notice.

Regenerate with `python scripts/generate_invoice_samples.py` (needs the dev extra for reportlab).
The documents are built from the Stage 1 operational tables in `data/raw/` (never from labels),
so a document may contain the same discrepancies as its operational record.

| File | Kind | Source invoice | Note |
|---|---|---|---|
| `xrechnung_ubl_de.xml` | xrechnung_ubl | INV-000001 | XRechnung 3.0 UBL rendered with the Stage 1 renderer |
| `xrechnung_ubl_foreign_supplier.xml` | xrechnung_ubl | INV-000006 | foreign supplier (non-German VAT rules); operational record is not an XRechnung invoice, rendered as one |
| `xrechnung_cii_de.xml` | xrechnung_cii | INV-000016 | XRechnung 3.0 CII syntax |
| `zugferd_en16931_de.pdf` | zugferd_facturx_pdf | INV-000022 | Factur-X EN 16931 with embedded factur-x.xml; visible text agrees with the XML |
| `zugferd_basic_en.pdf` | zugferd_facturx_pdf | INV-000110 | Factur-X BASIC, English layout |
| `zugferd_text_xml_discrepancy.pdf` | zugferd_facturx_pdf | INV-000008 | visible PDF total is 90.00 higher than the embedded XML GrandTotalAmount |
| `digital_de_classic.pdf` | digital_pdf | INV-000004 | German table layout |
| `digital_en_modern.pdf` | digital_pdf | INV-000007 | English layout (labels, slash dates, Bill to) |
| `digital_de_multivat.pdf` | digital_pdf | – | constructed fictional canteen invoice with 7 % and 19 % VAT (not in the operational data) |
| `scanned_de.pdf` | scanned_pdf | INV-000002 | image-only PDF, 200 dpi, rotated 0.35°, speckle noise |
| `scanned_en.pdf` | scanned_pdf | INV-000342 | image-only PDF, English layout |
| `edge_cases/empty_invoice.pdf` | edge_case | – | zero bytes |
| `edge_cases/corrupt_invoice.pdf` | edge_case | – | truncated PDF |
| `edge_cases/invalid_xml_invoice.xml` | edge_case | – | truncated, not well-formed |
| `edge_cases/xxe_attempt.xml` | edge_case | – | external entity (XXE) attempt |
| `edge_cases/not_an_invoice.xml` | edge_case | – | well-formed, not an invoice |
| `edge_cases/xrechnung_saved_as.pdf` | edge_case | INV-000006 | UBL XML with a .pdf extension: content wins over the extension |
| `edge_cases/invoice_archive.zip` | edge_case | – | ZIP container |
| `edge_cases/invoice_notes.txt` | edge_case | – | plain text |
| `edge_cases/encrypted_with_password.pdf` | edge_case | – | user password required |
| `edge_cases/encrypted_empty_user_password.pdf` | edge_case | INV-000004 | owner password only (permissions) |
| `edge_cases/zugferd_multiple_xml.pdf` | edge_case | INV-000022 | two embedded invoice XML files and a CSV; the conventional name is selected and a warning raised |
| `edge_cases/pdf_without_invoice_xml.pdf` | edge_case | INV-000004 | PDF with an embedded CSV but no invoice XML: falls back to the text layer with a warning |
| `edge_cases/xrechnung_with_errors.xml` | edge_case | INV-000001 | deliberate errors: IBAN checksum broken, gross +10.00, first line net +1.00 |
