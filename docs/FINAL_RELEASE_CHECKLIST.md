# TransmutIQ — Final Release Checklist (Stage 10)

Status on **2026-12-01**. `[x]` = verified, with the evidence named; `[ ]` = not done or not verifiable here (the
reason is given). "CI" means GitHub-hosted runners; "local" means the Linux build workspace; "owner" means a run on
the owner's Windows 11 laptop. All data is synthetic (fictional NordWerk GmbH).

## 1. Installation
- [x] Fresh clone + `pip install -e ".[dev]"` on Python 3.11.18 and 3.13.18 (local, commit `8348105`)
- [x] `pip check` clean (local 3.11/3.13; CI)
- [x] `setup_windows.ps1` first run: Python detection (`py -3.11` → 3.11.9), venv, install, `.env`, demo build (CI windows-latest)
- [x] `setup_windows.ps1` re-run is idempotent: `.env` edit kept, warehouse hash unchanged (CI)
- [x] `setup_windows.ps1 -RebuildDemo` backs up the old warehouse to `data\backups\` (CI)
- [x] `run_tests.bat` runs on Windows (CI: Stage 9 delivery tests, 44 passed)
- [x] `.bat` launchers check `.venv` and the installed package and work from any folder (code review + tests)
- [ ] `setup_windows.ps1`, `run_app.bat` and `run_demo.bat` executed by hand on a desktop Windows 10/11 machine. **Owner task**: not possible from the Linux workspace; the owner ran the full Stage 8 suite on Windows 11 earlier
- [x] Recovery instructions written (`docs/guides/WINDOWS_INSTALLATION.md` §7)

## 2. Reproducibility
- [x] `run_demo.py --regenerate-data` on a fresh clone: synthetic data byte-identical (same `data/raw/manifest.json` SHA-256)
- [x] Metrics signature `09cad5ac50dfd810` reproduced on: local 3.13, fresh-clone 3.11, the offline run, Windows CI
- [x] Reproducibility manifest written by every demo build; reference build documented (`docs/reproducibility/`)
- [x] Exact tested versions recorded (`constraints/py311-tested.txt`, `constraints/py313-tested.txt`)
- [x] Demo leaves tracked files unchanged (CI integrity step); `--regenerate-data` only rewrites `run_metadata.json` (documented)
- [x] Re-running the pipeline/demo never duplicates rows (full refresh / replace semantics; tests)

## 3. Offline operation
- [x] Complete demo in a network namespace with no internet route (generation → pipeline → mock discovery → scoring → documents → agent → simulation → exports → manifest), 58 s
- [x] Human review (confirm, refusal of a second review, refusal of an override without a reason) and audit-chain verification offline
- [x] Chatbot DE/EN and unknown invoice offline; CSV/Parquet read-back (45 pairs, 0 mismatches)
- [x] Streamlit app offline: health ok, 8 pages HTTP 200, 26/26 browser checks
- [x] Missing `GROQ_API_KEY`: `auto` resolves to a labelled mock; an explicit Groq request fails with a clear message (no silent substitution)

## 4. Security
- [x] Secret scan clean (506 files); no secret patterns in the full Git history; no `.env` ever committed; `.env.example` has empty values
- [x] No tracked databases, caches, logs or virtual environments
- [x] IBANs: masked in the extraction view (value + evidence + messages); 0 full IBANs in any of 54 app query results or agent outputs
- [x] Uploads validated (type, size, empty, name); XML parsed XXE-safe; wrong type rejected (e2e)
- [x] LLM cannot run SQL or change decisions; ground truth isolated (60+ tests)
- [x] bandit: 0 high; 75 medium B608 reviewed (constant identifiers, bound values)
- [x] Remaining risks documented (`docs/SECURITY_REVIEW.md` §4)

## 5. Dependencies
- [x] Inventory with versions, purpose, licence and status (`docs/DEPENDENCY_LICENSE_AUDIT.md`)
- [x] pip-audit: no known vulnerabilities (`requirements.txt`, `requirements-dev.txt`)
- [x] No unused, duplicate or future-stage dependencies; all declared deps bounded
- [x] Licence implications of pm4py (AGPL-3.0) and cvxopt (GPL-3.0) documented; MIT scope stated in LICENSE

## 6. Tests
- [x] Baseline at `7b03e23` (clean worktree): 1029 passed, 1 skipped on 3.11.18 (295.7 s) and 3.13.18 (302.8 s)
- [x] Fresh clone at `8348105`, Python 3.11.18: 1029 passed, 1 skipped (272.8 s)
- [x] Final tree, Python 3.13.18: 1045 passed, 1 skipped (opt-in live Groq test), 248.9 s
- [x] Final tree, Python 3.11.18: 1045 passed, 1 skipped, 252.1 s
- [x] No existing test weakened or deleted (one Stage 9 expectation extended by the new manifest step; version assertion updated to 1.0.1)
- [x] CI on the final code commit: ubuntu 3.11 ✅, ubuntu 3.13 ✅, windows 3.11 ✅ (1042 passed, 4 skipped: OCR tests without Tesseract plus the live Groq test), windows-setup ✅ (setup first run, idempotent re-run, rebuild + backup, `run_tests.bat` 60 passed, 8 pages, chatbot), security ✅, all on `998d743`
- [x] Owner's Windows desktop (2026-12-02, after `git pull` of the Stage 10 + Streamlit-demo state): `scripts\run_tests.bat` → 1046 passed, 1 skipped (574 s)
- [ ] Live Groq test: skipped (no key in this environment; opt-in only)

## 7. Application
- [x] All 8 pages render without errors (e2e, offline)
- [x] Navigation, charts, tables, upload, extraction, downloads (JSON, CSV, e-mail draft), agent re-run, review submission, chatbot, assumption change, saving a run, Power BI export (e2e)
- [x] Empty states and errors: missing warehouse, missing tables, rejected uploads, unknown invoices (tests + e2e)
- [x] No false hosted-deployment status (no Deploy button; sidebar "Databricks prepared, not connected", "Power BI file export only")

## 8. Documentation
- [x] README, Final Handover Guide, Windows installation guide, release checklist (this file)
- [x] Architecture, methodology, QA results, security review, dependency audit, reference build
- [x] Databricks, Power BI and German e-invoicing guides (prepared/untested status stated)
- [x] BUILD_STATUS, DECISIONS (ADR-076–080), CHANGELOG (1.0.1), FINAL_REPORT updated; historical stage results preserved
- [x] Relative Markdown links resolve (test)

## 9. Screenshots
- [x] 15 genuine captures; recaptured in Stage 10 and compared pixel by pixel (≤ 0.25 % mean difference: timestamps/IDs only), so the committed gallery is still accurate

## 10. Presentation
- [x] 15 slides, speaker notes embedded and in `PRESENTATION_NOTES.md`; figures match the business impact report (metrics signature unchanged)
- [x] Synthetic and simulated status stated on the title slide, in the footer of every slide, and in the notes

## 11. GitHub release
- [x] `v1.0.0` exists and was verified: published by `munshineel` (2026-12-01 06:40 UTC), lightweight tag on `1d6db04` (Stage 9's last CI-verified code commit), https://github.com/munshineel/TransmutIQ/releases/tag/v1.0.0. Kept unchanged (ADR-080)
- [ ] `v1.0.1` (Stage 10): **not created from this session.** The tag push for `v1.0.1` on `998d743` (the final Stage 10 commit with green CI) was refused by the session's Git proxy (the remote ended the connection; in Stage 9 the same call returned HTTP 403, and the release API answered "not permitted for this session type"). It was not retried. Owner steps: see the manual release steps in docs/FINAL_RELEASE_CHECKLIST.md (tag `v1.0.1` on `998d743`)

## 12. Final handover
- [x] All changes committed; `main` pushed and equal to `origin/main` (see BUILD_STATUS for the final hash)
- [x] No Stage 11 work started
- [ ] Owner: desktop Windows click-through (§1), `v1.0.1` tag/release (§11) if still open, optional demo video (`portfolio/RECORDING_GUIDE.md`), GitHub description and topics (`portfolio/GITHUB_PROJECT_DESCRIPTION.md`)

### Manual release steps for v1.0.1 (if not done in Stage 10)

```powershell
git pull
git log --oneline -8                      # the final Stage 10 commit with green CI is 998d743
git tag -a v1.0.1 998d743 -m "TransmutIQ v1.0.1 - Stage 10: reproducible setup, offline verification, handover"
git push origin v1.0.1
```

Then on GitHub: Releases → *Draft a new release* → tag `v1.0.1` → title "TransmutIQ v1.0.1" → notes from
`CHANGELOG.md` section `[1.0.1]` → Publish. Do not move or delete `v1.0.0`.
