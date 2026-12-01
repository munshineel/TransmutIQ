# Business impact simulation methodology (Stage 8)

> Fictional company, synthetic data. The simulation compares the **same** NordWerk invoice workload under two
> scenarios. Measured facts come from the warehouse; everything that depends on handling minutes, labour cost or
> TransmutIQ's effect is an **estimate** and is labelled as such. Results do not describe a real business.

Code: `src/transmutiq/simulation/` (`config.py`, `inputs.py`, `engine.py`, `store.py`, `cli.py`).
CLI: `python scripts/run_simulation.py`. Application: page *Business Impact*.

## 1. Inputs

| Input | Source | Basis |
|---|---|---|
| Invoice population (720), formats, amounts, dates, payment facts, duplicate links | `gold.fact_invoice` | measured |
| Manual touches per invoice: registrations, supplier lookups, validation passes, PO / goods-receipt matches, exception events (`Exception detected`, `Invoice corrected`, `Internal clarification requested`) | `silver.process_events` where `is_manual` | measured |
| Supplier correspondence e-mails per invoice (7 clarification categories, inbound/outbound) | `silver.emails` | measured |
| Status inquiries per invoice (payment-status / overdue e-mails, payment-status / blocked-invoice tickets) | `silver.emails`, `silver.support_tickets` | measured |
| Unlinked inquiries / correspondence, approval reminders and approval-workflow tickets | same | measured |
| Elapsed hours per lifecycle step | `gold.invoice_processing_times` | measured |
| Downstream payment problems (returned, amount differs, reused reference) | `silver.payments` | measured |
| Latest simulated decision, finding groups, pre-payment blocking findings, e-mail drafts | Stage 6 `exception_agent.*` | measured (agent output) |
| Months observed (18) | distinct months of process events | measured |

The same definitions as the Stage 4 effort pools are used, so Stage 4 and Stage 8 count the same work. Labels in
`data/ground_truth/` are never read (read-only connection with file access disabled; tested).

## 2. Assumptions (defaults)

Inherited from Stage 4 (`transmutiq.prioritization.catalogue`): minutes per unit — registration 6, supplier
lookup 2, validation 8, PO match 5, goods-receipt match 4, exception event 20, supplier e-mail 12, status inquiry 10,
approval admin item 10; hourly labour cost EUR 45; realizable-savings factor 0.5; productive hours per FTE 1,600;
payback horizon 36 months; implementation cost EUR 118,000 and recurring cost EUR 20,500 per year (sum of the
in-scope opportunities OPP-01 to OPP-07; OPP-08 approval routing is outside the roadmap).

Assisted-processing assumptions (new in Stage 8, editable):

| Parameter | Default | Meaning |
|---|---:|---|
| `review_minutes_flag / _escalate / _reject` | 10 / 20 / 5 | human review per agent decision type |
| `pdf_verification_minutes` / `scan_verification_minutes` | 1.5 / 3 | field check of extracted PDF / OCR data |
| `pdf_capture_requires_verification` | true | conservative: every PDF/scan is checked |
| `exception_effort_reduction` | 0.4 | share of exception-handling time saved by findings and evidence |
| `draft_time_reduction` | 0.5 | e-mail time saved where an agent draft exists |
| `chatbot_deflection_share` | 0.5 | status inquiries answered without AP staff |
| `automated_processing_hours` / `review_queue_hours` | 0.5 / 24 | elapsed time of automated steps / waiting for review |
| `volume_multiplier` | 1.0 | hypothetical scaling (results above 1 are hypothetical) |

## 3. Scenario logic (per invoice)

**Baseline** manual minutes = Σ recorded manual units × minutes per unit (capture, validation & matching,
exceptions, correspondence, inquiries).

**Assisted** manual minutes:

* capture: 0 for XRechnung / ZUGFeRD; PDF or scan field-check minutes otherwise;
* validation & matching: 0 if the agent recommends approval, otherwise the review minutes of its decision (an
  invoice without an assessment is treated as flagged);
* exceptions: baseline exception minutes × (1 − exception effort reduction);
* correspondence: baseline minutes × (1 − draft reduction) if a draft exists, else unchanged;
* inquiries: baseline minutes × (1 − chatbot deflection).

Approval administration and approvers' decisions are **unchanged** (no saving claimed); payment preparation is a
system step in the data and is not modelled in either scenario.

**Touchless** (no manual intervention) = no capture, review, exception or correspondence minutes. Status inquiries
are supplier-driven and do not make an invoice "manual".

**Cycle time receipt → posting**: baseline = observed receipt→registration + registration→validation +
validation→posting (invoices with all three timestamps). Assisted = automated hours (+ review queue hours if
reviewed) + the observed validation→posting time (approvals and posting stay as they were).

