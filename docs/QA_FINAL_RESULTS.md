# TransmutIQ — Final QA Results (Stage 9)

**Date:** 2026-12-01 · **Code under test:** the Stage 9 tree (final commit in [BUILD_STATUS.md](../BUILD_STATUS.md)).
Only checks that were actually executed are listed. Data is synthetic (fictional NordWerk GmbH).

## 1. Summary

| Check | Environment | Result |
|---|---|---|
| Full pytest suite | Linux, Python **3.13.18** | **1029 passed, 1 skipped (opt-in live Groq test), 229.5 s** |
| Full pytest suite | Linux, Python **3.11.18** (uv venv) | **1029 passed, 1 skipped, 233.8 s** |
| Full pytest suite, demo build, integrity | GitHub Actions: ubuntu-latest 3.11, ubuntu-latest 3.13, **windows-latest 3.11** | All three jobs **passed** on `a009934` (985 + Stage 9 changes up to that commit). Final-commit run: see BUILD_STATUS |
| Full pytest suite | Owner's Windows 11 laptop, Python 3.11.3 (Stage 8 tree) | 984 passed, 1 skipped, 1 failed → fixed (loopback in the offline test) → `test_stage8_app.py` 45 passed (985 equivalent) |
| Stage 9 baseline before changes | Linux, Python 3.13.18, commit `6c90b60` | 985 passed, 1 skipped (229.9 s) |
| Compilation | `python -m compileall -q src scripts tests app` | Pass |
| Lint | `ruff check src scripts tests app` (rules E4, E7, E9, F, B; ruff 0.17.6) | Pass. 23 findings fixed in Stage 9 (unused variables/imports, a dead duplicate dictionary key); B905 not enforced |
| Formatting | Not enforced | No formatter is configured. Stage 9 did not reformat working code, to avoid churn |
| Type checking | `mypy src/transmutiq --ignore-missing-imports` (mypy, Python 3.13) | **221 errors in 35 files**, reported and not enforced. Mostly pandas / Streamlit typing (`arg-type`, `assignment`, `attr-defined`). One sampled finding was reviewed and was not a runtime bug |
| Dependency consistency | `uv pip check` / CI `pip check` | "All installed packages are compatible"; a test checks that `requirements*.txt` mirror `pyproject.toml` |
| Dependency vulnerabilities | `pip-audit -r requirements.txt`; CI `security.yml` | "No known vulnerabilities found"; workflow passed |
| Static security scan | `bandit -r src scripts app -ll` | 0 high; 74 medium, all B608 (string-built SQL with constant identifiers and bound values), reviewed and accepted, see [SECURITY_REVIEW.md](SECURITY_REVIEW.md) |
| Secret scanning | `python scripts/check_secrets.py`; `git log -p --all` pattern search | No secrets in 493 files (final tree); 0 history matches |
| Streamlit startup | `streamlit run src/transmutiq/app/main.py --server.headless true` on the demo warehouse | `/_stcore/health` → `ok`; all 8 page URLs → HTTP 200; no errors in the server log |
| Interactive journeys (browser) | Playwright + Chrome against the running app | All 15 gallery captures produced by real interactions (see section 4) |
| Clean-clone reproducibility | Fresh `git clone` → new Python 3.11 venv → `pip install -e ".[dev]"` → `run_demo.py --regenerate-data` | Install OK; demo built in 53 s; regenerated data identical to the committed files (only `run_metadata.json` timestamp differs); simulation metrics signature `09cad5ac50dfd810`, identical to the main workspace |
| Without Graphviz | Discovery and Stage 8 tests with `dot` removed from `PATH` | 153 passed (process maps fall back to DOT sources) |

## 2. Tests by area

