# Dependency and Licence Audit (Stage 10)

**Date:** 2026-12-01 · **Environment:** fresh clone of commit `8348105`, `pip install -e ".[dev]"` with Python 3.11.18
(Linux). The same declared packages resolved to identical versions on Python 3.13.18; some transitive scientific
packages differ by Python version (3.13: contourpy 1.4.0, networkx 3.7, numpy 2.5.5, scipy 1.18.1). Licence
values are taken from each package's own metadata (`scripts/generate_dependency_inventory.py`). They are
self-declared and can be incomplete. Exact tested versions are in `constraints/py311-tested.txt` and
`constraints/py313-tested.txt`.

> **Not legal advice.** This is an engineering inventory to support a licence review. Obtain qualified legal advice
> before distributing TransmutIQ commercially or offering it as a service.

## 1. Declared dependencies

| Package | Purpose | Declared range | Installed (3.11 verification) | Licence (package metadata) | Status |
|---|---|---|---|---|---|
| groq | Groq API client (optional LLM calls; unused in mock mode) | `<2,>=1.0` | 1.7.0 | Apache-2.0 | required (runtime) |
| pydantic | Validation of settings, configs, LLM output, domain models | `<3,>=2.8` | 2.14.4 | MIT | required (runtime) |
| pydantic-settings | Typed settings from environment/.env | `<3,>=2.4` | 2.16.3 | MIT | required (runtime) |
| python-dotenv | .env loading used by pydantic-settings (also a dependency of it; declared explicitly) | `<2,>=1.0` | 1.2.4 | BSD-3-Clause | required (runtime) |
| duckdb | Local analytical warehouse (Bronze/Silver/Gold, stage schemas) | `<3,>=1.3` | 2.0.1 | MIT License | required (runtime) |
| pandas | Data frames for pipelines, app and exports | `<4,>=2.2` | 3.1.2 | BSD-3-Clause | required (runtime) |
| streamlit | Web application | `<2,>=1.40` | 1.67.0 | Apache-2.0 | required (runtime) |
| plotly | Interactive charts in the app | `<8,>=5.24` | 7.2.0 | MIT | required (runtime) |
| pyarrow | Parquet export / read-back | `<24,>=17` | 23.0.1 | Apache-2.0 | required (runtime) |
| pm4py | Process mining (DFG, Inductive Miner, Petri net, replay) | `<2.8,>=2.7.11` | 2.7.23.15 | AGPL-3.0-or-later | required (runtime) |
| matplotlib | Static charts (discovery reports, business impact report) | `<4,>=3.8` | 3.11.2 | Python Software Foundation License | required (runtime) |
| lxml | Hardened XML parsing and XSD validation (XRechnung UBL/CII) | `<7,>=5.0` | 6.2.1 | BSD-3-Clause | required (runtime) |
| pdfplumber | PDF text layer with positions | `<0.12,>=0.11` | 0.11.11 | MIT License | required (runtime) |
| pypdf | PDF structure, encryption check, embedded files | `<8,>=6.0` | 7.2.0 | BSD-3-Clause | required (runtime) |
| pypdfium2 | PDF page rendering for OCR | `<6,>=4.18` | 5.15.2 | BSD-3-Clause, Apache-2.0, dependency licenses | required (runtime) |
| factur-x | Factur-X/ZUGFeRD profile detection, bundled official XSDs, sample creation | `<8,>=7.0` | 7.10 | BSD License | required (runtime) |
| pillow | Images for OCR and scanned-style samples | `<14,>=10` | 13.0.0 | MIT-CMU | required (runtime) |
| pytest | Test runner | `<10,>=8` | 9.2.0 | MIT | optional (dev/test) |
| pytest-cov | Coverage measurement (optional) | `<8,>=5` | 7.1.0 | MIT | optional (dev/test) |
| reportlab | Renders the synthetic sample PDFs (scripts/generate_invoice_samples.py) | `<6,>=4.0` | 5.1.2 | BSD License | optional (dev/test) |
| ruff | Correctness lint in CI | `<1,>=0.6` | 0.17.6 | MIT | optional (dev/test) |