**Downstream problem** = returned payment, payment amount differs, reused payment reference, or a duplicate that was
paid. It counts as **prevented** only if the agent did not recommend approval *and* raised a blocking finding from a
pre-payment control (payment-history and anomaly findings are excluded because they look at payments made after
the invoice).

## 4. Metric definitions

| Metric | Formula | Basis |
|---|---|---|
| Automation rate | touchless invoices / total × 100 | baseline measured, assisted derived |
| Agent straight-through rate | `APPROVE_SIMULATED` / total × 100 | measured |
| Human intervention rate | invoices with manual intervention / total × 100 | baseline measured, assisted derived |
| Manual hours | Σ minutes / 60 (observed period, incl. unlinked work) | estimated |
| Hours saved | baseline manual hours − assisted manual hours | estimated |
| Hours saved per year | hours saved × 12 / months observed × volume multiplier | estimated |
| Handling time reduction | (baseline − assisted average minutes per invoice) / baseline × 100 | estimated |
| Processing time reduction | (baseline − assisted average cycle hours) / baseline × 100 | estimated (baseline measured) |
| Duplicates / VAT errors / matching discrepancies / IBAN anomalies detected | invoices with the corresponding Stage 6 finding group | measured |
| Exceptions escalated | `ESCALATE_TO_HUMAN` decisions | measured |
| Processing accuracy | invoices without a downstream problem / total × 100 (assisted: prevented problems count as resolved) | baseline measured, assisted derived |
| Capacity value | hours saved per year × hourly labour cost (capacity, **not** cash) | estimated |
| Realizable savings | capacity value × realizable-savings factor | estimated |
| Potential cost avoidance | annualised gross value of baseline-paid duplicates the agent flags (**not** in savings or ROI) | estimated |
| Net annual benefit | realizable savings − recurring cost | estimated |
| ROI (first year) | (realizable − recurring − implementation) / implementation × 100 (Stage 4 formula) | estimated |
| ROI (3 years) | (3 × net annual benefit − implementation) / implementation × 100 | estimated |
| Payback | implementation / (net annual benefit / 12); none if net ≤ 0; 0 if no implementation cost | estimated |
| Break-even volume | invoices/month at which net benefit repays implementation within the horizon | estimated |

No double counting: each manual minute belongs to exactly one component, invoice-level and unlinked work are added
once, and the component sums equal the totals (tested). Detected exceptions are never counted as prevented losses.

## 5. Results on the synthetic dataset (default configuration, run `SIM-…-6C99EF`)

| Metric | Baseline | Assisted |
|---|---:|---:|
| Automation rate | 0.3 % (measured) | 29.2 % (derived) |
| Agent straight-through rate | — | 72.2 % (measured) |
| Human intervention rate | 99.7 % | 70.8 % |
| Manual hours, 18 months | 349.8 h | 124.2 h |
| Average handling time per invoice | 27.7 min | 9.2 min (−67 %) |
| Average cycle time receipt → posting | 150.9 h (measured) | 72.6 h (−52 %) |
| Processing accuracy | 93.5 % | 99.3 % |

Measured detection (Stage 6): 15 duplicate invoices, 27 VAT errors, 78 matching discrepancies, 56 IBAN anomalies,
55 escalations, 200 invoices routed to review; in the baseline 99 invoices had recorded exceptions and 6 duplicates
were paid. Estimates: **150 hours saved per year (0.09 FTE)**, capacity value EUR 6,768, realizable savings
EUR 3,384 per year, net annual benefit −EUR 17,116, ROI −115 % (first year) / −144 % (3 years), **no payback**.
Payback within 36 months would need about **707 invoices per month** (NordWerk: 40). Potential cost avoidance from
flagged paid duplicates: EUR 33,171 per year — shown separately, not counted.

**Interpretation.** At NordWerk's volume the labour case does not pay back the Stage 4 implementation cost
(consistent with the Stage 4 result). The measurable value is control quality and speed: fewer manual touches,
shorter cycle time, and duplicates, bank-detail and VAT issues stopped before payment.

## 6. Reproducibility and persistence

The same warehouse content (dataset fingerprint) and configuration (config hash) always produce the same metrics
(metrics signature; tested). A run is saved only on an explicit action and appended to schema `simulation`
(`simulation_runs`, `simulation_metrics`, `simulation_components`, `simulation_monthly`,
`simulation_invoice_results`) and `exports/simulation/<id>.json`; an existing run ID is refused, nothing is
overwritten. Metadata: simulation ID, timestamp, source database, invoice population, months, agent run, full
configuration JSON (assumptions), methodology version, dataset fingerprint, metrics signature.

## 7. Limitations

Handling minutes and TransmutIQ's effects are planning assumptions, not time studies. The synthetic data is clean
and the agent rules were designed for its error types, so detection and accuracy figures are optimistic. Elapsed
times are observed timestamps, not active work. Implementation costs are illustrative Stage 4 estimates. The
volume sensitivity scales the measured mix linearly. Not a forecast for a real company.
