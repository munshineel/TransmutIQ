# Automation opportunity scoring methodology (Stage 4)

> **Synthetic data.** NordWerk GmbH is a fictional company and all data is synthetic. Every score and
> financial figure in TransmutIQ is a model estimate computed from measured synthetic volumes and the
> documented assumptions below. None of it is an achieved saving or a real company's ROI.

This document describes how TransmutIQ turns the Stage 2 warehouse and the Stage 3 process-discovery
outputs into a ranked automation backlog and a financial business case. The results for the synthetic
dataset are in [docs/business_case.md](../business_case.md).

* Code: `src/transmutiq/prioritization/` (`config`, `catalogue`, `evidence`, `scoring`, `financials`,
  `pipeline`, `exports`, `cli`)
* SQL: `sql/prioritization/01_metric_library.sql` … `05_sensitivity.sql`
* Run: `python scripts/run_prioritization.py` (after `run_data_pipeline.py --full-refresh` and
  `run_process_discovery.py --mock`)
* Decisions: ADR-037 to ADR-043 in [DECISIONS.md](../../DECISIONS.md)

## 1. Overview

```
 Stage 2 Gold + Silver ─┐                       ┌─ configuration (assumptions, JSON) ─┐
 Stage 3 process_*  ────┼─▶ 01_metric_library ──┤                                     │
                        │   (measured metrics)  └─▶ Python: effort pools, financials, ┘
                        │                            dimension inputs, scores,
                        │                            sensitivity → schema prioritization
                        └────────────────────────▶ 02–05 SQL: ranking, tiers, recommendations,
                                                    ROI, payback, portfolio, assumptions → gold.automation_*
                                                    → 27 checks → CSV / Parquet / Power BI exports
```

Two kinds of input are kept apart everywhere:

| Kind | Where it comes from | Examples | Label in the outputs |
|---|---|---|---|
| **Measured** | counted by SQL from the warehouse | invoices per month, manual events, error and rework rates, standardisation shares, exception mix, bottleneck case-hours | `measured` |
| **Derived** | measured volume × assumed handling minutes | current manual hours per month | `derived` |
| **Estimated** | configuration (expert / planning assumption) | handling minutes, automation shares, feasibility, complexity, costs, labour cost, realizable factor | `estimated` / `assumption` |
| **Missing** | no evidence defined or available | error rate of supplier correspondence | `missing` |

Ground-truth labels are never read. The metric library uses only operational and analytical tables
(Silver flags, Gold exceptions, process events, Stage 3 event log and bottlenecks); tests prove that no
file in the label folder is opened and that no label column, table or identifier reaches a Stage 4
table or export.

## 2. Opportunity catalogue

The catalogue is configuration (`transmutiq.prioritization.catalogue`), validated by Pydantic. Each
opportunity references measured evidence by **metric key** and holds only assumptions as numbers. Add or
change opportunities by editing a JSON file (`--write-default-config cfg.json`, edit, `--config cfg.json`);
no code change is needed.

| ID | Opportunity | Scope | Built in |
|---|---|---|---|
| OPP-01 | Invoice data extraction | capture of header/line data and supplier identification from XRechnung, ZUGFeRD, PDF and scans | Stage 5 |
| OPP-02 | Duplicate invoice detection | duplicate invoices and payment references before posting/payment | Stage 6 |
| OPP-03 | Purchase order matching | two-way match of invoices and lines to POs with tolerances | Stage 6 |
| OPP-04 | Goods receipt matching | quantity match to goods receipts (three-way match) for goods POs | Stage 6 |
| OPP-05 | VAT validation | VAT ID, rate and amount checks | Stage 6 |
| OPP-06 | Supplier communication | LLM-drafted clarification e-mails, reviewed and sent by a person | Stage 6 |
| OPP-07 | Invoice status inquiries | status answers from parameterised read-only lookups | Stage 7 |
| OPP-08 | Approval routing | routing, reminders and escalation by rules; approvers still decide | later (workflow) |

Per opportunity the catalogue defines: the volume, error, rework and standardisation metric keys, the
Stage 3 process steps it relieves (`bottleneck_items`), the effort pools it claims (§5), the automation
share, feasibility (1–5) and its confidence, complexity (1–5), implementation cost and recurring cost,
and free-text notes on the assumptions.

## 3. Measured evidence: `gold.automation_metric_library`

One row per metric key with value, unit, numerator, denominator, source tables and definition. Rates
use **all invoices** as the common denominator so that they compare across opportunities.

