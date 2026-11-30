# TransmutIQ — Project Brief

> Permanent reference for every development stage. Read this file and
> [`BUILD_STATUS.md`](BUILD_STATUS.md) before starting any stage.
> Part A is a structured summary; **Part B preserves the complete original
> project specification verbatim** (master overview provided by the project
> owner on 2026-11-30). If the two ever disagree, Part B wins.

---

## Part A — Structured summary

### 1. Vision

TransmutIQ is an AI-powered finance transformation platform for accounts payable
(AP) departments. It follows a closed loop:

1. **Discover** how the AP department actually operates (from data, not assumptions).
2. **Find** inefficiencies, bottlenecks, delays and manual work.
3. **Prioritize** which activities are worth automating.
4. **Quantify** expected ROI and payback with transparent formulas.
5. **Automate** invoice processing with AI-assisted, controlled automations.
6. **Measure** the real business impact with a before/after comparison.

The initial use case is **NordWerk GmbH**, a *fictional* German manufacturing
company, and its AP department. All data is synthetic.

### 2. Business problem

Mid-sized German manufacturers process thousands of supplier invoices per year
in mixed formats (XRechnung XML, ZUGFeRD/Factur-X, ordinary PDF, paper scans).
Typical pain points: manual data entry, missing or mismatched purchase orders,
VAT errors, duplicate payments, long approval waits, supplier status enquiries
by e-mail and phone, and no reliable data on where time is actually lost.
The mandatory B2B e-invoicing rollout in Germany (from 2025 with transition
periods) makes this a timely transformation topic. Finance leaders need
evidence of *where* to automate and *what it will return* before investing.

### 3. Target users

| User | Need |
|---|---|
| Head of Finance / CFO | Evidence-based automation business case, ROI and payback |
| AP team lead | Process transparency, bottlenecks, exception workload |
| AP clerks | Less manual entry, explained exceptions, drafted supplier replies |
| Approvers / cost-center managers | Faster, risk-ranked approvals |
| Suppliers (via chatbot) | Self-service invoice status in German or English |
| Transformation consultants / analysts | Process mining, opportunity scoring, Power BI exports |

### 4. Architecture — four layers

| Layer | Purpose | Key technology | Stage |
|---|---|---|---|
| 1. Data platform | Medallion architecture: Bronze (raw) → Silver (cleaned, validated) → Gold (business-ready). **Gold transformations in SQL.** Databricks Free Edition prepared but optional. | Python, DuckDB, SQL, Pandas, Parquet | 2 |
| 2. Discover | LLM-assisted structured event extraction from e-mails, tickets, invoices, POs, GRs, approvals and events; process mining of actual maps, variants, frequencies, waiting times, bottlenecks, rework, deviations, approval delays. Process maps are generated only from the discovered event log. | Groq, Pydantic, pm4py | 3 |
| 3. Prioritize | Automation opportunity scoring (volume, manual time, error rate, rework, bottleneck severity, standardization, feasibility, complexity, cost) → hours saved, savings, implementation and recurring costs, net benefit, ROI %, payback; ranked backlog; Power BI-ready exports and dashboard specs. | Python, SQL | 4 |
| 4. Automate | Three automation capabilities (below). | lxml, Factur-X libs, pdfplumber, Tesseract, Groq | 5–7 |

### 5. Automation capabilities

**A. Document intelligence (Stage 5)** — identify format (XRechnung XML,
ZUGFeRD/Factur-X, ordinary PDF, scanned PDF) and extract invoice number, invoice
date, due date, supplier name, VAT ID, IBAN, net amount, VAT rate and amount,
gross amount, currency, PO reference and line items. Deterministic parsing first;
LLM assistance only for unstructured information.

**B. Intelligent exception agent (Stage 6)** — supplier identification and master
data check, VAT validation, IBAN consistency, duplicate detection, PO matching,
goods-receipt matching, three-way match, amount discrepancies, anomalies,
explainable risk score, simulated decision recommendation, professional German
supplier e-mail drafts, escalation of uncertain cases. **Deterministic rules for
critical financial controls; the LLM can never override a failed check.** All
approvals/rejections are simulated; no real payments or e-mails are ever sent.
Complete audit trail.

**C. Invoice-status chatbot (Stage 7)** — German and English ("Wo ist meine
Rechnung?", "Why is my invoice blocked?", "Welche Rechnungen sind überfällig?",
"How many invoices are awaiting approval?"). Answers come from the project
database via **controlled, parameterized, read-only queries**. Unrestricted
LLM-generated SQL is never executed.

### 6. Business impact measurement (Stage 8)

The same synthetic invoice workload runs through (A) baseline manual AP processing
and (B) TransmutIQ-assisted processing. Compared: automation rate, processing
time, manual hours, hours saved, errors caught, duplicates detected, VAT
discrepancies detected, matching discrepancies, human intervention rate,
estimated savings, ROI and payback. Figures must come from actual execution
results, separate ground truth and documented assumptions — never invented.

