# Stage 4 — Automation opportunity scoring, ROI calculations and Power BI-ready exports

> **Status of this file: FINAL.** The detailed Stage 4 prompt was provided by
> the project owner on 2026-11-30 and is reproduced verbatim below. The owner's
> standing preservation instructions (preserve the seed-42 dataset, ground-truth
> separation, `.gitattributes`, CSV line-ending normalisation and all earlier
> regression tests; pull and verify `origin/main`, read BUILD_STATUS and the docs,
> run and record the baseline tests before implementing) still apply. See
> `docs/claude_prompts/STAGE_2.md` for their verbatim wording.

## Detailed prompt (verbatim)

```text
TRANSMUTIQ — STAGE 4
AUTOMATION OPPORTUNITY PRIORITIZATION AND FINANCIAL BUSINESS CASE
Stage: 4 of 10
Company: NordWerk GmbH
Repository: https://github.com/munshineel/TransmutIQ
Branch: main
Execution: Fully autonomous.
1. Initial inspection
Before implementation:

* Read PROJECT_BRIEF.md, BUILD_STATUS.md, DECISIONS.md and README.md.
* Read Stage 2 and Stage 3 architecture and methodology documentation.
* Inspect the actual repository, Git state and existing tests.
* Verify the Gold warehouse and Stage 3 process discovery outputs.
* Run the existing test suite and record actual results.
* Preserve all previous stages and commits.

Verify the actual starting commit rather than assuming it.
2. Objective
Build the Prioritize layer using genuine operational metrics from the Stage 2 Gold warehouse and Stage 3 process discovery outputs.
Identify, evaluate and rank automation opportunities for NordWerk GmbH's Accounts Payable department.
Do not use ground-truth labels to generate opportunity scores or financial results.
3. Automation opportunities
Evaluate at least:

1. Invoice data extraction.
2. Duplicate invoice detection.
3. Purchase order matching.
4. Goods receipt matching.
5. VAT validation.
6. Supplier communication.
7. Invoice status inquiries.
8. Approval routing.

Make the opportunity catalogue configurable and extensible.
4. Scoring methodology
Evaluate each opportunity using:

* Transaction volume.
* Manual processing time.
* Error rate.
* Rework rate.
* Bottleneck severity.
* Standardization.
* Automation feasibility.
* Implementation complexity.
* Implementation cost.

Create a transparent, configurable weighted scoring model.
Requirements:

* Normalize scoring dimensions to a documented common scale.
* Configure weights independently.
* Validate that weights are non-negative and sum to 100%.
* Document each scoring dimension.
* Document the evidence and assumptions supporting each score.
* Distinguish measured metrics from estimated values.
* Include confidence or evidence-quality indicators.
* Handle missing metrics explicitly.
* Never fabricate evidence.
* Generate rankings from calculated scores rather than manually assigned positions.

Document the scoring methodology and provide sensitivity analysis where practical.
5. Financial business case
For each opportunity calculate:

* Monthly transaction volume.
* Current manual hours.
* Estimated automated hours.
* Monthly hours saved.
* Annual hours saved.
* Annual gross financial benefit.
* Initial implementation cost.
* Recurring annual operating cost.
* Net annual financial benefit.
* ROI percentage.
* Payback period in months.

Make all assumptions configurable.
Use transparent formulas.
At minimum:
Annual hours saved:
Monthly hours saved × 12
Annual gross benefit:
Annual hours saved × hourly labour cost × realizable savings factor
Net annual benefit:
Annual gross benefit − annual recurring costs
ROI:
((Annual gross benefit − annual recurring costs − initial implementation cost) / initial implementation cost) × 100
Payback period:
Initial implementation cost / monthly net recurring benefit
Clearly document alternative treatment where the recurring benefit is zero or negative.
Handle:

* Zero implementation cost.
* Negative net benefits.
* Zero transaction volume.
* Missing labour estimates.
* Missing cost assumptions.
* No measurable payback.
* Uncertain automation feasibility.

Do not present released employee capacity as guaranteed cash savings.
Separate:

1. Capacity released.
2. Potential cost avoidance.
3. Realizable financial savings.
4. Net financial benefit.

Avoid double-counting savings across overlapping automation opportunities.
6. Scenario analysis
Where evidence permits, calculate conservative, base and optimistic scenarios.
Clearly identify which inputs are measured and which are assumptions.
Do not present estimated benefits as actual achieved savings.
Do not claim real business ROI.
7. Data architecture
Implement the prioritization functionality under the existing:
src/transmutiq/prioritization/
Integrate with the existing DuckDB warehouse.
Create suitable Gold analytical datasets for:

* Opportunity scoring.
* Ranked automation backlog.
* Opportunity financial estimates.
* ROI comparison.
* Payback analysis.
* Feasibility assessment.
* Scoring assumptions.
* Scenario analysis.

Preserve existing Gold tables and SQL transformations.
Use the existing architecture and conventions.
Use SQL where appropriate for warehouse transformations. Python may orchestrate scoring calculations and persist results.
Never load ground truth.
8. Exports
Generate:

* CSV exports.
* Parquet exports.
* Power BI-ready datasets.
* Export manifest.

Use:
exports/csv/ exports/parquet/ exports/powerbi/
Ensure read-back validation and consistent schemas.
9. Documentation
Create:
docs/methodology/AUTOMATION_SCORING_METHODOLOGY.md
Create:
docs/business_case.md
Document:

* Opportunity definitions.
* Scoring dimensions.
* Normalization.
* Weighting.
* Financial assumptions.
* ROI formulas.
* Payback calculations.
* Scenario methodology.
* Evidence quality.
* Limitations.
* Recommendations.

Include the ranked opportunities and actual calculated results from the synthetic NordWerk dataset.
Update README.md, BUILD_STATUS.md and DECISIONS.md.
10. Testing
Test:

* Scoring calculations.
* Weight validation.
* Score normalization.
* Ranking consistency.
* Missing input handling.
* Zero and negative financial values.
* ROI calculations.
* Payback calculations.
* Scenario calculations.
* Double-counting protections.
* Gold table creation.
* Export generation.
* Ground-truth exclusion.
* Repeatable execution.
* Existing Stage 0–3 regression tests.

Run the complete test suite.
Report actual results only.
11. Scope control
Do not implement:

* Document intelligence.
* OCR.
* Invoice exception agents.
* Chatbots.
* Before/after simulation.
* Integrated dashboard.

These belong to later stages.
12. Git and completion
Preserve existing history.
Create meaningful commits, push to the existing GitHub repository and verify origin/main.
Update BUILD_STATUS.md with:

* Starting and final commit.
* Completed functionality.
* Actual opportunity rankings.
* Actual financial calculations.
* Assumptions.
* Gold datasets.
* Exports.
* Tests and results.
* Dependencies.
* Known issues.
* Next stage.

Do not mark Stage 4 complete until acceptance criteria are satisfied.
13. Final response
Report:

1. Completion status.
2. Starting and final commit hashes.
3. Automation opportunities evaluated.
4. Actual calculated scores and rankings.
5. Financial assumptions.
6. Estimated savings and costs.
7. ROI and payback.
8. Scenario results.
9. Gold tables and exports.
10. Tests and Python versions.
11. Known limitations.
12. GitHub push verification.
13. Exact next steps.

Do not fabricate business metrics or claim actual savings.
Stop after Stage 4.
NEXT SESSION: STAGE 5 — GERMAN INVOICE DOCUMENT INTELLIGENCE.
```
