# German E-Invoicing — Context for TransmutIQ

**Verified on:** 1 December 2026, against the sources listed at the end. The rules may change after that date.

> **Disclaimer.** TransmutIQ is a synthetic educational and portfolio project. It is **not** certified tax,
> accounting or legal compliance software, and this guide is **not** tax or legal advice. NordWerk GmbH is
> fictional. TransmutIQ's parsers handle the formats described below, but the project has **not** been
> conformance-tested against the official KoSIT validator or the full XRechnung / ZUGFeRD test suites. It therefore
> makes no claim of complete standards compliance. Ask a tax adviser for real decisions.

## 1. Legal basis in one page

| Topic | Rule (status 1 Dec 2026) | Source |
|---|---|---|
| Definition | An **e-invoice** is issued, transmitted and received in a **structured electronic format** that allows electronic processing. Every other invoice, including paper and plain PDF, is a **sonstige Rechnung** (other invoice). | § 14 (1) UStG |
| Format | The structured format must comply with the European standard **EN 16931** and its list of syntaxes, or with a format agreed between the parties from which the required data can be extracted correctly into an EN 16931-compatible format (for example EDIFACT). | § 14 (1) UStG; BMF FAQ |
| Accepted formats | **XRechnung**, and **ZUGFeRD from version 2.0.1**, except the **MINIMUM** and **BASIC-WL** profiles. In hybrid formats (PDF plus embedded XML), only the **structured XML part** counts. | BMF FAQ; BMF letter 15 Oct 2024; BMF letter 15 Oct 2025 |
| Receiving | Since **1 January 2025**, every domestic business must be able to **receive** e-invoices. An existing e-mail inbox is enough. This also applies to small businesses (*Kleinunternehmer*). | BMF FAQ; BMF letter 15 Oct 2025 |
| Retention | Invoices must be kept for **eight years**. For an e-invoice, the structured part is the record that must be retained. | § 14b UStG |
| Validation | Validating an incoming e-invoice is recommended. It is **not** a legal precondition for input-tax deduction, and it does not replace the recipient's own duty to check the content. | BMF FAQ; BMF letter 15 Oct 2025 |

## 2. Issuing: transition timeline (§ 27 (38) UStG)

| Period | Who | What may still be issued instead of an e-invoice |
|---|---|---|
| Supplies made in **2025 and 2026**, invoiced **by 31 Dec 2026** | All domestic issuers | Paper always; other electronic formats (e.g. PDF) only with the recipient's consent, which can be implicit |
| Supplies made in **2027**, invoiced **by 31 Dec 2027** | Issuers whose **total turnover in the previous year (2026) was at most EUR 800,000** | Paper, or another electronic format with consent |
| Supplies made in **2027** | Issuers with **previous-year turnover above EUR 800,000** | No relief: domestic B2B invoices must be e-invoices from **1 Jan 2027** |
| Until **31 Dec 2027** | All issuers | **EDI** procedures that do not otherwise meet the e-invoice definition, with consent |
| From **1 Jan 2028** | All domestic B2B issuers | General transition rules end; only the permanent exceptions remain |

**Status of a postponement.** Business associations asked in 2026 to move the 1 January 2027 stage to 2028.
Sources dated November 2026 report that **no postponement had been enacted** and that § 27 (38) UStG was
unchanged. The Annual Tax Act 2026 (passed by the Bundestag on 12 Nov 2026) amends other provisions, not this one.
Re-check before relying on it.

## 3. Exceptions from the duty to issue an e-invoice

From the BMF FAQ (29 Oct 2026). Details are in the BMF letters.

- Supplies to **consumers** (B2C).
- Many **tax-exempt** supplies under § 4 Nos. 8–29 UStG.
- **Small-amount invoices** up to **EUR 250 gross** (*Kleinbetragsrechnungen*).
- **Tickets** that count as invoices (*Fahrausweise*).
- Supplies by **small businesses** (§ 19 UStG). They must still be able to receive e-invoices.
- Supplies to non-entrepreneurial legal entities (for example many associations), and certain property-related
  services to consumers.
- Special cases with longer deadlines: some final invoices and certain public-law fee notices may use the
  alternative rules until **30 June 2030**.

## 4. Administrative guidance

