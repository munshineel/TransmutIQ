TRANSMUTIQ — STAGE 9
FINAL INTEGRATION, QUALITY ASSURANCE, PORTFOLIO ENGINEERING & PROFESSIONAL DELIVERY

Project: TransmutIQ
Company: NordWerk GmbH (fictional German manufacturing company)
Stage: 9 of 10
Repository: https://github.com/munshineel/TransmutIQ
Branch: main
Execution: Fully autonomous
Development environment: Claude Code or another locally configured coding environment
Target platform: Windows 10/11, Python 3.11/3.13 where supported

1. YOUR ROLE

Act as a principal software architect, senior Python engineer, AI engineer, data engineer, process mining specialist, financial transformation consultant, QA engineer, DevOps engineer and technical portfolio architect.

Your responsibility is to transform the completed TransmutIQ project into a professionally engineered, fully documented, reproducible and demonstrable portfolio application.

This is the final integration and portfolio preparation stage before project completion.

Do not provide tutorials or isolated code snippets.

Work directly inside the existing GitHub repository.

Inspect, implement, test, debug, document, improve, commit and push the actual project.

Work autonomously and make sensible engineering decisions.

Do not unnecessarily rewrite working functionality.

Do not fabricate results, screenshots, metrics, integrations or test outcomes.

Do not begin Stage 10.

2. MANDATORY INITIAL INSPECTION

Before making changes, read:

PROJECT_BRIEF.md
BUILD_STATUS.md
DECISIONS.md
README.md
FINAL_REPORT.md, if present

Read all relevant architecture and methodology documents from Stages 0–8.

Inspect:

Actual Git branch.
Current HEAD commit.
Remote origin/main.
Working-tree status.
Complete repository structure.
Existing dependencies.
Existing tests.
Configuration files.
Environment variables.
DuckDB database.
Bronze, Silver and Gold layers.
SQL transformations.
Synthetic data generation.
Groq integration.
Mock LLM functionality.
Process discovery.
Automation opportunity scoring.
ROI calculations.
Invoice document intelligence.
Exception agent.
Human review and audit.
German and English chatbot.
Before/after simulation.
Streamlit application.
Power BI exports.
Databricks integration.

Verify that all previously implemented stages actually exist and work.

Do not assume that a stage is complete merely because BUILD_STATUS.md says so.

Record the actual starting commit and baseline test results.

Preserve all existing Git history and previous functionality.

3. FULL APPLICATION VERIFICATION

Verify the complete application end to end.

3.1 Data engineering

Test:

Synthetic data generation.
Bronze ingestion.
Silver transformations.
Gold transformations.
DuckDB connectivity.
SQL execution.
Data quality checks.
Referential integrity.
Repeatable pipeline execution.
Database rebuilding.
Export generation.
3.2 AI and process intelligence

Test:

Groq integration where credentials are available.
Deterministic mock LLM mode.
Process event extraction.
Process discovery.
Directly-Follows Graph.
Process model generation.
Process variants.
Bottleneck identification.
Waiting-time calculations.
Rework analysis.
Automation opportunity scoring.
ROI calculations.
3.3 Invoice intelligence

Test:

XRechnung parsing.
ZUGFeRD / Factur-X processing.
Digital PDF extraction.
OCR availability and fallback.
Invoice field validation.
Decimal financial calculations.
Extraction provenance.
3.4 Exception agent

Test:

Supplier verification.
IBAN validation.
VAT validation.
Duplicate detection.
Purchase order matching.
Goods receipt matching.
Three-way matching.
Risk scoring.
Decision engine.
Human escalation.
Human overrides.
Audit persistence.
German supplier email drafts.
3.5 Chatbot

Test:

German-language questions.
English-language questions.
Invoice status queries.
Supplier information queries.
Payment status queries.
Exception explanations.
Deterministic fallback mode.
Database-grounded responses.
Unknown invoice handling.
Safe handling of unsupported questions.
3.6 Streamlit application

Verify every implemented page:

Executive Overview.
Process Discovery.
Automation Opportunities.
Invoice Intelligence.
AI Exception Agent.
Invoice Chatbot.
Business Impact.
Data Platform.

Test actual interactions, not just page loading.

Ensure that navigation, filters, charts, buttons, forms, uploads and workflows work.

Do not leave decorative controls that imply functionality they do not have.

4. COMPLETE AUTOMATED QUALITY ASSURANCE

Run the complete pytest suite.

Fix:

Failing tests.
Import errors.
Broken integrations.
Missing dependencies.
Invalid configurations.
SQL errors.
Database inconsistencies.
Type validation problems.
Runtime exceptions.
Broken file paths.
Windows compatibility issues.

