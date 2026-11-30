# Stage 0 — Project initialization (original prompt)

Received from the project owner on 2026-11-30 and preserved verbatim below.
(The directory tree in Task 2 arrived flattened onto one line; it is kept as
received. The implemented layout is shown in the README.)

Execution record: see `BUILD_STATUS.md` → Stage 0.

```text
TRANSMUTIQ — STAGE 0
Project initialization and first GitHub development release
November 30, 2026
You are now authorized to execute Stage 0.
The GitHub repository is already created, connected and verified empty.
Repository: https://github.com/munshineel/TransmutIQ
Do not create another repository.
Your responsibility is to build the initial project foundation directly in this connected repository.
Work autonomously. Inspect, create, implement, install, test, debug, document, commit and push.
Do not ask unnecessary questions.
TASK 1 — INSPECT THE ENVIRONMENT
Inspect the connected repository and development environment.
Determine:

* Current working directory.
* Python version.
* Git version.
* Available dependencies.
* Git configuration.
* Available environment variables.
* Whether Groq credentials are accessible.

Never display or print API keys.
Do not assume the cloud environment has access to my local Windows files.
TASK 2 — CREATE THE PROJECT STRUCTURE
Create this structure:
TransmutIQ/ │ ├── app/ │ ├── pages/ │ └── components/ │ ├── src/ │ └── transmutiq/ │ ├── init.py │ ├── config/ │ ├── data_generation/ │ ├── data_platform/ │ ├── discovery/ │ ├── prioritization/ │ ├── document_intelligence/ │ ├── agents/ │ ├── chatbot/ │ ├── simulation/ │ └── integrations/ │ ├── data/ │ ├── raw/ │ ├── bronze/ │ ├── silver/ │ ├── gold/ │ ├── invoices/ │ └── ground_truth/ │ ├── sql/ │ ├── bronze/ │ ├── silver/ │ ├── gold/ │ └── databricks/ │ ├── notebooks/ ├── scripts/ ├── tests/ ├── exports/ │ ├── csv/ │ ├── parquet/ │ └── powerbi/ │ ├── docs/ │ ├── architecture/ │ ├── methodology/ │ └── claude_prompts/ │ ├── .env.example ├── .gitignore ├── README.md ├── PROJECT_BRIEF.md ├── BUILD_STATUS.md ├── DECISIONS.md ├── requirements.txt └── pyproject.toml
Create appropriate package initialization files and configuration files.
Do not create unnecessary empty files merely to make the structure look large.
TASK 3 — PERMANENT DOCUMENTATION
Create:
PROJECT_BRIEF.md
Document:

* Complete project vision.
* Business problem.
* Target users.
* Four architectural layers.
* All three automation capabilities.
* Synthetic data strategy.
* Technology stack.
* Business impact measurement.
* Full ten-stage roadmap.
* Local and cloud development architecture.

Preserve the complete project specification from the previous message.
BUILD_STATUS.md
Create a progress tracker for Stages 0–9.
For each stage record:

* Status.
* Objectives.
* Completed work.
* Pending work.
* Test results.
* Known issues.
* Next action.

Initially mark Stage 0 as IN PROGRESS.
DECISIONS.md
Record:

* DuckDB for local analytics.
* Groq for LLM functionality.
* Pydantic for validation.
* pm4py for process mining.
* SQL for Gold transformations.
* Streamlit for the working dashboard.
* Databricks as a future integration.
* Power BI-compatible exports.
* Synthetic company and separate ground truth.
* Mock mode for external API independence.

README.md
Create a polished initial portfolio README.
Include:

* Project introduction.
* Business problem.
* Architecture.
* Main capabilities.
* Technology stack.
* Synthetic data disclosure.
* Installation instructions.
* Development roadmap.
* Current implementation status.

Do not advertise unimplemented functionality as completed.
TASK 4 — CREATE STAGE PROMPT FILES
Create:
docs/claude_prompts/STAGE_0.md docs/claude_prompts/STAGE_1.md docs/claude_prompts/STAGE_2.md docs/claude_prompts/STAGE_3.md docs/claude_prompts/STAGE_4.md docs/claude_prompts/STAGE_5.md docs/claude_prompts/STAGE_6.md docs/claude_prompts/STAGE_7.md docs/claude_prompts/STAGE_8.md docs/claude_prompts/STAGE_9.md
Store the complete Stage 0 instructions in STAGE_0.md.
For future stages, create concise objective templates. Do not invent detailed implementation requirements that have not yet been established.
TASK 5 — PYTHON CONFIGURATION
Set up a Python environment appropriate to the available cloud workspace.
Use compatible versions of:

* groq
* pydantic
* pydantic-settings
* python-dotenv
* duckdb
* pandas
* pytest
* pytest-cov
* streamlit
* plotly

Do not install future-stage dependencies unnecessarily.
Create:

* requirements.txt
* pyproject.toml
* .env.example
* .gitignore

Configure logging and application settings.
Ensure the package can be imported correctly.
TASK 6 — GROQ LLM PROVIDER
Implement:
src/transmutiq/config/settings.py
src/transmutiq/integrations/llm_provider.py
Requirements:

* Groq client integration.
* Configurable model.
* Environment-based API key.
* Structured response support.
* Retry handling.
* Rate-limit handling.
* Error handling.
* Deterministic mock provider.

Check current Groq documentation for available models.
Do not hardcode a model without checking its current availability.
If credentials are not accessible in this cloud environment, implement mock mode and explain how I can configure GROQ_API_KEY through the appropriate project secrets or environment settings.
Do not ask me to paste the key into the conversation.
TASK 7 — INITIAL SYNTHETIC DATA GENERATOR
Implement an actual initial synthetic data generator for:
NordWerk GmbH.
Use Pydantic models for:

* Supplier.
* Invoice.
* Purchase order.
* Goods receipt.
* Process event.

Generate at least:

* 10 suppliers.
* 20 invoices.
* Associated purchase orders.
* Associated goods receipts.
* Basic process events.

Include planted examples of:

* Duplicate invoices.
* Incorrect VAT.
* Missing purchase orders.
* Amount mismatches.
* Delayed approvals.

Store ground-truth labels separately from operational records.
Use a reproducible random seed.
Save generated files in appropriate data subdirectories.
Add data validation and tests.
The full-scale dataset generation is reserved for Stage 1.
TASK 8 — GITHUB VERSION CONTROL
The repository is already connected.
Do not create another repository or change its identity.
Set up:

* Git configuration if needed.
* Main branch.
* .gitignore.
* Appropriate initial commit.

Exclude:

* .env.
* API keys.
* Virtual environments.
* Cache files.
* Temporary files.
* Private credentials.

Keep useful source code, documentation and synthetic datasets.
Check for accidentally committed secrets.
Create meaningful commits, for example:

1. chore: initialize TransmutIQ project structure
2. feat: add initial synthetic data generator
3. feat: add Groq provider and project configuration
4. docs: add project architecture and development roadmap

Push all completed work to:
https://github.com/munshineel/TransmutIQ
Verify the push and report the actual commit hashes.
Do not backdate commits.
The development history must honestly reflect the actual work performed on November 30, 2026.
TASK 9 — TESTING
Run:

* Python version verification.
* Dependency checks.
* Package import tests.
* Compilation tests.
* pytest.
* Synthetic data generation tests.
* Pydantic validation tests.
* Ground-truth consistency tests.
* Groq configuration tests.
* Mock LLM tests.
* Git secret-exclusion checks.

Fix errors where possible.
Never report tests as passed unless they were executed.
TASK 10 — FINAL VERIFICATION
Inspect the completed repository.
Verify:

* Project structure exists.
* Documentation is complete.
* Python environment is configured.
* Initial synthetic generator works.
* Groq provider abstraction exists.
* Mock mode works.
* Tests pass.
* Git history exists.
* GitHub push succeeded.

Update BUILD_STATUS.md.
Mark Stage 0 complete only when its acceptance criteria are satisfied.
Do not start Stage 1.
FINAL RESPONSE
Provide:

1. Repository URL.
2. Project structure.
3. Files created.
4. Python version.
5. Dependencies installed.
6. Groq integration status.
7. Synthetic records generated.
8. Actual pytest results.
9. Git commits and hashes.
10. Any blockers.
11. Exact next steps for me.

Include instructions for downloading or cloning the repository into my Windows directory:
C:\DS-AI-Spiced\TransmutIQ
End with:
NEXT SESSION: STAGE 1 — COMPLETE SYNTHETIC GERMAN COMPANY DATA GENERATION.
Begin immediately and work autonomously.
```
