# TransmutIQ — Business Impact Report

> **Disclosure.** NordWerk GmbH is a **fictional** company. Every number below comes from **synthetic data**
> (seed 42) and from **documented assumptions**. Agent decisions are **simulated**: nothing was approved, paid or
> sent. The results show how TransmutIQ measures impact. They do **not** describe the real-world performance of
> any company.

**Source of the figures.** The Stage 8 simulation engine (`src/transmutiq/simulation/`, methodology version 8.0.0)
was run on the offline demo warehouse on **2026-12-01**: `python scripts/run_demo.py`, then
`python scripts/generate_business_impact_report.py`.

| Reproducibility field | Value |
|---|---|
| Invoice population / period | 720 invoices · 18 months (40 per month) |
| Configuration | Stage 4-based defaults, config hash `412c4bdf9fc24b0d` |
| Metrics signature | `09cad5ac50dfd810`. Identical on Python 3.13 (main workspace) and on a fresh clone with Python 3.11 and regenerated data |
| Machine-readable output | [`docs/business_impact/metrics.json`](business_impact/metrics.json) · [`components.csv`](business_impact/components.csv) · [`volume_sensitivity.csv`](business_impact/volume_sensitivity.csv) |
| Full method | [`docs/methodology/BUSINESS_IMPACT_SIMULATION_METHODOLOGY.md`](methodology/BUSINESS_IMPACT_SIMULATION_METHODOLOGY.md) |

Each metric has a **basis**:

- **measured**: counted directly from operational records or agent outputs;
- **derived**: arithmetic on measured values plus a documented rule (for example, what counts as "touchless");
- **estimated**: depends on assumed minutes, cost rates or factors.

## 1. Baseline vs assisted processing

| Metric | Baseline (manual) | TransmutIQ-assisted | Change | Basis |
|---|---|---|---|---|
| Automation rate (touchless invoices) | 0.3 % | 29.2 % | +28.9 pp | measured → derived |
| Agent straight-through rate (`APPROVE_SIMULATED`) | — | 72.2 % | — | measured (simulated decisions) |
| Human intervention rate | 99.7 % | 70.8 % | −28.9 pp | measured → derived |
| Average manual handling time per invoice | 27.7 min | 9.2 min | −67.0 % | estimated |
| Manual hours, observed 18 months | 349.8 h | 124.2 h | −225.6 h | estimated |
| Hours saved per year | — | 150.4 h | 0.09 FTE | estimated |
| Average cycle time, receipt → posting | 150.9 h | 72.6 h | −51.9 % | measured → estimated |
| Processing accuracy (invoices without a downstream payment problem) | 93.5 % | 99.3 % | +5.8 pp | measured → derived |

Why is the automation rate (29.2 %) lower than the straight-through rate (72.2 %)? Every PDF or scanned invoice
still needs a field check by a person under the default assumption (`pdf_capture_requires_verification = true`).
Only structured invoices that the agent approves count as touchless.

## 2. Control effectiveness (measured)

| Metric | Value |
|---|---|
| Invoices with exceptions recorded by AP (baseline) | 99 |
| Duplicate invoices **paid** in the baseline | 6 |
| Invoices routed to human review by the agent | 200 |
| Exceptions escalated to a human (`ESCALATE_TO_HUMAN`) | 55 |
| Duplicate invoices detected | 15 |
| VAT discrepancies detected | 27 |
| PO / goods-receipt / three-way matching discrepancies | 78 |
| IBAN / bank-detail anomalies | 56 |

![Detection counts](business_impact/02_detection_counts.png)

The agent flags far more invoices (200) than the AP team recorded as exceptions (99). Its rules are strict by
design: anything it cannot verify goes to a person. Its precision and recall against the evaluation labels are
measured separately by `scripts/evaluate_exception_agent.py`
(see [EXCEPTION_DETECTION_METHODOLOGY](methodology/EXCEPTION_DETECTION_METHODOLOGY.md)). The synthetic errors
are clean, so the detection figures are optimistic.

## 3. Where the hours go

![Manual hours by component](business_impact/01_manual_hours_by_component.png)

| Work component | Baseline h | Assisted h | Saved h |
|---|---|---|---|
| Invoice capture & supplier identification | 73.6 | 13.4 | 60.3 |
| Validation, PO & goods-receipt matching / agent review | 167.8 | 41.8 | 126.0 |
| Exception handling | 54.0 | 32.4 | 21.6 |
| Supplier correspondence | 33.2 | 21.4 | 11.8 |
| Status inquiries | 12.0 | 6.0 | 6.0 |
| Approval administration (unchanged) | 9.2 | 9.2 | 0.0 |
| **Total (observed 18 months)** | **349.8** | **124.2** | **225.6** |

