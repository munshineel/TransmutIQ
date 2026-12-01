# Stage 8 — Business impact simulation and enterprise Streamlit application

> **Status of this file: FINAL.** The detailed Stage 8 prompt was provided by the project owner on
> 2026-12-01 and is reproduced verbatim below. It was executed in a Claude chat workspace (Linux, Python 3.11
> and 3.13) connected to the repository; the owner verified Stage 7 on Windows beforehand.

## Detailed prompt (verbatim)

```text
TRANSMUTIQ — STAGE 8
BUSINESS IMPACT SIMULATION AND ENTERPRISE STREAMLIT APPLICATION

Project: TransmutIQ
Company: NordWerk GmbH (fictional German manufacturing company)
Stage: 8 of 10
Repository: https://github.com/munshineel/TransmutIQ
Branch: main
Execution: Fully autonomous
Development environment: Local Windows computer using Claude Code or another compatible local coding agent
Application runtime: Local Python environment
Deployment target: Local demonstration and portfolio presentation

1. YOUR ROLE

Act as a principal software architect, senior Python developer, AI engineer, process mining specialist, financial analyst, UI/UX designer, data engineer and QA engineer.

Your responsibility is to integrate the completed TransmutIQ functionality into a polished, functional enterprise application.

Do not provide a tutorial or isolated code snippets.

Implement the actual application directly in the existing repository.

Inspect, design, implement, test, debug, document and commit the completed functionality.

Work autonomously and make sensible engineering decisions.

Do not unnecessarily ask questions.

Do not recreate the repository or rewrite previous stages.

Do not begin Stage 9 or Stage 10.

2. MANDATORY INITIAL INSPECTION

Before changing anything, read:

PROJECT_BRIEF.md
BUILD_STATUS.md
DECISIONS.md
README.md
All Stage 0–7 architecture documentation.
All Stage 0–7 methodology documentation.
docs/claude_prompts/STAGE_8.md

Inspect:

Actual Git branch and HEAD.
Git working-tree status.
Origin/main.
Python environment.
Existing dependencies.
DuckDB database.
Bronze, Silver and Gold schemas.
Stage 3 process discovery.
Stage 4 prioritization.
Stage 5 document intelligence.
Stage 6 exception agent.
Stage 7 chatbot.
Existing scripts.
Existing application configuration.
Existing exports.
Existing tests.

Run the complete existing test suite before implementation.

Record actual baseline results.

Verify that all previous stages are functional.

If a previous stage is incomplete, document the issue and implement only the minimum integration repair required.

Do not falsely report a previous stage as complete.

3. STAGE 8 OBJECTIVE

Build a complete enterprise-style local application named:

TransmutIQ — Intelligent Accounts Payable Transformation Platform

The application must bring together the completed functionality from Stages 0–7.

It must demonstrate how NordWerk GmbH's fictional Accounts Payable department operates before and after the introduction of AI-assisted automation.

The application must be:

Functional rather than a static prototype.
Connected to the actual DuckDB warehouse.
Connected to existing Python modules.
Powered by actual operational and analytical records.
Interactive.
Visually polished.
Reproducible.
Usable offline.
Suitable for an academic, professional and portfolio demonstration.

Do not create a second independent business logic implementation inside Streamlit.

Streamlit must call the existing TransmutIQ services.

4. APPLICATION ARCHITECTURE

Inspect the existing architecture and integrate the application into it.

Recommended structure:

src/transmutiq/ app/ main.py navigation.py components/ sidebar.py metric_cards.py charts.py data_tables.py filters.py status_badges.py pages/ executive_overview.py process_discovery.py automation_opportunities.py invoice_intelligence.py exception_agent.py invoice_chatbot.py business_impact.py data_platform.py services/ dashboard_service.py simulation_service.py export_service.py data_service.py

Adapt this structure to the existing repository.

Avoid unnecessary duplication.

Use the existing application configuration.

5. ENTERPRISE UI/UX DESIGN

Build a professional enterprise application.

Application name:

TransmutIQ

Subtitle:

AI-Powered Accounts Payable Transformation

Company:

NordWerk GmbH

Design direction:

Modern enterprise SaaS.
Clean and professional.
Consistent typography.
Neutral background.
Dark navy or charcoal navigation.
Subtle blue accent colour.
Green for positive outcomes.
Amber for warnings.
Red for critical exceptions.
Consistent spacing.
Professional charts.
Responsive layout where practical.

Use Streamlit's supported layout and styling capabilities.

Create:

Sidebar navigation.
Company identity.
Application header.
Current page title.
Relevant filters.
KPI cards.
Interactive charts.
Data tables.
Expandable details.
Clear loading states.
Helpful empty states.
Error messages.

Avoid excessive gradients, decorative elements and unnecessary animations.

The application should look like a credible enterprise software product, not a generic Streamlit tutorial.

6. APPLICATION PAGES

Implement the following pages.

PAGE 1 — EXECUTIVE OVERVIEW

Purpose:

Provide management with an overview of the AP transformation.

Include:

Total invoices processed.
Total suppliers.
Total invoice value.
Average processing time.
Automation rate.
Exceptions detected.
Human review rate.
Estimated hours saved.
Estimated financial benefit.
Outstanding exceptions.

Visualizations:

Invoice processing trend.
Invoice status distribution.
Monthly invoice value.
Automation versus manual processing.
Exception categories.
Department-level processing performance.

Include a management summary generated from actual available metrics.

Clearly distinguish actual observed metrics from estimates.

PAGE 2 — PROCESS DISCOVERY

Integrate Stage 3.

Display:

Discovered process map.
Directly-Follows Graph.
Process variants.
Activity frequency.
Waiting-time analysis.
Bottleneck analysis.
Rework analysis.
Process deviations.
Department-level activity statistics.

Allow users to:

Filter by date.
Filter by supplier.
Filter by activity.
Explore process variants.
Inspect individual cases.
Examine transitions.
Investigate bottlenecks.

Use actual Stage 3 discovery outputs.

Do not manually construct process maps and present them as discovered results.

PAGE 3 — AUTOMATION OPPORTUNITIES

Integrate Stage 4.

Display the actual automation opportunity catalogue and rankings.

Include:

Opportunity name.
Opportunity category.
Transaction volume.
Manual processing time.
Automation feasibility.
Implementation complexity.
Weighted priority score.
Estimated implementation cost.
Estimated annual benefit.
ROI.
Payback period.

Provide:

Ranked opportunity chart.
Scoring dimension breakdown.
Financial comparison.
Scenario analysis.
Evidence quality.
Scoring assumptions.

Allow users to inspect each opportunity.

Do not recalculate scores using invented metrics.

PAGE 4 — INVOICE INTELLIGENCE

Integrate Stage 5.

Allow users to:

Browse existing invoice records.
Upload sample invoice documents.
Process supported invoice formats.
Run structured extraction.
Inspect extracted fields.
Inspect confidence values.
Inspect field provenance.
View validation results.
Examine discrepancies.
Download extraction results.

Support the actual implemented document formats.

Show clear errors for unsupported or corrupt documents.

Do not automatically approve invoices.

Respect existing document-processing security and file-size limits.

PAGE 5 — AI EXCEPTION AGENT

Integrate Stage 6.

Display:

Total invoices evaluated.
Exceptions detected.
Risk score distribution.
Simulated decisions.
Supplier verification results.
Duplicate detection.
PO matching.
Goods receipt matching.
Three-way matching.
Financial validation.
IBAN anomalies.
Human-review queue.

Allow users to:

Select an invoice.
Run exception validation.
Inspect individual findings.
View supporting evidence.
Examine risk-score contributions.
Review agent explanations.
Generate German supplier email drafts.
Generate English explanations.
Submit a simulated human-review decision.
Record review comments.

Preserve the original agent decision and audit trail.

Never initiate actual payments or automatically send supplier emails.

PAGE 6 — INVOICE CHATBOT

Integrate Stage 7.

Use the existing chatbot implementation.

Provide a conversational interface for questions about:

Invoice status.
Invoice details.
Supplier information.
Payment status.
Purchase orders.
Goods receipts.
Invoice exceptions.
Approval history.
Outstanding actions.

Requirements:

Use the existing chatbot service.
Preserve its safety restrictions.
Use read-only database access.
Do not expose unrestricted SQL execution.
Preserve source references where available.
Distinguish unavailable information from confirmed information.
Never invent invoice statuses.
Never allow the chatbot to approve or pay invoices.

Include example questions as suggestions.

The chatbot must work in the configured offline/mock mode.

PAGE 7 — BUSINESS IMPACT

Integrate the Stage 8 simulation engine.

This is one of the most important pages.

Implement the before/after comparison described in Section 7.

Display:

Manual versus assisted processing.
Automation percentage.
Hours saved.
Processing time reduction.
Exceptions identified.
Duplicate invoices detected.
VAT errors detected.
Matching discrepancies detected.
IBAN anomalies detected.
Human intervention.
Processing accuracy.
Financial impact.
ROI.
Payback period.

Allow users to change documented simulation assumptions.

Recalculate results when assumptions change.

Clearly distinguish measured results from hypothetical estimates.

PAGE 8 — DATA PLATFORM

Provide transparency into the underlying data platform.

Display:

DuckDB connection status.
Database schemas.
Available tables.
Table record counts.
Data freshness.
Bronze/Silver/Gold structure.
Data quality statistics.
Data lineage where available.
Export availability.

Allow users to explore approved analytical datasets.

Do not expose sensitive credentials or unrestricted database modification.

Include download functionality for permitted datasets.

7. BEFORE/AFTER BUSINESS IMPACT SIMULATION

Implement a genuine simulation engine.

Create an appropriate module under the existing package architecture.

Compare the same synthetic invoice workload under two scenarios.

Scenario A — Baseline manual processing

Represent the documented manual processing assumptions.

Use available operational data and documented assumptions for:

Invoice processing time.
Manual validation.
PO matching.
Goods receipt matching.
Supplier communication.
Exception handling.
Approval coordination.
Payment preparation.
Scenario B — TransmutIQ-assisted processing

Use actual Stage 3–7 execution results wherever available.

Account for:

Automated document extraction.
Deterministic validation.
Automated matching.
Duplicate detection.
Exception detection.
Chatbot-assisted status inquiries.
Human review.
Manual intervention.
Unresolved exceptions.

Do not assume that every invoice is fully automated.

7.1 Required metrics

Calculate:

Total invoices processed.
Automation rate.
Average processing time.
Manual hours.
Hours saved.
Processing time reduction.
Duplicate invoices detected.
VAT errors detected.
Matching discrepancies detected.
IBAN anomalies detected.
Exceptions escalated.
Human intervention rate.
Processing accuracy.
Potential cost avoidance.
Estimated financial savings.
Estimated ROI.
Estimated payback period.
7.2 Calculation requirements

Use actual measured execution results wherever available.

For estimated values, document assumptions.

Keep capacity released separate from realized cash savings.

Use transparent formulas.

For example:

Hours saved = Baseline manual hours − Assisted manual hours.

Automation rate = Eligible invoices completed without manual intervention / Total eligible invoices × 100.

Human intervention rate = Invoices requiring human intervention / Total invoices × 100.

Processing time reduction = (Baseline average time − Assisted average time) / Baseline average time × 100.

Do not treat every detected exception as a prevented financial loss.

Do not count duplicate invoice values as realized savings unless an actual avoided payment is demonstrated.

Avoid double-counting between overlapping automation functions.

7.3 Reproducibility

The same input workload and assumptions must produce identical results.

Store simulation metadata:

Simulation ID.
Execution timestamp.
Source dataset.
Invoice population.
Configuration.
Assumptions.
Calculation methodology.
Result metrics.

Support repeatable execution.

Do not overwrite historical simulation results without an explicit user action.

8. INTERACTIVE FEATURES

Implement practical user interactions.

Users should be able to:

Explore invoice records.
Filter suppliers.
Filter invoice statuses.
Search invoice numbers.
Upload sample documents.
Run extraction.
Run exception checks.
Review agent findings.
Generate email drafts.
Ask chatbot questions.
Explore process bottlenecks.
Compare process variants.
Explore automation rankings.
Adjust simulation assumptions.
Run a new simulation.
Download reports.
Export analytical datasets.

All buttons and controls must perform actual actions.

Do not create decorative or non-functional controls.

Use Streamlit session state appropriately.

Avoid unintended repeated processing when pages rerender.

9. PLOTLY VISUALIZATIONS

Use Plotly for interactive visualizations.

Include:

KPI trend charts.
Invoice volume trends.
Invoice status charts.
Process activity charts.
Process transition charts.
Process variant frequency.
Waiting-time distributions.
Bottleneck rankings.
Rework analysis.
Automation opportunity rankings.
Financial impact comparison.
Before/after comparison.
Exception distribution.
Risk distribution.
Department performance.

Use actual data.

Provide sensible labels, hover information and legends.

Handle empty datasets gracefully.

Do not invent chart data to make visualizations appear populated.

10. POWER BI PREPARATION

Prepare the project for optional Power BI integration.

Generate:

exports/powerbi/

Include:

Gold-layer CSV files.
Gold-layer Parquet files.
Export manifest.
Suggested semantic data model.
Table relationship documentation.
Suggested DAX measures.
Dashboard page specification.
Power BI import instructions.

Suggested DAX measures may include:

Total Invoices.
Total Invoice Value.
Automated Invoices.
Automation Rate.
Manual Hours.
Hours Saved.
Exception Rate.
Average Processing Time.
Estimated Annual Benefit.
ROI.
Payback Period.

Document which measures are actual metrics and which depend on estimated assumptions.

Power BI must remain optional.

Streamlit is the actual working application.

11. DATA SECURITY AND GROUND-TRUTH PROTECTION

Ground truth must never be used by the operational application or simulation.

Never read:

data/ground_truth/

Do not:

Display planted-error labels.
Include ground-truth labels in dashboard datasets.
Use ground-truth data to improve simulation outcomes.
Expose ground-truth files through download functionality.
Generate ground-truth exports.
Use ground-truth labels in chatbot responses.

Use only operational source records and validated analytical outputs.

Implement tests confirming this isolation.

Protect uploaded files.

Do not execute uploaded content.

Do not expose API credentials.

Keep database access controlled.

12. OFFLINE WINDOWS EXECUTION

The application must run locally without:

Claude Code cloud.
Databricks.
Power BI.
Internet connectivity.
Mandatory Groq credentials.

Use existing local dependencies.

Support deterministic mock mode.

Document:

Python version.
Virtual environment creation.
Dependency installation.
Environment configuration.
DuckDB preparation.
Database initialization.
Streamlit startup.
Mock mode.
Optional Groq configuration.
Troubleshooting.

Do not claim Windows compatibility unless actually tested.

13. EXECUTION SCRIPT

Provide an appropriate startup command or script.

For example:

streamlit run src/transmutiq/app/main.py

Prefer a Windows-friendly launcher if useful:

scripts/run_app.bat

Support application configuration through existing settings.

Do not introduce a separate application configuration system unnecessarily.

14. TESTING

Preserve all existing tests.

Add Stage 8 tests for:

Application
Application imports.
Page imports.
Navigation.
Database connection.
Empty datasets.
Missing tables.
Error handling.
Simulation
Baseline calculations.
Assisted calculations.
Automation rate.
Manual hours.
Hours saved.
Processing time reduction.
Human intervention rate.
Financial assumptions.
ROI.
Payback.
Zero-volume handling.
Missing-data handling.
Reproducibility.
No double-counting.
Integration
Stage 3 outputs.
Stage 4 outputs.
Stage 5 extraction.
Stage 6 exception processing.
Stage 7 chatbot.
DuckDB compatibility.
Security
Ground-truth exclusion.
No credentials in exports.
Uploaded file validation.
Read-only chatbot data access.
Exports
CSV generation.
Parquet generation.
Manifest creation.
Schema consistency.
Export read-back validation.

Run the complete pytest suite.

Run Python compilation checks.

Start the Streamlit application and verify that it starts successfully.

Where browser-based testing is available, test the primary user journeys.

Report actual results only.

15. DOCUMENTATION

Create:

docs/architecture/STAGE_8_BUSINESS_APPLICATION.md

Create:

docs/methodology/BUSINESS_IMPACT_SIMULATION_METHODOLOGY.md

Create:

docs/powerbi/POWER_BI_INTEGRATION.md

Document:

Application architecture.
Page structure.
Integration with previous stages.
Simulation methodology.
Financial assumptions.
Metric definitions.
Data lineage.
Security.
Ground-truth isolation.
Offline execution.
Power BI preparation.
Known limitations.

Update:

README.md
BUILD_STATUS.md
DECISIONS.md

Include screenshots where practical.

16. DEPENDENCY MANAGEMENT

Inspect dependencies before installing anything.

Potential dependencies:

Streamlit.
Plotly.
Existing DuckDB.
Existing Pandas.
Existing PyArrow.

Reuse existing dependencies wherever possible.

Do not install unrelated Stage 9 or Stage 10 dependencies.

Preserve compatibility with supported Python versions.

17. GIT AND GITHUB

Preserve the existing Git history.

Verify the starting commit.

Create meaningful Stage 8 commits.

Suggested commits:

feat: add business impact simulation engine
feat: build enterprise Streamlit application
feat: integrate process discovery and prioritization
feat: integrate invoice intelligence and exception agent
feat: integrate chatbot and business impact analytics
feat: add Power BI export preparation
test: add Stage 8 application integration tests
docs: document Stage 8 application and simulation

Adapt commit grouping to actual work.

Never commit:

.env files.
API keys.
Private credentials.
Virtual environments.
Cache files.
Temporary files.
Generated DuckDB databases.
Private uploaded invoices.

Push to:

https://github.com/munshineel/TransmutIQ

Verify:

Local main branch.
Remote main branch.
Final commit hash.
Local/remote synchronization.
Secret-exclusion checks.

If pushing fails, preserve local commits and document the blocker.

18. BUILD STATUS MANAGEMENT

Update BUILD_STATUS.md with:

Stage number and title.
Starting commit.
Final commit.
Completion status.
Files created and modified.
Streamlit application status.
Pages implemented.
Previous-stage integration status.
Business simulation results.
Actual and estimated metrics.
Simulation assumptions.
Visualizations generated.
Power BI exports.
Ground-truth isolation tests.
Full test results.
Python versions tested.
Dependencies added.
Known issues.
Git commit hashes.
GitHub push verification.
Exact next stage.

Do not mark Stage 8 complete until critical acceptance criteria are satisfied.

19. STRICT SCOPE CONTROL

Stage 8 is exclusively business impact simulation and application integration.

Do not implement:

New document intelligence capabilities.
New exception decision-making logic.
New process discovery algorithms unrelated to integration.
New automation scoring methodology.
Production payment execution.
Real supplier email sending.
Unrestricted autonomous invoice approvals.
Stage 9 final QA and portfolio packaging.
Stage 10 functionality.

Preserve existing functionality.

20. FINAL ACCEPTANCE CRITERIA

Stage 8 is complete only when:

Previous stages remain functional.
Streamlit starts successfully.
All eight application pages are implemented.
Actual DuckDB data is integrated.
Process discovery outputs are displayed.
Automation opportunities are displayed.
Invoice intelligence is functional.
Exception agent integration works.
Chatbot integration works.
Before/after simulation executes.
Simulation calculations are reproducible.
Business impact metrics are transparent.
Plotly visualizations work.
Power BI exports are generated.
Ground truth remains excluded.
Offline operation is demonstrated.
Tests pass.
Documentation is complete.
Git commits are created.
GitHub synchronization is verified or blockers documented.
21. FINAL RESPONSE

Provide a structured report containing:

Stage 8 completion status.
Repository URL.
Starting and final commit hashes.
Python versions tested.
Dependencies added.
Streamlit application status.
Pages implemented.
Previous-stage integrations.
Business simulation results.
Baseline metrics.
Assisted processing metrics.
Automation rate.
Hours saved.
Estimated financial benefits.
ROI and payback assumptions.
Visualizations generated.
Power BI exports.
Ground-truth exclusion results.
Full pytest results.
Known limitations.
GitHub push verification.
Exact instructions for launching the application locally.

Clearly distinguish actual execution results from estimated financial benefits.

Do not fabricate business metrics.

Do not claim that synthetic NordWerk results represent real-world business performance.

Do not begin Stage 9.

NEXT SESSION: STAGE 9 — FINAL QA, VALIDATION AND PORTFOLIO DELIVERY.
```