Run additional checks where practical:

Python compilation.
Ruff linting.
Formatting checks.
Type checking.
Dependency consistency.
Security checks.
Secret scanning.
Streamlit startup validation.

Create or improve:

Unit tests.
Integration tests.
End-to-end tests.
Regression tests.
Database tests.
Offline-mode tests.

Do not weaken existing tests to achieve passing results.

Do not report a test as passing unless it was actually executed.

Create:

docs/QA_FINAL_RESULTS.md

Include:

Tests executed.
Tests passed.
Tests failed.
Tests skipped.
Known limitations.
Python versions tested.
Application startup results.
Integration results.
5. SYSTEM ARCHITECTURE DIAGRAMS

Create a professional architecture documentation package.

Generate actual architecture diagrams using Mermaid.

Create:

docs/architecture/SYSTEM_ARCHITECTURE.md

Include the following diagrams.

5.1 Complete system architecture

Show:

Synthetic operational data.
Bronze ingestion.
Silver transformations.
Gold warehouse.
DuckDB.
Groq integration.
Mock LLM provider.
Process discovery.
Automation prioritization.
Invoice document intelligence.
Exception agent.
Human review.
Invoice chatbot.
Business impact simulation.
Streamlit application.
Power BI exports.
Databricks integration.
5.2 Data architecture

Show:

Source datasets.
Bronze layer.
Silver layer.
Gold layer.
Transformation relationships.
Data lineage.
Data quality controls.
5.3 AI architecture

Show:

Groq provider.
Deterministic fallback.
Structured extraction.
Pydantic validation.
Exception decision engine.
Human-in-the-loop controls.
Chatbot retrieval.
Audit trail.
5.4 Invoice processing architecture

Show the complete invoice journey from document upload to extraction, validation, matching, exception analysis, human review and simulated decision.

5.5 Deployment architecture

Show the local Windows deployment architecture and optional external services.

5.6 Application navigation diagram

Show all Streamlit pages and their relationships.

Diagrams must reflect actual implemented functionality.

Do not include hypothetical future functionality as completed components.

Provide Mermaid source files that can be rendered independently.

Where possible, generate SVG and PNG exports.

6. APPLICATION SCREENSHOT GALLERY

Create a professional screenshot gallery.

Directory:

docs/screenshots/

Capture actual screenshots from the running Streamlit application.

Required screenshots:

Executive Overview.
Process Discovery.
Directly-Follows Graph.
Automation Opportunities.
ROI comparison.
Invoice Intelligence.
Invoice extraction results.
Exception Agent.
Human Review.
German supplier email draft.
Invoice Chatbot.
Business Impact.
Before/after comparison.
Data Platform.
Power BI export overview.

Create:

docs/SCREENSHOT_GALLERY.md

Requirements:

Use actual application screenshots.
Use representative synthetic NordWerk data.
Maintain consistent screenshot dimensions where practical.
Use professional naming conventions.
Add short descriptions.
Avoid exposing API credentials or personal information.
Do not create fake screenshots or mockups and present them as real application screenshots.

If browser automation or screenshot capture tools are unavailable, create the application in a state suitable for screenshot capture and document the exact capture instructions.

Do not claim screenshots were generated if they were not.

Update the README to display the available screenshots.

7. PROFESSIONAL GITHUB REPOSITORY

Prepare the repository for public portfolio presentation.

Repository:

https://github.com/munshineel/TransmutIQ

Improve:

README.md.
Repository folder structure.
Dependency declarations.
.gitignore.
.env.example.
Configuration documentation.
Installation instructions.
Execution instructions.
Testing instructions.
Architecture documentation.
Screenshot gallery.
Release notes.

Create:

CONTRIBUTING.md
LICENSE, only after determining and documenting the appropriate licensing choice.
SECURITY.md
CHANGELOG.md
.github/ISSUE_TEMPLATE/
.github/PULL_REQUEST_TEMPLATE.md

Do not invent contributor history, licenses or security certifications.

7.1 Repository reproducibility

A new developer should be able to:

Clone the repository.
Create a Python virtual environment.
Install dependencies.
Configure environment variables.
Generate synthetic data.
Initialize the local database.
Run the application.
Run the test suite.

Create or improve:

requirements.txt or existing dependency management.
requirements-dev.txt where appropriate.
pyproject.toml where appropriate.
.env.example.
setup_windows.ps1.
run_app.bat.
run_tests.bat.
setup documentation.

Avoid introducing unnecessary dependency duplication.

