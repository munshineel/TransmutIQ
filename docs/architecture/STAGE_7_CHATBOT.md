# Stage 7 — German/English invoice-status chatbot

> Fictional company, synthetic data. The chatbot answers questions about the NordWerk GmbH warehouse built by
> Stages 2–6. It **only reads**: it never pays, approves, rejects, changes or sends anything, never runs SQL written
> by a user or an LLM, and never reads `data/ground_truth/`.

## 1. Architecture

```
user message ──► safety.sanitize_message ──► language (switch / detect / keep)
                                   │
                                   ├─► commands: help, reset, /de, /en
                                   ├─► safety.requested_action ──► polite refusal (pay, approve, reject,
                                   │                                 modify, send e-mail, run SQL)
                                   ▼
             entity_extractor (invoice IDs/numbers, supplier IDs/names, month/year)
                                   ▼
             intent_classifier (weighted DE/EN rules)  ──unknown──► llm_assist.classify (optional, validated)
                                   ▼
             query_router ──► database_retriever ──► DuckDB (read_only, no file access, timeouts)
                │  business rules (payment state, overdue, reference date)   ▲
                │                                                            │ whitelisted templates only
                ▼                                                    query_templates.TEMPLATES
             response_generator (deterministic DE/EN text)  ──► llm_assist.rephrase (optional, fact-checked)
                                   ▼
                     ChatResponse (text + facts + provenance + flags)
```

Package `src/transmutiq/chatbot/`:

| Module | Responsibility |
|---|---|
| `schemas.py` | Pydantic models: `Language`, `Intent` (13 values), `Entities`, `ClassifiedIntent`, `QueryResult`, `ChatResponse` |
| `language.py` | Deterministic language scores, explicit switches, German/English date and money formatting |
| `entity_extractor.py` | Invoice IDs (`INV-000123`), printed invoice numbers, supplier IDs (`SUP-0017`), supplier names (distinctive words only), month/year ranges |
| `intent_classifier.py` | Weighted German/English patterns per intent, priority tie-break, confidence 0–1 |
| `query_templates.py` | The whitelist: 27 constant `SELECT` templates, allowed tables, parameter specs, validation at import |
| `database_retriever.py` | Read-only DuckDB connection, parameter binding, timeouts, row limits, error categories |
| `query_router.py` | Intent → templates, reference resolution, conversation context, payment/overdue rules |
| `vocabulary.py` | German/English labels for statuses, decisions, activities, roles, check groups |
| `response_generator.py` | Deterministic answers, clarification questions, refusals and error texts in both languages |
| `llm_assist.py` | Optional Groq/mock help for unknown intents and rewording, with validation |
| `safety.py` | Input sanitising and recognition of change requests |
| `chatbot.py` | `InvoiceChatbot`: the orchestration, session language, context, reset |
| `cli.py` | `scripts/run_chatbot.py` / `transmutiq-chat` (interactive, `--ask`, `--demo`, `--json`) |

Streamlit: `app/streamlit_app.py` (minimal entry, to be extended by Stage 8) and
`app/pages/1_Invoice_Assistant.py` using `app/components/chat.py`.

## 2. Supported intents

| Intent | Example (DE / EN) | Data |
|---|---|---|
| `invoice_status` | Wo ist meine Rechnung INV-000711? / Where is my invoice? | invoice, approvals, latest process event, payments, Stage 6 assessment |
| `invoice_payment_date` | Wann wird meine Rechnung bezahlt? / When will my invoice be paid? | invoice, payment records |
| `payment_status` | Wurde meine Rechnung bereits bezahlt? / Has my invoice been paid? | invoice, payment records |
| `invoice_block_reason` | Warum wurde meine Rechnung blockiert/abgelehnt? / Why was it blocked/rejected? | hold reason, statuses, Stage 6 findings, review, e-mail drafts |
| `invoice_lookup` | Zeige Rechnung INV-000002 / a bare invoice number | as `invoice_status` plus net/VAT/PO |
| `overdue_invoices` | Welche Rechnungen sind überfällig? / Which invoices are overdue? | open invoices past due (reference date) |
| `pending_approvals` | Welche Rechnungen warten auf Genehmigung? / How many are awaiting approval? | open approval steps |
| `invoice_statistics` | Wie viele Rechnungen sind aktuell offen? / How many invoices in May 2026? | counts by status, open totals per currency |
| `supplier_exceptions` | Welche Lieferanten haben die meisten Ausnahmen? | Stage 6 assessments per supplier |
| `supplier_lookup` | Tell me about supplier SUP-0017 / Lieferant Grünfeld Metallhandel | supplier view, performance, open items, Stage 6 decisions |
| `exception_summary` | Übersicht der Ausnahmen / exception summary | Stage 6 decision summary, review queue, top rules |
| `processing_statistics` | Wie lange dauert die Bearbeitung? / processing times | Stage 2 lifecycle durations |
| `unknown_intent` | anything else | help text (no database access) |

## 3. Language handling

* Deterministic scoring of German and English markers (function words, AP terms such as *Rechnung, Lieferant,
  Zahlung, überfällig, Genehmigung, Freigabe, Bestellung, Wareneingang, Gutschrift, Ausnahme, Rechnungseingang*,
  umlauts). No LLM is used.
