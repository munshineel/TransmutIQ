# Chatbot query methodology (Stage 7)

How the invoice-status chatbot turns a question into facts. All figures below come from the synthetic NordWerk
dataset (seed 42, snapshot 30.06.2026) after `run_data_pipeline.py --full-refresh` and
`run_exception_agent.py run --full-refresh`; they describe a fictional company.

## 1. Intent classification

Each intent has weighted regular expressions in German and English (`intent_classifier.PATTERNS`). The weights of
all matching patterns are summed; the highest sum wins, ties are broken by specificity (`PRIORITY`: supplier
exceptions, overdue, pending approvals, processing statistics, block reason, payment date, payment status,
exception summary, invoice status, statistics, supplier lookup, invoice lookup). A result needs a summed weight of
at least 1.0; confidence = min(1, weight / 3). Adjustments: the bare word "supplier" without a supplier
reference is not a supplier lookup; a supplier reference boosts the supplier lookup; a message with only an
invoice reference is an invoice lookup. Everything else is `unknown_intent`.

## 2. Entity extraction

| Entity | Rule |
|---|---|
| Invoice ID | `INV-` + 6 digits (case-insensitive, hyphen optional), normalised to `INV-000123` |
| Invoice number | tokens with a digit, 4–40 characters of letters, digits and `- / . _`; excluding IDs, years, dates and tokens after "PO / Bestellung / Bestellnummer" |
| Supplier ID | `SUP-` + 4 digits |
| Supplier name | longest full-name match (legal or trading name without legal form); otherwise a name word that occurs in exactly one supplier name. Several matches → clarification |
| Period | "Mai 2026", "June 2025", "2026-05", "im Jahr 2025" → first and last day |

Printed invoice numbers are matched with separators and case ignored (`R2500694`, `r-2500694`). Because
suppliers reuse number formats, 46 printed numbers (47 when separators and case are ignored) occur on more than one invoice; the chatbot then lists the
candidates (ID, supplier, date, amount) and asks which one is meant. Unknown references are reported as not
found — never replaced by a similar one.

## 3. Query templates