| Group | Metrics (keys abbreviated) | Source |
|---|---|---|
| period | `months_observed` (distinct months with process events) | silver.process_events |
| volume | invoices, PO invoices, goods-PO invoices, approval invoices, supplier correspondence e-mails, status inquiries, approval admin items — all per month | gold.fact_invoice, silver.invoice_validation, silver.emails, silver.support_tickets |
| manual touches | manual registration, supplier identification, validation, PO matching, GR matching and exception-handling events per month; manual share of approval requests | silver.process_events (`is_manual`) |
| error rate | invoices with at least one exception in the scope (capture, duplicate, PO, GR, VAT, supplier data, approval, payment) / all invoices | gold.invoice_exceptions (Silver flags, process-event exceptions, holds), e-invoice import errors from gold.process_event_log |
| rework rate | invoices validated more than once **and** with an exception in the scope; repeated registrations; clarification → re-validation loops; repeated status inquiries; approval reminders/escalations | gold.process_event_log (Stage 3, approval levels excluded) |
| standardisation | machine-readable invoice share, rule-checkable duplicate keys, PO reference share, goods receipts available, domestic VAT share, categorised correspondence, invoice-linked inquiries, standard approval path | gold.fact_invoice, silver.invoice_validation, silver.emails, silver.support_tickets |
| exception mix | share of handled process-event exceptions per scope (sums to 1) | gold.invoice_exceptions |
| risk exposure | gross amount of EUR invoices with an exception in the scope (context only; never part of hours, savings or ROI) | gold.invoice_exceptions, gold.fact_invoice |

Exception types are grouped into scopes by a documented `VALUES` mapping at the top of the SQL file.

## 4. Scoring dimensions