System programs (not Python packages, all optional): **Graphviz** `dot` (EPL-1.0; process-map images), **Tesseract
OCR** (Apache-2.0; scanned invoices). Build-environment-only tools used in Stages 9–10 and **not** project
dependencies: mypy, pip-audit, bandit, Playwright, `@mermaid-js/mermaid-cli`, pptxgenjs.

## 2. Transitive packages (runtime closure)

| Transitive package | Installed | Licence (package metadata) | Pulled in by |
|---|---|---|---|
| altair | 6.3.0 | BSD License | streamlit |
| annotated-types | 0.8.0 | MIT | pydantic |
| anyio | 4.16.0 | MIT | streamlit |
| attrs | 26.1.0 | MIT | referencing |
| certifi | 2026.11.20 | MPL-2.0 | requests |
| cffi | 2.1.1 | MIT-0 | cryptography |
| charset-normalizer | 3.5.3 | MIT | requests |
| click | 8.5.1 | BSD-3-Clause | uvicorn |
| contourpy | 1.3.3 | BSD License | matplotlib |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | pdfminer-six |
| cvxopt | 1.3.3 | GPL-3.0-or-later (from licence text) | pm4py |
| cycler | 0.12.1 | BSD License | matplotlib |
| distro | 1.9.0 | Apache License, Version 2.0 | groq |
| fonttools | 4.69.1 | MIT | matplotlib |
| graphviz | 0.21 | MIT | pm4py |
| h11 | 0.16.0 | MIT | uvicorn |
| httpcore | 1.0.9 | BSD-3-Clause | httpx |
| httpx | 0.29.0 | BSD-3-Clause | groq |
| idna | 3.20 | BSD-3-Clause | requests |
| iso4217 | 1.16.20260101 | Public Domain | factur-x |
| itsdangerous | 2.2.0 | BSD License | streamlit |
| jinja2 | 3.1.6 | BSD License | pydeck |
| jsonschema | 4.26.0 | MIT | altair |
| jsonschema-specifications | 2025.9.1 | MIT | jsonschema |
| kiwisolver | 1.5.1 | BSD License | matplotlib |
| lxml | 6.2.1 | BSD-3-Clause | factur-x |
| markupsafe | 3.0.4 | BSD-3-Clause | jinja2 |
| narwhals | 2.30.0 | MIT | plotly |
| networkx | 3.6.1 | BSD-3-Clause | pm4py |
| numpy | 2.4.6 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | matplotlib |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | matplotlib |
| pandas | 3.1.2 | BSD-3-Clause | pm4py |
| pdfminer-six | 20260107 | MIT | pdfplumber |
| protobuf | 7.36.2 | 3-Clause BSD License | streamlit |
| pycparser | 3.12 | BSD-3-Clause | cffi |
| pydantic | 2.14.4 | MIT | pydantic-settings |
| pydantic-core | 2.50.5 | MIT | pydantic |
| pydeck | 0.9.3 | Apache License 2.0 | streamlit |
| pyparsing | 3.3.3 | MIT | matplotlib |
| pypdf | 7.2.0 | BSD-3-Clause | factur-x |
| python-dateutil | 4.0.0 | BSD-3-Clause | matplotlib |
| python-multipart | 0.0.34 | Apache-2.0 | streamlit |
| python-stdnum | 2.2 | LGPL | factur-x |
| pytz | 2026.6 | MIT | pm4py |
| referencing | 0.37.0 | MIT | jsonschema |
| requests | 2.34.2 | Apache-2.0 | factur-x |
| rpds-py | 2026.9.1 | MIT | jsonschema |
| scipy | 1.17.1 | GPL-3.0-or-later (from licence text) | pm4py |
| sniffio | 1.3.1 | MIT OR Apache-2.0 | groq |
| starlette | 1.10.0 | BSD-3-Clause | streamlit |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | pm4py |
| typing-extensions | 4.16.0 | PSF-2.0 | anyio |
| typing-inspection | 0.4.5 | MIT | pydantic-settings |
| tzdata | 2026.6 | Apache-2.0 | python-dateutil |
| urllib3 | 2.8.0 | MIT | requests |
| uvicorn | 0.55.0 | BSD-3-Clause | streamlit |
| watchdog | 7.1.1 | Apache-2.0 | streamlit |
| websockets | 17.4 | BSD-3-Clause | streamlit |

