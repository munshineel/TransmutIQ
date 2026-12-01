# TransmutIQ — Project Overview

**An AI-assisted accounts-payable transformation platform, built end to end on synthetic data.**
Author: Neel Munshi · Repository: https://github.com/munshineel/TransmutIQ · Version 1.0.0 (December 2026)

> NordWerk GmbH is a **fictional** German manufacturer. All data is **synthetic** (seed 42), agent decisions are
> **simulated**, and the financial figures are **estimates** under documented assumptions. TransmutIQ is a
> portfolio project. It has not been deployed for any real company.

## What TransmutIQ does

TransmutIQ follows the four steps a finance-transformation consultant would take with an accounts-payable (AP)
department, and implements each one as working software:

1. **Discover.** Rebuild how invoices really flow from system events plus e-mails and tickets, using an LLM (or a
   deterministic mock) for event extraction and pm4py for process mining.
2. **Prioritise.** Score eight automation opportunities on measured volumes and effort, and compute ROI and
   payback with capacity and cash kept apart.
3. **Automate.** Read German e-invoices (XRechnung, ZUGFeRD/Factur-X, PDF, scans), check them with an explainable
   exception agent with human review and a tamper-evident audit trail, and answer status questions in a
   German/English chatbot.
4. **Measure.** Simulate the same workload before and after, with every metric labelled as measured, derived
   or estimated.

Everything is presented in an eight-page Streamlit application and can be exported for Power BI.

## The business problem

Mid-sized German companies process invoices largely by hand. Registration, supplier lookup, PO and goods-receipt
matching, VAT checks, clarification e-mails and "where is my invoice?" calls take most of the time. Errors such
as duplicate payments or changed bank details are expensive. From 2027/2028, German law requires structured
e-invoices between businesses, which forces process change anyway. TransmutIQ shows how to find out where AP
time goes, which automation is worth paying for, and how to automate the checks without removing human control.

## Architecture in one paragraph

Synthetic operational data (16 tables) flows into a **DuckDB medallion warehouse**: Bronze (raw + lineage),
Silver (typed, validated) and Gold (60 SQL-built analytics tables). Python modules for discovery,
prioritisation, document intelligence, the exception agent, the chatbot and the simulation read Gold and write
their own schemas. An **LLM provider abstraction** switches between Groq and a deterministic mock. The
**Streamlit** app reads everything through read-only connections. Exports produce CSV/Parquet plus a Power BI
model specification. Databricks scripts are prepared but untested. Diagrams:
[docs/architecture/SYSTEM_ARCHITECTURE.md](../docs/architecture/SYSTEM_ARCHITECTURE.md).

## Main technologies

Python 3.11/3.13 · DuckDB and SQL · pandas · PyArrow/Parquet · Pydantic · Groq API (optional) · pm4py · Graphviz ·
lxml · pdfplumber / pypdf / pypdfium2 · factur-x · Tesseract OCR (optional) · Streamlit · Plotly · matplotlib ·
pytest · ruff · GitHub Actions · Mermaid.

## Implemented functionality (verified in Stage 9)

| Area | What works |
|---|---|
| Synthetic data | 120 suppliers, 720 invoices, 7,584 process events, e-mails, tickets and synthetic sample invoice documents (XML, PDF, scans). 283 planted errors and effects kept as separate evaluation labels |
| Data platform | Bronze/Silver/Gold rebuild in seconds; manifest reconciliation; data-quality checks; CSV/Parquet/Power BI exports |
| Process discovery | 7,711 mining events (127 extracted from text), 27 activities, 84 variants, DFG, Inductive Miner, Petri net, waiting times, bottlenecks, rework, deviations |
| Prioritisation | 8 opportunities, weighted scoring, ROI / payback / scenarios / sensitivity |
| Document intelligence | Format detection, XML and PDF extraction with provenance and confidence, Decimal validation, XSD checks, optional OCR |
| Exception agent | 66 rules (supplier, IBAN, VAT, duplicates, PO/GR/three-way matching), explainable risk score, four simulated decisions, human review with override history, hash-chained audit log, German e-mail drafts. Evaluation against labels: precision 0.99, recall 1.00 (synthetic) |
| Chatbot | 12 intents, German and English, 27 parameterised read-only SQL templates, optional validated LLM rewording |
| Simulation | Before/after metrics, reproducible and saved as append-only runs |
| Application | 8 Streamlit pages with real interactions, offline by default |
| Quality | 1,000+ automated tests on Python 3.11 and 3.13 (see [QA results](../docs/QA_FINAL_RESULTS.md)); CI on Ubuntu and Windows |

## Business value (synthetic results)

On the 720-invoice workload, the simulation estimates:

- the automation rate rises from 0.3 % to 29.2 %;
- handling time falls from 27.7 to 9.2 minutes per invoice;
- duplicates and bank-detail anomalies are caught before payment (6 duplicates were paid in the baseline).

At 40 invoices per month the estimated net annual benefit is **negative (−EUR 17,116)**. Payback within three
years would need about 707 invoices per month. The project reports this openly: at this size the case rests on
control quality, not labour savings. Full details: [docs/BUSINESS_IMPACT_REPORT.md](../docs/BUSINESS_IMPACT_REPORT.md).

## Limitations

- Synthetic data with clean, planted errors. Real invoices would lower detection precision and raise review effort.
- Not certified e-invoicing software: XSD validation only, no KoSIT Schematron rules, and no invoice issuing.
- Local single-user application without authentication.
- Groq is used only on bounded samples (free-tier rate limits). The full-dataset runs use the mock.
- Power BI and Databricks are prepared, not verified in those tools.

## Where to look next

[README](../README.md) · [Screenshot gallery](../docs/SCREENSHOT_GALLERY.md) ·
[Technical case study](TECHNICAL_CASE_STUDY.md) · [Demo script](DEMO_SCRIPT.md) ·
[Interview preparation](TECHNICAL_INTERVIEW_PREPARATION.md)