| # | Dimension | Raw value | Evidence | Direction | Normalisation (default) |
|---|---|---|---|---|---|
| 1 | Transaction volume | transactions per month (opportunity's volume metric) | measured | higher is better | `minmax_log` |
| 2 | Manual processing time | current manual hours per month (§5) | derived | higher is better | `minmax` |
| 3 | Error rate | share of invoices with an exception in scope | measured | higher is better (more to fix) | `minmax` |
| 4 | Rework rate | share of invoices with rework in scope | measured | higher is better | `minmax` |
| 5 | Bottleneck severity | elapsed case-hours per month in linked steps that Stage 3 flagged as bottlenecks | measured | higher is better | `minmax` |
| 6 | Standardisation | share of transactions on a rule-friendly path | measured | higher is better | `fixed` 0–1 |
| 7 | Automation feasibility | expert estimate 1–5 | estimated | higher is better | `fixed` 1–5 |
| 8 | Implementation complexity | expert estimate 1–5 | estimated | lower is better | `fixed` 1–5, inverted |
| 9 | Implementation cost | one-off cost (EUR) | estimated | lower is better | `minmax`, inverted |

**Bottleneck severity** uses the Stage 3 rule (ADR-036) unchanged: only linked steps with
`is_bottleneck = true` contribute their elapsed case-hours; linked steps that are not bottlenecks
contribute 0 and are listed in the evidence note. An opportunity without any linked step would be
`missing`, not 0.

### 4.1 Normalisation to the common 0–100 scale

* `minmax`: `score = (x − min) / (max − min) × 100` over the evaluated opportunities.
* `minmax_log`: the same on `log10(1 + x)`, so an order-of-magnitude volume gap does not swamp the other
  dimensions.
* `fixed`: `score = (x − lower) / (upper − lower) × 100`, clipped to [0, 100] (natural bounds).
* `lower_is_better` inverts the score (`100 − score`).
* Ties: when every present value is equal a min-max dimension cannot discriminate and all opportunities
  get the tie score (default 50) in both directions.
* Missing values are excluded from min and max and stay missing (§4.3).

Min-max scores are **relative** to the evaluated set: adding or removing an opportunity can move other
scores. Fixed-bound dimensions are absolute.

### 4.2 Weights

Default weights (percent; configurable independently; validated non-negative, finite and summing to
100 % within 1e-6):

| Volume | Manual time | Error | Rework | Bottleneck | Standardisation | Feasibility | Complexity | Cost |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15 | 20 | 10 | 10 | 10 | 10 | 10 | 7.5 | 7.5 |

Manual time and volume carry the most weight because they drive the financial benefit; the evidence
dimensions (error, rework, bottleneck, standardisation) together carry 40 %; the three estimated
dimensions carry 25 %, so measured evidence dominates the ranking.

```
priority_score = Σ_d  effective_weight_d / 100 × score_d          (0–100)
```

### 4.3 Missing metrics

Policy `missing_policy` (default `renormalize`):

* `renormalize`: a missing dimension is excluded and the remaining weights are rescaled to 100 %
  (`effective_weight_pct`). Nothing is imputed. `score_coverage` reports the share of the configured
  weight that had evidence.
* `neutral`: a missing dimension is scored at `neutral_score` (50) and flagged `imputed`.
* `zero`: a missing dimension scores 0 and is flagged `imputed`.

A missing value is never replaced by an invented number. With `renormalize`, an opportunity with a
missing dimension is scored on its remaining evidence; the backlog shows `missing_dimensions` and a
lower evidence confidence so the reader can see it.

### 4.4 Evidence quality and confidence

`evidence_quality = Σ_d weight_d × credit_d / 100` with credit 1 for measured, 0.5 for derived and 0 for
estimated or missing dimensions. Confidence is `high` at ≥ 0.60, `medium` at ≥ 0.40, else `low`
(configurable). With the default weights a fully evidenced opportunity reaches 0.65 (high); one missing
measured dimension of weight 10 gives 0.55 (medium). Separately, each opportunity carries a
**feasibility confidence** (high / medium / low) for its automation-share estimate, used by the scenarios.

### 4.5 Ranking, tiers and recommendations

* `priority_rank = rank() OVER (ORDER BY priority_score DESC)` in SQL (ties share a rank). Python uses the
  same rule; a check fails the run if a higher score ever has a worse rank. No position is assigned by
  hand.
* Tier A: score ≥ 60; tier B: ≥ 40; tier C: below (configurable).
* Recommendation rule (in `02_scoring_backlog.sql`):

| Condition (base scenario) | Recommendation |
|---|---|
| calculation incomplete or score coverage < 50 % | Collect evidence before deciding |
| pays back within horizon, tier A/B | Implement: pays back within horizon |
| pays back within horizon, tier C | Implement opportunistically |
| pays back after the horizon | Plan: pays back after the horizon |
| no payback, tier A | Design now, justify by volume, risk control or shared platform |
| no payback, tier B | Bundle with higher-ranked opportunities |
| no payback, tier C | Defer |

## 5. Manual effort, effort pools and double counting

Event timestamps are instantaneous, so active handling time is **not observable** in the data (Stage 3
reports elapsed waiting time only). Manual hours are therefore derived:

```
pool baseline hours / month = measured units per month × assumed minutes per unit / 60
current manual hours / month (opportunity) = Σ_claimed pools  claimed share × pool baseline hours
```

| Pool | Measured volume | Minutes (assumed) | Claimed by |
|---|---|---:|---|
| P_REGISTRATION | manual *Invoice registered* events | 6 | OPP-01 (100 %) |
| P_SUPPLIER_ID | manual *Supplier identified* events | 2 | OPP-01 (100 %) |
| P_VALIDATION | manual *Invoice validated* events | 8 | OPP-02 (15 %), OPP-05 (30 %); 55 % unclaimed |
| P_PO_MATCHING | manual *PO matched* events | 5 | OPP-03 (100 %) |
| P_GR_MATCHING | manual *Goods receipt matched* events | 4 | OPP-04 (100 %) |
| P_EXCEPTION_HANDLING | manual *Exception detected*, *Invoice corrected*, *Internal clarification requested* | 20 | OPP-01/02/03/04/05 by the **measured** exception mix |
| P_SUPPLIER_CORRESPONDENCE | supplier clarification e-mails (in + out) | 12 | OPP-06 (100 %) |
| P_STATUS_INQUIRY | inbound status/overdue e-mails + status/blocked tickets | 10 | OPP-07 (100 %) |
| P_APPROVAL_ADMIN | approval reminder e-mails + approval-workflow tickets | 10 | OPP-08 (100 %) |

**Double-counting protection.** Every unit of manual work belongs to exactly one pool, and the claimed
shares of a pool may not exceed 100 %:

* assumed shares are validated when the configuration loads (`PrioritizationConfig`);
* measured shares (exception mix) are validated at run time (`DoubleCountingError`);
* the output check `no_double_counting` re-verifies `gold.automation_effort_pool_allocation`.

Overlaps were removed by construction: *Supplier contacted* events describe the same e-mails as the
correspondence pool and are not counted again; payment-status e-mails belong to the inquiry pool, not
the correspondence pool; internal goods-receipt e-mails are part of exception handling. Because claims
partition the pools, portfolio totals are plain sums with no effort counted twice.

## 6. Financial model

All formulas are in `transmutiq.prioritization.financials` and re-checked in SQL by the output checks.

```
effective automation share = min(automation share × scenario multiplier × confidence adjustment, 0.95)
automated (residual) hours / month = current manual hours × (1 − effective automation share)
monthly hours saved                = current manual hours − automated hours
annual hours saved                 = monthly hours saved × 12                       (1) capacity released
capacity released (FTE)            = annual hours saved / 1,600 productive hours
potential cost avoidance           = annual hours saved × hourly labour cost        (2) if all capacity were redeployed
annual gross benefit               = annual hours saved × hourly labour cost × realizable savings factor
                                                                                    (3) realizable financial savings
net annual benefit                 = annual gross benefit − annual recurring cost  (4) net financial benefit
ROI %                              = (gross − recurring − implementation) / implementation × 100
payback months                     = implementation / (net annual benefit / 12)
first-year net benefit             = net annual benefit − implementation
3-year net benefit                 = net annual benefit × 3 − implementation
```

**The four benefit layers are never merged.** Released capacity is hours, not cash; cost avoidance
assumes every released hour is redeployed or not re-hired; only the *realizable* share
(`realizable_savings_factor`, base 0.5) is treated as a financial saving. A check verifies
realizable ≤ cost avoidance for every row.

**ROI convention.** The ROI follows the specified formula, which subtracts the implementation cost from
one year of net benefit: it is a **first-year ROI** (−100 % means the first year recovers nothing beyond
the run cost). The 3-year net benefit and the payback period complement it. With very small benefits
the first-year ROI is not monotonic across scenarios (a larger implementation cost dilutes the recurring
cost in the ratio), so compare scenarios on net annual benefit and payback.

### 6.1 Edge cases

| Situation | Treatment | Status |
|---|---|---|
| implementation cost = 0 | ROI undefined (division by zero); payback 0 if net > 0 | `not_defined_zero_investment`, `immediate` |
| net annual benefit ≤ 0 (benefit does not cover the recurring cost) | payback not computed; investment never recovered at this volume; ROI still computed (negative) | `no_payback` |
| zero transaction volume | 0 hours, 0 benefit, net = −recurring cost | `no_payback` |
| missing handling minutes or automation share | hours and money columns NULL | `missing_labour_estimate` |
| missing implementation or recurring cost | hours computed; ROI and payback NULL | `missing_cost_assumption` |
| missing hourly labour cost | money columns NULL | `missing_labour_estimate` |
| uncertain feasibility | automation share × confidence adjustment (base: low 0.8; conservative: medium 0.85, low 0.6) | noted per row |

### 6.2 Break-even

* **Maximum implementation cost recovered within the horizon** (36 months):
  `max(0, net annual benefit × 36 / 12)`.
* **Break-even volume multiplier**: the factor by which measured volume would have to grow for the
  investment to pay back within the horizon, assuming benefits scale linearly with volume and costs do
  not: `(implementation × 12 / 36 + recurring) / gross benefit`; `break_even_monthly_volume` = multiplier ×
  measured monthly volume.

## 7. Scenarios

Measured volumes are never changed; only assumptions move.

| Parameter | Conservative | Base | Optimistic |
|---|---:|---:|---:|
| handling minutes | × 0.8 | × 1.0 | × 1.2 |
| automation share | × 0.8 | × 1.0 | × 1.1 (cap 0.95) |
| confidence adjustment (high / medium / low) | 1.0 / 0.85 / 0.6 | 1.0 / 1.0 / 0.8 | 1.0 / 1.0 / 1.0 |
| realizable savings factor | 0.3 | 0.5 | 0.7 |
| implementation cost | × 1.3 | × 1.0 | × 0.9 |
| recurring cost | × 1.2 | × 1.0 | × 0.9 |

## 8. Default assumptions and their basis

| Assumption | Value | Basis |
|---|---:|---|
| hourly labour cost | EUR 45 | illustrative fully loaded German AP clerk: ~EUR 52k salary + ~21 % employer contributions + overhead ≈ EUR 72k / ~1,600 h |
| realizable savings factor | 0.5 | half of released capacity assumed convertible to savings (rest is capacity) |
| productive hours per FTE | 1,600 | converts hours to FTE |
| payback horizon / analysis horizon | 36 months / 3 years | common planning horizon for process automation |
| handling minutes per pool | 2–20 | see §5 (typical manual AP handling times; not measured) |
| automation shares | 0.40–0.80 | per opportunity, see catalogue notes |
| implementation costs | EUR 8k–35k | illustrative planning values, not quotes |
| recurring costs | EUR 1.5k–6k / year | illustrative licences, API usage and maintenance |

All values, with their basis text, are published row by row in `gold.automation_scoring_assumptions`.

## 9. Sensitivity analysis

* **Weights** (`gold.automation_weight_sensitivity`): each weight ± 5 points with the other weights
  rescaled proportionally to keep 100 %, plus equal weights (11.1 % each); scores and ranks are recomputed
  from the same evidence, with the rank change against the configured weights.
* **Financial drivers** (`gold.automation_financial_sensitivity`): one-way ± 20 % on hourly labour cost,
  realizable factor, handling minutes, automation share, implementation cost and recurring cost in the base
  scenario; reports the change in net annual benefit, ROI and payback.

## 10. Gold datasets

| Dataset | Grain | Content |
|---|---|---|
| `automation_metric_library` | metric_key | measured metrics with definitions and sources |
| `automation_effort_pool_allocation` | pool_id | pool volume, minutes, baseline hours, claimed / unclaimed share |
| `automation_opportunity_scores` | opportunity × dimension | raw value, evidence type and source, normalised score, weights, contribution |
| `automation_backlog` | opportunity | rank, score, tier, confidence, base business case, recommendation |
| `automation_scenario_analysis` | opportunity × scenario | hours, four benefit layers, costs, ROI, payback, break-even |
| `automation_financial_estimates` | opportunity | base-scenario estimate with separated benefit layers |
| `automation_roi_comparison` | opportunity | ROI and net benefit per scenario side by side, ROI rank |
| `automation_payback_analysis` | opportunity × scenario | payback, status, explanation, break-even cost and volume |
| `automation_portfolio_summary` | scenario | portfolio totals, ROI, payback, modelled AP manual hours |
| `automation_feasibility_assessment` | opportunity | feasibility, confidence, complexity, automation share, standardisation, readiness index |
| `automation_scoring_assumptions` | assumption_id | every configured input with unit, evidence type and basis |
| `automation_weight_sensitivity` | weight scenario × opportunity | scores and ranks under alternative weights |
| `automation_financial_sensitivity` | opportunity × driver × direction | one-way financial sensitivity |

Staging tables (schema `prioritization`) hold the Python results; the Gold tables are built from them by
SQL. The Stage 2 pipeline treats `sql/prioritization` as a later-stage Gold folder (like `sql/discovery`),
so incremental Stage 2 runs leave the Stage 4 tables in place; after a Stage 2 full refresh, rerun
Stage 3 and Stage 4.

## 11. Output checks (27, all blocking)

Grain of all 13 datasets; nine dimensions per opportunity; weights sum to 100; scores in [0, 100];
contributions add up to the priority score; rank consistent with score; ranks start at 1; no pool
claimed above 100 %; net = gross − recurring; ROI formula; payback formula (and no payback when net ≤ 0);
realizable ≤ cost avoidance; portfolio reconciles with the opportunities; no label columns or names;
portable column types.

## 12. Exports and Power BI

`exports/csv/`, `exports/parquet/` and `exports/powerbi/` receive one file per Stage 4 dataset
(`automation_*`), each read back and compared row-for-row (and type-for-type for Parquet) with the Gold
table. `exports/prioritization_export_manifest.json` lists datasets, counts, column names and types,
Power BI names, sources, SQL files and CSV hashes. `exports/powerbi/prioritization_powerbi_model.json`
defines tables, relationships (opportunity tables → `automation_backlog`, scenario tables →
`automation_portfolio_summary`) and measures; `exports/powerbi/prioritization_dashboard_spec.json`
specifies six report pages (backlog, score breakdown, business case, payback, feasibility and evidence,
sensitivity). The dashboard itself is Stage 8 work. Import with Get Data > Text/CSV, File Origin 65001
(UTF-8), Locale English (United States).

## 13. Limitations

* Handling minutes are assumptions: the event log has no active work time. Hours and money are therefore
  derived, not measured, and labelled so.
* Costs, automation shares, feasibility and complexity are illustrative planning values, not quotes or
  benchmarks for a specific product.
* The synthetic dataset is small (40 invoices per month); min-max scores are relative to the eight
  opportunities evaluated.
* Benefits are labour-based only. Avoided duplicate payments, VAT risk, early-payment discounts, supplier
  satisfaction and compliance value are not monetised (risk exposure is shown as context only).
* Shared platform costs between opportunities (e.g. one matching engine for PO and GR matching) are not
  modelled; each opportunity carries its own cost.
* The break-even volume assumes linear benefits and fixed costs.
* With `renormalize`, an opportunity with a missing measured dimension is scored on fewer dimensions; its
  coverage and confidence show this.
