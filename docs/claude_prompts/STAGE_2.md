# Stage 2 — Data engineering and analytical warehouse

> **Status of this file: FINAL.** The detailed Stage 2 prompt was provided by
> the project owner on 2026-11-30 and is reproduced verbatim below, followed by
> the owner's Stage 1 preservation instructions sent with it.

## Stage 1 preservation instructions (sent with the prompt)

```
IMPORTANT — STAGE 1 PRESERVATION
The latest Stage 1 fix is committed on main at 7f6b4e1.
Preserve all existing Stage 1 functionality, including:

* The original seed-42 synthetic dataset.
* Ground-truth separation.
* The .gitattributes configuration.
* CSV line-ending normalization.
* All Stage 1 regression tests.

Do not recreate, overwrite or unnecessarily modify working Stage 1 functionality.
Before implementation:

1. Pull the latest origin/main.
2. Verify the current commit.
3. Inspect BUILD_STATUS.md and all existing project documentation.
4. Run the existing test suite and record the actual results.
5. Investigate any failures before proceeding.

Then execute Stage 2 autonomously after my prompt
```

## Detailed prompt (verbatim)

```
TRANSMUTIQ — STAGE 2
DATA ENGINEERING AND ANALYTICAL WAREHOUSE

Stage: 2 of 10
Company: NordWerk GmbH
Repository: https://github.com/munshineel/TransmutIQ
Expected starting commit: Verify the actual current main branch. Stage 1 was reported complete at bc6cbdc.
Development environment: Claude Code connected to the existing GitHub repository
Local environment: Windows, Python 3.11 and 3.13
Execution mode: Fully autonomous

1. YOUR ROLE

Act as a principal data engineer, analytics engineer, SQL developer, Python developer, data architect and QA engineer.

Your task is to implement the complete Stage 2 data platform directly in the existing TransmutIQ repository.

Do not provide a tutorial or isolated code snippets.

Build the actual working application infrastructure.

Inspect, design, implement, execute, test, debug, document, commit and push the completed work.

Work autonomously.

Make sensible technical decisions without unnecessary questions.

Do not begin Stage 3 or any subsequent stage.

2. MANDATORY INITIAL INSPECTION

Before making changes, read:

PROJECT_BRIEF.md
BUILD_STATUS.md
DECISIONS.md
README.md
docs/claude_prompts/STAGE_2.md
Existing Stage 1 architecture and data methodology documentation.

Inspect the actual repository, including:

Git branch and commit history.
Git working-tree status.
Python package structure.
Existing Pydantic models.
Synthetic data generator.
Operational data loader.
Source CSV files.
Source Parquet files.
Ground-truth directory.
Existing tests.
Dependency declarations.
Existing documentation.

Verify the actual current Stage 1 implementation.

The expected Stage 1 dataset was generated using seed 42.

Reported dataset:

Entity	Records
Suppliers	120
Vendor master records	120
Invoices	720
Purchase orders	320
Goods receipts	360
Approvals	567
Payments	700
Emails	675
Support tickets	160
Process events	7,584
Ground-truth labels	283

There are 176 deliberately planted errors and 107 downstream consequences across 16 categories.

These counts are reference values. Verify the actual committed files rather than assuming them.

Stage 1 previously reported 191 passing tests and one skipped optional live Groq test.

A local reproducibility test was subsequently reported as failing after dependency installation. Inspect the current test status and repository state.

Do not assume this issue has been resolved.

Do not modify or overwrite the Stage 1 dataset unnecessarily.

If an existing Stage 1 defect prevents Stage 2 execution, investigate and fix it with the smallest appropriate change. Preserve the original operational data and ground truth.

Record the initial commit hash and Git state.

3. STAGE 2 OBJECTIVE

Build a complete, reusable Medallion data platform using:

Python.
DuckDB.
SQL.
Pandas.
Parquet.
PyArrow.

Implement:

BRONZE → SILVER → GOLD

The platform must transform the existing NordWerk operational datasets into reliable, validated, analytical datasets.

DuckDB is the primary local analytical database.

The application must work completely without Databricks, Spark or Power BI.

The architecture must be suitable for future migration to Databricks.

4. ARCHITECTURAL PRINCIPLES
Bronze — Raw data

Bronze stores ingested source records with minimal transformation.

Requirements:

Preserve original source information.
Preserve source identifiers.
Preserve original business values.
Record ingestion metadata.
Record source filenames.
Record ingestion timestamps.
Record record counts.
Track source checksums where appropriate.
Support reproducible ingestion.
Prevent accidental duplicate ingestion.

Bronze must not silently correct business anomalies.

Silver — Cleaned and validated data

Silver contains standardized and validated operational data.

Requirements:

Schema validation.
Data type normalization.
Timestamp normalization.
Date standardization.
Supplier ID normalization.
Invoice field standardization.
Currency standardization.
Null validation.
Referential integrity.
Duplicate identification.
Financial validation.
Data quality flags.

Important: Cleaning must never mean silently removing suspicious financial records.

Preserve business anomalies such as:

Incorrect VAT.
Invalid IBAN.
Duplicate invoices.
Missing PO references.
Amount discrepancies.
Missing supplier information.
Goods receipt discrepancies.

Do not fabricate missing business information.

Retain traceability to Bronze records.

Gold — Analytical warehouse

Gold contains business-ready analytical datasets.

ALL Gold transformations must be implemented in SQL.

Python may orchestrate SQL execution and exports but must not replace Gold SQL business transformations with Pandas calculations.

Use DuckDB to execute the SQL.

5. BRONZE IMPLEMENTATION

Build a reusable ingestion framework.

Ingest all applicable operational Stage 1 datasets:

Suppliers.
Supplier master records.
Employees.
Departments.
Invoices.
Invoice line items, if present.
Purchase orders.
Purchase order line items, if present.
Goods receipts.
Approvals.
Payments.
Emails.
Support tickets.
Process events.

Use actual existing Stage 1 schemas.

Do not invent replacement schemas.

Implement:

Source file discovery.
CSV ingestion.
Parquet ingestion.
Schema inspection.
DuckDB table creation.
Ingestion metadata.
Record-count verification.
Source-to-Bronze reconciliation.
Duplicate ingestion protection.
Clear error handling.
Repeatable full-refresh execution.

Create an appropriate Bronze schema.

Suggested tables:

bronze.suppliers bronze.supplier_master bronze.employees bronze.departments bronze.invoices bronze.purchase_orders bronze.goods_receipts bronze.approvals bronze.payments bronze.emails bronze.support_tickets bronze.process_events

Adapt to actual Stage 1 entities.

Create ingestion metadata tables recording:

Dataset name.
Source path.
Source format.
Source checksum.
Ingestion timestamp.
Record count.
Execution ID.
Status.

Ensure the same source file is not accidentally appended multiple times.

6. SILVER IMPLEMENTATION

Build standardized Silver datasets.

Use appropriate SQL transformations and Python validation orchestration.

6.1 Standardization

Implement:

Consistent column naming.
Correct data types.
Timestamp normalization.
Date normalization.
Decimal financial fields.
Currency normalization.
Consistent categorical values.
Supplier ID normalization.
Invoice identifier normalization.
Explicit null handling.
6.2 Financial checks

Validate:

Net amount.
VAT amount.
Gross amount.
VAT rate.
Line-item totals.
Currency consistency.
Invoice versus PO amounts.
Invoice versus goods receipt amounts.

Never silently correct discrepancies.

6.3 Supplier checks

Validate:

Supplier references.
Supplier master data.
VAT ID format.
IBAN structure and checksum where applicable.
Missing supplier information.
Supplier status.

Do not incorrectly assume all suppliers must have German VAT IDs.

6.4 Invoice checks

Validate:

Invoice number.
Invoice date.
Due date.
Supplier ID.
PO reference.
Currency.
Invoice amounts.
Duplicate invoice candidates.
Approval relationships.
Payment relationships.
6.5 Procurement checks

Validate:

PO references.
Supplier consistency.
Goods receipt relationships.
Quantity discrepancies.
Amount discrepancies.
Missing goods receipts.
Partial deliveries.
6.6 Process-event checks

Validate:

Case ID.
Invoice ID.
Activity.
Timestamp.
Department.
Role.
Outcome.
Supplier ID.
Exception category.

Preserve legitimate rework and exception sequences.

Do not fabricate missing process events.

6.7 Data quality framework

Implement a reusable quality-checking system.

Each check should record:

Dataset.
Check name.
Severity.
Description.
Affected record count.
Affected record identifiers where appropriate.
Execution timestamp.

Clearly distinguish:

A. Technical data defects.

B. Business anomalies.

For example, an incorrect VAT amount deliberately planted in the synthetic data is a business anomaly, not a pipeline defect.

Generate a machine-readable data quality report.

7. GOLD ANALYTICAL WAREHOUSE

Create SQL transformation files under:

sql/gold/

Implement at least the following analytical datasets.

7.1 Invoice KPIs

Create an invoice-level fact dataset.

Include relevant information from:

Invoices.
Suppliers.
Purchase orders.
Goods receipts.
Approvals.
Payments.

Define the grain explicitly.

Avoid duplicate invoice rows caused by one-to-many relationships.

7.2 Supplier performance

Calculate:

Invoice volumes.
Total invoiced amount.
Average invoice amount.
Payment delays.
Overdue invoice counts.
Exception frequency.
Supplier activity by month.
7.3 Processing times

Calculate measurable invoice lifecycle durations using actual available timestamps.

Include:

Receipt to registration.
Registration to validation.
Validation to approval.
Approval to posting where available.
Posting to payment where available.
Total observed processing duration.

Missing timestamps must remain missing.

Do not invent process stages.

7.4 Approval delays

Calculate:

Approval volumes.
Approval duration.
Average approval time.
Median approval time where supported.
Pending approvals.
Delayed approvals.
Approval outcomes.
Approval performance by department and role.
7.5 Exception categories

Provide analytical summaries of observable operational exceptions.

Use Silver validation indicators and operational source information.

Do not use ground-truth labels to generate Gold exception categories.

7.6 Process activity statistics

Create activity-level summaries from operational process events:

Activity frequency.
Invoice volumes by activity.
Activity frequency by month.
Outcome distribution.
Department distribution.
Average observed time between activities where calculable.

Do not claim this is process discovery. That belongs to Stage 3.

7.7 Automation opportunity inputs

Prepare business-ready input metrics for Stage 4:

Transaction volumes.
Exception frequencies.
Manual activity indicators where available.
Processing durations.
Rework indicators.
Approval delays.
Supplier-related workload.

Do not calculate final automation scores or ROI. Those belong to Stage 4.

7.8 Monthly finance performance

Calculate:

Invoice count by month.
Invoice value by month.
Paid invoice value.
Outstanding invoice value.
Overdue invoice value.
Average invoice value.
Payment performance.
Currency-aware financial summaries.

Never aggregate different currencies into one misleading monetary total.

7.9 AP operational KPIs

Create a consolidated KPI dataset containing:

Total invoices.
Total invoice value.
Average invoice value.
Paid invoices.
Outstanding invoices.
Overdue invoices.
Average approval duration.
Average observed processing duration.
Exception counts.
Invoice volume by status.
Monthly invoice volumes.

Document the exact definition and calculation of every KPI.

8. DATABASE IMPLEMENTATION

Create a persistent DuckDB database.

Default location:

data/transmutiq.duckdb

Make the path configurable.

Use separate schemas:

bronze
silver
gold
metadata

Do not load ground truth into any of these schemas.

Implement:

Database initialization.
Connection management.
Schema creation.
Transformation execution.
Error handling.
Database rebuild.
Safe closure of connections.

Generated DuckDB files should normally be excluded from Git.

The database must be reproducible from the committed operational source data.

9. PIPELINE ORCHESTRATION

Create a reusable pipeline under:

src/transmutiq/data_platform/

Suggested modules:

database.py
ingestion.py
bronze.py
silver.py
gold.py
quality.py
pipeline.py
exports.py

Adapt the architecture to existing conventions.

Create an executable script:

scripts/run_data_pipeline.py

The pipeline must:

Load application settings.
Initialize DuckDB.
Discover operational source datasets.
Ingest Bronze.
Validate Bronze.
Execute Silver transformations.
Run Silver quality checks.
Execute Gold SQL.
Validate Gold outputs.
Export analytical datasets.
Generate execution reports.
Print a useful summary.

Support practical CLI options such as:

--full-refresh --skip-exports --validate-only --output-dir

Implement incremental processing where practical.

For incremental ingestion:

Identify new or modified source files.
Use checksums or reliable metadata.
Prevent duplicate records.
Preserve source traceability.
Make reruns safe.

If full-refresh is requested, rebuild the database from operational sources.

A normal rerun must not inflate record counts.

Log pipeline execution IDs, durations, statuses and errors.

10. EXPORTS

Export Gold datasets into:

exports/csv/ exports/parquet/ exports/powerbi/

Requirements:

CSV exports.
Parquet exports.
Consistent schemas.
Read-back verification.
Business-friendly column names where appropriate.
Documented financial units and currencies.

Create an export manifest containing:

Dataset name.
Description.
Record count.
Column names.
Data types.
Generation timestamp.
Source tables.
SQL transformation file.
Output file paths.

Do not export ground-truth labels.

11. DATA DICTIONARY

Create:

docs/methodology/DATA_DICTIONARY.md

Document:

Dataset name.
Layer.
Table name.
Column name.
Data type.
Description.
Business definition.
Source dataset.
Transformation logic.
Nullability where known.

Include the Bronze, Silver and Gold datasets.

Keep the data dictionary aligned with the actual implemented schemas.

12. DATABRICKS PREPARATION

Prepare:

sql/databricks/

The directory must contain meaningful migration-ready SQL or clearly documented equivalents.

Document:

DuckDB-specific functions.
Portable SQL.
Databricks SQL differences.
Schema mapping.
Parquet integration.
Future Delta Lake considerations.
Migration approach.

Also document how a future PySpark implementation could reproduce the transformations.

Do not install PySpark unless genuinely required and justified.

Do not create a non-functional PySpark implementation simply to populate a directory.

Do not claim that Databricks or PySpark has been tested.

The application must continue to run locally without either.

13. GROUND-TRUTH PROTECTION

This requirement is mandatory.

The directory:

data/ground_truth/

must remain completely separate from operational processing.

The Stage 2 pipeline must never load ground-truth labels into:

Bronze.
Silver.
Gold.
DuckDB operational schemas.
Data quality reports.
CSV exports.
Parquet exports.
Power BI exports.

Do not use ground truth to correct operational records or generate analytical results.

Ground truth is reserved for later controlled evaluation.

Add explicit tests verifying that:

Ground truth is excluded from source discovery.
No ground-truth tables exist.
No ground-truth labels appear in Gold.
No ground-truth exports are generated.
The complete pipeline executes without reading ground-truth labels.
14. TESTING

Preserve all existing Stage 0 and Stage 1 tests.

Create comprehensive Stage 2 tests.

Test:

Bronze
Source discovery.
CSV ingestion.
Parquet ingestion.
Record counts.
Metadata.
Checksums where implemented.
Duplicate ingestion protection.
Full refresh.
Source reconciliation.
Silver
Schema validation.
Timestamp normalization.
Supplier ID normalization.
Financial validation.
Duplicate identification.
Referential integrity.
Business anomaly preservation.
Quality reporting.
Gold
SQL execution.
Dataset creation.
Correct table grain.
KPI calculations.
Financial reconciliation.
Currency separation.
Approval duration calculations.
Processing time calculations.
Supplier performance.
Exception summaries.
Monthly financial summaries.
Exports
CSV creation.
Parquet creation.
Read-back verification.
Schema consistency.
Manifest creation.
Pipeline
Full execution.
Repeat execution.
Full refresh.
Incremental ingestion.
Error handling.
Logging.
Ground truth
Directory exclusion.
No ground-truth database tables.
No ground-truth exports.

Use isolated temporary directories and DuckDB databases in tests.

Run the full existing test suite.

Where possible, verify Python 3.11 and 3.13 compatibility.

If only one version is available in the cloud environment, report this honestly.

Do not weaken tests or change expected results simply to obtain a passing suite.

15. DOCUMENTATION

Create:

docs/architecture/STAGE_2_DATA_PLATFORM.md

Include:

Architecture overview.
Medallion responsibilities.
Database structure.
Bronze ingestion design.
Silver standardization.
Gold analytical warehouse.
SQL dependencies.
Pipeline orchestration.
Incremental processing.
Data quality framework.
Export architecture.
Ground-truth separation.
Databricks migration considerations.

Create:

docs/methodology/DATA_QUALITY_METHODOLOGY.md

Document:

Technical defects versus business anomalies.
Data validation rules.
Financial controls.
Duplicate identification.
Referential integrity.
Quality report interpretation.
Known limitations.

Update:

README.md
BUILD_STATUS.md
DECISIONS.md

Update PROJECT_BRIEF.md only if required to reflect the implemented architecture.

Do not advertise unimplemented functionality.

16. ENGINEERING QUALITY

Maintain clean, modular and maintainable code.

Requirements:

Meaningful logging.
Explicit error handling.
Configurable paths.
Type hints.
Reusable components.
Clear SQL.
Reproducible transformations.
Efficient DuckDB operations.
Appropriate Pandas usage.
Parquet support.

Avoid unnecessary row-by-row processing.

Prefer SQL for analytical transformations.

Do not overengineer the pipeline.

17. DEPENDENCIES

Inspect existing dependencies before adding anything.

Reuse existing:

DuckDB.
Pandas.
PyArrow.
Pydantic.
Pytest.

Add only dependencies that are genuinely required.

Do not install future-stage dependencies.

Maintain compatibility with Python 3.11 and 3.13 where practical.

18. STRICT SCOPE CONTROL

Stage 2 is exclusively the data engineering and analytical warehouse stage.

Do not begin:

Groq event extraction.
LLM-powered process discovery.
pm4py process mining.
Process maps.
Process variant discovery.
Bottleneck discovery.
Automation opportunity scoring.
ROI calculations.
Document intelligence.
Invoice exception agents.
Chatbots.
Before/after simulation.
Integrated Streamlit dashboard.

These belong to later stages.

Do not mark later stages complete.

19. GIT AND GITHUB

Work in the existing repository.

Preserve all existing commits and history.

Do not recreate the repository.

Do not rewrite Git history.

Create meaningful commits reflecting actual work.

Suggested commit groups:

feat: add DuckDB data platform foundation
feat: implement Bronze ingestion
feat: implement Silver standardization and quality checks
feat: add SQL-based Gold analytical warehouse
feat: implement pipeline orchestration and exports
test: add Medallion pipeline integration tests
docs: document Stage 2 architecture and methodology

Adapt commit grouping to actual implementation.

Run secret and repository hygiene checks.

Never commit:

.env
API keys.
Private credentials.
Virtual environments.
Cache files.
Temporary files.
Generated DuckDB databases unless specifically justified.

Push to:

https://github.com/munshineel/TransmutIQ

Verify:

Remote main branch.
Final commit hash.
Commit history.
Local and remote synchronisation.
Visibility of new files on GitHub.

If pushing fails, preserve local commits and diagnose the actual permission issue.

Do not create another repository.

20. BUILD STATUS AND PROGRESS MANAGEMENT

Continuously maintain BUILD_STATUS.md.

At completion record:

Stage number and title.
Completion status.
Starting commit.
Final commit.
Completed functionality.
Bronze tables and record counts.
Silver tables and record counts.
Gold datasets and record counts.
SQL files created.
Export files created.
Data quality results.
Tests executed.
Actual test results.
Python versions tested.
Dependencies added.
Known issues.
Pending work.
GitHub push verification.
Exact next stage.
Exact resumption instructions.

Also save the final Stage 2 execution instructions in:

docs/claude_prompts/STAGE_2.md

Do not mark Stage 2 complete until its acceptance criteria are satisfied.

21. FINAL ACCEPTANCE CRITERIA

Stage 2 is complete only when:

DuckDB database works locally.
All applicable operational source datasets are ingested.
Bronze preserves source information.
Ingestion metadata is recorded.
Duplicate ingestion is controlled.
Silver standardization works.
Data quality checks work.
Business anomalies remain detectable.
Referential integrity checks work.
Gold transformations are implemented in SQL.
All required Gold analytical datasets exist.
Financial calculations are validated.
One-to-many joins preserve the intended grain.
Different currencies are not incorrectly aggregated.
Ground truth remains excluded.
CSV exports work.
Parquet exports work.
Power BI-ready exports are available.
Data dictionary is complete.
Pipeline is repeatable and reproducible.
Tests pass.
Existing Stage 0 and Stage 1 tests remain intact and passing.
Documentation is complete.
BUILD_STATUS.md and DECISIONS.md are updated.
Meaningful Git commits exist.
GitHub push is verified, or any blocker is honestly documented.
22. FINAL RESPONSE

Provide a structured report containing:

Stage 2 completion status.
Repository URL.
Starting commit hash.
Final commit hash.
DuckDB database location.
Bronze datasets and record counts.
Silver datasets and record counts.
Gold analytical datasets.
SQL transformations implemented.
Data quality results.
Financial reconciliation results.
Ground-truth exclusion verification.
CSV and Parquet exports.
Power BI readiness.
Pipeline execution commands.
Dependencies added.
Full pytest results.
Python versions tested.
Known issues and limitations.
Git commit hashes.
GitHub push verification.
Exact instructions for the next stage.

Never fabricate metrics, test results or deployment claims.

Do not claim process discovery has been implemented.

Do not begin Stage 3.

Stop after Stage 2.

NEXT SESSION

STAGE 3 — LLM-POWERED PROCESS DISCOVERY USING GROQ AND PM4PY.

The next session must begin by reading PROJECT_BRIEF.md and BUILD_STATUS.md and inspecting the actual repository state.
```