| Document | Content relevant here |
|---|---|
| BMF letter of **15 Oct 2024** | First application letter: formats (XRechnung, ZUGFeRD ≥ 2.0.1 except MINIMUM/BASIC-WL), receiving, transition rules, archiving |
| BMF letter of **15 Oct 2025** | Second letter: format and validation questions, error classes (format errors vs. content errors), structured part takes precedence in hybrid formats, small-business rules; integrated into the UStAE |
| BMF letter of **15 Oct 2026** | Third letter: further additions (e.g. advance and partial-payment invoices issued before the issuer's mandatory date need not be e-invoices). States that the rules will be reviewed once a reporting system is introduced |
| BMF FAQ (dated **29 Oct 2026**) | Non-binding FAQ. Confirms the above and announces a planned **transaction-based reporting system** (*Meldesystem*), whose legislation will follow later |

## 5. Standards and formats

| Standard | What it is | Maintained by | Status (Dec 2026) |
|---|---|---|---|
| **EN 16931** | European semantic data model for e-invoices plus permitted syntaxes (UBL 2.1, UN/CEFACT CII). A revised **EN 16931-1:2026** was published by CEN in 2026 for B2B and ViDA reporting. | CEN | EN 16931-1:2017 in force; the 2026 revision is being adopted in national formats |
| **XRechnung** | The German CIUS (core invoice usage specification) of EN 16931, in UBL or CII syntax. Mandatory for invoices to German federal authorities (ERechV). | KoSIT (for the IT Planning Council), published on xeinkauf.de | **3.0.x** is the normative version (bundle 3.0.2); a **4.0 pre-release** aligned with EN 16931-1:2026 was published in autumn 2026 |
| **ZUGFeRD / Factur-X** | A hybrid PDF/A-3 file with an embedded CII XML, developed jointly by Germany (FeRD) and France (FNFE-MPE). Profiles: MINIMUM, BASIC-WL, BASIC, EN 16931 (Comfort), EXTENDED, XRECHNUNG. | FeRD / FNFE-MPE | Versions 2.x. MINIMUM and BASIC-WL are **not** valid e-invoices under German VAT law |
| **EU ViDA** | "VAT in the Digital Age" package, adopted 11 Mar 2025 (Council Directive (EU) 2025/516). Cross-border B2B e-invoicing and digital reporting from **1 July 2030**. Member states may require domestic e-invoicing without a derogation. | EU Council / Commission | Adopted; staged roll-out until 2035 |

## 6. What TransmutIQ implements, and what it does not

| Requirement area | TransmutIQ (Stage 5 / 6) | Gap to production compliance |
|---|---|---|
| Receive structured invoices | Parses **XRechnung UBL and CII** (hardened lxml, XXE-safe) and the **embedded XML of ZUGFeRD/Factur-X** PDFs; detects the profile | No inbound channel (e-mail, PEPPOL, portal) and no Leitweg-ID handling |
| "Structured part prevails" | For hybrid PDFs, the XML is the primary source; differences between the XML and the PDF text are reported as discrepancies (sample `zugferd_text_xml_discrepancy.pdf`) | Matches the BMF principle in the demo only; no legal assessment |
| Format validation | **XSD** validation with the official schemas bundled in `factur-x` (Factur-X profiles, UBL 2.1); XRechnung CII is checked against the Factur-X EN 16931 XSD | **No Schematron business rules** (EN 16931 and XRechnung rules from KoSIT), so it is not a conformance validator |
| Content checks | Decimal arithmetic for totals and VAT, VAT rate plausibility, dates, IBAN checksum, VAT ID format, PO / goods-receipt / three-way matching, duplicates | Rules fit the synthetic data; there is no VAT ID verification against the BZSt service |
| Other invoices (PDF, scans) | Digital PDF text extraction and optional Tesseract OCR, with lower confidence and stricter review | These are *sonstige Rechnungen*; from 2027/2028 they are only valid within the transition rules above |
| Issuing e-invoices | **Not implemented.** TransmutIQ only receives and checks invoices. Synthetic sample files are generated for testing only. | — |
| Retention (8 years) | Not implemented. Data lives in a local DuckDB demo file that the demo rebuilds | Needs GoBD-compliant archiving |
| Exceptions (≤ EUR 250, tickets, small businesses) | Not modelled | — |

## Sources

- § 14 UStG (definition and format): https://www.gesetze-im-internet.de/ustg_1980/__14.html
- § 27 (38) UStG (transition rules): https://www.gesetze-im-internet.de/ustg_1980/__27.html
- § 14b UStG (retention): https://www.gesetze-im-internet.de/ustg_1980/__14b.html
- BMF FAQ on the mandatory e-invoice (page dated 29 Oct 2026): https://www.bundesfinanzministerium.de/Content/DE/FAQ/e-rechnung.html
- BMF letter of 15 Oct 2025: https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2025-10-15-einfuehrung-obligatorische-e-rechnung.pdf
- BMF letter of 15 Oct 2026: https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2026-10-15-obligatorische-elektronische-rechnung.pdf
- E-Rechnungsverordnung (ERechV, federal B2G, XRechnung): https://www.gesetze-im-internet.de/erechv/ERechV.pdf
- KoSIT / XStandards Einkauf (XRechnung specifications, validator): https://xeinkauf.de/
- European Commission, adoption of the ViDA package (11 Mar 2025): https://taxation-customs.ec.europa.eu/news/adoption-vat-digital-age-package-2025-03-11_en
- Secondary sources used only for the status of the postponement debate (Nov 2026): IHK Stuttgart, IHK Gera, Traub Rechtsanwälte (15 Nov 2026) and similar practitioner pages. The legal text above is the primary reference.