## 4. Financial view (estimates)

| Item | EUR | Notes |
|---|---|---|
| Hourly labour cost | 45.00 | Stage 4 assumption |
| Value of released capacity per year | 6,768 | 150.4 h × EUR 45. This is capacity, **not cash** |
| Realizable savings per year | 3,384 | Capacity value × realizable-savings factor 0.5 |
| Recurring cost per year | 20,500 | OPP-01 to OPP-07 (the opportunities implemented in Stages 5–7) |
| Implementation cost | 118,000 | OPP-01 to OPP-07. The Stage 4 portfolio of 8 opportunities totals EUR 130,000 because it includes approval routing (OPP-08), which is not implemented |
| **Net annual benefit** | **−17,116** | Realizable savings − recurring cost |
| ROI, first year | −114.5 % | (net annual benefit − implementation cost) / implementation cost |
| ROI, 3 years | −143.5 % | Same formula over 36 months |
| Payback period | none | Net annual benefit is negative |
| Potential cost avoidance (duplicates flagged before payment) | 33,171 per year | Shown separately, **not** included in savings or ROI |

![Annual financials](business_impact/03_annual_financials.png)

**Separation of benefit types.**

- *Potential capacity released* (EUR 6,768) is time freed up, not money saved.
- *Realizable financial benefit* (EUR 3,384) applies the 0.5 factor, because freed time only turns into savings
  when work is actually redeployed.
- *Cost avoidance* (EUR 33,171) depends on duplicates that would otherwise have been paid and recovered late, so
  it is reported but never added to the ROI.

## 5. Volume sensitivity

At NordWerk's measured volume of 40 invoices per month, the automation does not pay back. The engine scales the
measured workload to show when it would. This is hypothetical scaling of the same invoice mix.

| Invoices / month | Realizable savings / year | Net annual benefit | ROI year 1 | Payback |
|---|---|---|---|---|
| 40 (measured) | 3,384 | −17,116 | −114.5 % | none |
| 200 | 16,920 | −3,580 | −103.0 % | none |
| 400 | 33,840 | 13,340 | −88.7 % | 106 months |
| 600 | 50,760 | 30,260 | −74.4 % | 47 months |
| 708 | 59,897 | 39,397 | −66.6 % | 36 months |
| 1,000 | 84,600 | 64,100 | −45.7 % | 22 months |

![Volume sensitivity](business_impact/04_volume_sensitivity.png)

The engine reports **about 707 invoices per month** as the volume at which payback falls within the 36-month horizon.

## 6. Synthetic assumptions

From the Stage 4 catalogue and the Stage 8 configuration; all can be edited on the Business Impact page or with
`python scripts/run_simulation.py --config FILE`.

| Assumption | Default |
|---|---|
| Minutes per manual unit | Registration 6, supplier lookup 2, validation 8, PO match 5, GR match 4, exception 20, e-mail 12, inquiry 10, approval admin 10 |
| Review minutes (flag / escalate / reject) | 10 / 20 / 5 |
| Field check for PDF / scan | 1.5 / 3 min (every PDF is checked) |
| Exception-effort reduction · draft-assisted e-mail reduction · chatbot deflection | 40 % · 50 % · 50 % |
| Assisted cycle time | 0.5 h automated processing + 24 h review queue for reviewed invoices |
| Labour cost · realizable-savings factor | EUR 45/h · 0.5 |
| Implementation · recurring cost | EUR 118,000 · EUR 20,500 per year |

## 7. Interpretation and limits

- **Honest result:** the business case is **negative** at the measured volume. The value of TransmutIQ for a
  company of this size lies in **control quality**: 6 duplicates were paid in the baseline, while the agent flagged
  15 duplicates and 56 bank-detail anomalies before payment. Labour savings alone do not justify it.
- Detection and accuracy use clean synthetic errors and are optimistic. Real invoices would produce more false
  positives and more review time.
- "Processing accuracy" is an operational proxy (no downstream payment problem), not an audited error rate.
- The cycle-time estimate assumes a 24-hour review queue. Approval waiting time, the largest real delay, is not
  changed because approval routing (OPP-08) is not implemented.
- The cost figures are planning assumptions, not quotes.