| Area | Test files (examples) | What is covered |
|---|---|---|
| Environment & hygiene | `test_environment.py`, `test_repository_hygiene.py` | Version 1.0.0 consistency, compilation, required files, no secrets, synthetic disclosure |
| Synthetic data | `test_stage1_*`, `test_data_generation.py` | Reproducibility, counts, planted errors vs the oracle, manifest hashes, exports |
| Data platform | `test_stage2_*` | Bronze lineage, Silver typing and flags, Gold contracts, data quality, incremental runs, exports, label isolation |
| Process discovery | `test_stage3_*` | Mock/Groq extraction validation, timestamp quality, pm4py outputs, bottlenecks, Gold marts |
| Prioritisation | `test_stage4_*` | Metric library, scoring, weights, ROI/payback edge cases, scenarios, exports, docs |
| Document intelligence | `test_stage5_*` | UBL/CII parsing, Factur-X profiles, XSD, PDF, OCR (skipped without Tesseract), security edge cases, Decimal validation |
| Exception agent | `test_stage6_*` | Each rule group, risk score, decision precedence, review rules, audit chain, drafts, evaluation separation |
| Chatbot | `test_stage7_*` | Language/intent rules, entities, templates, read-only access, LLM validation, unknown invoices, safety |
| Simulation & app | `test_stage8_simulation.py`, `test_stage8_app.py` | Formulas, reproducibility, append-only runs, CLI; every page on real data, journeys, uploads, exports, offline mode |
| Stage 9 delivery | `test_stage9_delivery.py` | Demo mode (offline env, steps, failure stop), launchers, requirements mirror, CI workflows, required docs, Mermaid sources = document, screenshot gallery, links, presentation slides and notes, ≥ 40 interview questions, business report = engine output, no production claims, licence ADR, LLM label, IBAN masking, toolbar, report generator |

Live Groq integration: one opt-in test (`RUN_LIVE_LLM_TESTS=1`) is **skipped** in all automated runs because no
key is used in this environment. The owner ran the live checks on Windows in Stages 7–8 (`check_environment.py
--live` succeeded, the chatbot and agent ran with Groq). They were not re-run in Stage 9.

## 3. Integration results (end to end, demo warehouse)

| Step | Command | Result |
|---|---|---|
| Synthetic data | `generate_synthetic_data.py --seed 42` | Identical to the committed data (clean clone) |
| Warehouse | `run_data_pipeline.py --full-refresh` | ~5 s; Bronze 16, Silver 17, Gold 60 tables; quality PASS |
| Discovery (mock) | `run_process_discovery.py --mock` | ~17 s; 7,711 mining events, 84 variants |
| Prioritisation | `run_prioritization.py` | 8 opportunities; top: purchase-order matching (72.4) |
| Documents | `process_invoice_documents.py --llm off` | All samples processed; edge cases rejected or warned as designed |
| Agent | `run_exception_agent.py run --full-refresh` | 520 approve · 137 flag · 55 escalate · 8 reject (simulated) |
| Evaluation (labels) | `evaluate_exception_agent.py` | Finding-level P 0.993 / R 1.0 / F1 0.996; invoice-level P 0.96 / R 1.0 |
| Simulation | `run_simulation.py` | Metrics signature `09cad5ac50dfd810` |
| Power BI | `export_powerbi.py` | 10 datasets, 0 skipped; all primary keys verified |
| Chatbot | `run_chatbot.py --ask "…"` | German and English answers from templates; unsupported phrasing → safe "cannot assign" answer |

## 4. Application interaction checks (Playwright, running app)

Executive Overview rendered · Process Discovery tab "Process map" (DFG, slider) · Automation Opportunities tab
"Financial comparison" · Invoice Intelligence: sample `xrechnung_cii_de.xml` → **Run extraction** → fields,
validation, discrepancies, downloads · AI Exception Agent: "Invoice investigation" → select `INV-000341` → match
results, e-mail draft expanded, review form · Invoice Chatbot: German question, language switched to English,
second question answered · Business Impact tab "Manual vs assisted" · Data Platform tab "Exports" →
**Export Power BI datasets** → "10 datasets written … 0 skipped". Review submission and simulation saving are
covered by AppTest journeys (`test_stage8_app.py`), not by the screenshot run, which keeps the demo database
unchanged.

Issues found during this review and fixed: an IBAN was unmasked in the evidence column; the "Deploy" toolbar entry
was visible; the "Clear conversation" button was low-contrast; the offline test failed on Windows (loopback).

## 5. Known limitations of the QA

- No KoSIT/Schematron conformance testing; XSD validation only.
- Power BI files not opened in Power BI Desktop; Databricks scripts never executed.
- Live Groq not re-tested in Stage 9; mypy not enforced; no load or concurrency testing.
- Windows coverage: the owner's laptop (Stage 8 tree) plus GitHub-hosted `windows-latest` (Python 3.11). Windows with Python 3.13 was not run.
- The agent's detection quality is measured on synthetic labels only.