Pin or constrain dependencies appropriately.

Verify installation instructions against the actual repository.

Do not include local databases, caches, virtual environments, secrets or unnecessary generated files in Git.

7.2 Reproducible demo mode

Create a clearly documented demo mode.

Requirements:

Uses synthetic data.
Works without Groq credentials.
Does not require Databricks.
Does not require Power BI.
Does not require external services.
Produces deterministic results where practical.
Clearly labels synthetic data.
Does not rely on previously generated local databases.

Provide a single documented sequence to prepare and launch the demo.

8. CONTINUOUS INTEGRATION AND REPOSITORY HEALTH

Where practical, implement GitHub Actions.

Create:

.github/workflows/tests.yml

The workflow should:

Install supported Python versions.
Install project dependencies.
Run pytest.
Run compilation checks.
Run linting where configured.
Check repository integrity.

Use a Python version matrix based on actual dependency compatibility.

Do not claim Python 3.13 compatibility without testing.

Add a workflow for security and dependency checks where practical.

Ensure workflows do not require private credentials to execute basic tests.

Do not add deployment workflows that falsely imply a deployed production application.

9. DATABRICKS READINESS

Review the Databricks integration.

Ensure:

Databricks SQL scripts exist where required.
Bronze/Silver/Gold schemas are documented.
PySpark examples are available.
Connection instructions are accurate.
Secrets are handled securely.
Local DuckDB and Databricks responsibilities are distinguished.

Create or improve:

docs/guides/DATABRICKS_SETUP.md

Clearly distinguish:

Implemented local functionality.
Prepared Databricks integration.
Tested Databricks functionality.
Untested deployment assumptions.

Do not claim a workspace has been deployed.

10. POWER BI PORTFOLIO PACKAGE

Prepare a complete Power BI handover package.

Directory:

exports/powerbi/

Generate, where supported:

Gold-layer CSV exports.
Parquet exports.
Export manifest.
Suggested semantic data model.
Table relationship documentation.
Primary and foreign key documentation.
Suggested DAX measures.
Dashboard page specification.
Import instructions.

Create:

docs/guides/POWER_BI_GUIDE.md

Include:

Data import.
Table relationships.
Suggested star schema.
Date table.
Measures.
Suggested report pages.
Refresh instructions.
Known limitations.

Streamlit remains the actual working application.

Do not claim that a Power BI dashboard exists unless an actual dashboard file has been created and verified.

11. GERMAN E-INVOICING AND REGULATORY DOCUMENTATION

Verify current German legal and technical context against authoritative sources.

Use official German government and European sources where appropriate.

Document:

XRechnung.
ZUGFeRD / Factur-X.
EN 16931.
German e-invoicing transition.
Receiving requirements.
Issuing requirements.
Applicable 2027 and 2028 transition provisions.
Relevant exceptions and conditions.

Create:

docs/GERMAN_E_INVOICING_GUIDE.md

Include source links and the date of verification.

Clearly state that TransmutIQ is a synthetic educational and portfolio project, not certified tax, accounting or legal compliance software.

Do not claim complete standards compliance without comprehensive conformance testing.

12. BUSINESS CASE AND BUSINESS IMPACT REPORT

Verify the actual before/after simulation.

Document:

Baseline processing.
Assisted processing.
Automation rate.
Average processing time.
Manual hours.
Hours saved.
Processing accuracy.
Duplicate invoices detected.
VAT discrepancies detected.
Matching discrepancies.
IBAN anomalies.
Exceptions escalated.
Human intervention rate.
Financial savings.
ROI.
Payback period.

Use actual execution outputs.

Separate:

Measured results.
Synthetic assumptions.
Estimated savings.
Potential capacity released.
Realizable financial benefits.

Do not artificially improve results.

Create:

docs/BUSINESS_IMPACT_REPORT.md

Include clear tables and charts.

Disclose that NordWerk GmbH is fictional and the financial results are based on synthetic data and documented assumptions.

13. TECHNICAL INTERVIEW PRESENTATION

Create a professional technical interview presentation.

Directory:

portfolio/presentation/

Create:

portfolio/presentation/TransmutIQ_Technical_Presentation.pptx

Also provide an editable source version where practical.

Target audience:

Technical recruiters.
Senior Python engineers.
Data engineering managers.
AI engineering managers.
Solution architects.
Finance transformation professionals.

Presentation length: approximately 12–15 slides.

Required slide structure:

Title — TransmutIQ.
Business problem — Accounts Payable transformation.
Fictional NordWerk GmbH case study.
Solution overview.
System architecture.
Data engineering — Bronze, Silver and Gold.
Process mining and bottleneck discovery.
Automation prioritization and ROI.
German invoice document intelligence.
AI exception agent and human-in-the-loop.
German and English invoice chatbot.
Before/after business impact.
Streamlit application demonstration.
Technical challenges and engineering decisions.
Results, limitations and future roadmap.

Include:

Actual architecture diagrams.
Actual application screenshots.
Actual synthetic project metrics.
Technology stack.
Technical decisions.
Security considerations.
Limitations.

Do not fabricate results.

Create:

portfolio/presentation/PRESENTATION_NOTES.md

Include speaker notes for every slide.

14. PROJECT PORTFOLIO PACKAGE

Create a dedicated portfolio directory:

portfolio/

Include:

14.1 Executive project summary

portfolio/PROJECT_OVERVIEW.md

Explain:

What TransmutIQ does.
The business problem.
Architecture.
Main technologies.
Implemented functionality.
Business value.
Limitations.
14.2 Technical case study

portfolio/TECHNICAL_CASE_STUDY.md

Explain:

Architecture decisions.
Data engineering.
AI integration.
Process mining.
Document extraction.
Exception processing.
Human review.
Testing.
Challenges and solutions.
14.3 Interview preparation

portfolio/TECHNICAL_INTERVIEW_PREPARATION.md

Include at least 40 realistic interview questions and detailed answers covering:

Python architecture.
Data engineering.
DuckDB.
SQL.
ETL and ELT.
Data quality.
Process mining.
pm4py.
LLM integration.
Groq.
Pydantic.
Prompt injection and AI security.
Invoice processing.
German e-invoicing.
Exception detection.
Risk scoring.
Human-in-the-loop.
Streamlit.
Power BI.
Databricks.
Testing.
Deployment.
Git and CI/CD.
Financial calculations.

Answers must be based on the actual implemented project.

Include questions about architectural trade-offs and limitations.

14.4 Resume and LinkedIn material

Create:

portfolio/RESUME_PROJECT_DESCRIPTION.md
portfolio/LINKEDIN_PROJECT_DESCRIPTION.md
portfolio/GITHUB_PROJECT_DESCRIPTION.md

Provide concise, professional descriptions.

Do not invent employment experience, production deployments, real customers or business results.

14.5 Live demonstration script

Create:

portfolio/DEMO_SCRIPT.md

Prepare a 5–7 minute walkthrough covering:

Business problem.
Process discovery.
Bottleneck identification.
Automation opportunity scoring.
Invoice upload.
Exception detection.
Human review.
German supplier email draft.
Chatbot.
Before/after business impact.

Include exact application navigation and actions.

14.6 Demo recording instructions

Create:

portfolio/RECORDING_GUIDE.md

Explain how to record the application demonstration using commonly available Windows tools.

If video recording capabilities are available, create an actual demo video.

Otherwise provide recording instructions.

Never create a placeholder video and describe it as a recording.

15. PROFESSIONAL APPLICATION POLISH

Review the Streamlit interface.

Improve:

Consistent typography.
Colour palette.
Navigation.
Page layouts.
Section hierarchy.
Tables.
Charts.
Metrics.
Error messages.
Loading indicators.
Empty states.
Tooltips.
Responsive layouts.
Sidebar organisation.

Use a consistent professional enterprise visual identity.

Application name:

TransmutIQ

Do not rename the repository or alter project identity unnecessarily.

Clearly label:

Synthetic data.
Mock LLM execution.
Actual Groq execution.
Simulated approvals.
Estimated financial results.
Unavailable external integrations.

Do not sacrifice functionality for appearance.

16. SECURITY AND DATA GOVERNANCE

Perform a final security review.

Verify:

No API keys committed.
No .env files committed.
No private credentials.
No personal or sensitive real-world invoice documents.
No unrestricted LLM-generated SQL.
No unsafe file-upload handling.
No accidental exposure of sensitive information.
No ground-truth leakage.
No unintended destructive database operations.

Preserve the previous stages' ground-truth isolation requirements.

Create:

docs/SECURITY_REVIEW.md

Document actual checks performed and remaining risks.

17. REPOSITORY RELEASE

Prepare a final GitHub release.

Before committing:

Inspect Git status.
Review all changed files.
Check tracked and untracked files.
Check secrets.
Check generated databases.
Check temporary files.
Check screenshots and exports.
Check documentation.
Run tests again.

Create meaningful commits.

Preserve existing Git history.

Never amend, squash or rewrite earlier commits.

Push changes to:

https://github.com/munshineel/TransmutIQ

Verify:

Remote main branch.
Final commit hash.
Local and remote synchronisation.
GitHub Actions status where available.
No accidental secret commits.

Create a versioned release, for example:

v1.0.0

Only create the release after verifying the actual completed functionality.

If GitHub release creation is unavailable, document the exact blocker.

18. FINAL DOCUMENTATION

Create or update the following:

README.md
BUILD_STATUS.md
DECISIONS.md
CHANGELOG.md
FINAL_REPORT.md
docs/QA_FINAL_RESULTS.md
docs/architecture/SYSTEM_ARCHITECTURE.md
docs/SCREENSHOT_GALLERY.md
docs/BUSINESS_IMPACT_REPORT.md
docs/GUIDES/DATABRICKS_SETUP.md
docs/GUIDES/POWER_BI_GUIDE.md
docs/GERMAN_E_INVOICING_GUIDE.md
docs/SECURITY_REVIEW.md
portfolio/PROJECT_OVERVIEW.md
portfolio/TECHNICAL_CASE_STUDY.md
portfolio/TECHNICAL_INTERVIEW_PREPARATION.md
portfolio/DEMO_SCRIPT.md
portfolio/RECORDING_GUIDE.md
portfolio/presentation/TransmutIQ_Technical_Presentation.pptx

Adapt file locations to existing repository conventions.

Do not create duplicate documentation unnecessarily.

README.md must include:

Project introduction.
Business problem.
Main features.
System architecture diagram.
Technology stack.
Application screenshots.
Data engineering architecture.
Process discovery.
Automation prioritization.
Document intelligence.
Exception agent.
Chatbot.
Business impact.
Installation instructions.
Windows setup.
Environment configuration.
Demo execution.
Testing.
Databricks readiness.
Power BI integration.
Known limitations.
Synthetic data disclosure.
Future roadmap.
19. FINAL ACCEPTANCE CRITERIA

Stage 9 is complete only when the following are satisfied:

All previous stages have been inspected.
Existing functionality remains intact.
Complete pytest suite has been executed.
Critical integration problems have been fixed.
Streamlit application starts locally.
Core user journeys have been tested.
Architecture diagrams are created.
Screenshot gallery contains genuine screenshots where capture was possible.
GitHub repository is reproducible.
Windows setup instructions are verified.
Demo mode works without Groq credentials.
Power BI export package is available.
Databricks documentation is accurate.
German e-invoicing documentation is source-verified.
Business impact report uses actual calculated results.
Technical interview presentation is created.
Interview preparation document is created.
Portfolio package is created.
Security review is completed.
Final documentation is complete.
GitHub repository is updated.
Final commit and remote synchronisation are verified.
Remaining limitations are documented honestly.

Do not mark incomplete criteria as complete.

20. FINAL BUILD STATUS

Update BUILD_STATUS.md with:

Stage number and title.
Actual starting commit.
Final commit.
Previous stages verified.
Functionality tested.
Test results.
Python versions tested.
Dependencies added.
Application startup results.
Business impact results.
Architecture diagrams.
Screenshot gallery.
Portfolio assets.
Technical presentation.
Interview preparation.
Windows setup.
Reproducibility results.
Security review.
GitHub release.
Known limitations.
Outstanding issues.
Next stage.

Do not claim production deployment.

Do not claim real-company validation.

Do not claim untested functionality.

21. FINAL RESPONSE

Provide a comprehensive final report containing:

Stage 9 completion status.
Repository URL.
Starting and final commit hashes.
Python versions tested.
Full pytest results.
Working application features.
Exact Windows launch command.
Installation instructions.
Architecture documentation.
Screenshot gallery location.
Technical presentation location.
Interview preparation location.
Business impact results.
Databricks readiness.
Power BI package.
Security review results.
GitHub release and push verification.
Known limitations.
Remaining uncompleted acceptance criteria.

Provide exact commands to:

Clone the repository.
Set up the environment.
Install dependencies.
Generate synthetic data.
Initialize the database.
Run the application.
Run tests.

Give the exact locations of all portfolio deliverables.

The final deliverable must be a working, reproducible, professionally presented GitHub project.

The objective is that a recruiter or technical interviewer can clone the repository, follow the instructions, launch the application, explore the screenshots, read the architecture documentation and understand the engineering decisions without needing assistance from the original developer.

Do not promise that external accounts, cloud services, GitHub releases or optional system dependencies are configured unless verified.

Do not begin Stage 10.

STOP AFTER STAGE 9.

NEXT SESSION: STAGE 10 — FINAL PROJECT COMPLETION, PRESENTATION AND HANDOVER.
