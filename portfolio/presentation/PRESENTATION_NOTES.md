# TransmutIQ — Presentation Speaker Notes

Speaker notes for [TransmutIQ_Technical_Presentation.pptx](TransmutIQ_Technical_Presentation.pptx) (15 slides, about 20 minutes plus questions). The same notes are embedded in the .pptx (View → Notes). Editable source: [build_presentation.js](build_presentation.js); rebuild with `node portfolio/presentation/build_presentation.js` (requires `npm install pptxgenjs`).

All figures are synthetic results for the fictional NordWerk GmbH, verified on 2026-12-01. Say "synthetic" and "simulated" whenever you quote a result.

## Slide 1 — TransmutIQ

*Suggested time: 0:30*

Introduce TransmutIQ as an end-to-end AP transformation platform built in ten stages. Say up front that all data is synthetic, the company is fictional, decisions are simulated and money figures are estimates.

## Slide 2 — Accounts payable is still manual, slow and risky

*Suggested time: 1:30*

Frame the problem the way a finance transformation consultant would: time, risk and a regulatory deadline. The three numbers are from the synthetic baseline; handling time is an estimate from Stage 4 minutes, the other two are counted.

## Slide 3 — Case study: the fictional NordWerk GmbH

*Suggested time: 1:30*

Explain why the data is synthetic and why the ground truth is physically and programmatically separated: only the evaluation package may read data/ground_truth. That is what makes the agent's precision and recall meaningful, while still being an upper bound.

## Slide 4 — Four steps, each implemented as working software

*Suggested time: 1:30*

Walk through the four steps. Mention that the same workload flows through all of them, so the measurement at the end refers to the automation actually built. Point out the offline-first design.

## Slide 5 — System architecture

*Suggested time: 1:30*

Left to right: synthetic sources, the DuckDB medallion warehouse, the intelligence modules, consumers. The LLM provider is advisory only. Ground truth only feeds the separate evaluation. Databricks is a set of prepared scripts, never executed.

## Slide 6 — Data engineering: a DuckDB medallion warehouse

*Suggested time: 1:30*

Explain Bronze as strings so defects stay visible, Silver flags instead of fixing, Gold in SQL so it is reviewable and portable to Databricks. Mention DuckDB trade-off: single writer, perfect for a local analytical workload.

## Slide 7 — Process mining and bottleneck discovery

*Suggested time: 1:30*

The DFG comes from pm4py over the combined log. Explain timestamp quality and why waits driven by payment terms are not bottlenecks. Inductive Miner, Petri net and token replay are used for conformance and deviations.

## Slide 8 — Automation prioritisation and ROI

*Suggested time: 1:30*

Purchase order matching ranks first. Stress the separation of released capacity and realizable savings. The portfolio ROI is negative at NordWerk's volume; the project reports it instead of tuning assumptions.

## Slide 9 — German invoice document intelligence

*Suggested time: 1:30*

Show the extraction table: method, confidence, validation status and masked evidence. The 16 % VAT warning comes from the operational data. Be explicit that this is not certified e-invoicing software.

## Slide 10 — AI exception agent with human in the loop

*Suggested time: 2:00*

72.2 percent straight-through, 200 invoices to review, 55 escalated. Explain why a changed IBAN escalates rather than rejects (fraud pattern). The LLM can never approve or override. Evaluation is synthetic and therefore an upper bound.

## Slide 11 — German and English invoice chatbot

*Suggested time: 1:00*

Demonstrate a German status question and an English supplier question. The facts always come from fixed SQL templates over approved views on a read-only connection; this is the main defence against prompt injection here.

## Slide 12 — Before/after business impact (estimates)

*Suggested time: 2:00*

Handling time falls from 27.7 to 9.2 minutes per invoice, 150 hours a year. But the honest result is negative at this volume: realizable savings of 3,384 euros against 20,500 recurring cost. The value at this size is control quality: 15 duplicates and 56 bank-detail anomalies flagged before payment, 6 duplicates paid in the baseline. Cost avoidance of about 33,000 euros is shown separately and never included in ROI.

## Slide 13 — Streamlit application: eight working pages

*Suggested time: 1:00*

If time allows, switch to the live app and follow portfolio/DEMO_SCRIPT.md. The four screenshots show the overview with measured/estimate badges, the agent dashboard, the business impact page and the data platform with lineage and exports.

## Slide 14 — Technical challenges and engineering decisions

*Suggested time: 1:30*

Pick two challenges to tell as stories: the offline mock design and the honest-evaluation setup. Mention the decisions log in DECISIONS.md (over 70 ADRs) and that CI runs the full suite plus the demo build on Linux and Windows.

## Slide 15 — Results, limitations and roadmap

*Suggested time: 1:00*

Close with what works, what does not, and what you would build next. Offer to show the live demo or go deeper into any component. Repeat that the results are synthetic.
