# TransmutIQ — Technical Case Study

*How an AP-transformation platform was designed, built and verified in ten stages. All data is synthetic
(fictional NordWerk GmbH). Decision numbers refer to [DECISIONS.md](../DECISIONS.md).*

## 1. Architecture decisions

| Decision | Choice | Why | Trade-off |
|---|---|---|---|
| Analytical store | **One DuckDB file** with medallion schemas (ADR-001, ADR-020) | Zero-ops, fast columnar SQL, runs on a laptop and in CI, reproducible rebuild in seconds | Single writer. It is not a shared, multi-user database |
| Transformations | **Gold only in SQL** with metadata headers (ADR-005, ADR-023) | Reviewable, portable to Databricks SQL, testable per table | Some logic (IBAN mod-97) needs SQL macros/UDFs |
| LLM | **Provider abstraction**: Groq or a deterministic mock (ADR-002, ADR-010, ADR-031) | The whole system runs offline, so tests are deterministic and the demo needs no key | Mock extraction is rule-based and fits the synthetic phrasing |
| Validation | **Pydantic** for settings, LLM output, configs and domain models (ADR-003) | Every untrusted boundary is typed and rejected on mismatch | More model code |
| Process mining | **pm4py**, with Graphviz optional (ADR-004, ADR-032) | Standard algorithms (DFG, Inductive Miner, token replay) | AGPL-3.0 licence, recorded for any commercial use |
| Application | **Streamlit** with `st.navigation`, a service layer and views (ADR-006, ADR-066) | Fast to build data apps in Python, easy to test with `AppTest` | Single-user. Layout control is limited |
| Ground truth | **Physically and programmatically separated** labels (ADR-009, ADR-014, ADR-024) | Honest evaluation: nothing operational can "peek" at the answers | Extra plumbing (`config/data_access.py`, read-only connections, tests) |
| Machine learning | **No scikit-learn.** Behavioural indicators are rules (ADR-055) | 720 invoices are too few for a trustworthy model, and rules are explainable | No learned anomaly detection |

## 2. Data engineering

- **Synthetic generator (Stage 1).** Seed-controlled generation of suppliers, POs, goods receipts, invoices,
  payments, approvals, e-mails, tickets and process events. 176 planted errors plus 107 emergent effects in
  16 categories are written only to `data/ground_truth/`. A SHA-256 manifest makes the data byte-exact on every
  platform (ADR-019 fixed CRLF issues on Windows with `.gitattributes`).
- **Bronze.** All-VARCHAR landing with lineage columns (`_source_file`, `_row_hash`, `_ingested_at`) and replace
  semantics, so type defects stay visible (ADR-021).
- **Silver.** Typed, trimmed and standardised data (IBAN, VAT ID, currency). Business anomalies are **flagged,
  never corrected** (ADR-022). `invoice_validation` collects matching and rule flags per invoice.
- **Gold.** 60 SQL-built tables: star schema (`fact_invoice`, `dim_supplier`, `dim_date`, `dim_employee`),
  KPIs, exceptions, approvals, and the Stage 3/4 marts.
- **Quality and reconciliation.** Row counts and hashes against the manifest; not-null, uniqueness,
  referential-integrity and range checks in `metadata.data_quality_results`; incremental runs by checksum and
  transform fingerprint (ADR-026).

## 3. AI integration

Three narrow LLM uses, each with a deterministic fallback and validation:

1. **Event extraction from e-mails and tickets (Stage 3).** A strict JSON schema, then Pydantic validation.
   Timestamps are never invented (an explicit timestamp-quality field, ADR-030). A category-consistency check and
   rule agreement are reported. Groq ran on bounded samples because of the free tier's 8,000 tokens/minute; full
   runs use the mock.
2. **Agent narrative (Stage 6).** Generated **after** the deterministic decision, from redacted findings. The
   decision engine never reads it (ADR-058).
3. **Chatbot help (Stage 7).** Only (a) an intent fallback when the rules return `unknown_intent`, with evidence
   that must appear verbatim in the question, and (b) rewording that is accepted only if every number, date and ID
   matches the database answer (ADR-060).

There is no LLM-generated SQL anywhere. The chatbot's facts come from 27 whitelisted, parameterised templates
on read-only connections (ADR-059).

## 4. Process mining

Recorded events plus accepted extracted events form a 7,711-event log over 720 cases, with 27 activities and
84 variants (the top variant covers 38.5 % of cases). pm4py produces the directly-follows graph (frequency and
performance), the Inductive Miner process tree and Petri net, token-based replay and variants. Bottlenecks use a
documented rule: median waiting time combined with a share over a threshold, with term-driven waits such as
payment terms excluded (ADR-036). Rework loops, deviations (for example "posted before approval") and approval
backlogs feed the Stage 4 metric library. In the app, filters re-run pm4py on the filtered log.

## 5. Automation prioritisation

A measured metric library (SQL) plus validated assumptions (JSON/Pydantic) score 8 opportunities on value,
feasibility, risk and evidence. Missing metrics are excluded and the weights renormalised (ADR-040). Effort is
allocated from effort pools, so two opportunities cannot claim the same hours (ADR-038). Financials keep
**capacity value**, **realizable savings** (× 0.5) and **cash** apart. ROI, payback, scenarios (conservative /
base / optimistic) and weight sensitivity are all exported. Purchase-order matching ranks first (score 72.4).