### 7. Synthetic data strategy

* Fictional company **NordWerk GmbH**; all suppliers, employees and records are
  invented and disclosed as synthetic in the README.
* Entities: suppliers, supplier master records, invoices, purchase orders, goods
  receipts, employees and approval roles, e-mails, support tickets, process events.
* Deliberately planted errors and inefficiencies (duplicates, wrong VAT, missing
  POs, amount mismatches, delayed approvals, and more in Stage 1).
* **Ground truth is stored separately** from operational records so detection
  performance (precision/recall) can be evaluated honestly.
* Reproducible random seeds; generated files are versioned in the repository.
* Stage 0 delivers a small initial generator; Stage 1 delivers full scale.

### 8. Technology stack

* **Primary:** Python, SQL, Groq API, Pydantic, pm4py, DuckDB, Pandas,
  Streamlit, Plotly, pytest.
* **Document processing:** lxml, Factur-X/ZUGFeRD libraries, pdfplumber, Tesseract OCR.
* **Analytics:** scikit-learn; Power BI-ready CSV and Parquet exports.
* **Future integrations:** Databricks, Azure, Docker, CI/CD.
* Dependencies are added only when their stage begins.

### 9. Ten-stage roadmap

| Stage | Scope |
|---|---|
| 0 | Project initialization, architecture, documentation, Python environment, Groq abstraction, initial synthetic generator, GitHub setup |
| 1 | Complete synthetic German company data generation and ground truth |
| 2 | Bronze/Silver/Gold data platform with DuckDB and SQL |
| 3 | LLM-powered process discovery using Groq and pm4py |
| 4 | Automation opportunity scoring, ROI calculations and Power BI-ready exports |
| 5 | Invoice document intelligence for XRechnung, ZUGFeRD, PDF and scans |
| 6 | Intelligent AP exception agent, matching, validation, audit trail and German supplier e-mail drafts |
| 7 | German/English invoice-status chatbot |
| 8 | Before/after simulation and integrated Streamlit dashboard |
| 9 | Full integration, QA, documentation, screenshots, demo preparation and portfolio delivery |

One stage at a time. Detailed prompts for each stage are stored in
[`docs/claude_prompts/`](docs/claude_prompts/).

### 10. Local and cloud development architecture

```
 Claude Code on the web (cloud container)          GitHub (source of truth)            Owner's PC (Windows)
 ─────────────────────────────────────────         ───────────────────────────         ─────────────────────────────
  clone of munshineel/TransmutIQ                    github.com/munshineel/TransmutIQ    C:\DS-AI-Spiced\TransmutIQ
  Python 3.13, pip install -e ".[dev]"   ── push ─▶ main branch  ◀── pull/clone ──     Python 3.11+ venv, .env
  GROQ_API_KEY from environment settings            (no secrets, no .env)               GROQ_API_KEY in local .env
  tests, data generation, commits                                                       Streamlit, Power BI (later)
```

* Development happens in the cloud container connected to GitHub. Nothing is
  written to the owner's Windows filesystem directly; the owner pulls from GitHub.
* Secrets are never committed. Locally the key lives in `.env` (git-ignored);
  in the cloud it comes from the environment's configured variables.
* Without a key, `LLM_MODE=auto` falls back to a deterministic mock so every
  feature and test runs offline.
* Databricks and Power BI are optional consumers of the exports; the platform
  always runs locally on DuckDB.

### 11. Autonomous execution rules (summary)

Real working software only; read this brief and BUILD_STATUS.md each stage;
inspect before changing; don't rewrite working functionality; decide
independently and ask only when essential; mock mode when Groq is unavailable;
never expose keys; meaningful, executed tests; fix errors before declaring done;
maintain BUILD_STATUS.md and DECISIONS.md; meaningful commits pushed to GitHub;
never fabricate tests, metrics or deployment claims; distinguish completed,
partial and untested features; never delete work without explicit authorization;
always runnable locally without Databricks or Power BI.

---

## Part B — Original project specification (verbatim)

The following text is the master overview as provided by the project owner on
2026-11-30, preserved without changes.

