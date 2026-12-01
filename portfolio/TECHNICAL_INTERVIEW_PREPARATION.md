# TransmutIQ — Technical Interview Preparation

Forty-five realistic questions with answers based on the implemented project. Numbers come from the synthetic
demo data (fictional NordWerk GmbH) as verified on 2026-12-01. Say "synthetic" whenever you quote a result.

---

## A. Architecture and Python

### Q1. Give me the 60-second overview of TransmutIQ.
It is an AP-transformation platform built in ten stages on synthetic data for a fictional German manufacturer.
It **discovers** the real invoice process with LLM-assisted event extraction and pm4py, **prioritises** eight
automation opportunities with ROI, **automates** invoice reading and checking with an explainable exception agent
and human review, answers status questions in a German/English chatbot, and **measures** before and after with a
reproducible simulation. A DuckDB medallion warehouse sits underneath, and a Streamlit app on top. It runs fully
offline with a deterministic mock instead of Groq.

### Q2. How is the Python code organised?
One installable package, `src/transmutiq`, with a sub-package per capability: `data_generation`,
`data_platform`, `discovery`, `prioritization`, `document_intelligence`, `agents`, `evaluation`, `chatbot`,
`simulation` and `app` (views, services, components). There is shared `config` (Pydantic settings, the
label-protection helper) and `integrations/llm_provider.py`. Every stage has a CLI in `scripts/` and a console
entry point in `pyproject.toml`. SQL lives in `sql/<stage>/`.

### Q3. Why a service layer in the Streamlit app?
The views only render. Services (`data_service`, `agent_service`, `document_service`, …) own data access, input
validation and calls into the domain packages. That keeps SQL out of the UI, makes the read-only and
approved-schema rules enforceable in one place, and lets tests call the services without a browser.

### Q4. How do you configure the system and handle secrets?
`pydantic-settings` reads `.env` and environment variables into a typed `Settings` object. `GROQ_API_KEY` is a
`SecretStr`, so it never appears in logs or repr. `LLM_MODE=auto|groq|mock` and `effective_llm_mode` resolves
`auto`. `.env` is git-ignored, `.env.example` has no values, and `scripts/check_secrets.py` runs in CI.
Demo mode strips credentials from child processes.

### Q5. What was the hardest architectural trade-off?
Making everything work offline and deterministically while still using an LLM. The answer was a provider
interface with a rule-based mock that implements the same contract, plus restricting the LLM to advisory roles
whose output is validated. Without it there would be no reproducible tests, CI or demo. The cost: the mock fits the
synthetic phrasing, and live Groq quality is only checked on samples.

## B. Data engineering, DuckDB and SQL

### Q6. Why DuckDB instead of PostgreSQL or Spark?
The workload is analytical, single-user and small (tens of thousands of rows). DuckDB gives columnar SQL with no
server, so it runs on a laptop, in CI and on Windows, and a full rebuild takes about five seconds. Spark would
add cluster overhead for no benefit at this size; Databricks is prepared for scale. The limitation is one writer
at a time.

### Q7. Explain your medallion layers.
Bronze: an all-VARCHAR copy of each source file with lineage columns, replaced per load. Silver: typed, trimmed,
standardised data (IBAN, VAT ID, currency, dates) with data-quality flags. Anomalies are flagged, never fixed, plus
`invoice_validation`. Gold: 60 SQL-only tables, including the `fact_invoice` star schema, KPIs, exceptions,
approvals and the process and automation marts.

### Q8. Why land Bronze as strings?
Type inference would silently cast or drop bad values, which are exactly the defects Silver needs to detect and
report. With all-VARCHAR, a malformed date in the source becomes a visible Silver quality flag instead of a NULL.

### Q9. ETL or ELT, and why?
ELT. Raw data is loaded first, then transformed inside the database with SQL. This keeps raw evidence for
reconciliation, makes transformations reviewable and re-runnable, and maps directly to Databricks SQL.

### Q10. How do you make the pipeline repeatable and incremental?
Every source file is listed with its SHA-256 in a manifest. Bronze skips a table whose checksum and transform
fingerprint have not changed (ADR-026). `--full-refresh` deletes and rebuilds the file. Runs and steps are logged
in `metadata.pipeline_runs/steps`. Demo mode always does a full refresh, so it never depends on an old database.

