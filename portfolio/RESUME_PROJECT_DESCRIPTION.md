# Resume entry — TransmutIQ

Copy one of the versions below into your CV. All results are from **synthetic data** for a fictional company.
Do not present them as client or employer results.

## Version A — Data & AI / consulting roles (4 bullets)

**TransmutIQ — AI-assisted accounts-payable transformation platform** · Personal portfolio project · 2026 ·
github.com/munshineel/TransmutIQ
- Built an end-to-end AP transformation platform for a fictional German manufacturer on synthetic data (720
  invoices, 120 suppliers): DuckDB Bronze/Silver/Gold warehouse with 60 SQL Gold tables, reconciliation and
  data-quality checks.
- Discovered the as-is process from system events and LLM-extracted e-mail/ticket events (Groq with a
  deterministic mock, Pydantic validation, pm4py): 84 variants, bottlenecks, rework; scored 8 automation
  opportunities with ROI and payback.
- Implemented German e-invoice extraction (XRechnung, ZUGFeRD/Factur-X, PDF, OCR) and an explainable exception
  agent (66 rules, risk score, simulated decisions, human review, hash-chained audit trail); precision 0.99 /
  recall 1.0 on synthetic labels.
- Delivered an 8-page Streamlit app, a DE/EN chatbot on parameterised read-only SQL, a reproducible before/after
  simulation, Power BI exports, and 1,000+ pytest tests with GitHub Actions on Linux and Windows.

## Version B — Engineering roles (3 bullets)

**TransmutIQ** · Python, DuckDB, SQL, Pydantic, pm4py, Groq, Streamlit, pytest · github.com/munshineel/TransmutIQ
- Designed a modular Python package (10 sub-packages, CLIs, service layer) on a DuckDB medallion warehouse with
  SQL-only Gold transformations and byte-exact, reproducible synthetic data.
- Constrained LLM use to validated, advisory roles (schema-checked extraction, post-decision narratives, grounded
  chatbot rewording) with a deterministic offline mock; no LLM-generated SQL.
- Secured untrusted inputs (XXE-safe XML, upload checks, read-only connections, IBAN masking) and automated
  quality with 1,000+ tests, ruff, pip-audit, secret scanning and CI.

## Version C — One line

TransmutIQ: AI-assisted AP-transformation platform (DuckDB, pm4py, Groq, Streamlit) with process discovery, ROI
prioritisation, German e-invoice extraction, an explainable exception agent with human review, and a
reproducible before/after simulation, built on synthetic data.