```text
TRANSMUTIQ — MASTER PROJECT OVERVIEW
You are building a complete, portfolio-quality software project called TransmutIQ.
Act as an autonomous principal software engineer, AI engineer, data engineer, process mining specialist, financial transformation consultant and QA engineer.
I do not want a tutorial or a collection of code snippets. I want you to build the actual working application in the connected GitHub repository.
1. PROJECT VISION
TransmutIQ is an AI-powered finance transformation platform for accounts payable (AP) departments.
Its purpose is to:

1. Analyse how an AP department actually operates.
2. Discover inefficiencies, bottlenecks, delays and manual work.
3. Identify which activities are worth automating.
4. Calculate the expected financial ROI and payback.
5. Implement AI-powered invoice-processing automations.
6. Measure the actual business impact through a before/after comparison.

The initial use case is a fictional German manufacturing company and its accounts payable department.
The platform should be designed professionally enough to demonstrate capabilities relevant to data engineering, AI engineering, process mining, business transformation and consulting roles.
2. THE FOUR ARCHITECTURAL LAYERS
LAYER 1 — DATA PLATFORM
Build a Medallion architecture:

* Bronze: raw source data.
* Silver: cleaned, validated and standardized data.
* Gold: business-ready analytical datasets.

Technology:

* Python.
* DuckDB for local development.
* SQL for data transformations.
* Pandas.
* Parquet.

Important: Gold-layer transformations must be written in SQL.
Prepare a future Databricks Free Edition integration, but do not make Databricks necessary for local execution.
LAYER 2 — DISCOVER
The objective is to discover how the AP department actually works, rather than relying on an assumed process.
Inputs:

* Emails.
* Support tickets.
* Invoice records.
* Purchase orders.
* Goods receipts.
* Approval histories.
* Process events.

Use:

* Groq API for LLM-assisted structured event extraction.
* Pydantic for structured validation.
* pm4py for process mining.

Discover:

* Actual process maps.
* Common process variants.
* Activity frequencies.
* Waiting times.
* Bottlenecks.
* Rework loops.
* Process deviations.
* Approval delays.

Generate visual process maps based on the discovered event log.
Never manually fabricate a process map and claim it was discovered.
LAYER 3 — PRIORITIZE
Build an automation opportunity scoring engine.
Evaluate activities using:

* Transaction volume.
* Manual processing time.
* Error rate.
* Rework frequency.
* Bottleneck severity.
* Standardization.
* Automation feasibility.
* Implementation complexity.
* Estimated implementation cost.

Calculate:

* Monthly and annual hours saved.
* Estimated annual financial savings.
* Implementation costs.
* Recurring costs.
* Net annual benefit.
* ROI percentage.
* Payback period.

Create a ranked automation backlog.
Use transparent formulas and documented assumptions.
Prepare Power BI-ready exports and dashboard specifications.
LAYER 4 — AUTOMATE
Implement three automation capabilities.
A. Document intelligence
Support:

* XRechnung XML.
* ZUGFeRD / Factur-X.
* Ordinary PDF invoices.
* Scanned PDF invoices.

Identify invoice formats and extract:

* Invoice number.
* Invoice date.
* Due date.
* Supplier name.
* VAT ID.
* IBAN.
* Net amount.
* VAT rate and amount.
* Gross amount.
* Currency.
* Purchase order reference.
* Line items.

Use deterministic parsing wherever possible, with LLM assistance for unstructured information.
B. Intelligent exception agent
The agent should:

1. Identify and verify the supplier.
2. Check supplier master data.
3. Validate VAT information.
4. Check IBAN consistency.
5. Detect duplicate invoices.
6. Perform purchase order matching.
7. Perform goods receipt matching.
8. Execute three-way matching.
9. Detect amount discrepancies.
10. Identify anomalies.
11. Generate an explainable risk score.
12. Recommend a simulated decision.
13. Draft professional German supplier emails.
14. Escalate uncertain cases to human reviewers.

Use deterministic rules for critical financial controls.
The LLM must never override failed financial validation checks.
All approvals and rejections must be simulated. Never initiate actual payments or send supplier emails automatically.
Maintain a complete audit trail.
C. Invoice-status chatbot
Build a German and English chatbot.
Example German questions:

* Wo ist meine Rechnung?
* Wann wird meine Rechnung bezahlt?
* Warum wurde meine Rechnung blockiert?
* Welche Rechnungen sind überfällig?

Example English questions:

* Where is my invoice?
* Why is my invoice blocked?
* Which invoices are overdue?
* How many invoices are awaiting approval?

The chatbot must retrieve real information from the project's database.
Use controlled, parameterized, read-only database queries. Never execute unrestricted LLM-generated SQL.
3. CLOSING THE LOOP — BUSINESS IMPACT
Run the same synthetic invoice workload through two scenarios:
A. Baseline manual AP processing.
B. TransmutIQ-assisted AP processing.
Compare:

* Automation rate.
* Processing time.
* Manual hours.
* Hours saved.
* Errors caught.
* Duplicate invoices detected.
* VAT discrepancies detected.
* Matching discrepancies.
* Human intervention rate.
* Estimated financial savings.
* ROI.
* Payback period.

Use actual execution results, separate ground truth and documented assumptions.
Never invent business impact figures.
4. SYNTHETIC DATA
Create a fictional German manufacturing company:
NordWerk GmbH.
Generate realistic synthetic:

* Suppliers.
* Supplier master records.
* Invoices.
* Purchase orders.
* Goods receipts.
* Employees and approval roles.
* Emails.
* Support tickets.
* Process events.

Plant deliberately known errors and inefficiencies.
Maintain separate ground-truth records so detection performance can be evaluated.
The README must openly disclose that the company and data are synthetic.
Do not present synthetic results as results from a real business.
5. TECHNOLOGY STACK
Primary:

* Python.
* SQL.
* Groq API.
* Pydantic.
* pm4py.
* DuckDB.
* Pandas.
* Streamlit.
* Plotly.
* pytest.

Document processing:

* lxml.
* Factur-X / ZUGFeRD-compatible libraries.
* pdfplumber.
* Tesseract OCR.

Analytics:

* scikit-learn.
* Power BI-ready CSV and Parquet exports.

Future integrations:

* Databricks.
* Azure.
* Docker.
* CI/CD.

Do not install every dependency on Day 1. Add dependencies when their corresponding stages begin.
6. MY DEVELOPMENT ENVIRONMENT

* Operating system: Windows.
* Existing projects directory: C:\DS-AI-Spiced.
* Local project folder already created: C:\DS-AI-Spiced\TransmutIQ.
* GitHub repository: https://github.com/munshineel/TransmutIQ
* Claude Code: browser-based version connected to the GitHub repository.
* LLM API key: GROQ_API_KEY is available.
* Databricks Free Edition: not yet configured.
* Power BI: not installed.

IMPORTANT CLOUD/LOCAL WORKFLOW:
You are working through Claude Code on the web.
Your actual development environment is the connected cloud repository, not my Windows filesystem.
Build and commit directly to the connected GitHub repository.
After the first successful push, I will clone or pull the repository into:
C:\DS-AI-Spiced\TransmutIQ
Do not claim to have modified my local Windows files.
7. DEVELOPMENT ROADMAP
Build the project in exactly these ten stages:
STAGE 0 — Project initialization, architecture, documentation, Python environment, Groq abstraction, initial synthetic generator and GitHub setup.
STAGE 1 — Complete synthetic German company data generation and ground truth.
STAGE 2 — Bronze/Silver/Gold data platform with DuckDB and SQL.
STAGE 3 — LLM-powered process discovery using Groq and pm4py.
STAGE 4 — Automation opportunity scoring, ROI calculations and Power BI-ready exports.
STAGE 5 — Invoice document intelligence for XRechnung, ZUGFeRD, PDF and scans.
STAGE 6 — Intelligent AP exception agent, matching, validation, audit trail and German supplier email drafts.
STAGE 7 — German/English invoice-status chatbot.
STAGE 8 — Before/after simulation and integrated Streamlit dashboard.
STAGE 9 — Full integration, quality assurance, documentation, screenshots, demo preparation and portfolio delivery.
8. AUTONOMOUS EXECUTION RULES
You must follow these rules throughout the project:

1. Build real working software, not pseudocode or mock implementations presented as finished functionality.
2. Read PROJECT_BRIEF.md and BUILD_STATUS.md before starting each stage.
3. Inspect the existing repository before creating or modifying files.
4. Never unnecessarily rewrite working functionality.
5. Make sensible technical decisions independently.
6. Do not ask me questions unless genuinely essential.
7. Use deterministic mock mode when Groq is unavailable.
8. Never expose API keys.
9. Use meaningful tests and run them.
10. Fix errors before declaring a task complete.
11. Maintain BUILD_STATUS.md continuously.
12. Maintain DECISIONS.md for important technical decisions.
13. Commit completed stages with meaningful Git commit messages.
14. Push changes to the connected GitHub repository.
15. Never fabricate test results, business metrics or deployment claims.
16. Clearly distinguish completed, partially completed and untested features.
17. Never delete existing project work without a compelling reason and explicit authorization.
18. Keep the application runnable locally without Databricks or Power BI.

9. PROGRESS MANAGEMENT
Create a permanent progress tracker.
At the end of every stage, record:

* Stage number and title.
* Completed tasks.
* Files created or modified.
* Tests executed and actual results.
* Known issues.
* Pending work.
* Git commit hash.
* Exact next stage.
* Exact instructions for resuming.

Save all detailed stage prompts under:
docs/claude_prompts/
If the session stops unexpectedly, I must be able to return and resume by reading the repository documentation without explaining the entire project again.
10. IMMEDIATE ASSIGNMENT
Today, November 30, 2026, we are completing STAGE 0 only.
Do not begin Stage 1.
I will provide the detailed Stage 0 execution prompt in my next message.
First acknowledge that you understand the architecture, roadmap, development environment and autonomous execution rules.
Then wait for the detailed Stage 0 prompt.
```
