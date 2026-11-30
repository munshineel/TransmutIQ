# Process discovery methodology (Stage 3)

> All data describes the fictional company NordWerk GmbH and is synthetic. Figures quoted here come from
> the reference mock run on 2026-11-30 (`python scripts/run_process_discovery.py --mock`, seed-42 data)
> unless stated otherwise. They describe the synthetic event log, not a real AP department.

The guiding rule: every number and every map must trace back to recorded events or to text that a
communication actually contains. Where the evidence is weak, the event is kept and labelled, not
mined; where an event is missing, that is reported as an indicator, not as a fact.

## 1. Event extraction

**Inputs.** The 7,584 recorded process events in `silver.process_events` (the system of record), and the 675
e-mails and 160 support tickets in Silver. Records are read in id order; their text is never modified.

**What is extracted.** For each communication, the extractor returns the accounts-payable events the text
supports, from a closed list of 26 communication activities (for example *Invoice received*, *Supplier
contacted*, *Clarification received*, *Goods receipt requested/confirmed*, *Approval reminder sent*,
*Approval escalated*, *Approval delay reported*, *Payment status requested/provided*, *Payment reminder
received*, *Payment failure reported*, *E-invoice import error reported/resolved*, *Supplier master data
change requested/updated*). A communication with no AP event (for example an access request) yields none.
Each candidate carries a verbatim evidence quote, a confidence, an outcome, an optional exception category,
the invoice or PO number exactly as written, and a timestamp basis (section 2).

**Two extractors, one contract.** Groq (`openai/gpt-oss-120b`, strict JSON schema, temperature 0) and the
deterministic rules (mock mode) both return the same Pydantic `EventCandidate` model, and both outputs go
through the same resolution and validation. The method is recorded on every event.

**Resolution against operational records** (`resolve_candidates`, never inventive):

* *Case link*: the communication system's own invoice link first; otherwise the invoice number quoted in the
  text, matched exactly (after the same normalisation Silver uses) and restricted to the record's supplier.
  Unknown or ambiguous numbers leave the event without a case (it is then rejected, with the reason). A quoted
  number that contradicts the system link keeps the link and adds the warning `invoice_reference_conflict`.
* *People*: inbound supplier e-mails are performed by the supplier; ticket resolutions by the assigned employee;
  internal and outbound mails by the sender, if the name matches exactly one employee.
* *Evidence guard*: if the evidence is not a verbatim substring of the record (whitespace-insensitive), the
  event gets `evidence_not_verbatim` and its confidence is capped at 0.5, which keeps it out of mining.

**Plausibility checks without labels.** The extractor never sees the record's mailbox or service-desk
category. Afterwards, `category_consistency` checks whether the extracted activities fit that category (for
example a "payment status enquiry" mail should yield *Payment status requested*). In Groq runs, the rules run
on the same records and `compare_methods` reports per-record agreement. Both are plausibility checks, not
accuracy against labels.

## 2. Timestamp interpretation

No timestamp is ever invented. The extractor states *how* the text relates to time, and the code decides the
timestamp:

| Basis (extractor) | Resolved timestamp | `timestamp_quality` | Mined? |
|---|---|---|---|
| operational process event | recorded time | `recorded` | yes |
| `communication_time`: the event *is* this message or ticket being created | record timestamp (`sent_at` / `created_at`) | `source_record` | yes |
| `stated_in_text` with date and time | that date and time, if the date is written in the text | `explicit_datetime` | yes |
| `stated_in_text` with a date only | `event_date` only, no timestamp | `explicit_date` | no |
| `resolution_recorded`: the documented ticket resolution | upper bound = ticket `closed_at` | `upper_bound` | no |
| `not_stated`: an earlier event without a time | upper bound = record timestamp | `upper_bound` | no |
| any basis whose time cannot be established | none | `unknown` | no |

Two safeguards: a stated date that does not appear in the text becomes `unknown` (and confidence is capped at
0.5); a stated date after the communication is a plan, not an observed event, and becomes `unknown`. An
e-mail's send time is therefore used only when the e-mail itself is the event; the date of an event described
in its body is never replaced by the send time.

Reference mock run: 7,584 recorded, 812 source-record, 55 explicit-date and 127 upper-bound timestamps.

## 3. Validation and mining eligibility

Statuses (nothing is deleted):

* **rejected**: unknown activity, no case, missing or invalid precise timestamp, confidence below 0.3;
* **duplicate_candidate**: same case, same business event as a higher-priority event (operational records
  first, then the earlier time, then the smaller id) within 120 minutes; date-only events on the same date;
  upper-bound events in the 30 days up to the bound. *Goods receipt requested* ≈ *Internal clarification
  requested* and *Goods receipt confirmed* ≈ *Clarification received* count as the same business event;
