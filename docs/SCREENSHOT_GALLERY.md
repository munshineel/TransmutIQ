# TransmutIQ — Screenshot Gallery

Genuine screenshots of the running Streamlit application, captured on **2026-12-01** with
[`scripts/capture_screenshots.py`](../scripts/capture_screenshots.py) (Playwright driving headless Chrome on Linux,
viewport 1600 × 1000). Each one comes from a real browser interaction with the app running on the offline demo
warehouse (`python scripts/run_demo.py`, deterministic mock LLM, no Groq key).

All data is **synthetic**. NordWerk GmbH, its suppliers, contacts, IBANs and invoices are fictional. Agent decisions
are **simulated**, e-mail drafts are **never sent**, and financial figures are **estimates** based on documented
assumptions. No credentials or personal data appear in the images. IBANs are masked in the extraction view.

| # | Screen | What it shows |
|---|---|---|
| 01 | [Executive Overview](screenshots/01_executive_overview.png) | Headline KPIs, each tagged *Measured*, *Derived*, *Estimate* or *Simulated*; a management summary generated from those metrics; the processing trend; the sidebar status (warehouse, mock LLM, simulated decisions, Databricks not connected, Power BI file export only). |
| 02 | [Process Discovery](screenshots/02_process_discovery.png) | Event-log KPIs (720 cases, 7,711 mining events, 84 variants), filters that re-run pm4py on a filtered log, and the analysis tabs. |
| 03 | [Directly-Follows Graph](screenshots/03_directly_follows_graph.png) | The pm4py directly-follows graph with transition counts, an edge-threshold slider and the pm4py algorithm status. |
| 04 | [Automation Opportunities](screenshots/04_automation_opportunities.png) | Eight opportunities ranked by weighted priority score, each with its tier and the stage that implements it. |
| 05 | [ROI comparison](screenshots/05_roi_comparison.png) | Annual gross benefit, recurring cost and implementation cost per opportunity (base scenario, estimates). Released capacity is not counted as cash. |
| 06 | [Invoice Intelligence](screenshots/06_invoice_intelligence.png) | Upload (XML/PDF, max 20 MiB) or choose a synthetic sample; OCR mode switch. |
| 07 | [Invoice extraction results](screenshots/07_invoice_extraction_results.png) | Result of running the extraction on `xrechnung_cii_de.xml`: fields with method, confidence, validation status and masked evidence; validation findings; cross-method discrepancies; downloads. |
| 08 | [AI Exception Agent](screenshots/08_exception_agent.png) | Simulated decision split, risk-score distribution by decision, and the most frequent findings by severity. |
| 09 | [Human Review](screenshots/09_human_review.png) | Investigating invoice INV-000341: PO / goods-receipt / three-way match results and the simulated review form (an override needs a reason). |
| 10 | [German supplier e-mail draft](screenshots/10_german_supplier_email_draft.png) | An editable German draft about a possible duplicate invoice, with an English explanation. Status `draft_not_sent`. |
| 11 | [Invoice Chatbot](screenshots/11_invoice_chatbot.png) | A German status question about INV-000341 and an English question about the suppliers with most exceptions, both answered from read-only SQL templates; simulated-decision notices; "show underlying data". |
| 12 | [Business Impact](screenshots/12_business_impact.png) | The before/after simulation: automation rate, hours saved, handling and cycle time, detection counts, processing accuracy; configuration hash and dataset fingerprint. |
| 13 | [Before/after comparison](screenshots/13_before_after_comparison.png) | Manual hours per work component and per month, baseline vs TransmutIQ-assisted. |
| 14 | [Data Platform](screenshots/14_data_platform.png) | Warehouse connection, 9 schemas / 150 tables, the last pipeline run (quality PASS) and rows per layer. |
| 15 | [Power BI export overview](screenshots/15_powerbi_export_overview.png) | Export folders, and the result of pressing **Export Power BI datasets** (10 datasets written, 0 skipped). |

## Gallery

### 01 · Executive Overview
![Executive Overview](screenshots/01_executive_overview.png)

### 02 · Process Discovery
![Process Discovery](screenshots/02_process_discovery.png)

### 03 · Directly-Follows Graph
![Directly-Follows Graph](screenshots/03_directly_follows_graph.png)

### 04 · Automation Opportunities
![Automation Opportunities](screenshots/04_automation_opportunities.png)

### 05 · ROI comparison
![ROI comparison](screenshots/05_roi_comparison.png)

### 06 · Invoice Intelligence
![Invoice Intelligence](screenshots/06_invoice_intelligence.png)

### 07 · Invoice extraction results
![Invoice extraction results](screenshots/07_invoice_extraction_results.png)

### 08 · AI Exception Agent
![AI Exception Agent](screenshots/08_exception_agent.png)

### 09 · Human Review
![Human Review](screenshots/09_human_review.png)

### 10 · German supplier e-mail draft
![German supplier e-mail draft](screenshots/10_german_supplier_email_draft.png)

### 11 · Invoice Chatbot
![Invoice Chatbot](screenshots/11_invoice_chatbot.png)

### 12 · Business Impact
![Business Impact](screenshots/12_business_impact.png)

### 13 · Before/after comparison
![Before/after comparison](screenshots/13_before_after_comparison.png)

### 14 · Data Platform
![Data Platform](screenshots/14_data_platform.png)

### 15 · Power BI export overview
![Power BI export overview](screenshots/15_powerbi_export_overview.png)

## Recapturing

```bash
python scripts/run_demo.py
python -m streamlit run src/transmutiq/app/main.py --server.port 8599 --server.headless true
# second terminal (Playwright is optional and not a project dependency)
pip install playwright
python scripts/capture_screenshots.py http://localhost:8599 docs/screenshots "C:\Program Files\Google\Chrome\Application\chrome.exe"
```

On Windows, you can also take screenshots manually with **Win + Shift + S** (Snipping Tool) after following
[portfolio/DEMO_SCRIPT.md](../portfolio/DEMO_SCRIPT.md).