## 6. Document extraction

Content-based format detection (never the file extension), hardened XML parsing (no entities, no network, no
DTDs), and XSD validation with the official Factur-X/UBL schemas (ADR-044 to ADR-046). Every field carries
provenance (method, location, snippet) and a rule-based confidence (ADR-047). Money is validated with `Decimal`
and flagged, never corrected (ADR-048). For hybrid ZUGFeRD files, the XML is authoritative and differences from
the PDF text are reported. This matches the BMF principle that the structured part prevails. Scans use pypdfium2
rendering plus the Tesseract program if installed; German umlaut variants from OCR are tolerated (ADR-065).
13 edge-case files (encrypted, corrupt, XXE attempt, multiple XML attachments…) are part of the tests.

## 7. Exception processing

66 configurable rules across supplier verification (unknown or blocked supplier, master-data gaps, IBAN
checksum, **changed IBAN**), financial validation (VAT rate and amount, totals, currency, dates), duplicate
detection (exact vs potential, ADR-056), and PO / goods-receipt / three-way matching with tolerances. The risk
score is additive, capped, and counts each rule once (ADR-052). The decision precedence is deterministic:

1. critical control failed → `ESCALATE_TO_HUMAN`;
2. hard-reject rule → `REJECT_SIMULATED`;
3. score ≥ 80 with a supplier-correctable finding → `REJECT_SIMULATED`;
4. score ≥ 60 → `ESCALATE_TO_HUMAN`;
5. blocking finding, missing evidence or score ≥ 20 → `FLAG_FOR_REVIEW`;
6. otherwise → `APPROVE_SIMULATED`.

Result on the demo data: 72.2 % straight-through, 200 invoices routed to review, 55 escalated. Against the
evaluation labels (run separately): precision 0.993, recall 1.0 at finding level, and invoice-level precision
0.96. These are synthetic, clean errors, so the figures are an upper bound.

## 8. Human review and audit

Every non-approved decision enters a review queue. A reviewer records a decision and comments. An **override
needs a reason**. Approving an invoice that still has open critical findings is allowed but recorded with
the status `approved_simulated_with_open_critical_findings`, with the open findings listed. Reviews never
overwrite the agent's record: they are appended, with full override history. Each assessment, review and
processed document is a row in a **hash-chained audit log** (`record_hash` = SHA-256 over the payload and the
previous hash, ADR-054). `run_exception_agent.py verify-audit` detects any tampering. German supplier e-mail
drafts are generated from templates for supplier-facing findings and stored as `draft_not_sent`.

## 9. Testing

- More than 1,000 pytest tests (Stage 0–9). The exact numbers per Python version are in
  [docs/QA_FINAL_RESULTS.md](../docs/QA_FINAL_RESULTS.md). The suite runs offline; one live Groq test is opt-in.
- Kinds of test: unit tests (rules, formulas, parsers), integration tests (pipeline, agent, chatbot on a full
  warehouse built once per session), app tests with `streamlit.testing.AppTest` (every page plus journeys such as
  upload, investigation, review, chat and saving a simulation), security tests (XXE, upload names, read-only
  connections, ground-truth spies, export scans for IBANs and keys), and reproducibility tests (identical metrics
  signature).
- Stage 9 added a clean-clone check (fresh clone → install → `run_demo.py --regenerate-data` → identical data and
  identical simulation metrics on Python 3.11) and CI on Ubuntu (3.11, 3.13) and Windows (3.11).

## 10. Challenges and solutions

| Challenge | Solution |
|---|---|
| Windows checkouts changed CSV bytes (CRLF), so manifest hashes failed | `.gitattributes` `data/** -text`; batch files forced to CRLF (ADR-019) |
| Full test runs on Windows are slow (about 10–22 minutes, against about 4 on Linux) | Accepted and documented. Stage 8+ tests share one session-scoped warehouse fixture; the owner verified the full suite on Windows 11 |
| Groq free-tier rate limit (8k tokens/min) | Bounded, stratified samples with cached extractions; mock mode for full runs; rule agreement reported |
| LLM hallucinating timestamps or values | Explicit timestamp-quality field; validators that reject anything not grounded in the source text |
| OCR read "Fällig" as "Fallig" | Label patterns tolerate umlaut variants (ADR-065) |
| Windows asyncio needs a loopback socket, so the offline test failed | The test blocks only non-loopback connections and records any external attempt |
| IBAN masked in the value column but not in the evidence column | Found in the Stage 9 screenshot review; masking applied to every displayed text |
| An honest business case is negative | Reported as such, with a break-even volume and cost avoidance shown separately |

## 11. What I would do next

Schematron validation with the KoSIT validator, a real inbound channel (e-mail or PEPPOL) and invoice issuing;
authentication and roles; a server database; a tested Databricks migration with parity checks; Stage 3–8
schemas in Unity Catalog; and evaluation on anonymised real invoices to replace the synthetic upper bounds.
