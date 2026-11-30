# Stage 6 — Intelligent AP exception agent, matching, validation, audit trail and German supplier email drafts

> **Status of this file: FINAL.** The detailed Stage 6 prompt was provided by
> the project owner on 2026-11-30 and is reproduced verbatim below, preceded by
> the owner's Stage 5 preservation and offline instructions that were sent with it.

## Stage 5 preservation instructions (verbatim)

```text
STAGE 5 PRESERVATION — MANDATORY
Stage 5 is complete at commit `486aeda`.
Before modifying anything:

1. Verify local HEAD matches `origin/main`.
2. Read PROJECT_BRIEF.md, BUILD_STATUS.md and DECISIONS.md.
3. Inspect the complete Stage 5 implementation.
4. Run the existing full test suite and record actual results.
5. Preserve all Stage 5 document parsers, XML schemas, PDF extraction, OCR, validation, confidence scoring and regression tests.
6. Do not unnecessarily modify Stages 0–5.
7. Implement Stage 6 only.
8. Commit and push completed work to the existing GitHub repository.

OFFLINE DEVELOPMENT REQUIREMENT
Design Stage 6 so deterministic exception detection, financial validation, matching, risk scoring and audit logging work locally without Groq credentials or internet access. LLM assistance must remain optional.
```

```text
MANDATORY PRESERVATION AND OFFLINE REQUIREMENTS
Stage 5 is complete at commit 486aeda.
Before implementation:

1. Verify local HEAD matches origin/main.
2. Read PROJECT_BRIEF.md, BUILD_STATUS.md and DECISIONS.md.
3. Inspect existing Stages 0–5.
4. Run the complete existing test suite.
5. Preserve all existing functionality and regression tests.
6. Never use ground truth during operational invoice processing. Use it only in a separate evaluation process.
7. All financial controls must be deterministic.
8. Groq must remain optional.
9. The agent must work locally without internet access.
10. Never initiate actual payments or send emails.
11. Implement Stage 6 only. Do not start Stage 7.
12. Commit and push all completed work to the existing repository.
```

## Detailed prompt (verbatim)

