# Stage 6 — Intelligent AP exception agent: architecture

> All data is synthetic (fictional NordWerk GmbH). Every decision is **simulated**: the agent never initiates a
> payment, never sends an e-mail and never changes supplier master data.

## Purpose

The agent takes one invoice at a time — either a recorded invoice from the Stage 2 Silver tables or a document
extracted by Stage 5 — and runs a fixed sequence of **deterministic** controls against the operational data:
supplier verification, financial validation, duplicate detection, payment history, purchase-order matching,
goods-receipt matching, three-way matching and a few behavioural indicators. Each control writes *findings*
(rule, severity, expected and observed value, explanation, evidence, recommended action). The findings feed an
explainable additive risk score and a precedence-ordered decision engine that returns one of
`APPROVE_SIMULATED`, `FLAG_FOR_REVIEW`, `REJECT_SIMULATED` or `ESCALATE_TO_HUMAN`. Supplier-facing findings get a
German e-mail *draft* with an English explanation. Everything is stored in the DuckDB schema `exception_agent`
with a hash-chained audit log, and non-approved invoices go to a human review queue.

An LLM (Groq, or the offline mock) is optional and only writes an advisory narrative **after** the decision.

## Data flow

```
Stage 2 Silver tables ──► repository.load_reference_data ──► ReferenceData (read-only, in memory)
                                                                     │
Recorded invoice ──► inputs.from_operational ─┐                     │
Stage 5 JSON     ──► inputs.from_extracted_document ─► AgentInvoiceInput
                                                                     ▼
                         ExceptionAgent.assess (exception_agent.py)
   input quality → supplier verification → (document ↔ recorded invoice link) → financial validation
   → duplicates → payment history → PO matching → goods receipt matching → three-way match → indicators
                                                                     ▼
                     risk_scoring.score_findings → decision_engine.decide
                                                                     ▼
                     email_drafts.build_drafts → (optional) llm_assist.NarrativeWriter
                                                                     ▼
                     InvoiceAssessment ──► audit.AuditStore (DuckDB, hash chain) ──► outputs (JSON/CSV/MD)
                                                                     ▼
                     human_review.apply_review (reviewer decision, override reason, appended to the chain)

Separate, afterwards:  evaluation.exception_agent_evaluation  (reads stored findings + Stage 1 labels)
```

## Package layout (`src/transmutiq/agents/`)

| Module | Responsibility |
|---|---|
| `config.py` | `AgentConfig` (tolerances, VAT expectations, thresholds, rule catalogue with points and flags), JSON load/write, config hash |
| `schemas.py` | Pydantic models: `AgentInvoiceInput` with per-field value state, `Finding`, `CheckResult`, `MatchResult`, `RiskAssessment`, `DecisionResult`, `EmailDraft`, `LlmNarrative`, `InvoiceAssessment`, `ReviewRecord` |
| `repository.py` | Constant, parameterised SQL over the Silver tables; `ReferenceData` with lookup indexes |
| `inputs.py` | Mapping of recorded invoices and Stage 5 extraction results to the common input (keeps Stage 5 value states, confidence, warnings and a SHA-256 document fingerprint) |
| `context.py` | Per-invoice working state: deterministic finding IDs, check results, history visible to the invoice |
| `supplier_verification.py` | Identity resolution, status, master record, name/VAT/address/currency, IBAN (ISO 13616) and VAT ID checks, bank-detail changes |
| `invoice_validation.py` | Input completeness/validity, Decimal arithmetic (VAT per rate group, gross, lines, header totals), expected VAT rate, dates and payment terms |
| `duplicate_detection.py` | Same document, exact duplicate, potential duplicate (with number variants), payment-history checks |
| `purchase_order_matching.py` | PO reference, supplier, currency, line assignment, price variance, quantities, remaining PO value, partial invoicing |
| `goods_receipt_matching.py` | Delivery-specific or cumulative receipts, accepted vs rejected quantities, services without receipt, three-way match |
| `anomaly_detection.py` | Deterministic behavioural indicators (unusual amount, frequency spike, first invoice, round amount, weekend date) |
| `risk_scoring.py` | Additive, capped, explainable risk score |
| `decision_engine.py` | Precedence-ordered decision rules, bilingual explanation, review priority |
| `email_drafts.py` | Seven German templates, English explanations, IBAN masking |
| `llm_assist.py` | Optional advisory narrative (off / mock / groq), redaction, call limit |
| `exception_agent.py` | Orchestration of one assessment |
| `audit.py` | DuckDB DDL, `AuditStore`, hash chain, `verify_audit_chain` |
| `human_review.py` | Review queue and review recording |
| `pipeline.py` | Batch run (operational / documents / both), skip-or-reprocess, transaction, exports |
| `outputs.py` | `assessments.json`, `csv/*.csv`, `email_drafts.json/.md`, `run_summary.json`, `exception_agent_report.md` |
| `cli.py` | `run`, `queue`, `review`, `show`, `verify-audit`, `--write-default-config` |