27 whitelisted templates (see `query_templates.py`; names appear in each response's `templates_used`):

| Group | Templates |
|---|---|
| Reference data | `company_snapshot`, `supplier_catalogue` |
| One invoice | `invoice_by_id`, `invoices_by_number`, `invoice_payments`, `invoice_approvals`, `invoice_latest_event` |
| Stage 6 for one invoice | `invoice_assessment`, `invoice_findings`, `invoice_review`, `invoice_email_drafts` |
| Lists | `overdue_invoices`, `overdue_summary`, `pending_approvals`, `pending_approval_summary` |
| Statistics | `invoice_status_counts`, `open_invoice_summary`, `processing_time_summary` |
| Suppliers | `supplier_by_id`, `supplier_performance`, `supplier_open_summary`, `supplier_agent_decisions`, `top_supplier_exceptions` |
| Stage 6 summaries | `exception_decision_summary`, `exception_top_rules`, `review_queue_summary`, `agent_run_info` |

Grain: invoice templates read `gold.fact_invoice` (one row per invoice); approvals, payments and findings are
read separately, so no one-to-many join multiplies invoices. Money is summed per currency only.

## 4. Business rules

**Reference date.** Injected (`date_provider`, `--reference-date`) or, by default, `silver.company.snapshot_date`
(30.06.2026). Every answer that depends on it states it ("Stichtag" / "Reference date").

**Payment state** (`query_router.payment_state`), evaluated in this order:

| State | Condition | What the answer says |
|---|---|---|
| paid | `payment_status = 'paid'` or a `payment_date` | paid on the recorded date; days after due if late |
| not payable | `payment_status = 'not_payable'`, `processing_status = 'rejected'` or `is_rejected` | recorded rejection, no payment planned |
| scheduled | `payment_status = 'scheduled'` | planned date **only** from a payment record with status `scheduled` and a `scheduled_date`, called "planned, not a payment confirmation"; if that date lies before the reference date, it says no execution is recorded; without such a record: "no planned execution date; the due date is not a payment date" (+ returned payment if any) |
| payment failed | `payment_status = 'payment_failed'` | returned payment, not paid |
| overdue | unpaid, `due_date < reference date` | days overdue, no payment date scheduled |
| not yet paid | unpaid, due on or after the reference date | due date, explicitly not a promised payment date |
| unavailable | no invoice row, or no due date for an unpaid invoice | payment information unavailable |

**Overdue list**: `payment_status NOT IN ('paid','not_payable') AND processing_status <> 'rejected' AND
payment_date IS NULL AND due_date < reference date`. Paid invoices can never appear. On the snapshot: 6 overdue
invoices (all with failed payments), EUR 38,035.82. With 31.07.2026 as reference date the list grows (tested
against an independent SQL count).

**Open invoices**: the same condition without the due-date clause (27 invoices, EUR 281,713.77 on the snapshot).

**Pending approvals**: approval steps with `is_pending` (3 invoices on the snapshot), with role, department and
days waiting since assignment. Approver names are not shown.

**Block / rejection reasons** combine: the operational hold reason and statuses (on hold, rejected, failed
payment, approval pending), the latest Stage 6 assessment (decision, risk score, finding counts), up to 5
findings ordered by critical control, blocking flag and risk points, the human-review status, and whether a
supplier e-mail draft exists (never sent). Stage 6 decisions are always labelled as simulated recommendations;
if the user asks about a rejection and the invoice is not recorded as rejected, the answer says so.

**Supplier exceptions** rank suppliers by the number of invoices whose latest Stage 6 assessment is not
`APPROVE_SIMULATED`, then by findings (top 5). This uses the agent's operational findings only.

**Processing statistics** report Stage 2 medians and P90 of observed elapsed time per lifecycle step — elapsed
time, not active working time.

## 5. Hallucination prevention

* Every fact in an answer comes from a template result; templates are listed in `templates_used`.
* Missing values are rendered as unavailable ("—", "nicht verfügbar", "not available"); missing Stage 6 tables
  are listed in `missing`.
* Responses carry `contains_simulated_decision` and `reference_date`; there are no estimates in Stage 7
  answers (`contains_estimate` is always false).
* LLM rewording is accepted only if it introduces no new number/date/identifier, keeps all identifiers and the
  simulated notice and stays in the same language (`verify_rephrase`).

## 6. Example results (actual output, reference date 30.06.2026)

* "Wo ist meine Rechnung INV-000711?" → RE-2026-00326 von Overbeck Frachtdienst KG, 7.339,27 EUR, wartet seit
  22.06.2026 auf die Genehmigung durch die Lagerleitung (Wareneingang und Lager), fällig am 18.07.2026, kein
  Zahlungstermin hinterlegt; Ausnahmeagent: simulierte Freigabeempfehlung (Risikowert 0/100).
* "Why was invoice INV-000643 blocked?" → on hold (bank details issue), payment returned, 24 days overdue;
  agent escalated to a human (risk 40/100) because of `SUPPLIER_MASTER_IBAN_INVALID`; review pending (urgent).
* "Has invoice INV-000700 been paid?" → scheduled in payment run PR-2026-053 for 10 June 2026, not executed;
  the planned date is before the reference date and no execution is recorded.
* "Welche Lieferanten haben die meisten Ausnahmen?" → Grünfeld Metallhandel GmbH (22 of 22 invoices),
  Freese IT-Service e.K. (21 of 21), Alpen Meccanica S.p.A. (15 of 15), …
* "Wurde meine Rechnung RE-2025-00852 bereits bezahlt?" → two invoices carry this number (INV-000001,
  INV-000440); the chatbot asks which one is meant.

## 7. Limitations

Rule-based intent recognition and entity extraction cover the documented question types, not open
conversation. The synthetic data has clean, consistent statuses; real ERP data would need more status mappings
(e.g. partial payments, credit notes). Context handling is deliberately shallow (one invoice, one supplier).