* **accepted_with_warnings**: valid with a warning (imprecise timestamp, confidence 0.3 to 0.6, reference
  conflict, after the snapshot date, more than 2 hours before the case's recorded receipt);
* **accepted**.

An event is mined only if it is accepted (with or without warnings), has a case, a precise timestamp and
confidence ≥ 0.6. Reference mock run: 994 extracted events from 835 records; 125 accepted, 27 accepted with
warnings, 672 duplicate candidates (most extracted events restate a recorded event), 170 rejected (no case,
for example access requests and general VAT questions not tied to an invoice). 127 extracted events entered
the mining log, adding activities the operational systems do not record: *Payment status requested* (37),
*Payment status provided* (35), *E-invoice import error reported* (16), *Payment reminder received* (13),
*Approval delay reported* (12), *Duplicate invoice notified* (8), *Payment failure reported* (6). Mining log:
7,711 events, 720 cases, 27 activities.

**Approval levels.** NordWerk approves larger invoices in up to three sequential levels. The level is read
from the event text ("Stufe 2") and repeats are counted per level, so a level-2 request after level 1 is policy,
not rework.

## 4. Process discovery

pm4py runs on the mining log (stable order: case, timestamp, source priority, event id). The log is first
diagnosed (at least two cases and two activities, no missing timestamps); an unsuitable log is reported, never
modelled. Algorithms: frequency DFG, performance DFG, variants, Inductive Miner (infrequent, noise threshold
0.2) to a process tree, conversion to a Petri net, and token-based replay fitness and precision.

Reference mock run: 79 DFG edges, 84 variants; Petri net with 35 places, 51 transitions (26 visible), 110 arcs;
token-based replay log fitness 0.9855, 76.8% of traces fit perfectly, precision 0.297. The low precision means
the noise-filtered model allows more behaviour than observed (typical of Inductive Miner on logs with optional
communication events); the DFG maps are the more faithful picture of what happened.

## 5. Process variants

A variant is the exact ordered activity sequence of a case (`gold.process_variants`). Variants are ranked by
case count, then by sequence text, so ids (V001, …) are reproducible. A variant is *unusual* if it covers fewer
than 1% of cases; flags mark variants with a repeated activity (rework), an exception, or an extracted event.
The SQL variants must reconcile exactly with `pm4py.get_variants` (checked every run).

Reference mock run: 84 variants. V001 covers 277 cases (38.5%), V002 160 (22.2%), V003 60 (8.3%); 74 variants
are unusual, 37 involve rework and 54 involve an exception.

## 6. Activity frequency

`gold.process_activity_statistics` gives per activity the event count, cases, events per case, repeats, the
split by source (operational, e-mail, ticket) and performer type, and the elapsed time since the previous event.
Breakdowns by month, department (and performer type), outcome and supplier category are separate tables.
Reference mock run: *Invoice validated* 806 events in 717 cases (repeats), *Invoice registered* 734, *Invoice
received* 720, *Approval requested* 548 events in 383 cases (multi-level approvals).

## 7. Waiting-time calculations

Events are instantaneous (no start/complete lifecycle), so **active processing time is not observable**. All
durations are **observed elapsed time** between two recorded events; the summary table says so
(`measure = 'observed_elapsed_hours'`, `processing_time_observable = FALSE`).

For each lifecycle segment (`gold.process_waiting_times`), the elapsed time runs from the first start event of
a case to the first end event at or after it. A case with a start but no end event is kept as a *missing
observation*, never imputed. Segments and reference results (median / P90 hours, share over 72 h):

| Segment | Observed (missing) | Median | P90 | > 72 h |
|---|---|---:|---:|---:|
| Invoice received → registered | 718 (2) | 23.2 | 71.6 | 7.1% |
| Registered → validated | 717 (1) | 20.1 | 66.0 | 3.4% |
| Validated → approval requested | 383 (334) | 5.2 | 171.3 | 17.2% |
| Approval requested → completed | 381 (2) | 20.3 | 77.2 | 14.7% |
| Approval completed → posted | 376 (5) | 24.6 | 88.9 | 13.8% |
| Posted → payment completed | 681 (19) | 530.7 | 1,200.9 | 94.6% |
| Received → payment completed (end to end) | 681 (39) | 665.9 | 1,363.5 | 100% |

None of the 334 cases without an approval request has an approval record in `silver.approvals` (checked), so
these invoices did not go through approval at all: the count is of absent events, not of failures.

## 8. Bottleneck definitions

Bottlenecks are scored, not eyeballed (`gold.process_bottlenecks`, every directly-follows transition and every
segment). Indicators, with thresholds passed as SQL variables from `DiscoveryOptions` and written to the run
summary:

* `sufficient_volume`: affected cases ≥ 20;
* `long_median`: median elapsed time ≥ 48 h;
* `long_tail`: 90th percentile ≥ 120 h;
* `high_exceedance`: share of observations above 72 h ≥ 25%;
* `term_driven_wait`: a payment step where ≥ 90% of payments are made on or before the invoice due date. The
  wait is then scheduled by payment terms, not caused by a backlog;
* **`is_bottleneck` = sufficient_volume AND (long_median OR (long_tail AND high_exceedance)) AND NOT
  term_driven_wait**, ranked by total elapsed case-hours (cases × elapsed time).

Reference mock run, 3 bottlenecks: (1) *Payment scheduled → Payment status requested* (28 cases, median 589 h):
suppliers chase payment of scheduled invoices; (2) *Supplier contacted → Clarification received* (68 cases,
median 171 h, 90% over 72 h): waiting for supplier answers; (3) *Approval requested → Approval reminder sent*
(24 cases, 120 h): approvals that needed a reminder. *Posted → payment* (median 531 h) is long but
term-driven (96.3% paid by the due date) and therefore not a bottleneck.

Related tables: `gold.process_approval_delays` (each completed approval paired with its request of the same
level; reference medians 20.3 h, 17.0 h, 20.6 h for levels 1 to 3), `gold.process_approval_backlog_monthly`
(open approval requests at each month end), `gold.process_exception_delays` (case throughput per exception
category against cases without exceptions; for example cases with an overdue-payment reminder take a median
494 h longer).

## 9. Rework definitions

Rework is an activity that occurs again in the same case (`activity_occurrence > 1`, per approval level for
approvals), grouped into categories: repeated validation, registration, supplier clarification, approval
request, PO matching, invoice correction, exception handling and payment enquiry
(`vocabulary.REWORK_CATEGORIES`, mirrored in `06_rework.sql` and tested). Loops are self-loops (A → A) or
loop-backs into an activity already seen in the case.

Reference mock run: repeated validation in 89 cases (12.4%), repeated registration in 16 (2.2%). Main loops:
*Invoice corrected → Invoice validated* (53 cases), *Clarification received → Invoice validated* (35),
*E-invoice import error reported → Invoice registered* (14). Department-level rework is in
`gold.process_rework_department`.

## 10. Process deviations

`gold.process_deviations` reports two classes:

* **observable_deviation**: the recorded sequence itself shows the pattern: approval before validation, payment
  without prior posting, posting without prior validation, activity after payment, repeated exception handling
  (≥ 2), repeated supplier contact (≥ 2), unusually long gap (> 240 h and above the transition's own 95th
  percentile), supplier payment chase, approval escalation, case not started by *Invoice received*;
* **missing_event_indicator**: an expected event is absent, for example no payment or rejection by the snapshot
  date. The activity may have happened outside the recorded systems, so this is an indicator, not proof.

Reference mock run: long gaps in 49 cases, supplier payment chases in 49, no end event at snapshot in 27,
approval escalations in 19. The other seven checks found no case in the synthetic log.

## 11. Discovery quality

Every run writes `gold.process_discovery_quality` (30 metrics), `reports/discovery_quality_report.md` and
38 technical checks (`discovery.quality_checks`): one row per grain for all 25 Gold tables, every Silver event
kept, mining log = eligible events, mined events have case and precise time, nothing rejected or duplicate is
mined, extraction provenance complete, one extraction log row per record, pm4py variants and transitions
reconcile with SQL, waits non-negative, case counts reconcile, variant shares sum to one, no label columns,
portable column types. Any failure fails the run.

Observed versus inferred: recorded and source-record times are observed; explicit dates are stated; upper
bounds and unknown times are not used for timing. Case links by quoted invoice number are inferred and flagged
(`case_link_method`).

**Live Groq sample (2026-11-30, `--groq --limit 40 --llm-min-interval 20`).** 40 records (18 e-mails, 22
tickets, stratified sample), 37 with events, 3 without, 0 failed, 0 retries; 54 events; 69,023 prompt and
23,008 completion tokens; about 80 s of model latency (the run took 13 minutes because of pacing for the free
tier). Groq and the rules produced identical activity sets for 33 of 40 records (82.5%); 51 activities were
found by both, 3 only by Groq, 7 only by the rules. Category consistency 39 of 40. No evidence quote failed the
verbatim check. These numbers are from one bounded sample and are not a full-dataset accuracy figure.

## 12. Synthetic data limitations

* The correspondence was generated from templates, so wording is less varied than real mail; the deterministic
  rules exploit that, which is why mock mode reaches complete category consistency by construction.
* Process timings follow the Stage 1 simulation parameters; bottlenecks reflect those parameters.
* The log has no lifecycle transitions or resource calendars, so working time, queue time versus touch time and
  utilisation cannot be separated.
* Ground truth exists for evaluation in later stages; Stage 3 does not use it, so no precision or recall of the
  discovered findings is claimed here.
