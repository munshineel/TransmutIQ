# Automation business case — NordWerk GmbH accounts payable (Stage 4)

> **Synthetic data, estimated figures.** NordWerk GmbH is a fictional company and every record is
> synthetic. The figures below are model estimates: measured synthetic volumes combined with the
> documented assumptions in [AUTOMATION_SCORING_METHODOLOGY.md](methodology/AUTOMATION_SCORING_METHODOLOGY.md).
> They are not achieved savings and not a real company's ROI. Actual effects are measured in Stage 8.

Source: `python scripts/run_prioritization.py` on the seed-42 dataset after
`run_data_pipeline.py --full-refresh` and `run_process_discovery.py --mock` (2026-11-30). All values are
in `gold.automation_*` and in `exports/reports/prioritization_report.md`; re-running reproduces them.

## 1. Executive summary

* **Ranking.** Purchase order matching (score 72.4) and invoice data extraction (65.2) are the two tier-A
  opportunities. Purchase order matching ranks first under every weight variation tested; extraction
  stays between ranks 2 and 4. Invoice status inquiries rank last (35.9, tier C).
* **Size of the prize at NordWerk's measured volume is small.** The modelled manual AP effort is
  **19.4 hours per month** (about 0.15 FTE) for 40 invoices per month. The eight opportunities address
  15.5 of those hours and would release **121 hours per year (0.08 FTE)** in the base scenario.
* **No opportunity pays back on labour savings alone at this volume.** Base-scenario realizable savings
  are **EUR 2,731 per year** for the whole portfolio against **EUR 22,500** recurring cost and
  **EUR 130,000** implementation cost (net **−EUR 19,769 per year**). Every opportunity has
  `no_payback` in all three scenarios: the realizable benefit does not even cover the recurring cost.
* **What would change the answer.** Payback within 36 months needs roughly **12.6× (VAT validation) to
  87× (approval routing)** today's volume under the base assumptions, i.e. about 500–600 invoices per
  month for the validation and matching opportunities. Alternatively the build and run costs would have to
  fall close to zero, as they would if the capabilities are delivered once as a shared platform.
* **Recommendation.** Do not justify the automation programme for NordWerk on labour cost at the
  synthetic volume. Design PO matching and invoice data extraction first (highest scores, strongest
  evidence) as the core of a shared platform, justify it by control value, scalability and the e-invoicing
  mandate, and bundle VAT validation, duplicate detection and goods-receipt matching into the same build
  because they reuse the same data and rules. Defer the status-inquiry chatbot.

## 2. Measured situation (inputs from the warehouse)

| Metric | Value | Source |
|---|---:|---|
| Months observed | 18 | silver.process_events |
| Invoices per month | 40.0 | gold.fact_invoice |
| Invoices with a PO / goods PO / approval, per month | 39.1 / 20.4 / 21.3 | silver.invoice_validation, gold.fact_invoice |
| Manual registration / supplier-identification / validation events per month | 30.9 / 30.0 / 44.8 | silver.process_events |
| Manual PO / GR matching events per month | 29.1 / 13.9 | silver.process_events |
| Manual exception-handling events per month | 9.0 | silver.process_events |
| Supplier clarification e-mails / status inquiries / approval admin items per month | 9.2 / 4.0 / 3.1 | silver.emails, silver.support_tickets |
| Machine-readable invoices (XRechnung, ZUGFeRD, text PDF) | 82.6 % (structured e-invoices 43.2 %) | gold.fact_invoice |
| Invoices with PO-matching / capture / VAT / duplicate exceptions | 9.2 % / 5.1 % / 3.75 % / 2.9 % | gold.invoice_exceptions |
| Stage 3 bottlenecks linked to opportunities | payment chasing (886 case-h/month), supplier clarification (629), approval reminders (160) | gold.process_bottlenecks |
| Approval requests already system-routed | 100 % (manual share 0) | silver.process_events |

## 3. Ranked automation backlog (base scenario)

