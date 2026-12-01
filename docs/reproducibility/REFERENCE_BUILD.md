# Reference Build (Stage 10)

The build below was produced on a **fresh clone** with **no previous database**, using the documented
procedure. Anyone can repeat it and compare. Machine-readable: [reference_manifest_py311.json](reference_manifest_py311.json),
written by `scripts/build_reproducibility_manifest.py` (it now runs as the last step of every `run_demo.py`). All data
is synthetic (fictional NordWerk GmbH).

## Procedure

```bash
git clone https://github.com/munshineel/TransmutIQ.git && cd TransmutIQ
python3.11 -m venv .venv && . .venv/bin/activate          # Windows: py -3.11 -m venv .venv; .venv\Scripts\activate
pip install -e ".[dev]"                                     # optional exact versions: -c constraints/py311-tested.txt
python scripts/run_demo.py --regenerate-data
```

## Recorded values

| Field | Value |
|---|---|
| Git commit | `8348105a626f1d651e06d9b941e41b06d5dc2f92` (`v1.0.0-7-g8348105`) |
| Built at (UTC) | 2026-12-01T07:10:25+00:00 |
| Python | 3.11.18 (CPython, virtual environment) on Linux |
| Key packages | duckdb 2.0.1, pandas 3.1.2, pm4py 2.7.23.15, streamlit 1.67.0, pydantic 2.14.4, pyarrow 23.0.1 |
| Synthetic data seed | 42 |
| Configured / effective LLM mode | mock / mock (demo forces mock; Groq key present: False) |
| `data/raw/manifest.json` SHA-256 | `dbe2872db414e92a49323422944d3445ab696a97830477e3aad49be2cab5dbe9`. Identical to the committed file, so the regenerated data is byte-identical |
| Latest simulation | SIM-20261201T071023-952911 · config hash `412c4bdf9fc24b0d` · **metrics signature `09cad5ac50dfd810`** · 720 invoices |
| Demo duration | 60 s (Linux container) |
| Tracked files changed by the build | only `data/ground_truth/generation_metadata/run_metadata.json` (timestamp and package versions of the generator run), because `--regenerate-data` was used |

### Warehouse

| Schema | Tables | Rows |
|---|---|---|
| bronze | 16 | 13,968 |
| discovery | 11 | 9,696 |
| document_intelligence | 8 | 579 |
| exception_agent | 11 | 13,809 |
| gold | 60 | 28,367 |
| metadata | 5 | 353 |
| prioritization | 9 | 499 |
| silver | 17 | 14,688 |
| simulation | 5 | 785 |

### Generated outputs

| Folder | Files | Bytes |
|---|---|---|
| exports/csv | 46 | 1,369,327 |
| exports/document_intelligence | 34 | 835,358 |
| exports/exception_agent | 8 | 12,339,835 |
| exports/ | 2 | 107,751 |
| exports/parquet | 46 | 511,191 |
| exports/powerbi | 54 | 1,497,149 |
| exports/process_discovery | 81 | 13,529,522 |
| exports/reports | 5 | 273,769 |
| exports/simulation | 1 | 16,626 |

## How to compare your build

1. Run the procedure, then open `exports/reproducibility_manifest.json`.
2. `warehouse.latest_simulation.metrics_signature` must be `09cad5ac50dfd810`, and
   `synthetic_data.manifest_sha256` must be `dbe2872db414e92a…`.
3. Per-schema row counts should match the table above. Files whose content includes a timestamp (manifests, logs,
   reports) will have different hashes; data files (`exports/csv`, `exports/parquet`) should not.

The same signature was obtained on Python 3.13.18 (main workspace), on Python 3.11.18 (fresh clones in Stages 9 and 10),
and inside a network-isolated namespace (Stage 10 offline run).
