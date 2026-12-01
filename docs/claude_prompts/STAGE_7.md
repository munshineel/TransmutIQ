# Stage 7 — German and English invoice-status chatbot

> **Status of this file: FINAL.** The detailed Stage 7 prompt was provided by the project owner on
> 2026-12-01 and is reproduced verbatim below. It was executed in a Claude chat workspace (Linux, Python 3.11
> and 3.13) connected to the repository, after the owner's Claude Code cloud credit was used up.

## Detailed prompt (verbatim)

```text
TRANSMUTIQ — STAGE 7
GERMAN AND ENGLISH INVOICE-STATUS CHATBOT

Project: TransmutIQ
Company: NordWerk GmbH
Stage: 7 of 10
Repository: https://github.com/munshineel/TransmutIQ
Development environment: Existing connected GitHub repository or local Windows development environment
Execution mode: Fully autonomous

1. YOUR ROLE

Act as a principal AI engineer, Python developer, database architect, conversational AI engineer, financial transformation consultant and QA engineer.

Build the complete bilingual invoice-status chatbot directly into TransmutIQ.

Do not provide a tutorial or isolated code snippets.

Build actual working software.

Inspect, implement, test, debug, document, commit and push.

Do not begin Stage 8 or Stage 9.

2. MANDATORY INITIAL INSPECTION

Read:

PROJECT_BRIEF.md
BUILD_STATUS.md
DECISIONS.md
README.md
docs/claude_prompts/STAGE_7.md

Inspect all previous stages, particularly:

Stage 2 DuckDB database.
Stage 3 process discovery.
Stage 4 analytical datasets.
Stage 5 invoice extraction.
Stage 6 exception agent.
Existing Groq abstraction.
Existing configuration.
Existing Streamlit architecture.
Existing database schemas.
Existing tests.

Verify actual Git branch, HEAD and origin/main.

Stage 6 must be complete before implementation begins.

Run the full existing test suite.

Preserve all previous functionality.

Do not unnecessarily rewrite existing modules.

3. OBJECTIVE

Build a bilingual conversational assistant for NordWerk GmbH's accounts payable department.

The chatbot must answer questions about actual invoice and supplier information retrieved from the project's DuckDB database.

Support both German and English.

The chatbot must be useful without Groq credentials through deterministic intent recognition and response templates.

4. SUPPORTED QUESTIONS

German examples:

Wo ist meine Rechnung?
Wann wird meine Rechnung bezahlt?
Warum wurde meine Rechnung blockiert?
Welche Rechnungen sind überfällig?
Welche Rechnungen warten auf Genehmigung?
Wie viele Rechnungen sind aktuell offen?
Welche Lieferanten haben die meisten Ausnahmen?
Warum wurde meine Rechnung abgelehnt?
Wurde meine Rechnung bereits bezahlt?

English examples:

Where is my invoice?
When will my invoice be paid?
Why was my invoice blocked?
Which invoices are overdue?
How many invoices are awaiting approval?
Which suppliers have the most exceptions?
Has my invoice been paid?
Why was my invoice rejected?

Support invoice-specific queries using invoice numbers and identifiers.

5. ARCHITECTURE

Implement modular components under:

src/transmutiq/chatbot/

Suggested modules:

chatbot.py
intent_classifier.py
entity_extractor.py
query_router.py
query_templates.py
database_retriever.py
response_generator.py
language.py
schemas.py
safety.py

Adapt to existing package conventions.

Use:

Python.
DuckDB.
Pydantic.
Existing Groq provider.
Existing Stage 6 agent outputs.
SQL.
Streamlit integration where appropriate.

Avoid unnecessary dependencies.

6. LANGUAGE DETECTION

Implement German and English support.

Detect language deterministically where possible.

Support explicit language selection.

Keep the user's selected language throughout the conversation unless they request a change.

Handle common German business terminology:

Rechnung.
Lieferant.
Zahlung.
Überfällig.
Genehmigung.
Freigabe.
Bestellung.
Wareneingang.
Gutschrift.
Ausnahme.
Rechnungseingang.

Handle English equivalents.

Do not depend on an LLM for basic language identification.

7. INTENT IDENTIFICATION

Implement structured intent classification.

Supported intents should include:

invoice_status
invoice_payment_date
invoice_block_reason
overdue_invoices
pending_approvals
invoice_statistics
supplier_exceptions
supplier_lookup
invoice_lookup
payment_status
exception_summary
processing_statistics
unknown_intent

Use Pydantic to validate the classified intent.

Identify required entities such as:

Invoice number.
Invoice ID.
Supplier ID.
Supplier name.
Date range.
Status.

When required information is missing, ask a concise clarification question.

Do not invent missing invoice references.

8. SAFE DATABASE RETRIEVAL

This is a critical security requirement.

The chatbot must retrieve information using controlled SQL query templates.

Implement:

Read-only database access.
Parameterized queries.
Whitelisted tables.
Whitelisted query templates.
Input validation.
Query timeouts or appropriate limits.
Safe error handling.

Never execute unrestricted LLM-generated SQL.

Never allow user messages to modify database records.

Never expose database credentials or internal configuration.

The chatbot must not access:

data/ground_truth/

Ground truth must remain unavailable to operational chatbot queries.

9. INVOICE LOOKUP

Support invoice-specific retrieval.

Return actual available information:

Invoice number.
Supplier.
Invoice date.
Due date.
Gross amount.
Currency.
Processing status.
Approval status.
Payment status.
Payment date where available.
Exception findings.
Latest recorded process activity where available.

Never invent payment dates or processing statuses.

If a value is missing, say it is unavailable.

10. PAYMENT STATUS

Support questions about payment status.

Distinguish:

Not yet paid.
Payment scheduled.
Paid.
Overdue.
Payment information unavailable.

Use actual database fields and documented business rules.

Do not confuse due dates with payment dates.

If payment is scheduled but no payment date exists, explain the distinction.

Never promise that a payment will occur on a specific date unless the database contains reliable scheduled payment information.

11. BLOCKED INVOICE EXPLANATIONS

Integrate with Stage 6 exception-agent findings.

Explain:

Why an invoice is blocked or flagged.
Which validation failed.
Which financial discrepancy was identified.
Whether supplier clarification is required.
Whether human review is pending.
What action is recommended.

Distinguish simulated agent decisions from actual business approvals.

Never represent a simulated rejection as a real rejection.

Never override Stage 6 decisions.

12. OVERDUE INVOICES

Implement overdue invoice retrieval.

Calculate overdue status using:

Due date.
Actual payment status.
Payment date.
Current date.

Use an injectable date provider so tests are deterministic.

Do not classify an already-paid invoice as overdue.

Support summary statistics and invoice-level results.

13. SUPPLIER QUERIES

Support:

Supplier lookup.
Invoice volume by supplier.
Outstanding invoices.
Overdue invoices.
Recorded exceptions.
Payment performance.

Use actual operational and analytical data.

Do not use ground-truth labels.

14. GROQ INTEGRATION

Use the existing Groq abstraction.

LLM functionality may be used for:

More flexible intent recognition.
Natural-language response generation.
Follow-up question interpretation.

However:

Groq must not generate executable unrestricted SQL.
Groq must not invent database facts.
Groq must not override retrieved results.
Groq must not modify database records.
Groq must not access ground truth.

All factual response content must be supported by retrieved data.

Implement deterministic mock mode.

The chatbot must remain useful without API credentials or internet connectivity.

15. RESPONSE GENERATION

Generate clear, concise responses.

Examples:

German:

"Rechnung INV-1001 wurde am 12.11.2026 erfasst. Sie wartet derzeit auf die Genehmigung durch Finance Management. Ein Zahlungsdatum ist noch nicht hinterlegt."

English:

"Invoice INV-1001 was registered on 12 November 2026. It is currently awaiting approval from Finance Management. No payment date is currently recorded."

These are examples only. Actual responses must use database information.

Clearly distinguish:

Known information.
Missing information.
Estimated information.
Simulated decisions.

Never invent facts.

16. CONVERSATION CONTEXT

Implement limited, controlled conversation context.

Support sensible follow-up questions such as:

"And what about its payment date?"
"Warum wurde sie blockiert?"
"What about overdue invoices?"

Retain relevant invoice or supplier references when unambiguous.

Avoid retaining unnecessary personal or sensitive information.

Provide a way to reset conversation context.

17. STREAMLIT INTEGRATION

Integrate the chatbot into the existing application architecture.

If a Streamlit application already exists, extend it rather than rebuilding it.

Provide:

German/English language selection.
Chat input.
Conversation history.
Clear conversation control.
Loading and error states.
Readable invoice result summaries.
Appropriate empty states.

The chatbot interface must work locally.

Do not create a separate competing dashboard application.

If the integrated dashboard belongs to Stage 8, implement only the chatbot page/component needed for Stage 7.

18. ERROR HANDLING

Handle:

Unknown invoice numbers.
Unknown suppliers.
Missing database tables.
Empty query results.
Invalid identifiers.
Unsupported questions.
Database connection failures.
Groq unavailability.
Malformed LLM responses.

Explain errors in the selected language.

Do not return fabricated fallback facts.

19. TESTING

Create comprehensive pytest coverage.

Test:

A. Language

German questions.
English questions.
Explicit language selection.
Mixed-language handling.

B. Intent

Invoice status.
Payment status.
Block reasons.
Overdue invoices.
Pending approvals.
Supplier queries.
Unknown intents.

C. Database

Existing invoices.
Missing invoices.
Existing suppliers.
Missing suppliers.
Actual payment information.
Approval information.
Exception information.

D. Business logic

Overdue calculations.
Paid invoice exclusion.
Missing payment dates.
Pending approvals.
Simulated decisions.

E. SQL safety

Parameterized queries.
Whitelisted templates.
Injection attempts.
Read-only operation.
Ground-truth isolation.

F. LLM

Mock mode.
Groq unavailable.
Invalid structured response.
Hallucination prevention.
Database facts taking precedence.

G. Conversation

Follow-up questions.
Context retention.
Context reset.
Missing invoice reference.

Preserve all previous tests.

Run the full project test suite.

Test Python 3.11 and 3.13 where possible.

Report actual results.

20. DOCUMENTATION

Create:

docs/architecture/STAGE_7_CHATBOT.md

docs/methodology/CHATBOT_QUERY_METHODOLOGY.md

Document:

Architecture.
Supported intents.
Language handling.
Query templates.
SQL safety.
Database retrieval.
Ground-truth isolation.
Groq integration.
Offline functionality.
Conversation context.
Known limitations.

Update:

README.md BUILD_STATUS.md DECISIONS.md

Save complete instructions in:

docs/claude_prompts/STAGE_7.md

21. OFFLINE WINDOWS REQUIREMENTS

Prepare the chatbot for local execution.

Document:

Python requirements.
Dependency installation.
Environment configuration.
DuckDB preparation.
Mock-mode configuration.
Streamlit startup.
Test execution.
Troubleshooting.

The chatbot must work without Claude Code, Groq or internet access.

Do not claim offline functionality unless actually tested.

22. GIT AND GITHUB

Preserve the existing repository and history.

Create meaningful commits.

Push to:

https://github.com/munshineel/TransmutIQ

Verify:

Local HEAD.
Remote main.
Final commit hash.
Local/remote synchronisation.
Secret exclusion.
Previous-stage preservation.

Never rewrite existing history.

23. BUILD STATUS

Update BUILD_STATUS.md with:

Stage number and title.
Starting commit.
Final commit.
Completed functionality.
Supported intents.
Supported languages.
Database query templates.
SQL safety results.
Ground-truth isolation tests.
Groq and mock-mode results.
Tests executed.
Python versions tested.
Dependencies added.
Known issues.
GitHub push verification.
Exact next stage.
24. ACCEPTANCE CRITERIA

Stage 7 is complete only when:

German queries work.
English queries work.
Intent identification works.
Invoice lookups retrieve actual data.
Payment status is accurate.
Overdue calculations work.
Approval queries work.
Supplier queries work.
Stage 6 exception findings are retrievable.
SQL execution is controlled and read-only.
No unrestricted LLM-generated SQL executes.
No ground truth is accessed.
Mock mode works.
Offline functionality is demonstrated.
Streamlit integration works.
Tests pass.
Documentation is complete.
GitHub push is verified.
25. STRICT SCOPE CONTROL

Do not begin Stage 8.

Do not implement the before/after simulation.

Do not implement the complete integrated dashboard.

Stop after Stage 7.

26. FINAL RESPONSE

Provide:

Completion status.
Repository URL.
Starting and final commit hashes.
Supported German and English intents.
Database integration.
SQL safety implementation.
Actual example query results.
Groq and mock-mode status.
Offline execution status.
Streamlit integration.
Ground-truth exclusion verification.
Dependencies added.
Actual pytest results.
Python versions tested.
Known limitations.
GitHub push verification.
Exact Windows execution instructions.

Do not fabricate results or claim untested functionality.

NEXT SESSION: STAGE 8 — BEFORE/AFTER BUSINESS IMPACT SIMULATION AND INTEGRATED STREAMLIT DASHBOARD.

The next session must begin by reading PROJECT_BRIEF.md and BUILD_STATUS.md and inspecting the actual repository state.
```