## 3. Dev-only transitive packages

| Dev-only transitive package | Installed | Licence | Pulled in by |
|---|---|---|---|
| coverage | 7.18.0 | Apache-2.0 | pytest-cov |
| iniconfig | 2.3.1 | MIT | pytest |
| pluggy | 1.7.0 | MIT | pytest |
| pygments | 2.21.0 | BSD-2-Clause | pytest |
| pytest | 9.2.0 | MIT | pytest-cov |


## 4. Findings

| Check | Result |
|---|---|
| Known vulnerabilities | `pip-audit -r requirements.txt` and `-r requirements-dev.txt`: **no known vulnerabilities** (2026-12-01); the CI `security` workflow passes |
| Unused dependencies | None found: every declared runtime package is imported in `src/` or `scripts/`, except `python-dotenv`, which pydantic-settings uses for `.env` (kept explicitly, because removing it would change nothing at install time). `reportlab` is dev-only (sample generation) |
| Duplicate dependencies | None. `requirements.txt` / `requirements-dev.txt` mirror `pyproject.toml` (enforced by a test) |
| Future-stage dependencies | None. scikit-learn and pytesseract are not declared (ADR-055; Tesseract is called as a program) |
| Unpinned / incompatible | Every declared dependency has a lower and an upper bound; `pip check` reports no conflicts on 3.11 and 3.13. Exact tested versions are available as optional constraints files |
| Python versions | Declared `>=3.11`; tested 3.11 and 3.13. The 3.12 classifier was removed because 3.12 is untested |

## 5. Licence findings

**Project licence.** TransmutIQ's own source code is published under **MIT** (ADR-071). The repository contains no
third-party source code; dependencies are installed separately by pip.

**Copyleft and weak-copyleft components in the dependency tree.**

| Package | Licence | How it enters | Practical implication (engineering reading, not legal advice) |
|---|---|---|---|
| pm4py | **AGPL-3.0-or-later** | Direct runtime dependency (process mining) | Distributing TransmutIQ **together with** pm4py, or letting others use a modified, network-accessible deployment, triggers AGPL obligations for the combined work (offering source code of the whole, under AGPL-compatible terms). MIT is compatible with being combined into an AGPL work, but it does **not** override pm4py's licence. Running it privately on your own machine for a portfolio does not distribute it |
| cvxopt | **GPL-3.0-or-later** (from its licence text) | Transitive, via pm4py | Same direction as above: a distributed combined work must respect the GPL; it is subsumed by the AGPL obligations that already apply through pm4py |
| python-stdnum | LGPL-2.1-or-later | Transitive, via factur-x | Normally fine for use as an unmodified, separately installed library; modifications to it must be shared under the LGPL |
| certifi, tqdm (part) | MPL-2.0 | Transitive | File-level copyleft: only modified MPL files must be shared |
| matplotlib | PSF-based (matplotlib licence) | Direct | Permissive |
| All others | MIT, BSD, Apache-2.0, ISC-style, PSF, public domain | — | Permissive (attribution and notice requirements apply on redistribution) |

**What this means for TransmutIQ.**
1. Publishing this repository (source only) under MIT is consistent with the dependency licences.
2. Distributing a **bundle** (an installer, a Docker image, a frozen executable) that includes pm4py/cvxopt, or
   operating TransmutIQ as a hosted service for third parties, would have to satisfy AGPL-3.0/GPL-3.0 terms for
   that combined work, in practice by offering the complete corresponding source under AGPL-compatible terms.
3. A commercial, closed-source use would need pm4py's commercial licence (offered by its maintainers) or a
   replacement for the process-mining component. The other modules do not depend on pm4py.
4. Notices: a redistribution should include the licence texts of all bundled packages (pip keeps them in each
   package's `*.dist-info` folder).

## 6. How to regenerate

```bash
python scripts/generate_dependency_inventory.py     # Markdown tables for sections 1-3
pip-audit -r requirements.txt -r requirements-dev.txt
pip check
```