```text
TRANSMUTIQ — STAGE 6
AI-POWERED ACCOUNTS PAYABLE EXCEPTION AGENT
Project: TransmutIQ
Company: NordWerk GmbH
Stage: 6 of 10
Repository: https://github.com/munshineel/TransmutIQ
Development environment: Claude Code connected to the existing GitHub repository
Execution mode: Fully autonomous
1. YOUR ROLE
Act as a principal AI engineer, Python engineer, financial controls specialist, accounts payable transformation consultant, data engineer and QA engineer.
Your responsibility is to implement the complete Stage 6 exception-processing agent directly in the existing TransmutIQ repository.
Do not provide a tutorial or isolated code snippets.
Build actual working software.
Inspect, implement, test, debug, document, commit and push the completed functionality.
Work autonomously and make sensible engineering decisions.
Do not ask unnecessary questions.
Do not begin Stage 7 or any subsequent stage.
2. MANDATORY INITIAL INSPECTION
Before implementation, read:

* PROJECT_BRIEF.md
* BUILD_STATUS.md
* DECISIONS.md
* README.md
* docs/claude_prompts/STAGE_6.md

Inspect the actual repository and all previous stages.
Pay particular attention to:

* Existing DuckDB database and Gold tables.
* Stage 2 data platform.
* Stage 3 process discovery.
* Stage 4 opportunity scoring.
* Stage 5 document intelligence.
* Existing Pydantic models.
* Application configuration.
* Groq integration.
* Synthetic invoice records.
* Supplier master records.
* Purchase orders.
* Goods receipts.
* Approval histories.
* Payments.
* Ground-truth directory.
* Existing tests and dependencies.

Verify the actual current Git branch, HEAD, origin/main and working-tree status.
Stage 5 was reported complete at commit 486aeda. Verify the actual current repository state rather than assuming it.
Run the complete existing test suite before making changes.
Preserve all previous-stage functionality.
Never recreate working functionality unnecessarily.
Never rewrite Git history.
3. OBJECTIVE
Build a deterministic, explainable, AI-assisted accounts payable exception-processing agent.
The agent must consume extracted invoice data from Stage 5 and retrieve relevant operational information from the existing DuckDB database.
It must evaluate invoice validity, supplier identity, procurement matching, financial discrepancies and operational anomalies.
It must recommend simulated decisions while preserving human control.
The agent must work locally without internet connectivity or Groq credentials.
4. ARCHITECTURE
Implement modular components under the existing package architecture.
Suggested modules:
src/transmutiq/agents/

* exception_agent.py
* supplier_verification.py
* invoice_validation.py
* duplicate_detection.py
* purchase_order_matching.py
* goods_receipt_matching.py
* risk_scoring.py
* decision_engine.py
* audit.py
* human_review.py
* email_drafts.py
* schemas.py

Adapt to existing conventions and avoid unnecessary duplication.
Use:

* Python.
* Pydantic.
* DuckDB.
* SQL.
* Existing Stage 5 extraction models.
* Existing Groq provider.
* scikit-learn only where justified.

Do not install unnecessary dependencies.
5. INVOICE INPUT
The agent must accept validated invoice extraction results from Stage 5.
Support:

* Extracted invoice fields.
* Source document identifier.
* Supplier details.
* Invoice line items.
* Extraction confidence.
* Field provenance.
* Validation warnings.

Distinguish:

* Extracted values.
* Inferred values.
* Missing values.
* Invalid values.

Never silently replace extracted financial values.
Where invoice data is incomplete, report the missing information.
6. SUPPLIER VERIFICATION
Implement deterministic checks for:

* Supplier identity.
* Supplier master record.
* Supplier legal name.
* VAT ID.
* IBAN.
* BIC where available.
* Supplier status.
* Supplier address.
* Supplier currency.

Implement IBAN checksum validation.
Do not assume all suppliers have German VAT IDs.
Compare extracted supplier information against the existing supplier master.
Identify:

* Unknown suppliers.
* Inactive suppliers.
* VAT mismatches.
* IBAN mismatches.
* Missing master data.
* Inconsistent supplier information.

A changed IBAN must be treated as a high-risk finding.
Never automatically update supplier master data.
7. FINANCIAL VALIDATION
Implement deterministic validation of:

* Net amount.
* VAT rate.
* VAT amount.
* Gross amount.
* Currency.
* Invoice line-item totals.
* Payment terms.
* Invoice dates.
* Due dates.

Use Decimal arithmetic.
Use configurable rounding tolerances.
Preserve the original extracted values.
Do not silently correct financial discrepancies.
Generate individual validation findings with:

* Finding ID.
* Invoice ID.
* Validation rule.
* Severity.
* Expected value.
* Observed value.
* Explanation.
* Evidence.
* Recommended action.

8. DUPLICATE DETECTION
Implement duplicate detection using multiple signals:

* Supplier ID.
* Invoice number.
* Invoice date.
* Gross amount.
* Currency.
* Invoice document fingerprint where available.

Distinguish exact duplicates from potential duplicates.
Do not automatically reject invoices solely because a similarity score is high.
Check existing operational invoice records and previously processed documents.
Prevent duplicate processing of the same source document.
9. PURCHASE ORDER MATCHING
Implement invoice-to-PO matching.
Compare:

* Supplier.
* PO number.
* Currency.
* Net amount.
* VAT amount.
* Gross amount.
* Line items.
* Quantities.
* Unit prices.

Support partial invoicing and legitimate differences where the available data permits.
Identify:

* Missing PO.
* Unknown PO.
* Supplier mismatch.
* Amount mismatch.
* Quantity mismatch.
* Currency mismatch.
* PO already exhausted.

Return an explainable matching result.
10. GOODS RECEIPT MATCHING
Implement invoice-to-goods-receipt matching.
Compare:

* PO reference.
* Supplier.
* Received quantities.
* Accepted quantities.
* Rejected quantities.
* Invoice quantities.
* Delivery dates.

Support partial deliveries and multiple goods receipts.
Identify missing goods receipts and quantity discrepancies.
11. THREE-WAY MATCHING
Implement three-way matching between:
Invoice. Purchase order. Goods receipt.
Produce:

* Match status.
* Matched quantities.
* Matched amounts.
* Unmatched quantities.
* Amount discrepancies.
* Missing records.
* Explanation.

Do not claim a successful match when the required evidence is missing.
12. ANOMALY DETECTION
Use deterministic controls as the primary mechanism.
Evaluate scikit-learn only where meaningful.
Possible anomaly indicators:

* Unusual invoice amounts.
* Unusual supplier frequency.
* Repeated invoice patterns.
* Unusual transaction timing.
* Supplier behaviour changes.

Do not allow unsupervised anomaly scores to override deterministic controls.
Do not train using ground-truth labels as operational inputs.
If there is insufficient data to justify machine learning, implement the deterministic checks and document the limitation rather than adding an artificial model.
13. EXPLAINABLE RISK SCORING
Create a configurable risk-scoring framework.
Possible factors:

* Supplier identity mismatch.
* IBAN mismatch.
* VAT discrepancy.
* Duplicate probability.
* PO mismatch.
* Goods receipt mismatch.
* Financial discrepancies.
* Missing information.
* Unusual transaction characteristics.

Each finding must have a documented contribution to the risk score.
Implement configurable thresholds for:
APPROVE_SIMULATED FLAG_FOR_REVIEW REJECT_SIMULATED ESCALATE_TO_HUMAN
Critical financial control failures must never be overridden by Groq.
Use deterministic decision rules.
Document exactly how scores and thresholds work.
Handle boundary values and missing evidence correctly.
14. LLM ASSISTANCE
Use the existing Groq abstraction where useful.
LLM responsibilities may include:

* Explaining findings in plain language.
* Summarising invoice exceptions.
* Drafting supplier correspondence.
* Producing reviewer-friendly explanations.

The LLM must never:

* Override failed financial validation.
* Approve invoices independently.
* Change supplier master data.
* Initiate payments.
* Modify audit records.
* Execute unrestricted SQL.

Use deterministic mock mode when Groq is unavailable.
Do not expose API credentials.
15. GERMAN AND ENGLISH SUPPLIER EMAIL DRAFTS
Generate professional German email drafts for:

* Missing purchase order.
* Incorrect invoice amount.
* VAT discrepancy.
* Missing goods receipt.
* Duplicate invoice.
* Invalid invoice details.
* Supplier master data clarification.

Provide English explanations.
Include:

* Subject.
* Greeting.
* Clear explanation.
* Relevant invoice reference.
* Requested clarification.
* Professional closing.

Never send emails automatically.
All drafts must be editable by a human.
Do not expose unnecessary sensitive financial information.
16. HUMAN REVIEW
Implement a human-review workflow.
Support:

* Pending review.
* Reviewer identity.
* Review timestamp.
* Original agent decision.
* Human decision.
* Override reason.
* Review comments.

Support simulated approval overrides.
Record every override.
Never allow an override to erase the original findings.
Critical control failures should remain visible even after a simulated human approval.
17. AUDIT TRAIL
Implement persistent audit records.
Record:

* Audit ID.
* Invoice ID.
* Processing timestamp.
* Agent version.
* Checks performed.
* Findings.
* Risk score.
* Decision.
* Decision explanation.
* Reviewer information.
* Override history.
* Source document reference.

Audit records must be traceable and protected against accidental modification.
Never store API keys or unnecessary sensitive data.
18. GROUND-TRUTH EVALUATION
This is mandatory.
Operational exception processing must never load ground truth.
Implement a separate evaluation module that can compare actual agent findings against the isolated Stage 1 ground-truth dataset.
Calculate:

* True positives.
* False positives.
* False negatives.
* Precision.
* Recall.
* F1 score.
* Detection performance by error category.

Distinguish independently detectable errors from interacting downstream consequences.
Report limitations honestly.
Ground truth must never be available to the operational decision engine.
19. DATABASE INTEGRATION
Use the existing DuckDB database.
Create appropriate agent-related tables or schemas.
Do not unnecessarily modify existing Bronze, Silver or Gold transformations.
Implement safe parameterized queries.
Ensure the agent can retrieve:

* Supplier master data.
* Existing invoices.
* Purchase orders.
* Goods receipts.
* Payment records.
* Approval records.

Never execute unrestricted LLM-generated SQL.
Support database rebuilding and repeatable agent execution.
20. TESTING
Create comprehensive pytest coverage.
Test:

* Supplier verification.
* VAT validation.
* IBAN checksums.
* Financial calculations.
* Duplicate detection.
* PO matching.
* Goods receipt matching.
* Three-way matching.
* Risk thresholds.
* Decision rules.
* Human escalation.
* Human overrides.
* German email drafts.
* English explanations.
* Audit persistence.
* Ground-truth isolation.
* Precision and recall calculations.
* Mock Groq mode.
* Offline execution.
* DuckDB integration.

Test both valid and deliberately anomalous invoices.
Preserve all previous tests.
Run the complete test suite.
Report actual results only.
Where possible, test Python 3.11 and 3.13.
21. DOCUMENTATION
Create:
docs/architecture/STAGE_6_EXCEPTION_AGENT.md
docs/methodology/EXCEPTION_DETECTION_METHODOLOGY.md
Document:

* Agent architecture.
* Validation rules.
* Matching methodology.
* Risk scoring.
* Decision thresholds.
* Human review.
* Audit trail.
* Ground-truth evaluation.
* LLM limitations.
* Offline operation.
* Known limitations.

Update:
README.md BUILD_STATUS.md DECISIONS.md
Save complete execution instructions in:
docs/claude_prompts/STAGE_6.md
22. OFFLINE WINDOWS REQUIREMENTS
Prepare the implementation for local Windows execution.
Document:

* Required Python version.
* Dependency installation.
* Environment configuration.
* DuckDB database preparation.
* Groq optional configuration.
* Mock mode.
* Tesseract requirements where relevant.
* Test execution.
* Agent execution commands.

Do not claim Windows compatibility unless tested.
The application must remain useful without Claude Code, Groq or internet access.
23. GIT AND GITHUB
Preserve the existing repository and history.
Create meaningful commits.
Push to:
https://github.com/munshineel/TransmutIQ
Verify:

* Remote main branch.
* Final commit hash.
* Local/remote synchronisation.
* No accidentally committed secrets.
* Previous stages remain intact.

Do not amend, squash or rewrite earlier commits.
24. BUILD STATUS
Update BUILD_STATUS.md with:

* Stage number and title.
* Starting commit.
* Final commit.
* Completed functionality.
* Files created and modified.
* Agent database tables.
* Validation rules.
* Risk scoring configuration.
* Ground-truth evaluation results.
* Precision, recall and F1.
* Tests executed.
* Python versions tested.
* Dependencies added.
* Known issues.
* GitHub verification.
* Exact next stage.

25. ACCEPTANCE CRITERIA
Stage 6 is complete only when:

* Supplier verification works.
* Financial validation works.
* Duplicate detection works.
* PO matching works.
* Goods receipt matching works.
* Three-way matching works.
* Risk scoring is explainable.
* Decisions are deterministic.
* LLM cannot override financial controls.
* German email drafts work.
* Human review works.
* Audit records persist.
* Ground-truth evaluation works separately.
* Offline mode works.
* Tests pass.
* Documentation is complete.
* Changes are committed and pushed.

26. STRICT SCOPE CONTROL
Do not begin Stage 7.
Do not implement the chatbot.
Do not implement the integrated dashboard.
Do not implement before/after simulation.
Stop after Stage 6.
27. FINAL RESPONSE
Provide:

1. Completion status.
2. Repository URL.
3. Starting and final commit hashes.
4. Implemented capabilities.
5. Validation results.
6. Matching results.
7. Risk-scoring methodology.
8. Ground-truth precision and recall.
9. Audit and human-review implementation.
10. German email functionality.
11. Offline execution status.
12. Dependencies added.
13. Actual pytest results.
14. Python versions tested.
15. Known limitations.
16. GitHub push verification.
17. Exact Windows setup instructions.

Do not fabricate test results or detection metrics.
NEXT SESSION: STAGE 7 — GERMAN AND ENGLISH INVOICE-STATUS CHATBOT.
The next session must begin by reading PROJECT_BRIEF.md and BUILD_STATUS.md and inspecting the actual repository state.
```