* A language chosen in the UI or with `--language` is **locked**. Otherwise the first message with clear evidence
  sets the session language, which then stays until the user asks for a change (`/de`, `/en`, "auf Englisch
  bitte", "in German please").
* Intent patterns cover both languages at once, so mixed questions ("Where is meine Rechnung INV-000711?") work;
  the answer uses the session language.

## 4. Safe database retrieval

1. **Whitelisted templates only.** The router selects a template *by name*. `validate_templates()` runs at import
   and in the tests: every statement is a single constant `SELECT`/`WITH`, contains no write/DDL/file keywords
   (`insert`, `copy`, `attach`, `read_csv`, `pragma`, `set`, …), reads only `ALLOWED_TABLES` and declares exactly
   the placeholders it uses.
2. **Validated, bound parameters.** `ParamSpec` checks each value (invoice ID / supplier ID / invoice number
   formats, alphanumeric keys, `date`, limits 1–25) before DuckDB sees it; values are passed as named
   parameters, never formatted into SQL. A source test checks that no f-string in the package builds SQL and that
   only the retriever calls `execute`.
3. **Locked-down connection.** `duckdb.connect(read_only=True, config={"enable_external_access": False,
   "lock_configuration": True})`: no writes, no `ATTACH`, no file reads (the ground-truth CSV/Parquet files
   included) and the setting cannot be switched back.
4. **Limits.** Each query is interrupted after 10 s (configurable) and returns at most `max_rows`.
5. **Errors** become categories (`missing_database`, `missing_table`, `invalid_parameter`, `timeout`,
   `database_error`) explained in the user's language; no stack trace or path internals are shown in the UI.
6. **Change requests are refused** before any query (pay, approve, reject, delete/change, send e-mail, run SQL).

Allowed tables: `silver.{company, suppliers, payments, approvals, process_events, departments}`,
`gold.{fact_invoice, dim_supplier, dim_employee, supplier_performance, processing_time_summary}` and the Stage 6
outputs `exception_agent.{v_latest_assessments, agent_findings, agent_review_queue, agent_reviews,
agent_email_drafts, v_decision_summary, v_rule_summary, agent_runs}`. No Bronze, no raw files, no bank details
(templates never select IBANs), no employee names.

## 5. Ground-truth isolation

The warehouse contains no ground-truth tables (Stage 2 guarantee). The chatbot package imports nothing from
`transmutiq.evaluation` and only `assert_operational_path` from `transmutiq.config.data_access`; the retriever
refuses a database inside a protected directory; DuckDB file access is disabled. Tests: source scan, a file-access
spy during a whole conversation (`load_evaluation_labels` patched to fail), whitelist check against
`GROUND_TRUTH_ENTITIES`, and a `read_csv` attempt on a ground-truth file that must fail.

## 6. Groq integration (optional)

Mode `off` (default without a key), `mock` (deterministic `MockLLMProvider`, for tests) or `groq` (existing
`GroqProvider`; chosen automatically only when `GROQ_API_KEY` is configured and `LLM_MODE` resolves to Groq).

* **Intent fallback** only for `unknown_intent`. The LLM returns an `Intent` and evidence; the evidence and any
  reference must occur verbatim in the message, references are re-parsed deterministically.
* **Rewording** of the deterministic answer. Rejected unless every number, date and identifier in it also occurs
  in the deterministic answer, all identifiers are kept, the "simulated" notice survives and the language is
  unchanged. Text that the redactor would change (IBAN, VAT ID, e-mail, phone) is never sent.
* The LLM never sees or produces SQL, cannot change retrieved values, and errors (rate limits, timeouts,
  malformed output) fall back to the deterministic answer. At most 50 LLM calls per session.
* What leaves the machine in `groq` mode: the user's question (redacted) for unknown intents, and the
  deterministic answer text (invoice numbers, supplier names, amounts, dates) for rewording. Use `--llm off` or
  `llm_rephrase=False` to avoid sending answers. **Live Groq was not called during Stage 7 development** (the
  build environment blocks api.groq.com); only mock mode is tested.

## 7. Conversation context

Only the last unambiguous invoice ID and supplier ID and the language are kept (`ConversationContext`). They are
used when a follow-up has no reference of its own ("And what about its payment date?", "Warum wurde sie
blockiert?"); answers based on context are marked `classification_method = context`. References expire after
8 turns without use; `reset` / "Kontext löschen" / the UI button clears them. No message text is stored by the
chatbot (the Streamlit page keeps the visible chat history in the browser session only).

## 8. Offline operation and running

```bash
python scripts/run_data_pipeline.py --full-refresh     # Stage 2 warehouse (required)
python scripts/run_exception_agent.py run --full-refresh  # Stage 6 results (for block reasons / exceptions)
python scripts/run_chatbot.py --demo --language de     # example questions
python scripts/run_chatbot.py --ask "Welche Rechnungen sind überfällig?"
python scripts/run_chatbot.py                          # interactive
streamlit run app/streamlit_app.py                     # web UI → "Invoice assistant"
```

Without Stage 6 the chatbot still answers status, payment, overdue, approval, statistics and supplier questions
and says that agent assessments are unavailable. Tested with sockets blocked (no network).

## 9. Known limitations

* Rule-based understanding: unusual phrasings fall back to the help text (or, with Groq, to the validated LLM
  fallback). Only invoice IDs, printed invoice numbers, supplier IDs and supplier names are recognised as
  references — no amounts or dates as invoice identifiers.
* The default reference date is the warehouse snapshot (30.06.2026), not today, because the synthetic history
  ends there; it is stated in every date-dependent answer and injectable (`--reference-date`).
* Stage 6 finding titles and recommended actions exist only in English; German answers show them with a German
  check-group label.
* Supplier categories, countries and statuses are shown as stored codes.
* Answers describe synthetic data of a fictional company and simulated agent decisions only.
* Windows: the setup is documented in the README but was not executed on Windows.