### Q11. Show me a DuckDB-specific SQL feature you used.
The IBAN mod-97 check as a SQL macro: letters are mapped to numbers and the long number is reduced with
`list_reduce` over digit chunks, using the `lambda x:` syntax (which is why DuckDB ≥ 1.3 is required). Other
examples: `QUALIFY` for "latest PO match per line", `SELECT * EXCLUDE`, and `range()` to generate `dim_date`.
The Databricks equivalents are documented in `sql/databricks/README.md`.

### Q12. How do you test data quality?
Rules write to `metadata.data_quality_results`: not-null, uniqueness, referential integrity (every invoice
supplier exists, every PO line has a PO) and ranges. Bronze is reconciled against manifest row counts and
hashes. The pipeline reports PASS/FAIL. pytest asserts these outcomes and the Gold contracts (columns, types and
grains for Power BI).

### Q13. How do you avoid mixing currencies?
Amounts carry an ISO currency column and are never summed across currencies. KPIs group by currency, the app
shows EUR and GBP separately ("plus GBP 44,625, not converted"), and the DAX measures filter by currency. There
is no FX conversion, by design.

### Q14. How is ground truth kept out of the pipeline?
Labels live in `data/ground_truth/` and are never ingested. `config/data_access.py` refuses paths inside
protected folders, connections disable external access, and tests spy on file opens and scan the source code
of all downstream packages. Only `src/transmutiq/evaluation/` may read the labels, to compute precision and recall.

## C. Process mining and pm4py

### Q15. Where does the event log come from?
7,584 recorded system events (registration, matching, approvals, payments) plus events extracted from
e-mails and support tickets. After deduplication and quality filtering, 127 extracted events were accepted. That
gives 7,711 events, 720 cases, 27 activities and 84 variants.

### Q16. What does pm4py compute for you?
The directly-follows graph (frequency and performance), variants, the Inductive Miner process tree, its Petri net
conversion, and token-based replay for conformance. Waiting times, bottlenecks, rework and deviations are computed
in SQL/pandas and joined to the pm4py output.

### Q17. How do you define a bottleneck?
A documented rule: an activity or transition is a bottleneck when its median waiting time and the share of cases
above a threshold both exceed limits. Waits driven by payment terms are excluded, because they are contractual, not
inefficiency (ADR-036). The rule is in configuration, so it can be challenged and changed.

### Q18. Directly-follows graph vs Inductive Miner: when would you use each?
The DFG is intuitive and shows real frequencies, which suits management conversations, but it is not a sound
model. The Inductive Miner guarantees a sound, block-structured model (process tree / Petri net), which you need for
conformance checking. TransmutIQ shows the DFG in the app and uses the Inductive Miner output for replay and
deviation analysis.

### Q19. How do you handle uncertain timestamps from e-mails?
Each extracted event has an explicit timestamp quality (exact, date-only, inferred from metadata, missing). The
LLM is not allowed to invent times: if the text has none, the field stays missing and the event may be rejected or
used only for activity frequency. Duplicates between sources become `duplicate_candidate` (672 such events in the
demo).

## D. LLMs, Groq, Pydantic and AI security

### Q20. Why Groq?
Fast, inexpensive inference for open-weight models through an OpenAI-compatible API, with a free tier that suits
a portfolio project. The model names are configurable (`openai/gpt-oss-120b`, fallback `gpt-oss-20b`, checked
against the models endpoint). Retries, timeouts and a rate-limit interval are built in.

### Q21. How do you validate LLM output?
Each use has a Pydantic schema, and the prompt asks for strict JSON. The response is parsed and validated. On
failure the answer is discarded and the deterministic path is used, with a retry only for transport errors.
Extra validators check grounding: quoted evidence must appear in the source, IDs must occur verbatim, and numbers
must match the database answer.

### Q22. What can the LLM never do in TransmutIQ?
It can never write or run SQL, approve or reject an invoice, change a risk score or finding, read the evaluation
labels, or send anything. The decision engine has no LLM input at all, so an LLM can never override a failed
control.

### Q23. How do you defend against prompt injection?
By limiting what injected text could achieve. Chatbot answers come from fixed templates, and rewording is rejected
unless all facts match. The agent narrative is produced after the decision from redacted findings. Stage 3
extraction output is schema-validated and cannot add timestamps. A malicious e-mail could at most cause a wrong
extracted event, which the validators and the rule-agreement check would flag. There are no tools or actions an
injection could trigger.

### Q24. Why is there a mock provider, and isn't that cheating?
The mock implements the same interface with deterministic rules. It makes tests reproducible, lets CI and the demo
run without secrets, and gives a baseline to compare Groq against (agreement is reported). It is labelled in the
UI ("deterministic mock (offline) · no Groq calls"), so nobody mistakes it for LLM output.

