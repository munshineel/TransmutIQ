# Stage 3 — LLM-powered process discovery using Groq and pm4py

> **Status of this file: FINAL.** The detailed Stage 3 prompt was provided by
> the project owner on 2026-11-30 and is reproduced verbatim below. It was sent
> together with the owner's standing preservation instructions (preserve the
> seed-42 dataset, ground-truth separation, `.gitattributes`, CSV line-ending
> normalisation and all Stage 1 regression tests; pull and verify `origin/main`,
> read BUILD_STATUS and the docs, run and record the baseline tests and
> investigate failures before implementing). See `docs/claude_prompts/STAGE_2.md`
> for the verbatim wording of those instructions.

## Detailed prompt (verbatim)

```text
TRANSMUTIQ — STAGE 3
LLM-POWERED PROCESS DISCOVERY USING GROQ AND PM4PY
Stage: 3 of 10
Company: NordWerk GmbH (fictional German manufacturing company)
Repository: https://github.com/munshineel/TransmutIQ
Branch: main
Starting commit: Verify actual repository state before implementation.
Development environment: Claude Code connected to the existing GitHub repository.
Execution mode: Fully autonomous.
1. YOUR ROLE
Act as a principal AI engineer, data engineer, process mining specialist, Python developer, business process analyst and QA engineer.
Your responsibility is to implement the complete Stage 3 Discover layer directly in the existing TransmutIQ repository.
Do not provide a tutorial, implementation proposal or isolated code snippets.
Build the actual working functionality.
Inspect, design, implement, execute, test, debug, document, commit and push the completed work.
Work autonomously and make sensible engineering decisions.
Do not ask unnecessary questions.
Do not begin Stage 4 or subsequent stages.
2. MANDATORY INITIAL INSPECTION
Before modifying anything, read:

* PROJECT_BRIEF.md
* BUILD_STATUS.md
* DECISIONS.md
* README.md
* docs/claude_prompts/STAGE_3.md
* docs/architecture/STAGE_2_DATA_PLATFORM.md
* docs/methodology/SYNTHETIC_DATA_METHODOLOGY.md
* docs/methodology/DATA_QUALITY_METHODOLOGY.md
* docs/methodology/DATA_DICTIONARY.md

Inspect:

* Current Git branch and commit history.
* Working-tree status.
* Existing Python package structure.
* Stage 1 synthetic data generation.
* Stage 2 DuckDB database.
* Bronze, Silver and Gold schemas.
* Existing process events.
* Emails and support tickets.
* Existing SQL transformations.
* Existing application configuration.
* Groq provider implementation.
* Pydantic models.
* Existing tests.
* Dependency declarations.

The last reported Stage 2 commit is:
7eaa7c2
Verify the actual current commit rather than assuming it.
Run the existing test suite before making changes.
Record the actual baseline test results.
Preserve all existing Stage 0, Stage 1 and Stage 2 functionality.
Do not rewrite working functionality unnecessarily.
Do not recreate the repository or modify its identity.
3. STAGE 3 OBJECTIVE
Build a genuine process discovery platform that reveals how NordWerk GmbH's Accounts Payable department operates.
Use the existing operational datasets:

* Process events.
* Emails.
* Support tickets.
* Invoices.
* Purchase orders.
* Goods receipts.
* Approval records.
* Payments.
* Supplier information.

Combine existing structured operational events with additional events extracted from unstructured communications.
The objective is to discover:

1. Actual operational process flows.
2. Common process variants.
3. Activity frequencies.
4. Waiting times.
5. Bottlenecks.
6. Rework loops.
7. Process deviations.
8. Approval delays.
9. Exception patterns.
10. Department-level processing behaviour.

The results must be derived from actual operational records.
Do not manually construct process maps and present them as discovered processes.
4. ARCHITECTURE
Implement Stage 3 within the existing architecture.
Recommended package:
src/transmutiq/discovery/
Potential modules:

* models.py
* extraction.py
* event_extractor.py
* event_normalizer.py
* event_validation.py
* event_log.py
* process_discovery.py
* process_variants.py
* bottleneck_analysis.py
* rework_analysis.py
* waiting_time_analysis.py
* visualizations.py
* discovery_pipeline.py

Adapt this structure to the existing repository.
Do not create unnecessary modules merely to match this example.
Maintain clear separation between:
A. Operational source records.
B. Extracted communication events.
C. Normalized event logs.
D. Process mining outputs.
E. Analytical reports.
5. GROQ-POWERED EVENT EXTRACTION
Extend the existing Groq integration rather than creating an unnecessary second provider.
Use:

* Groq API.
* Existing application settings.
* GROQ_API_KEY.
* Pydantic.
* Structured outputs where supported by the selected model.
* Deterministic mock mode.

Check current Groq documentation and model availability before selecting a model.
Do not assume that a previously used model remains available.
Do not expose API credentials.
5.1 Event extraction schema
Create validated Pydantic models for extracted events.
Each event should contain:

* Event ID.
* Case ID.
* Invoice ID, when identifiable.
* Supplier ID, when identifiable.
* Activity.
* Event timestamp.
* Department.
* Employee ID, when identifiable.
* Employee role, when identifiable.
* Outcome.
* Exception category.
* Confidence score.
* Source type.
* Source record ID.
* Extraction method.
* Extraction timestamp.
* Evidence or supporting text.
* Validation status.

Use appropriate optional fields.
Do not force the LLM to invent missing information.
5.2 Extraction behaviour
Extract events from:

* Supplier emails.
* Internal AP emails.
* Support tickets.
* Other suitable unstructured operational records.

Identify activities such as:

* Invoice received.
* Invoice registered.
* Supplier contacted.
* Clarification requested.
* Clarification received.
* Missing PO identified.
* Goods receipt requested.
* Goods receipt confirmed.
* Approval requested.
* Approval completed.
* Approval delayed.
* Invoice corrected.
* Invoice rejected.
* Payment status requested.
* Payment completed.

These are examples, not mandatory events for every record.
The extraction must reflect the actual source content.
5.3 Critical timestamp requirements
Never invent timestamps.
Distinguish between:

* Explicitly stated event timestamps.
* Reliable source-record timestamps.
* Inferred or ambiguous timestamps.

Use source timestamps only when their relationship to the event is justified.
If the actual event time cannot be established, retain the uncertainty.
Do not silently substitute an email's received timestamp for an event timestamp described in its body.
5.4 Extraction reliability
Implement:

* Retry handling.
* Rate-limit handling.
* Timeout handling.
* Invalid structured response recovery.
* Missing field handling.
* Pydantic validation.
* Duplicate event detection.
* Confidence thresholds.
* Clear error logging.

Use bounded retries.
Do not retry indefinitely.
If extraction fails, retain the source record for subsequent processing.
Do not silently discard failed records.
5.5 Mock mode
The entire discovery pipeline must work without Groq credentials.
Implement deterministic extraction fallbacks.
Mock mode must:

* Produce reproducible results.
* Use actual source records.
* Respect available timestamps.
* Avoid fabricating unsupported activities.
* Follow the same Pydantic validation rules.
* Record that mock extraction was used.

Clearly distinguish:

* Groq-extracted events.
* Deterministically extracted events.
* Original operational process events.

Do not represent mock extraction as real LLM execution.
6. EVENT NORMALIZATION AND VALIDATION
Create a unified event-log schema compatible with pm4py.
Normalize:

* Case identifiers.
* Invoice identifiers.
* Activity names.
* Timestamps.
* Department names.
* Employee roles.
* Outcomes.
* Exception categories.

Preserve source identifiers and provenance.
Validate:

* Required case identifiers.
* Activity names.
* Timestamp validity.
* Timestamp ordering where applicable.
* Referential consistency where identifiable.
* Duplicate events.
* Missing timestamps.
* Invalid event sequences.

Do not automatically delete suspicious records.
Create a clear distinction between:

* Accepted events.
* Events accepted with warnings.
* Rejected events.
* Duplicate candidates.

Preserve the original source records.
7. PROCESS MINING USING PM4PY
Use pm4py to perform genuine process discovery.
Do not substitute manually coded diagrams for process mining algorithms.
7.1 Event log construction
Construct an event log with:

* Case ID.
* Activity.
* Timestamp.
* Relevant additional attributes.

Use the appropriate pm4py event-log structures or dataframe-based interfaces.
Validate that the event log is suitable for the selected discovery algorithms.
7.2 Process discovery
Implement suitable discovery algorithms, including where supported:

* Directly-Follows Graph (DFG).
* Inductive Miner.
* Petri net discovery.
* Process tree discovery.

Select appropriate algorithms based on event-log characteristics.
Generate actual process visualizations from discovered models.
Where model discovery is not possible because of insufficient data or invalid event logs, report the reason.
Never fabricate a process model to conceal insufficient evidence.
7.3 Process variants
Identify:

* Unique process variants.
* Variant frequencies.
* Percentage of total cases.
* Most common variants.
* Unusual variants.
* Variants involving rework.
* Variants involving exceptions.

Make the variant calculation reproducible.
7.4 Activity statistics
Calculate:

* Total event frequency.
* Unique cases per activity.
* Activity frequency by month.
* Activity frequency by department.
* Outcome distribution.
* Activity distribution by supplier category where available.

7.5 Waiting-time analysis
Calculate measurable elapsed time between relevant activities.
Include:

* Invoice received to registration.
* Registration to validation.
* Validation to approval request.
* Approval request to approval completion.
* Approval completion to posting.
* Posting to payment.

Only calculate durations when both timestamps are supported by actual events.
Distinguish:

* Processing time.
* Observed elapsed time.
* Waiting time.
* Missing observations.

Do not describe total elapsed time as active employee processing time.
7.6 Bottleneck analysis
Identify activities and transitions associated with:

* Long waiting times.
* High case volumes.
* Repeated delays.
* Approval backlogs.
* Exception-related delays.

Define bottleneck indicators transparently.
For example, consider:

* Median waiting time.
* 90th percentile waiting time.
* Number of affected cases.
* Percentage of cases exceeding a documented threshold.

Do not identify bottlenecks solely through arbitrary visual interpretation.
7.7 Rework analysis
Identify repeated activities and recurring transitions.
Examples:

* Repeated invoice validation.
* Repeated supplier clarification.
* Repeated approval requests.
* Repeated PO matching.
* Invoice correction followed by revalidation.

Calculate:

* Cases involving rework.
* Rework frequency.
* Repeated activity counts.
* Rework loops by category.
* Department-level rework patterns.

Use actual event sequences.
7.8 Process deviations
Identify deviations from common observed process patterns.
Examples:

* Approval completed before expected validation.
* Repeated exception handling.
* Unusually long gaps.
* Repeated supplier contact.
* Payment activity without an observable preceding posting event.

Be careful: absence of an event does not automatically prove that a business activity did not occur.
Report these as observable deviations or missing-event indicators, not definitive operational failures.
8. GOLD LAYER INTEGRATION
Integrate Stage 3 outputs with the existing Stage 2 DuckDB warehouse.
Preserve existing Bronze, Silver and Gold functionality.
Do not drop or overwrite existing analytical tables.
Create suitable Stage 3 Gold datasets, for example:

* gold.discovered_events
* gold.process_activity_statistics
* gold.process_variants
* gold.process_transitions
* gold.waiting_time_analysis
* gold.process_bottlenecks
* gold.process_rework_analysis
* gold.process_deviations
* gold.process_discovery_summary

Adapt names and schemas to existing conventions.
Ensure repeatable execution.
Store extraction provenance and discovery metadata.
Do not load ground-truth labels into any operational schema.
Where necessary, distinguish original operational events from extracted events using explicit source and extraction fields.
9. VISUALIZATIONS AND REPORTS
Generate actual process discovery visualizations.
Include:

1. Directly-Follows Graph.
2. Discovered process model.
3. Process variant frequency chart.
4. Activity frequency chart.
5. Waiting-time analysis.
6. Bottleneck analysis.
7. Rework analysis.
8. Department-level activity analysis.

Use suitable libraries already available or add justified dependencies.
Save visual outputs in an appropriate directory, for example:
exports/process_discovery/
Include:

* PNG or SVG visualizations.
* CSV analytical reports.
* Parquet analytical reports where supported.
* Structured event log.
* JSON discovery summary.

All diagrams must be generated from actual event-log analysis.
Include metadata describing:

* Event-log record count.
* Case count.
* Activity count.
* Discovery algorithm.
* Discovery timestamp.
* Extraction mode.
* Confidence and validation statistics.

10. GROUND-TRUTH PROTECTION
This is mandatory.
Never read:
data/ground_truth/
The discovery pipeline must work independently of ground truth.
Do not use planted-error labels to:

* Extract events.
* Correct operational records.
* Create process models.
* Identify bottlenecks.
* Classify process variants.
* Generate discovery reports.

Use only operational source records and validated extracted events.
Create explicit tests proving that:

* Ground truth is excluded from discovery source discovery.
* No ground-truth tables are created.
* No ground-truth labels enter Gold.
* No ground-truth exports are generated.
* Process inefficiencies are identified from operational evidence.

Ground truth may be used separately in controlled tests to evaluate discovery results, but it must never be an input to the discovery algorithms.
11. DISCOVERY QUALITY AND EVALUATION
Create a discovery quality report.
Include:

* Total source records examined.
* Emails processed.
* Tickets processed.
* Original process events.
* Extracted events.
* Accepted events.
* Rejected events.
* Duplicate candidates.
* Events with missing timestamps.
* Events with low confidence.
* Unique cases.
* Unique activities.
* Process variants discovered.

Distinguish between observed and inferred information.
Document the limitations of synthetic source data.
Do not claim that discovered process flows represent a real company's actual AP department.
12. PIPELINE ORCHESTRATION
Create an executable script:
scripts/run_process_discovery.py
Support practical arguments such as:
--mock --force --limit --output-dir --skip-visualizations
The pipeline should:

1. Load application settings.
2. Connect to the existing DuckDB database.
3. Retrieve operational source records.
4. Extract communication events.
5. Validate and normalize events.
6. Combine them with original operational process events.
7. Construct the pm4py event log.
8. Discover process models.
9. Calculate process statistics.
10. Analyse waiting times.
11. Identify bottlenecks.
12. Analyse rework.
13. Identify process deviations.
14. Write Stage 3 Gold outputs.
15. Generate visualizations.
16. Export reports.
17. Produce an execution summary.

Ensure repeatable execution.
Do not inflate event counts on reruns.
Support deterministic mock execution.
Provide useful logging and error handling.
13. TESTING
Preserve all Stage 0, Stage 1 and Stage 2 tests.
Add comprehensive Stage 3 tests.
Test:
Extraction

* Pydantic schema validation.
* Valid structured extraction.
* Invalid JSON recovery.
* Missing fields.
* Timestamp validation.
* Confidence validation.
* Duplicate detection.
* Mock extraction.
* Groq unavailable behaviour.
* Rate-limit handling.

Event logs

* Correct pm4py event-log construction.
* Case identification.
* Activity identification.
* Timestamp ordering.
* Missing timestamp handling.
* Duplicate event handling.
* Provenance preservation.

Process mining

* DFG discovery.
* Process model discovery.
* Process variants.
* Activity statistics.
* Waiting-time calculations.
* Bottleneck identification.
* Rework detection.
* Deviation analysis.

Use small, deterministic test event logs with known expected outcomes.
Ground truth

* Ground-truth directory excluded.
* No ground-truth database tables.
* No ground-truth labels in outputs.
* Discovery executes without accessing ground truth.

Integration

* End-to-end mock discovery.
* Gold table creation.
* Repeat execution.
* Export generation.
* Visualization generation.
* Existing Stage 2 database compatibility.

Run the complete test suite.
Report actual results only.
Test Python 3.11 and 3.13 where available.
Do not weaken existing tests to obtain passing results.
14. DEPENDENCIES
Inspect existing dependencies before adding anything.
Reuse existing:

* Groq.
* Pydantic.
* DuckDB.
* Pandas.
* PyArrow.
* Plotly.
* Pytest.

Add pm4py and any additional visualization dependency only if required and compatible.
Do not install unrelated future-stage dependencies.
Maintain compatibility with Python 3.11 and 3.13 where practical.
15. DOCUMENTATION
Create:
docs/architecture/STAGE_3_PROCESS_DISCOVERY.md
Document:

* Discovery architecture.
* Groq integration.
* Mock extraction.
* Event schemas.
* Event provenance.
* Event normalization.
* pm4py integration.
* Discovery algorithms.
* Gold integration.
* Visualizations.
* Pipeline execution.
* Ground-truth protection.
* Known limitations.

Create:
docs/methodology/PROCESS_DISCOVERY_METHODOLOGY.md
Document:

* Event extraction methodology.
* Timestamp interpretation.
* Process variants.
* Activity frequency.
* Waiting-time calculations.
* Bottleneck definitions.
* Rework definitions.
* Process deviation methodology.
* Discovery quality.
* Synthetic data limitations.

Update:

* README.md
* BUILD_STATUS.md
* DECISIONS.md
* docs/claude_prompts/STAGE_3.md

Do not claim Stage 4 or subsequent functionality is implemented.
16. STRICT SCOPE CONTROL
Stage 3 is exclusively process discovery.
DO NOT implement:

* Automation opportunity scoring.
* ROI calculations.
* Automation backlog prioritization.
* Invoice document intelligence.
* XRechnung parsing.
* ZUGFeRD parsing.
* PDF OCR.
* Intelligent exception agents.
* Supplier email drafting.
* Invoice-status chatbot.
* Before/after simulation.
* Integrated Streamlit dashboard.

These belong to subsequent stages.
17. GIT AND GITHUB
Preserve all existing Git history.
Do not recreate the repository.
Do not rewrite or amend previous commits.
Create meaningful Stage 3 commits.
Suggested commits:

* feat: add LLM-assisted process event extraction
* feat: implement pm4py process discovery
* feat: add bottleneck and rework analytics
* feat: integrate process discovery into Gold warehouse
* test: add process discovery integration tests
* docs: document Stage 3 discovery methodology

Adapt commit grouping to actual work.
Run repository secret-exclusion checks.
Never commit:

* .env
* API keys.
* Private credentials.
* Virtual environments.
* Cache files.
* Temporary files.
* Generated DuckDB databases.

Push completed work to:
https://github.com/munshineel/TransmutIQ
Verify the remote main branch and final commit hashes.
If pushing fails, preserve local commits and report the actual blocker.
18. BUILD STATUS MANAGEMENT
Continuously maintain BUILD_STATUS.md.
At completion record:

* Stage number and title.
* Starting commit.
* Final commit.
* Completion status.
* Files created and modified.
* Groq integration status.
* Mock extraction status.
* Extracted event counts.
* Event validation results.
* Process discovery algorithms.
* Process variants discovered.
* Activity statistics.
* Waiting-time results.
* Bottleneck results.
* Rework results.
* Gold datasets created.
* Visualizations generated.
* Export results.
* Ground-truth exclusion verification.
* Tests executed and actual results.
* Python versions tested.
* Dependencies added.
* Known issues.
* Pending work.
* Git commit hashes.
* GitHub push verification.
* Exact next stage.

Do not mark Stage 3 complete until all critical acceptance criteria are satisfied.
19. FINAL ACCEPTANCE CRITERIA
Stage 3 is complete only when:

1. Existing Stage 0–2 functionality remains intact.
2. Groq extraction works when credentials are available.
3. Deterministic mock extraction works without credentials.
4. Pydantic validates extracted events.
5. Event provenance is maintained.
6. Original and extracted events can be combined safely.
7. A valid pm4py event log is constructed.
8. Genuine process discovery algorithms execute.
9. Process maps are generated from discovered models.
10. Process variants are calculated.
11. Activity statistics are generated.
12. Waiting times are calculated from supported timestamps.
13. Bottlenecks are identified using documented metrics.
14. Rework is identified from actual event sequences.
15. Process deviations are analysed.
16. Gold outputs are created without breaking Stage 2.
17. Visualizations and exports are generated.
18. Ground truth remains completely excluded from discovery.
19. Tests pass.
20. Documentation is complete.
21. BUILD_STATUS.md and DECISIONS.md are updated.
22. Git commits are created.
23. GitHub push is verified, or blockers are documented honestly.

20. FINAL RESPONSE
Provide a structured report containing:

1. Stage 3 completion status.
2. Repository URL.
3. Starting and final commit hashes.
4. Python versions tested.
5. Dependencies added.
6. Groq integration status.
7. Mock extraction results.
8. Number of source records examined.
9. Number of events extracted.
10. Number of accepted and rejected events.
11. Number of cases and activities.
12. Process discovery algorithms used.
13. Process variants discovered.
14. Activity statistics.
15. Waiting-time findings.
16. Bottlenecks identified.
17. Rework patterns identified.
18. Gold datasets created.
19. Visualizations and exports generated.
20. Ground-truth exclusion test results.
21. Full pytest results.
22. Known limitations.
23. Git commit hashes.
24. GitHub push verification.
25. Exact instructions for the next stage.

Never fabricate metrics, process discovery results or test outcomes.
Clearly distinguish mock extraction from actual Groq execution.
Do not claim that synthetic process discovery represents a real company's operations.
Do not begin Stage 4.
Stop after Stage 3.
NEXT SESSION
STAGE 4 — AUTOMATION OPPORTUNITY PRIORITIZATION, SCORING AND FINANCIAL ROI.
The next development session must begin by reading PROJECT_BRIEF.md and BUILD_STATUS.md and inspecting the actual repository state.
```