Evaluation lives in a separate package, `src/transmutiq/evaluation/`, which the agent never imports.

## Inputs

* **Recorded invoices** (`--mode operational`): the invoice header and lines from `silver.invoices` and
  `silver.invoice_line_items`. VAT rates stored as fractions are converted to percent.
* **Stage 5 documents** (`--mode documents`): the JSON results in `exports/document_intelligence/documents/`.
  Every field keeps the Stage 5 status (`extracted`, `inferred`, `missing`, `conflicting`, `invalid`, …),
  method and confidence; unreadable documents (`rejected`, `unsupported`, `failed`) are assessed as
  `INPUT_DOCUMENT_UNREADABLE` with every check `not_evaluable`. The supplier is resolved from VAT ID, IBAN or
  name because a document carries no ERP supplier ID.
* **Reference data**: suppliers, supplier master records, purchase orders and lines, goods receipts and lines,
  invoices and lines, payments, approvals and the company record — read once per run, never written.

## Replay semantics

The Stage 1 data is a finished half-year, so the agent assesses it as a *retrospective review*:

* duplicate detection and PO consumption only see invoices received **before** the invoice under review
  (ordered by `received_date`, then invoice ID), so the first copy of a duplicate is not flagged as a duplicate
  of its own later copy;
* other controls (goods receipts, master data, payments) use the data snapshot. An invoice can therefore be
  matched against a goods receipt posted after the invoice arrived; an invoice *dated* before the first
  matching receipt gets the low-weight finding `GR_INVOICE_BEFORE_DELIVERY`.
* Documents are processed with a configurable processing date (`--reference-date`) and see every recorded
  invoice plus the documents processed before them. `document_link_policy = link_exact_match` links a document
  to the recorded invoice with the same supplier, number, date and amount (it is the same invoice, not a
  duplicate); `treat_as_new` treats every document as a new submission.

## Database (`exception_agent` schema)

| Table | Content |
|---|---|
| `agent_runs` | One row per run: mode, LLM mode, config hash and JSON, counts per decision |
| `agent_assessments` | One row per assessment (audit ID, invoice key, source, supplier, amounts, score, band, decision, rule, explanations, snapshot with masked IBAN) |
| `agent_findings` | Every finding with severity, points, flags, expected/observed, explanation, evidence JSON, action |
| `agent_checks` | Status of each control (`passed`, `failed`, `warning`, `not_applicable`, `not_evaluable`) |
| `agent_risk_contributions` | Per-rule points behind each score |
| `agent_match_results` | PO, goods-receipt and three-way results with line detail |
| `agent_email_drafts` | Draft subject, body, English explanation, status `draft_not_sent` |
| `agent_review_queue` | Pending human reviews with priority |
| `agent_reviews` | Recorded human decisions, overrides and reasons, open critical findings |
| `agent_processed_documents` | Fingerprints and keys of processed Stage 5 documents |
| `agent_audit_log` | Append-only hash chain of assessment and review events |