### Q25. How do you protect personal or financial data sent to the LLM?
Redaction before the call replaces IBANs, VAT IDs, e-mail addresses and phone numbers with placeholders, and the
character count per document is capped. In the UI, IBANs are masked in values and evidence. With no key, nothing
leaves the machine.

## E. Invoice processing and German e-invoicing

### Q26. What is an e-invoice under German law, and what changes in 2027/2028?
§ 14 UStG: an invoice issued, transmitted and received in a structured electronic format that allows electronic
processing, compliant with EN 16931 (XRechnung, ZUGFeRD ≥ 2.0.1 except MINIMUM and BASIC-WL). Every business must be
able to receive one since 1 January 2025. Under § 27 (38) UStG, issuers with more than EUR 800,000 turnover in 2026
must issue e-invoices for domestic B2B supplies from 1 January 2027, and everyone from 2028. EDI is allowed until
the end of 2027. Exceptions include invoices up to EUR 250 and tickets. (Verified 2026-12-01.)

### Q27. XRechnung vs ZUGFeRD?
XRechnung is the German CIUS of EN 16931: pure XML in UBL or CII syntax, maintained by KoSIT, and mandatory for
federal B2G. ZUGFeRD/Factur-X is a hybrid PDF/A-3 with embedded CII XML. Humans read the PDF; the XML is legally
authoritative. TransmutIQ parses both and reports discrepancies between the XML and the PDF text.

### Q28. How does format detection work?
By content, never by file extension: XML root and namespace (UBL vs CII), PDF structure via pypdf (encryption,
attachments, XMP Factur-X conformance level), text layer present or not (digital vs scan). An XRechnung renamed to
`.pdf` is detected correctly; there is an edge-case test for exactly that.

### Q29. Is TransmutIQ compliant with EN 16931?
No claim. It validates against the official XSDs (structure) but does not run the EN 16931/XRechnung Schematron
business rules, does not issue invoices, and has not been conformance-tested with the KoSIT validator (ADR-046).
That is the first thing I would add for production.

### Q30. Why Decimal and not float?
Money must add up exactly. Floats cannot represent 0.10 exactly, so line totals, VAT and payable amounts could
drift by cents and trigger false discrepancies. Validation uses `Decimal` with explicit rounding and tolerances, and
flags differences instead of "fixing" them (ADR-048).

## F. Exception detection, risk scoring and human-in-the-loop

### Q31. Walk me through the exception agent.
It loads the invoice with supplier master, PO, goods receipt and payment history. 66 configurable rules run in
groups: supplier verification (unknown or blocked supplier, IBAN checksum, IBAN changed against master),
financial validation (VAT, totals, dates), duplicates, and PO / goods-receipt / three-way matching. Findings
carry severity and risk points. A capped additive score and a fixed precedence produce one of four simulated
decisions. Then come German e-mail drafts, the review queue entry and audit records.

### Q32. How does the risk score work, and why not a model?
Each rule contributes its configured points once (a rule cannot be counted twice), and the total is capped at 100
(ADR-052). The decision thresholds are: approve below 20, escalate at 60, reject at 80 when the supplier can correct
the issue. The precedence puts critical controls first. A learned model on 720 synthetic invoices would be
unreliable and opaque; auditors need to see why each point was added (ADR-055).

### Q33. Why does a changed IBAN escalate instead of reject?
A changed bank account is the classic payment-fraud pattern (CEO fraud, supplier impersonation). Rejecting with
an e-mail to the address on the invoice could alert the fraudster. The safe action is to escalate to a human who
verifies the change through a known contact, so it is a critical control.

### Q34. How does human review work?
Every non-approved decision enters a queue. The reviewer submits a decision and comments, and overriding the
agent requires a reason. Approving with open critical findings is allowed but recorded with a distinct status
and the list of open findings. Reviews are appended (never overwrite the agent record), with full override history.

### Q35. How is the audit trail tamper-evident?
Each event (assessment, review, processed document) is appended to `agent_audit_log` with a sequence number and
`record_hash = SHA-256(payload + previous hash)`. Changing or deleting any row breaks the chain, and
`run_exception_agent.py verify-audit` recomputes it. It is not WORM storage, but it makes silent edits detectable.

### Q36. How good is the agent?
On the synthetic labels: finding-level precision 0.993 and recall 1.0; invoice-level precision 0.96. That is an upper
bound, because the planted errors are clean and the rules were designed alongside them. The honest operational
signal is that it routes 200 of 720 invoices to review against 99 recorded exceptions: it is cautious by design.