| Rank | Opportunity | Score | Tier | Evidence | Manual h / month | Hours saved / yr | Realizable savings / yr | Recurring / yr | Net / yr | Implementation | ROI % (first year) | Payback | Recommendation |
|---:|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | OPP-03 Purchase order matching | 72.40 | A | high | 3.30 | 27.7 | 623.72 | 3,000 | −2,376.28 | 20,000 | −111.88 | none | Design now, justify by volume, risk control or shared platform |
| 2 | OPP-01 Invoice data extraction | 65.16 | A | high | 4.54 | 38.2 | 858.71 | 6,000 | −5,141.29 | 35,000 | −114.69 | none | Design now, justify by volume, risk control or shared platform |
| 3 | OPP-06 Supplier communication | 56.62 | B | medium | 1.84 | 7.1 | 159.36 | 3,000 | −2,840.64 | 15,000 | −118.94 | none | Bundle with higher-ranked opportunities |
| 4 | OPP-05 VAT validation | 55.72 | B | high | 2.09 | 18.8 | 424.06 | 2,000 | −1,575.94 | 10,000 | −115.76 | none | Bundle with higher-ranked opportunities |
| 5 | OPP-02 Duplicate invoice detection | 51.46 | B | high | 1.14 | 10.9 | 245.80 | 1,500 | −1,254.20 | 8,000 | −115.68 | none | Bundle with higher-ranked opportunities |
| 6 | OPP-08 Approval routing | 48.98 | B | high | 0.51 | 3.1 | 68.75 | 2,000 | −1,931.25 | 12,000 | −116.09 | none | Bundle with higher-ranked opportunities |
| 7 | OPP-04 Goods receipt matching | 45.89 | B | high | 1.38 | 10.8 | 242.92 | 2,000 | −1,757.08 | 12,000 | −114.64 | none | Bundle with higher-ranked opportunities |
| 8 | OPP-07 Invoice status inquiries | 35.90 | C | medium | 0.67 | 4.8 | 108.00 | 3,000 | −2,892.00 | 18,000 | −116.07 | none | Defer |

Money in EUR. "none" = `no_payback`: net annual benefit ≤ 0, so the implementation cost is never recovered.

**Why this order.** Purchase order matching combines near-maximum volume (39 invoices/month), the highest
error rate (9.2 % of invoices have a PO exception), high rework and 97.8 % PO coverage (standardisation).
Invoice data extraction has the most manual hours (4.5 h/month: registration, supplier lookup and capture
errors) but is held back by its estimated cost and complexity (OCR for 17 % scanned invoices). Supplier
communication ranks third on the strongest rework signal and a flagged bottleneck, but its error rate is
not measured (missing; weights renormalised, confidence medium) and its feasibility is low-confidence.
Invoice status inquiries are low-volume (4 per month) and only 56 % name an invoice; the flagged
payment-chasing bottleneck alone does not lift them.

### 3.1 Score breakdown (weighted contributions, points)

| Opportunity | Volume | Manual time | Error | Rework | Bottleneck | Standard. | Feasibility | Complexity | Cost | **Score** |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| OPP-03 | 14.84 | 13.84 | 10.00 | 8.53 | 0.00 | 9.78 | 7.50 | 3.75 | 4.17 | **72.40** |
| OPP-01 | 15.00 | 20.00 | 3.70 | 8.82 | 0.00 | 8.26 | 7.50 | 1.88 | 0.00 | **65.16** |
| OPP-06 | 5.66 | 7.35 | missing | 11.11 | 7.89 | 8.70 | 5.56 | 4.17 | 6.17 | **56.62** |
| OPP-05 | 15.00 | 7.86 | 1.52 | 2.94 | 0.00 | 8.33 | 7.50 | 5.63 | 6.94 | **55.72** |
| OPP-02 | 15.00 | 3.12 | 0.22 | 0.00 | 0.00 | 10.00 | 10.00 | 5.63 | 7.50 | **51.46** |
| OPP-08 | 10.65 | 0.00 | 0.87 | 6.76 | 1.81 | 9.37 | 7.50 | 5.63 | 6.39 | **48.98** |
| OPP-04 | 10.36 | 4.34 | 0.00 | 3.82 | 0.00 | 9.73 | 7.50 | 3.75 | 6.39 | **45.89** |
| OPP-07 | 0.00 | 0.87 | missing | 0.00 | 11.11 | 6.17 | 8.33 | 4.17 | 5.25 | **35.90** |

Measured dimensions: volume, error, rework, bottleneck, standardisation; derived: manual time (measured
volume × assumed minutes); estimated: feasibility, complexity, cost. Raw values, units and sources per
cell: `gold.automation_opportunity_scores`.

## 4. Financial assumptions

