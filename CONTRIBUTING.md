# Contributing to TransmutIQ

TransmutIQ is a personal portfolio project by Neel Munshi. It has a single author, and there is no
contributor history beyond the Git log. Issues and pull requests are welcome; please follow the rules below.

## Development setup

```bash
git clone https://github.com/munshineel/TransmutIQ.git
cd TransmutIQ
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
python scripts/run_demo.py            # offline rebuild of the demo warehouse (about 1 minute)
python -m pytest -q                   # full suite, offline
```

On Windows, `powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1` does all of the above, and
`scripts\run_tests.bat` runs the tests.

## Rules every change must keep

1. **Ground truth is evaluation-only.** Nothing outside `src/transmutiq/evaluation/` may read
   `data/ground_truth/`. Tests enforce this.
2. **Simulated decisions only.** No code may pay an invoice, approve a real payment or send an e-mail.
3. **No LLM-generated SQL.** The chatbot uses fixed, parameterised templates; LLM output is validated with Pydantic
   and can never override a deterministic control.
4. **Offline first.** Every feature must work in mock mode without a Groq key.
5. **Honest numbers.** Label metrics as measured, derived or estimated. Never invent results, and never present
   synthetic NordWerk figures as real business performance.
6. **No secrets or generated artefacts in Git.** `.env`, keys, DuckDB files, caches, virtual environments and
   `exports/` stay untracked. Run `python scripts/check_secrets.py` before committing.
7. **Gold logic in SQL.** Warehouse transformations live in `sql/`; Python orchestrates.

## Before opening a pull request

```bash
python -m ruff check src scripts tests app
python -m compileall -q src scripts tests app
python scripts/check_secrets.py
python -m pytest -q
```

Describe what changed, which tests you ran (Python version and result line), and update `DECISIONS.md` for
architectural choices. Git history is preserved: please do not rewrite published commits.

## Code style

Python 3.11+, type hints, `ruff` correctness rules (configuration in `pyproject.toml`), line length 120. Decimal
for money in the document-intelligence and agent code. Tests use `pytest` and run offline.