## G. Streamlit, Power BI, Databricks

### Q37. What does the Streamlit app demonstrate, and how did you test it?
Eight pages: overview, process discovery (with live pm4py re-discovery), opportunities, invoice extraction,
exception agent (investigation, drafts, review form), chatbot, business impact (editable assumptions, saved
runs) and data platform (lineage, previews, exports). Tests use `streamlit.testing.AppTest` to render every page on
a real warehouse and drive journeys. Stage 9 also captured 15 screenshots with Playwright from the running app.

### Q38. Why Streamlit and not Power BI as the main UI?
Power BI cannot run the agent, the extraction, the chatbot or a what-if simulation. The application needs
Python logic and interaction. Power BI is supported as an optional reporting layer: CSV/Parquet exports, a model
specification with primary and foreign keys, DAX measures and a page spec. No `.pbix` exists, and I say so.

### Q39. What is the Databricks story?
Prepared, not executed. There are Unity Catalog schema scripts, a Bronze landing template, SQL UDF versions of the
Silver macros, the `fact_invoice` translation, and a PySpark orchestration example. A construct-by-construct
mapping table covers the other files. The first real task would be parity checks of row counts and money totals
against DuckDB. I never claim a workspace was deployed.

## H. Testing, deployment, Git, CI/CD and finance

### Q40. How do you test a system that uses an LLM?
The default path is deterministic (mock), so tests are reproducible. LLM-specific logic is tested with a mock
provider that returns valid, invalid and malicious payloads, to prove the validators reject bad output. One opt-in
live test (`RUN_LIVE_LLM_TESTS=1`) calls Groq. Reproducibility tests assert identical metric signatures.

### Q41. How is the project deployed?
Primarily as a local application, plus a public demo on Streamlit Community Cloud (https://transmutiq.streamlit.app). The cloud container has no database at first, so `app/bootstrap.py` builds the demo warehouse once per container (mock LLM, no secrets) before the first page renders. `scripts/run_demo.py` rebuilds everything offline in
about one minute. Every build writes a reproducibility manifest (commit, versions, seed, row counts, metrics signature); a fresh clone, an offline network namespace and Windows CI all produced the same signature. `setup_windows.ps1` and the `.bat` launchers cover Windows. A recruiter can clone, install and run
it. A hosted version would need authentication, a server database and secrets management; that is future work.

### Q42. What does CI do?
GitHub Actions `tests.yml` runs on Ubuntu (Python 3.11, 3.13) and Windows (3.11): install, `pip check`, compile,
ruff, the secret scan, pytest, the demo build, and a check that the demo does not modify tracked files. A separate Windows job executes `setup_windows.ps1` itself (first run, an idempotent re-run that must keep `.env` and the warehouse unchanged, a forced rebuild with backup), `run_tests.bat` and an app start on all eight pages.
`security.yml` runs pip-audit and the secret scan, also weekly. No secrets are needed. There is no deployment
workflow: Streamlit Community Cloud redeploys from `main` itself.

### Q43. How did you keep Git history clean across ten stages?
Each stage has its prompt saved, meaningful commits per concern (feat/fix/test/docs/ci), and a BUILD_STATUS entry
with start and end hashes. Earlier commits are never amended or rewritten. Generated databases and exports are
git-ignored, and the data checkout is byte-exact across platforms.

### Q44. Explain ROI and payback in your simulation, and why the result is negative.
Realizable savings = hours saved × EUR 45 × realizable factor 0.5 = EUR 3,384 per year. Net annual benefit =
savings − recurring cost of EUR 20,500 = −EUR 17,116. First-year ROI = (net − implementation cost of EUR 118,000) /
implementation = −114.5 %, so there is no payback. Payback within 36 months needs about 707 invoices per month. Capacity
value (EUR 6,768) and cost avoidance from flagged duplicates (EUR 33,171) are shown separately and never mixed
into ROI. I kept the negative result because that is what the numbers say.

### Q45. What are the main limitations, and what would you do with two more months?
Limitations: synthetic data (optimistic detection), no Schematron conformance, no invoice issuing or inbound
channel, a single-user app without authentication, Groq tested on samples, and Power BI and Databricks unverified.
Next: the KoSIT validator, a PEPPOL or e-mail inbound channel, role-based review with SSO, a server database, a
tested Databricks migration with parity checks, and evaluation on anonymised real invoices.