| Assumption | Base value | Evidence |
|---|---:|---|
| Hourly labour cost (fully loaded) | EUR 45 | assumption (illustrative German AP clerk) |
| Realizable savings factor | 0.5 | assumption |
| Productive hours per FTE | 1,600 | assumption |
| Payback horizon | 36 months | assumption |
| Handling minutes per pool | 2–20 | assumption (see methodology §5) |
| Automation shares | 0.40 (supplier communication) – 0.80 (duplicates); supplier communication × 0.8 in base for low feasibility confidence | assumption |
| Implementation cost | EUR 8,000 – 35,000 per opportunity | assumption (illustrative, not quotes) |
| Recurring cost | EUR 1,500 – 6,000 per year | assumption |
| Volumes, error and rework rates, standardisation, exception mix, bottlenecks | see §2 | measured |

## 5. Benefit layers (base scenario, EUR per year unless stated)

| Opportunity | Current manual h / month | Automated h / month | Hours saved / yr (capacity) | FTE | Potential cost avoidance | Realizable savings | Net financial benefit |
|---|---:|---:|---:|---:|---:|---:|---:|
| OPP-01 | 4.54 | 1.36 | 38.2 | 0.024 | 1,717.42 | 858.71 | −5,141.29 |
| OPP-02 | 1.14 | 0.23 | 10.9 | 0.007 | 491.61 | 245.80 | −1,254.20 |
| OPP-03 | 3.30 | 0.99 | 27.7 | 0.017 | 1,247.43 | 623.72 | −2,376.28 |
| OPP-04 | 1.38 | 0.48 | 10.8 | 0.007 | 485.85 | 242.92 | −1,757.08 |
| OPP-05 | 2.09 | 0.52 | 18.8 | 0.012 | 848.13 | 424.06 | −1,575.94 |
| OPP-06 | 1.84 | 1.25 | 7.1 | 0.004 | 318.72 | 159.36 | −2,840.64 |
| OPP-07 | 0.67 | 0.27 | 4.8 | 0.003 | 216.00 | 108.00 | −2,892.00 |
| OPP-08 | 0.51 | 0.25 | 3.1 | 0.002 | 137.50 | 68.75 | −1,931.25 |
| **Portfolio** | **15.48** | **5.36** | **121.4** | **0.076** | **5,462.66** | **2,731.32** | **−19,768.68** |

Released capacity is not cash. Only the realizable column is treated as a financial saving; the net column
subtracts the recurring cost.

**No double counting.** The 19.43 modelled manual hours per month sit in nine effort pools; each pool is
claimed at most 100 % (validation 45 %, exception handling 77.8 % by the measured exception mix, the
others 100 %), so the portfolio row is a plain sum.

## 6. Scenario results

| Scenario | Hours saved / yr | FTE | Cost avoidance | Realizable savings | Recurring | Net / yr | Implementation | Portfolio first-year ROI % | Paying back within 36 m |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Conservative | 71.1 | 0.044 | 3,199.66 | 959.90 | 27,000 | −26,040.10 | 169,000 | −115.41 | 0 of 8 |
| Base | 121.4 | 0.076 | 5,462.66 | 2,731.32 | 22,500 | −19,768.68 | 130,000 | −115.21 | 0 of 8 |
| Optimistic | 162.6 | 0.102 | 7,315.88 | 5,121.11 | 20,250 | −15,128.89 | 117,000 | −112.93 | 0 of 8 |

Net annual benefit per opportunity (EUR):

| Opportunity | Conservative | Base | Optimistic |
|---|---:|---:|---:|
| OPP-03 Purchase order matching | −3,360.49 | −2,376.28 | −1,547.37 |
| OPP-01 Invoice data extraction | −6,919.72 | −5,141.29 | −3,813.11 |
| OPP-06 Supplier communication | −3,554.10 | −2,840.64 | −2,331.88 |
| OPP-05 VAT validation | −2,237.16 | −1,575.94 | −1,016.33 |
| OPP-02 Duplicate invoice detection | −1,705.61 | −1,254.20 | −895.75 |
| OPP-08 Approval routing | −2,377.56 | −1,931.25 | −1,672.95 |
| OPP-04 Goods receipt matching | −2,320.71 | −1,757.08 | −1,351.08 |
| OPP-07 Invoice status inquiries | −3,564.75 | −2,892.00 | −2,500.42 |

Even the optimistic scenario (longer handling times, 70 % realizable, 10 % lower costs) leaves every
opportunity below its recurring cost. First-year ROI is near −110 % to −120 % everywhere because the
benefit is small relative to both costs; compare scenarios on net benefit, not on ROI.

