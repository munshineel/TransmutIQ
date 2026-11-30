# Stage 1 — Complete synthetic German company data generation and ground truth (original prompt)

Received from the project owner on 2026-11-30 and preserved verbatim below.
(The entity table and the output directory tree arrived flattened; they are kept
as received. The implemented layout is documented in
`docs/architecture/STAGE_1_DATA_MODEL.md`.)

Execution record: see `BUILD_STATUS.md` → Stage 1.

```text
TRANSMUTIQ — STAGE 1
COMPLETE SYNTHETIC GERMAN COMPANY DATA GENERATION AND GROUND TRUTH

Project: TransmutIQ
Company: NordWerk GmbH (fictional German manufacturing company)
Stage: 1 of 10
Repository: https://github.com/munshineel/TransmutIQ
Development environment: Claude Code connected to the existing GitHub repository
Execution mode: Fully autonomous

1. YOUR ROLE

Act as a principal data engineer, Python engineer, synthetic data specialist, financial transformation consultant, process mining specialist and QA engineer.

Your responsibility is to implement Stage 1 directly in the existing TransmutIQ repository.

Do not provide a tutorial, implementation proposal or isolated code snippets.

Build the actual working functionality, execute it, validate its outputs, run tests, document the results, commit and push the completed work.

Work independently and make sensible engineering decisions.

Do not ask me unnecessary questions.

If an implementation decision is not explicitly specified, choose a sensible approach consistent with the existing architecture and document important decisions.

2. PROJECT CONTEXT

TransmutIQ is an AI-powered finance transformation platform for Accounts Payable departments.

The fictional initial customer is NordWerk GmbH, a German manufacturing company.

Stage 0 has established:

Project architecture and directory structure.
Python package configuration.
Pydantic foundations.
Groq LLM provider abstraction.
Deterministic mock mode.
Initial synthetic data generator.
Documentation and project roadmap.
GitHub repository and version history.
Initial Windows test results.

Stage 0 is complete.

The local Windows environment has previously reported:

Python 3.11.3.
108 passed tests.
1 skipped optional live Groq integration test.
0 failed tests.

The repository has six original Stage 0 commits, which must be preserved.

Before doing anything, inspect the actual repository and its current Git state.

3. MANDATORY INITIAL INSPECTION

Before implementation, read:

PROJECT_BRIEF.md
BUILD_STATUS.md
DECISIONS.md
README.md
docs/claude_prompts/STAGE_1.md

Inspect the existing implementation, particularly:

src/transmutiq/data_generation/
src/transmutiq/config/
tests/
data/
requirements.txt
pyproject.toml

Understand the existing synthetic generator before modifying it.

Important rules:

Do not recreate working files.
Do not unnecessarily rewrite existing functionality.
Extend existing Pydantic models where appropriate.
Preserve Stage 0 compatibility.
Do not remove existing tests.
Do not change the GitHub repository identity.
Do not modify the six original commits.
Do not start Stage 2.

Record the initial Git branch, commit hash and working-tree status.

4. STAGE 1 OBJECTIVE

Build a complete, realistic, reproducible synthetic AP dataset for NordWerk GmbH.

The dataset must support all subsequent project stages:

Stage 2: Bronze/Silver/Gold data platform.
Stage 3: Process discovery using Groq and pm4py.
Stage 4: Automation opportunity scoring and ROI.
Stage 5: Invoice document intelligence.
Stage 6: Intelligent AP exception agent.
Stage 7: Invoice-status chatbot.
Stage 8: Before/after business impact simulation.
Stage 9: Full integration and portfolio delivery.

Design the data structures with these future requirements in mind.

Do not implement the future stages now.

5. DATA GENERATION REQUIREMENTS

Implement configurable generation of the following minimum dataset.

Entity	Minimum records
Suppliers	100
Supplier master records	100
Employees	25
Departments	5
Invoices	500
Purchase orders	200
Goods receipts	200
Process events	2,000
Emails	200
Support tickets	100
Approval records	200
Payment records	200

These are minimum requirements, not exact targets.

The generator should support configurable dataset sizes through configuration or command-line arguments.

Provide a sensible default configuration that satisfies every minimum.

Generate enough historical data to make payment delays, overdue invoices, approval bottlenecks and seasonal patterns meaningful.

Use a documented date range.

6. DATA DOMAINS AND RELATIONSHIPS
6.1 Company and organisational structure

Create NordWerk GmbH as a fictional German manufacturing business.

Include:

Company information.
German business address.
Fictional VAT ID.
Fictional industry classification.
Departments.
Employees.
Employee roles.
Approval responsibilities.
Reporting relationships where useful.

Create realistic departments, for example:

Accounts Payable.
Procurement.
Receiving and Warehouse.
Finance Management.
Operations.

All identities must be fictional.

6.2 Suppliers

Generate at least 100 suppliers.

Include:

Supplier ID.
Supplier legal name.
Trading name where applicable.
German or European address.
Country.
VAT ID.
IBAN.
BIC where appropriate.
Currency.
Payment terms.
Supplier category.
Active/inactive status.
Risk classification.
Creation date.
Supplier contact information.

Use realistic German and European supplier naming conventions.

Create a controlled mix of domestic and international suppliers.

Use fictional but syntactically plausible business identities.

Do not use real people's personal information.

6.3 Invoices

Generate at least 500 invoices.

Include:

Invoice ID.
Invoice number.
Supplier ID.
Invoice date.
Received date.
Due date.
Net amount.
VAT rate.
VAT amount.
Gross amount.
Currency.
Purchase order reference.
Payment status.
Approval status.
Processing status.
Payment date where applicable.
Payment terms.
Invoice description.

Include invoice line items as a separate entity or a well-defined nested structure.

Line items should include:

Description.
Quantity.
Unit.
Unit price.
Net amount.
VAT rate.
VAT amount.
Gross amount.

Financial calculations must be internally consistent except where deliberately planted discrepancies exist.

Use Decimal for financial calculations rather than floating-point arithmetic.

Use EUR as the primary currency.

Include appropriate foreign-currency cases where useful, with explicit currency identification.

6.4 Purchase orders

Generate at least 200 purchase orders.

Include:

PO ID.
PO number.
Supplier ID.
Order date.
Delivery date.
Currency.
Net amount.
VAT amount.
Gross amount.
Purchasing employee.
PO status.
Line items.

Create realistic relationships between purchase orders and invoices.

Support partial deliveries and multiple goods receipts where appropriate.

6.5 Goods receipts

Generate at least 200 goods receipts.

Include:

Goods receipt ID.
GR number.
PO ID.
Supplier ID.
Receipt date.
Received quantities.
Accepted quantities.
Rejected quantities.
Receiving employee.
Warehouse.
Inspection status.

Create realistic cases involving partial deliveries, quantity discrepancies and delayed goods receipt recording.

6.6 Approvals

Generate at least 200 approval records.

Include:

Approval ID.
Invoice ID.
Employee ID.
Approval role.
Approval level.
Assigned timestamp.
Decision timestamp.
Outcome.
Comments.
Escalation status.

Support multiple approval steps.

Generate realistic approval delays and escalations.

6.7 Payments

Generate at least 200 payment records.

Include:

Payment ID.
Invoice ID.
Supplier ID.
Payment reference.
Payment date.
Amount.
Currency.
Payment status.
Payment method.
Simulated bank reference.

All payment information is synthetic.

Never connect to banking services or initiate real payments.

6.8 Emails

Generate at least 200 fictional email records.

Include:

Email ID.
Timestamp.
Sender.
Recipient.
Subject.
Body.
Related supplier ID where identifiable.
Related invoice ID where identifiable.
Department.
Communication category.

Emails should resemble realistic German business correspondence.

Include both German and English messages.

Examples:

Invoice submission.
Missing PO clarification.
Payment status enquiry.
VAT discrepancy.
Missing goods receipt.
Duplicate invoice notification.
Approval reminder.
Supplier master data update.
Overdue payment enquiry.

Email content must provide enough contextual information for future LLM-based event extraction.

Do not manually assign a process activity based solely on a fabricated narrative. Store communication metadata separately from any later extracted process events.

6.9 Support tickets

Generate at least 100 fictional AP support tickets.

Include:

Ticket ID.
Created timestamp.
Closed timestamp where applicable.
Category.
Priority.
Status.
Description.
Resolution.
Department.
Related invoice ID.
Related supplier ID.
Assigned employee.

Create realistic recurring support issues.

6.10 Process events

Generate at least 2,000 process events.

This dataset is particularly important for Stage 3.

Each event must contain:

Event ID.
Case ID.
Invoice ID.
Activity.
Timestamp.
Department.
Employee ID where applicable.
Role.
Outcome.
Supplier ID.
Exception category where applicable.
Source system.
Event description where useful.

Use consistent activity naming.

Generate plausible activities such as:

Invoice received.
Invoice registered.
Supplier identified.
Invoice validated.
PO matched.
Goods receipt matched.
Approval requested.
Approval completed.
Exception detected.
Supplier contacted.
Clarification received.
Invoice corrected.
Invoice posted.
Payment scheduled.
Payment completed.
Invoice rejected.

IMPORTANT:

Generate process events as synthetic operational records with plausible sequences and timestamps.

Do not claim these events were discovered through process mining.

Actual process discovery belongs to Stage 3.

Generate genuine variations in process paths rather than one identical sequence for every invoice.

7. CONTROLLED ERROR INJECTION

Plant deliberate data quality problems and operational inefficiencies.

Include at least the following categories:

Duplicate invoices.
Incorrect VAT rates.
Incorrect VAT amounts.
Missing purchase orders.
Goods receipt discrepancies.
Invoice-to-PO amount mismatches.
Invalid IBAN formats or checksums.
Missing supplier master information.
Delayed approvals.
Rework loops.
Overdue invoices.
Incorrect invoice references.
Duplicate payment references.
Inconsistent supplier information.
Missing goods receipt records.
Incorrect invoice line-item totals.

Do not simply generate random corrupted records.

Create deliberate, controlled anomalies with identifiable expected detection outcomes.

For each planted error, record:

Ground-truth ID.
Entity type.
Entity ID.
Related entity IDs.
Error category.
Error description.
Expected detection target.
Severity.
Injection method.
Relevant fields.
Whether the error is independently detectable.
Whether it interacts with other planted errors.

Ensure some records contain multiple interacting issues where realistic.

However, make every planted issue independently identifiable through its ground-truth record.

Document the error injection methodology.

8. CRITICAL: GROUND-TRUTH SEPARATION

Ground truth must be stored separately from operational data.

Suggested structure:

data/ raw/ ground_truth/

Operational records must never contain ground-truth labels or hidden detection answers.

Ground-truth records must not be joined into the normal operational dataset.

Design the generator so future detection algorithms can process operational records without accessing the ground-truth directory.

The generator may use ground truth internally during generation and testing, but downstream application components must not automatically load it.

Provide explicit validation tests demonstrating this separation.

Ground truth should support future precision, recall and detection-performance calculations.

Never leak planted-error labels into emails, invoice descriptions or operational fields in a way that directly reveals the answer unless that disclosure is a deliberate realistic business communication.

9. GERMAN BUSINESS REALISM

Use realistic German business conventions.

Include:

EUR currency.
German date formats in human-readable documents.
ISO timestamps in structured data.
German VAT rates, including standard and reduced rates where appropriate.
Plausible German payment terms.
German IBAN formatting.
German VAT ID format.
German supplier addresses.
German business terminology.
German and English correspondence.

Use valid deterministic validation for IBAN checksums where applicable.

Do not use real personal information.

Do not use real companies' actual bank details.

All identities and records must be explicitly fictional.

Document any simplifications or limitations.

10. DATA MODELS AND VALIDATION

Use Pydantic models for all important entities.

Reuse the existing Stage 0 Pydantic and settings architecture where possible.

Models should include:

Appropriate field types.
Required-field validation.
Date validation.
Decimal financial validation.
Currency validation.
Identifier consistency.
Referential integrity checks.
Sensible enumerations.
Clear validation errors.

Avoid unnecessary duplication of model definitions.

Use shared base models where sensible.

The generated records must be validated before export.

Provide a data quality report describing:

Record counts.
Missing values.
Duplicate identifiers.
Referential integrity violations.
Invalid dates.
Invalid financial calculations.
Ground-truth counts by category.

Expected deliberate errors should be distinguished from accidental generator defects.

11. REPRODUCIBILITY

The generator must be reproducible.

Requirements:

Fixed default random seed.
Configurable seed.
Configurable record counts.
Deterministic record generation.
Deterministic error injection.
Stable identifier generation.
Consistent output ordering.
Documented generation configuration.

Running the same configuration twice must produce identical logical datasets.

Where output metadata contains generation timestamps, separate nondeterministic metadata from the reproducible business records.

Add tests verifying reproducibility.

12. OUTPUT FORMATS AND DIRECTORY STRUCTURE

Use the existing project architecture.

Suggested output:

data/ raw/ suppliers/ employees/ departments/ invoices/ invoice_line_items/ purchase_orders/ purchase_order_line_items/ goods_receipts/ approvals/ payments/ emails/ support_tickets/ process_events/

ground_truth/
    planted_errors/
    generation_metadata/
    quality_reports/


Use CSV as the baseline portable format.

Use Parquet where the available dependencies support it.

Do not introduce unnecessary heavy dependencies.

Use appropriate existing dependencies such as pandas and pyarrow if already available or justified.

If Parquet requires an additional dependency, add it with compatible version constraints and document the reason.

Use UTF-8 encoding.

Ensure German characters are preserved correctly.

Avoid unnecessary duplication of large datasets.

Provide a manifest describing generated files, record counts, schemas, seed and configuration.

13. COMMAND-LINE INTERFACE

Provide an easy command to generate the dataset.

For example:

python scripts/generate_synthetic_data.py

Support optional arguments such as:

--seed --suppliers --invoices --purchase-orders --goods-receipts --output-dir

The default command must generate a complete dataset meeting the minimum requirements.

Allow a smaller dataset for quick testing.

Do not hardcode dataset sizes in the generator.

Document all available options.

14. SAMPLE INVOICE DOCUMENTS

Where practical, generate a small collection of synthetic sample invoice files for future Stage 5 development.

Prioritise structured sample data or simple deterministic invoice representations.

If PDF generation requires an additional dependency, assess whether it is justified.

Do not expand Stage 1 unnecessarily into full document intelligence.

Do not implement OCR, XRechnung parsing, ZUGFeRD parsing or LLM document extraction. These belong to Stage 5.

15. TESTING REQUIREMENTS

Create meaningful pytest tests.

At minimum test:

A. Record counts

At least 100 suppliers.
At least 500 invoices.
At least 200 purchase orders.
At least 200 goods receipts.
At least 2,000 process events.
At least 300 emails and support tickets combined.
At least 200 approval records.
At least 200 payment records.
At least 25 employees.
At least 5 departments.

B. Pydantic validation

Valid records pass.
Invalid records fail.
Financial validation works.
Date validation works.
Identifier validation works.

C. Referential integrity

Every referenced supplier exists.
Every referenced employee exists.
Every invoice references valid related records where applicable.
PO and GR relationships are consistent.
Approval records reference valid invoices and employees.
Payment records reference valid invoices.
Process events reference valid cases and invoices.

C. Ground truth

All planted errors have corresponding ground-truth records.
Ground-truth records reference existing entities.
Ground-truth labels are absent from operational datasets.
Error categories are represented.
No accidental ground-truth leakage occurs.

D. Reproducibility

Identical seed and configuration produce identical business records.
Different seeds produce different datasets.

E. Data quality

No accidental duplicate primary keys.
No unexpected nulls in mandatory fields.
No invalid financial calculations except explicitly planted anomalies.
No unexpected referential integrity violations.

F. CLI

Default generation works.
Custom generation sizes work.
Output directory can be configured.
Invalid arguments are handled clearly.

G. Export

CSV files can be read back.
Parquet files can be read back where supported.
German characters survive round-trip validation.

Use temporary directories for tests wherever practical.

Avoid making the test suite unnecessarily slow.

Do not weaken existing Stage 0 tests.

Run the complete project test suite after implementation.

Report actual test results only.

16. DOCUMENTATION

Create or update appropriate documentation.

At minimum create:

docs/methodology/SYNTHETIC_DATA_METHODOLOGY.md

Document:

Fictional company profile.
Dataset domains.
Record counts.
Generation architecture.
Random seed strategy.
Data relationships.
Error injection methodology.
Ground-truth separation.
German business assumptions.
Known simplifications.
Reproducibility.
Limitations.

Create:

docs/architecture/STAGE_1_DATA_MODEL.md

Document:

Entities.
Important attributes.
Primary identifiers.
Foreign-key relationships.
Data flow.
Operational data versus ground truth.
Future-stage integration considerations.

Update README.md to explain the generated dataset without claiming later-stage capabilities are implemented.

Update DECISIONS.md with important Stage 1 design decisions.

17. SCOPE CONTROL

Stage 1 is exclusively synthetic data generation and ground truth.

DO NOT start:

DuckDB data ingestion.
Bronze/Silver/Gold transformations.
SQL analytics.
Databricks integration.
Process mining.
pm4py analysis.
Groq event extraction.
Automation scoring.
ROI calculations.
Document intelligence.
Exception agent.
Chatbot.
Before/after simulation.
Integrated dashboard.

These belong to later stages.

Do not install future-stage dependencies without a genuine Stage 1 requirement.

18. GIT AND VERSION CONTROL

Work in the existing repository.

Preserve all existing commits and branches.

Do not recreate the Git repository.

Do not rewrite Git history.

Do not amend or squash the Stage 0 commits.

Create meaningful new commits for Stage 1.

Suggested commit structure:

feat: expand NordWerk synthetic business data models
feat: generate relational AP operational datasets
feat: add controlled error injection and ground truth
test: validate synthetic data quality and reproducibility
docs: document Stage 1 synthetic data methodology

You may adjust commit grouping to reflect actual implementation.

Run secret-exclusion checks.

Never commit:

.env
API keys
Private credentials
Virtual environments
Cache files
Temporary files

Push completed commits to:

https://github.com/munshineel/TransmutIQ

Verify the remote branch after pushing.

If GitHub permissions prevent pushing:

Preserve all local commits.
Diagnose the actual error.
Do not create another repository.
Do not overwrite or rebuild anything.
Report the blocker honestly.
19. BUILD STATUS MANAGEMENT

Continuously maintain BUILD_STATUS.md.

At completion record:

Stage number and title.
Status.
Completed tasks.
Dataset record counts.
Files created and modified.
Tests executed.
Actual test results.
Known issues.
Pending work.
Commit hashes.
GitHub push verification.
Exact next stage.

Stage 1 must only be marked COMPLETE when its acceptance criteria are satisfied.

Do not mark untested functionality complete.

Do not mark the stage complete if critical tests fail or the implementation is incomplete.

20. FINAL ACCEPTANCE CRITERIA

Stage 1 is complete only when:

All minimum dataset sizes are met.
All major entities have validated Pydantic models.
Operational datasets are relationally consistent.
Controlled planted errors exist.
Ground truth is separate from operational records.
Reproducibility is demonstrated.
CSV exports work.
Parquet exports work where configured.
Data quality reports are generated.
Tests cover all critical requirements.
The complete existing test suite passes.
Documentation is updated.
BUILD_STATUS.md is updated.
DECISIONS.md is updated.
Git commits are created.
GitHub push is verified, or any blocker is honestly documented.
21. FINAL RESPONSE

When finished, provide a structured report containing:

Stage 1 completion status.
Repository URL.
Dataset record counts by entity.
Number of planted errors by category.
Ground-truth separation implementation.
Data quality validation results.
Reproducibility test results.
CSV and Parquet export status.
New files and important modified files.
Dependencies added and reasons.
Full pytest results.
Known issues and limitations.
Git commit hashes.
GitHub push verification.
Exact next action.

Do not invent metrics or claim unexecuted tests passed.

Do not claim that process mining or automation functionality exists yet.

Stop after Stage 1.

Do not begin Stage 2.

NEXT SESSION

STAGE 2 — BRONZE/SILVER/GOLD DATA PLATFORM WITH DUCKDB AND SQL.

The next development session must begin by reading PROJECT_BRIEF.md and BUILD_STATUS.md and inspecting the actual repository state.
```
