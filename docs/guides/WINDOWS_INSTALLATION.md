# Windows Installation Guide

How to install, run, test, update and repair TransmutIQ on Windows 10/11. Everything runs offline after the
one-time `pip` download. No Groq key, Databricks or Power BI is needed. All data is synthetic (fictional NordWerk GmbH).

> **What has been verified.** On GitHub-hosted **Windows Server runners** (`windows-latest`, Python 3.11), CI runs
> `setup_windows.ps1`, its idempotent re-run, the `-RebuildDemo` path, `run_tests.bat` and an app start that
> serves all eight pages. CI also runs the full test suite and the demo build. The owner ran the full Stage 8 suite
> on a **Windows 11 laptop** (Python 3.11.3). The Stage 9/10 scripts have **not** yet been run by hand on a
> desktop Windows machine. The status is tracked in [FINAL_RELEASE_CHECKLIST.md](../FINAL_RELEASE_CHECKLIST.md).

## 1. Prerequisites

| Item | Required? | How |
|---|---|---|
| Windows 10 or 11, PowerShell 5.1+ (built in) | yes | — |
| **Python 3.11 or 3.13** (64-bit) | yes | https://www.python.org/downloads/. Tick "Add python.exe to PATH" and keep the "py launcher". Python 3.12 is untested |
| Git | yes (or download the ZIP from GitHub) | https://git-scm.com/download/win |
| Internet | once, for `pip install` | Afterwards everything runs offline |
| Graphviz | optional (process-map images) | `winget install graphviz`, then open a new terminal |
| Tesseract OCR + German data | optional (scanned invoices) | `winget install --id UB-Mannheim.TesseractOCR` (tick German) or set `TESSERACT_CMD` |

## 2. Install (recommended: one command)

```powershell
git clone https://github.com/munshineel/TransmutIQ.git
cd TransmutIQ
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
```

The script prints each step:

1. **Python detection.** It tries `py -3.13`, then `py -3.11`, then `python`, and accepts only 3.11 or newer. Use
   `-Python 3.11` to choose a version.
2. **Virtual environment.** It creates `.venv\`. An existing `.venv` is reused, never deleted.
3. **Dependencies.** `pip install -e ".[dev]"`, then `pip check`. Re-running only updates.
4. **`.env`.** It is copied from `.env.example` **only if missing**. Your existing `.env` and any key in it are never
   overwritten.
5. **Demo warehouse.** It runs `scripts\run_demo.py` **only if `data\transmutiq.duckdb` is missing**. A plain
   re-run therefore never wipes saved simulation runs or human reviews.
6. **Optional tools.** It reports whether Graphviz and Tesseract were found.

Switches: `-SkipDemo` (install only), `-RebuildDemo` (force a fresh demo build; the old warehouse is first copied to
`data\backups\`), `-Python 3.13`.

Working directory: the script and all `.bat` files switch to the repository folder themselves, so you can start
them from anywhere (for example `C:\> C:\code\TransmutIQ\scripts\run_app.bat`).

## 3. Manual install (equivalent)

```powershell
cd TransmutIQ
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1            # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -e ".[dev]"                 # or: pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python scripts\generate_synthetic_data.py --seed 42   # optional: the committed data is identical
python scripts\run_demo.py                            # build the DuckDB warehouse and all stage outputs (~1 min)
```

## 4. Daily use

| Task | Command |
|---|---|
| Start the app | `scripts\run_app.bat`, then open http://localhost:8501. Stop with **Ctrl+C** |
| Rebuild the demo data and start | `scripts\run_demo.bat` (backs up the existing warehouse first) |
| Run all tests | `scripts\run_tests.bat` (about 10–20 minutes on Windows) |
| Run some tests | `scripts\run_tests.bat -k stage8` |
| Ask the chatbot from the terminal | `.venv\Scripts\python.exe scripts\run_chatbot.py --ask "Wo ist Rechnung INV-000341?"` |
| Check the environment | `.venv\Scripts\python.exe scripts\check_environment.py` |
| Use a different port | `.venv\Scripts\python.exe -m streamlit run src\transmutiq\app\main.py --server.port 8502` |

## 5. Groq (optional)

Without a key, `LLM_MODE=auto` uses the deterministic mock, and the sidebar says "deterministic mock (offline) · no
Groq calls". To use Groq, put `GROQ_API_KEY=...` in `.env` (never commit it) and check it with
`python scripts\check_environment.py --live`. If you request Groq explicitly (for example `--llm groq`) without a
key, the CLIs stop with a clear message ("GROQ_API_KEY is not configured …"). They never silently substitute mock
results.

## 6. Updating

```powershell
git pull
powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1     # updates dependencies; keeps .env and data
scripts\run_demo.bat                                                    # only if you want the latest demo outputs
```

## 7. Recovery

| Symptom | Cause | Fix |
|---|---|---|
| `Python 3.11 or newer was not found` | Python missing, or not on PATH | Install Python 3.11/3.13 with the py launcher, open a **new** PowerShell, re-run setup |
| `running scripts is disabled on this system` | PowerShell execution policy | Use `powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1`, or `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `Installing the dependencies failed` | No internet, a proxy, or a broken venv | Check the connection or proxy (`pip config set global.proxy …`), then re-run. If it still fails: `Remove-Item -Recurse -Force .venv` and re-run setup |
| `No .venv found` from a `.bat` file | Setup never ran | Run `scripts\setup_windows.ps1` |
| `TransmutIQ is not installed in .venv` | Interrupted install | Re-run setup (safe) |
| `Building the demo warehouse failed` | The database is locked by a running app, or a step failed | Close the app (Ctrl+C), then `.venv\Scripts\python.exe scripts\run_demo.py`. The failing step is named |
| `IO Error: Could not set lock on file ... transmutiq.duckdb` | A second process has the warehouse open | Close the other app or terminal. DuckDB allows one writer |
| App shows "Warehouse not built" | No `data\transmutiq.duckdb` | `scripts\run_app.bat` builds it automatically, or run `run_demo.py` |
| Port 8501 in use | Another Streamlit app is running | Close it, or use `--server.port 8502` |
| Process maps missing as images | Graphviz not installed | Optional. `winget install graphviz`, new terminal, re-run `scripts\run_process_discovery.py --mock` |
| Scanned PDFs say OCR unavailable | Tesseract not installed | Optional. Install it with German data or set `TESSERACT_CMD` |
| Data hash or manifest test failures after cloning | Git converted line endings | The repo forces `data/** -text`. Re-clone, or `git rm --cached -r data` then `git reset --hard` |
| Restore an older warehouse | You want saved reviews or runs back | Copy a file from `data\backups\` over `data\transmutiq.duckdb` while the app is stopped |
| Start completely fresh | — | Stop the app; delete `.venv`, `data\transmutiq.duckdb` and `exports\` (generated); run setup again. `.env` stays unless you delete it |

## 8. What setup never does

It never installs system software, deletes `.env`, deletes the warehouse without a backup, prints or stores an
API key, contacts Groq, or changes files outside the repository folder (apart from pip's own cache).