## 7. Payback and break-even (base scenario)

| Opportunity | Payback | Max implementation cost recovered in 36 m | Volume multiplier for 36-month payback | Monthly volume needed (today) |
|---|---|---:|---:|---:|
| OPP-05 VAT validation | none | 0 | 12.6× | 503 invoices (40) |
| OPP-03 Purchase order matching | none | 0 | 15.5× | 606 PO invoices (39) |
| OPP-02 Duplicate invoice detection | none | 0 | 17.0× | 678 invoices (40) |
| OPP-01 Invoice data extraction | none | 0 | 20.6× | 823 invoices (40) |
| OPP-04 Goods receipt matching | none | 0 | 24.7× | 504 goods-PO invoices (20) |
| OPP-06 Supplier communication | none | 0 | 50.2× | 463 e-mails (9) |
| OPP-07 Invoice status inquiries | none | 0 | 83.3× | 333 inquiries (4) |
| OPP-08 Approval routing | none | 0 | 87.3× | 1,857 approval invoices (21) |

The multiplier assumes benefits grow linearly with volume while costs stay fixed.

## 8. Sensitivity

* **Weights.** Across 19 alternative weightings (each of the nine weights ± 5 points, plus equal weights), purchase order
  matching stays rank 1, goods-receipt matching rank 7 and status inquiries rank 8 in every case. The
  largest movement is two places (invoice data extraction 2–4, supplier communication 2–5). With equal
  weights the order is OPP-03, OPP-06, OPP-05, OPP-01, OPP-08, OPP-02, OPP-04, OPP-07.
* **Financial drivers (± 20 %, base).** For purchase order matching, ± 20 % on labour cost, realizable
  factor, handling minutes or automation share each move net benefit by about ± EUR 125 per year; ± 20 % on
  the recurring cost moves it by ± EUR 600. The recurring cost dominates the result, which is why no
  single benefit driver can reach payback. Full table: `gold.automation_financial_sensitivity`.

## 9. Evidence quality

Six opportunities have **high** evidence confidence (evidence quality 0.65: five measured dimensions plus
derived manual time). Supplier communication and status inquiries are **medium** (0.55) because no error
rate is defined for them (score coverage 90 %). Feasibility confidence is high for duplicate detection,
PO matching and VAT validation, medium for extraction, GR matching, status inquiries and approval routing,
and low for supplier communication (drafting time saved is uncertain; its automation share is reduced by
20 % in the base scenario).

Risk exposure (context, not counted as savings): EUR invoices with PO-matching exceptions total
EUR 972,909; with capture exceptions EUR 319,575; duplicate EUR 278,315; VAT EUR 248,786;
goods-receipt EUR 123,117 (`exposure_eur_*` in `gold.automation_metric_library`).

## 10. Recommendations

1. **Treat the backlog order as the build order, not as an investment approval.** PO matching and invoice
   data extraction lead on evidence; they form the core of Stages 5 and 6.
2. **Build one platform, not eight projects.** VAT validation, duplicate detection and goods-receipt
   matching reuse the extraction output and the PO-matching rules; their stand-alone costs in this case
   overstate their marginal cost (shared costs are not modelled).
3. **Justify by control value and scale, not by labour cost.** At 40 invoices per month the labour benefit
   is about EUR 2,700 per year. The case rests on preventing errors (EUR 0.97 m of invoices carry PO
   exceptions, EUR 0.28 m duplicate exceptions), on readiness for mandatory e-invoicing, and on volumes
   above roughly 500 invoices per month.
4. **Defer** the status-inquiry chatbot and approval routing for NordWerk: low volume, routing is already
   system-driven, and the bottlenecks they relate to are driven by payment terms and supplier response time.
5. **Measure before scaling.** Stage 8 should replace the assumed handling minutes and automation shares
   with measured results from the same workload before any figure is used outside this portfolio.

## 11. Limitations

* Handling minutes, automation shares, feasibility, complexity and costs are assumptions; the event log
  records no active work time.
* Labour savings only: avoided duplicate payments, VAT risk, discounts and compliance value are not
  monetised.
* Min-max scores are relative to the eight evaluated opportunities.
* Synthetic data: volumes and error rates are design choices of the generator, not a real company.
* ROI is first-year ROI as specified; use net benefit, payback and the 3-year net benefit alongside it.