Reporting views (`sql/exception_agent/01_reporting_views.sql`): `v_latest_assessments`, `v_decision_summary`,
`v_rule_summary`, `v_match_summary`, `v_open_reviews`.

All SQL is constant text; values are bound as parameters. A run is one transaction: if anything fails, nothing of
that run is stored. A Stage 2 `--full-refresh` deletes the whole warehouse file, including this schema and its
audit log (as for Stages 3–5): rerun the agent afterwards. An incremental Stage 2 run leaves it untouched (tested).

## Decisions and human review

See the methodology document for the rule catalogue, points and precedence. Every decision except
`APPROVE_SIMULATED` enters `agent_review_queue` (priority `urgent` for failed critical controls, `high` for
score escalations, `normal` otherwise). `human_review.apply_review`:

* requires a human reviewer ID (`agent`, `system`, `llm`, `groq`, `mock`, `transmutiq` and empty values are refused);
* records the original agent decision and the human decision; a different decision is an *override* and needs a
  reason;
* never changes the stored agent assessment or its findings;
* approving an invoice with critical findings sets the final status
  `approved_simulated_with_open_critical_findings` and stores the open critical findings with the review;
* appends a `human_review` event to the audit chain. A reviewed assessment cannot be reviewed again; a new agent
  run creates a new assessment.

## Audit trail

Each assessment and review is appended to `agent_audit_log` with
`record_hash = SHA-256(previous_hash | payload_hash | event_id | event_type | audit_id | event_at)`.
`verify_audit_chain` recomputes every link and reports the first broken one (modified payload, modified
metadata, removed or re-ordered event); it runs at the end of every agent run and via
`run_exception_agent.py verify-audit`. The store has no update or delete method for audit events. Re-running
the agent skips invoices that were already assessed unless `--reprocess` is given, in which case a new
assessment (new run and audit ID) is appended and `v_latest_assessments` shows the latest one. Payloads contain
masked IBANs only and never an API key. This is tamper-*evident*, not tamper-*proof*: someone with write access
to the file can rebuild the whole chain; a production system would anchor the last hash externally.

## LLM assistance

`NarrativeWriter` is called after the decision with a redacted text summary of the findings (IBANs, VAT IDs,
e-mail addresses and phone numbers replaced by placeholders, using the Stage 5 redaction). Its answer is stored
in `assessment.narrative` with `advisory_only = true`. The decision engine has no LLM parameter, so the
narrative cannot approve an invoice, change a finding, the score, the master data or the audit chain. Modes:
`off` (default), `mock` (deterministic, offline) and `groq` (needs `GROQ_API_KEY`; bounded by `--llm-limit` and
`--llm-min-interval`). A failed call is recorded as an error and does not affect the assessment.

## Offline operation

The agent needs only Python, the installed packages and the DuckDB warehouse built by Stage 2. It makes no
network call unless `--llm groq` is chosen. The test suite blocks sockets in one end-to-end test to prove it.
Stage 5 documents need Tesseract only when scans are processed in Stage 5; the agent itself reads the Stage 5
JSON and needs no OCR.

## Commands

```bash
python scripts/run_data_pipeline.py --full-refresh            # Stage 2 warehouse (prerequisite)
python scripts/run_exception_agent.py run --full-refresh      # assess all recorded invoices (offline)
python scripts/process_invoice_documents.py                   # Stage 5 (only for --mode documents)
python scripts/run_exception_agent.py run --mode documents --reference-date 2026-06-30
python scripts/run_exception_agent.py queue                   # pending reviews, most urgent first
python scripts/run_exception_agent.py review AUD-... --reviewer EMP-0003 --decision FLAG_FOR_REVIEW
python scripts/run_exception_agent.py show INV-000123
python scripts/run_exception_agent.py verify-audit
python scripts/run_exception_agent.py --write-default-config agent_config.json   # edit, then run --config
python scripts/evaluate_exception_agent.py                    # separate evaluation against the Stage 1 labels
```

Exit codes: `0` success, `2` invalid input or configuration (or refused review), `3` missing warehouse or run
failure.
