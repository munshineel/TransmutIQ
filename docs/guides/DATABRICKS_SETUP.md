# Databricks Setup Guide (prepared, untested)

**Status on 2026-12-01:** TransmutIQ runs entirely on **local DuckDB**. A Databricks migration is **prepared**
as SQL scripts and a PySpark example. **No Databricks workspace has been created, connected or deployed for
this project, and none of the Databricks files has been executed.** Treat everything below as a migration plan.

## 1. What is implemented, prepared, tested and assumed

| Category | Item | Evidence |
|---|---|---|
| **Implemented locally (tested)** | Bronze/Silver/Gold warehouse in DuckDB, reconciliation, data-quality checks, exports | `src/transmutiq/data_platform/`, `sql/silver/`, `sql/gold/`; Stage 2 tests; `python scripts/run_data_pipeline.py --full-refresh` |
| **Prepared for Databricks (not executed)** | Unity Catalog schemas and a landing volume | [`sql/databricks/00_create_schemas.sql`](../../sql/databricks/00_create_schemas.sql) |
| | Bronze landing template (`read_files`, all-STRING, lineage columns) | [`01_bronze_ingest.sql`](../../sql/databricks/01_bronze_ingest.sql) |
| | SQL UDF versions of all Silver DuckDB macros (IBAN mod-97, VAT ID checks, standardisation) | [`02_silver_functions.sql`](../../sql/databricks/02_silver_functions.sql) |
| | `fact_invoice` translated to Databricks SQL, as the pattern for the other Gold files | [`03_gold_fact_invoice.sql`](../../sql/databricks/03_gold_fact_invoice.sql) |
| | PySpark orchestration example (discover → Bronze → reconcile → SQL → DQ) | [`04_pyspark_pipeline_example.py`](../../sql/databricks/04_pyspark_pipeline_example.py), syntax-checked only |
| | Construct-by-construct DuckDB → Databricks SQL mapping | [`sql/databricks/README.md`](../../sql/databricks/README.md) |
| **Tested on Databricks** | Nothing | — |
| **Untested assumptions** | Databricks Runtime 14.x syntax (`DECLARE VARIABLE`, `read_files`, `QUALIFY`, `UNPIVOT`); Unity Catalog permission to create a catalog; volumes mounted as local paths on DBR for the SHA-256 helper; numeric parity between DuckDB and Spark rounding (`HALF_UP` for DECIMAL) | Must be verified in a workspace |
| **Not prepared** | Stage 3–8 schemas (discovery, prioritization, document intelligence, exception agent, simulation), the Streamlit app on Databricks Apps, and model serving | Out of scope |

## 2. Responsibilities: local DuckDB vs Databricks

| Concern | Local DuckDB (current) | Databricks (target, if migrated) |
|---|---|---|
| Storage | Single file `data/transmutiq.duckdb`, rebuilt by `scripts/run_demo.py` | Delta tables in Unity Catalog `transmutiq.{bronze,silver,gold,metadata}` |
| Source landing | `data/raw/*` read by `ingestion.py` with a SHA-256 manifest check | Upload `data/raw` to `/Volumes/transmutiq/bronze/landing/` (never `data/ground_truth`) |
| Transformations | `sql/silver/*.sql`, `sql/gold/*.sql` (DuckDB dialect) | Translated SQL files run by a Job or the PySpark example |
| Data quality | `metadata.data_quality_results` | Same table; optionally DLT expectations in `warn` mode (never `drop`, because anomalies are the point) |
| AI, process mining, agent, chatbot, simulation, app | Python package + Streamlit, local | Not migrated. They would read Gold through the Databricks SQL connector |
| BI | CSV/Parquet package in `exports/powerbi/` | Power BI's Databricks connector reads Gold Delta tables directly |

## 3. Step-by-step plan (to run in your own workspace)

1. **Workspace.** Use a Databricks workspace with Unity Catalog. The Free Edition may restrict catalog creation.
   If it does, replace `transmutiq` with an existing catalog in `00_create_schemas.sql`.
2. **Repo.** Link `https://github.com/munshineel/TransmutIQ` as a Git folder (Repos), or upload the `sql/databricks` folder.
3. **Schemas and volume.** Run `00_create_schemas.sql` in a SQL editor attached to a SQL warehouse.
4. **Upload the synthetic sources.** Copy the *contents* of `data/raw/` (including `manifest.json`) to
   `/Volumes/transmutiq/bronze/landing/`. Do **not** upload `data/ground_truth/`, because those are evaluation labels.
5. **Bronze.** Either run `01_bronze_ingest.sql` once per table (change the table name and path), or run the
   PySpark example as a notebook or job. The example lands all 16 tables and reconciles the counts.
6. **Silver UDFs.** Run `02_silver_functions.sql`. Then translate the remaining `sql/silver/*.sql` files using
   the mapping table in `sql/databricks/README.md`.
7. **Gold.** Run `03_gold_fact_invoice.sql`. Translate the other Gold files the same way.
8. **Parity check (first real task).** Compare row counts and money totals per Gold table with the local build:
   `python scripts/run_data_pipeline.py --full-refresh`, then query `gold.fact_invoice` locally. Record the
   result before claiming that the migration works.
9. **Power BI (optional).** Connect Power BI to the SQL warehouse instead of the CSV package
   (see [POWER_BI_GUIDE.md](POWER_BI_GUIDE.md)).

## 4. Connection and secrets

- Inside the workspace, notebooks and SQL need **no credentials** in code.
- External clients (Power BI, a local Python script with `databricks-sql-connector`) need the server hostname,
  the HTTP path of the SQL warehouse and a personal access token or OAuth. Store tokens in a **secret scope**
  (`dbutils.secrets.get(scope, key)`) or in your local `.env`, never in Git. `.gitignore` already excludes
  `.env`, `*.pem`, `*.key`, `credentials*.json` and `.streamlit/secrets.toml`.
- TransmutIQ has **no** Databricks client code. `databricks-sql-connector` is not a dependency, and
  `DATABRICKS_HOST` / `DATABRICKS_TOKEN` are not read anywhere. `scripts/run_demo.py` removes them from the
  environment of its child processes.

## 5. Bronze / Silver / Gold schema reference

The table lists and column dictionaries are generated from the real warehouse:

- [`docs/methodology/DATA_DICTIONARY.md`](../methodology/DATA_DICTIONARY.md): every column of Bronze, Silver and Gold;
- [`docs/architecture/STAGE_2_DATA_PLATFORM.md`](../architecture/STAGE_2_DATA_PLATFORM.md): layer design, keys and quality rules;
- [`docs/architecture/SYSTEM_ARCHITECTURE.md`](../architecture/SYSTEM_ARCHITECTURE.md): data architecture diagram.

Counts in the demo warehouse (2026-12-01): Bronze 16 tables, Silver 17, Gold 60, metadata 5.

## 6. Known gaps

- Only one Gold file (`fact_invoice`) is translated.
- The SHA-256 helper assumes volume paths are readable with `open()` on the driver (true for Unity Catalog
  volumes on recent runtimes; unverified here).
- `monotonically_increasing_id()` does not reproduce source row positions exactly. Use the file row index if
  exact positions matter.
- Nothing in this guide has been executed. The first person to run it should expect syntax fixes.
