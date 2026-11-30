# Stage 2 data platform (Bronze, Silver, Gold on DuckDB)

> All data describes the fictional company NordWerk GmbH and is synthetic (Stage 1, seed 42).

Stage 2 turns the Stage 1 operational files in `data/raw/` into a tested analytical warehouse in one
DuckDB file. Later stages read Gold: process discovery (Stage 3) uses the event and processing-time
datasets, ROI scoring (Stage 4) uses the automation inputs, and the dashboard (Stage 8) uses the KPIs.

## Run it

```bash
python scripts/run_data_pipeline.py --full-refresh        # rebuild everything (about 4 s)
python scripts/run_data_pipeline.py                       # incremental: reload only changed sources
python scripts/run_data_pipeline.py --validate-only       # re-run all checks on the existing database
python scripts/run_data_pipeline.py --skip-exports        # build the warehouse, no export files
python scripts/run_data_pipeline.py --output-dir out/     # exports and reports elsewhere
python scripts/run_data_pipeline.py --source-format parquet   # land the Parquet copies instead of CSV
python scripts/generate_data_dictionary.py                # refresh docs/methodology/DATA_DICTIONARY.md
```

Also available as `python -m transmutiq.data_platform.cli` and the `transmutiq-pipeline` console script.
Other options: `--db-path`, `--raw-dir`, `--approval-sla-days` (default 5), `--price-tolerance`
(default 0.02), `--log-level`. Exit codes: 0 success, 1 blocking data-quality failure, 2 invalid
arguments, 3 any other error. The database path can also be set with `DUCKDB_PATH` in `.env`.

## Flow

```
data/raw/<table>/<table>.csv|parquet  +  data/raw/manifest.json          (data/ground_truth is never read)
        │  discover_sources: manifest contract, SHA-256, protected-path guard
        ▼
bronze.<table>        16 tables  as delivered (CSV: all VARCHAR) + 6 lineage columns, one snapshot each
        │  reconcile_bronze: independent record count, manifest count, single snapshot, checksum
        ▼
silver.<table>        17 tables  typed, trimmed, standardised; dq_* flags; nothing corrected or dropped
silver.invoice_validation        one row per invoice, ~33 cross-table flag_* columns
        │  technical checks (blocking) and business-anomaly checks (reported)
        ▼
gold.<dataset>        22 tables  built only by sql/gold/*.sql
        │  grain, reconciliation and portability checks
        ▼
exports/csv, exports/parquet, exports/powerbi (+ powerbi_model.json), exports/export_manifest.json
exports/reports/data_quality_report.{json,md}, exports/reports/pipeline_run_latest.json
```

Reference build (committed data, CSV source): Bronze 16 tables / 13,968 rows, Silver 17 / 14,688,
Gold 22 / 4,648. 243 checks: 0 technical failures; 42 of 69 business-anomaly checks flag 1,439
records. Quality status PASS.

## Code layout

| Path | Responsibility |
|---|---|
| `src/transmutiq/data_platform/database.py` | `Database` wrapper, schemas, SQL file execution, `PlatformPaths` |
| `src/transmutiq/data_platform/ingestion.py` | Source discovery from the manifest, checksums, schema contract, protected-path guard |
| `src/transmutiq/data_platform/bronze.py` | Bronze landing, `metadata.ingestion_log`, reconciliation |
| `src/transmutiq/data_platform/silver.py` | Runs `sql/silver/`, primary keys, technical and business checks |
| `src/transmutiq/data_platform/gold.py` | Runs `sql/gold/`, parses dataset metadata headers, Gold checks |
| `src/transmutiq/data_platform/quality.py` | Check model, severity, blocking rule, result table, reports |
| `src/transmutiq/data_platform/exports.py` | CSV, Parquet and Power BI exports with read-back verification and manifest |
| `src/transmutiq/data_platform/pipeline.py` | Orchestration, incremental logic, run and step logging |
| `src/transmutiq/data_platform/cli.py` | Command line |
| `src/transmutiq/data_platform/dictionary.py` | Data dictionary generator |
| `src/transmutiq/config/data_access.py` | The single place that names evaluation-only label locations (ADR-024) |
| `sql/silver/00_macros.sql` … `08_invoice_validation.sql` | Silver standardisation and validation |
| `sql/gold/01_dimensions.sql` … `10_ap_kpis.sql` | Gold datasets |
| `sql/databricks/` | Untested migration preparation |

## Layers

### Bronze

* One table per source dataset, `bronze.<dataset>`, holding exactly one snapshot of the source file.
  Stage 1 files are full extracts, so a changed file **replaces** its table inside a transaction.
  Re-running can never append duplicates (`single_snapshot` check).
* CSV is read with explicit columns from the manifest, every column `VARCHAR`, no auto-detection,
  so values arrive exactly as delivered (whitespace, case and malformed values included). Parquet
  keeps its stored types.
* Lineage columns: `_source_row_number`, `_source_file` (path relative to the project root),
  `_source_format`, `_source_checksum` (SHA-256), `_ingestion_id`, `_ingested_at`.
* The column list must equal the manifest schema in name and order, otherwise ingestion fails with
  `SchemaMismatchError`. The landed row count must equal the manifest count.
* `metadata.ingestion_log` records every attempt (`loaded`, `skipped_unchanged`, `failed`);
  `metadata.bronze_reconciliation` records source, Bronze and manifest counts per run.
* A checksum mismatch with the manifest (typically a CRLF checkout on Windows, ADR-019) is reported
  as a medium, non-blocking finding; Silver normalises line endings.

### Silver

* One Silver table per Bronze table (same grain, same row count), plus `silver.invoice_validation`.
* Standardisation through reusable macros (`00_macros.sql`): trim and empty→NULL, lower-case codes,
  upper-case identifiers without whitespace, IBAN electronic format, VAT ID comparison keys,
  invoice-number keys for duplicate detection, CRLF→LF in long text, `TRY_CAST` to typed columns,
  money as `DECIMAL(18,2)`.
* Two source columns named `timestamp` are renamed (`emails.sent_at`, `process_events.event_timestamp`).
* Validation logic: IBAN ISO 13616 mod-97 and national length; VAT ID format by the ID's own country
  prefix, plus the German MOD 11,10 check digit; expected VAT rate (simplified rule, ADR-028).
* Business anomalies become `dq_*` (entity tables) and `flag_*` (`invoice_validation`) boolean columns.
  **No record is corrected, dropped or deduplicated.** See `DATA_QUALITY_METHODOLOGY.md`.
* `silver.process_events` adds case sequence, activity occurrence, previous event, hours since the
  previous event and manual/system/repeat markers for Stage 3.

### Gold

* Built only by the SQL files in `sql/gold/`. Each dataset starts with a header the pipeline parses:

  ```sql
  -- dataset: gold.fact_invoice
  -- description: Invoice-level fact with ...
  -- grain: one row per invoice (invoice_id)
  CREATE OR REPLACE TABLE gold.fact_invoice AS ...
  ```

  The pipeline refuses a file that creates an undeclared table or declares a table it does not create.
  Source tables are read from the SQL and written to the export manifest.
* Every monetary grain includes `currency` (EUR and GBP occur); amounts are never summed across
  currencies.
* One-to-many sources are aggregated before joining, so joins never multiply rows (`grain` checks).

| Dataset | Grain | Rows (reference build) |
|---|---|---|
| `dim_date` | one row per calendar day | 589 |
| `dim_supplier` | one row per supplier | 120 |
| `dim_employee` | one row per employee | 30 |
| `fact_invoice` | one row per invoice | 720 |
| `invoice_processing_times` | one row per invoice | 720 |
| `processing_time_summary` | lifecycle stage | 8 |
| `supplier_performance` | supplier and invoice currency | 98 |
| `supplier_monthly_activity` | supplier, invoice month and currency | 454 |
| `approval_performance` | approval step | 567 |
| `approval_summary` | approver department, role and level | 7 |
| `invoice_exceptions` | invoice, exception source and type (long format) | 384 |
| `exception_summary` | exception source, type and currency | 42 |
| `exception_monthly` | invoice month, exception source and type | 262 |
| `activity_statistics` | activity | 20 |
| `activity_monthly` | activity and event month | 303 |
| `activity_department` | activity, department and role | 34 |
| `automation_activity_inputs` | activity | 20 |
| `automation_process_inputs` | metric | 18 |
| `supplier_workload` | supplier | 120 |
| `monthly_finance` | invoice month and currency | 27 |
| `monthly_payments` | payment month and currency | 26 |
| `ap_kpis` | KPI, dimension value and currency | 79 |

Exact grains, sources and column definitions are in `docs/methodology/DATA_DICTIONARY.md`.

## Metadata schema

| Table | Content |
|---|---|
| `metadata.ingestion_log` | One row per ingestion attempt: dataset, path, format, checksum, manifest checksum, counts, duration, status |
| `metadata.bronze_reconciliation` | Per run and dataset: source, Bronze and manifest counts, checksums, distinct ingestions |
| `metadata.data_quality_results` | Every check of every run: layer, dataset, category, severity, affected count and IDs, status, blocking |
| `metadata.pipeline_runs` | One row per run: execution ID, mode, options, transform fingerprint, status, error, duration |
| `metadata.pipeline_steps` | One row per step and run: step number, status, duration, message |

Every run has a UUID `execution_id` that appears in all log lines, metadata rows, reports and the
export manifest.

## Incremental behaviour

Without `--full-refresh`:

1. Each source whose SHA-256 and format equal the last successful load, and whose Bronze table still
   has that row count, is skipped (`skipped_unchanged`). Others are reloaded.
2. Silver and Gold are rebuilt when any source was reloaded, when the **transform fingerprint**
   changed (SHA-256 over every Silver and Gold SQL file and the parameters), or when a table is
   missing. Otherwise they are kept, and only the checks run.
3. Checks and exports always run, so reports always describe the current database.

`--full-refresh` deletes the database file and rebuilds it. `--validate-only` opens the existing
database, runs every check and writes the quality and run reports without changing any Bronze, Silver
or Gold table (it only appends its own run and check rows to `metadata`) and writes no exports;
without a database it fails cleanly.

## Exports

* `exports/csv/<dataset>.csv`: UTF-8, LF line endings, header row, `ORDER BY ALL` for stable diffs.
* `exports/parquet/<dataset>.parquet`: typed (DECIMAL money, DATE, TIMESTAMP).
* `exports/powerbi/<dataset>.csv` with friendly column names (`vat_amount` → `VAT Amount`) and
  `powerbi_model.json` (tables, columns, types and relationships to the dimensions).
* `exports/export_manifest.json`: per dataset description, grain, SQL file, source tables, record
  count, column names and types, output paths, and `read_back_verified` (each file is read back and
  compared with the Gold table using `EXCEPT ALL`).
* Generated exports, reports and the database are not committed (ADR-025). Stale export files from
  earlier runs are removed.

## Ground-truth protection

The evaluation-only labels in `data/ground_truth/` are never a source (ADR-014, ADR-024):

* `config/data_access.py` names the protected location; `discover_sources` and `ingest_source`
  refuse any path inside it or containing its folder name, even if a manifest lists it.
* The Gold check `no_label_columns` fails if any Gold column looks like a label column.
* Tests prove that discovery skips it, that no table, column or value in DuckDB, no report and no
  export contains label tables, label columns or `GT-` identifiers, that a project without the folder
  builds the same warehouse, and (with an `open()` spy) that a full run never opens a file in it.

## Platform notes

* Python 3.11 and 3.13 are tested; DuckDB `>=1.3,<3` (tested with 1.3.2 and 2.0.1).
* Windows: the database is always closed in `finally` blocks (DuckDB holds a file lock); paths in
  metadata use forward slashes; CSV exports are written with LF; a database file named after a schema
  (for example `bronze.duckdb`) is rejected because it makes the catalog name ambiguous.
* Databricks: see `sql/databricks/README.md` (prepared, not tested).

## Known limitations

* Bronze holds only the latest snapshot per dataset; history lives in `metadata.ingestion_log`.
  Change data capture is not needed for full extracts and was not built.
* Rebuilds of Silver and Gold are full (seconds at this size); per-table incremental transforms
  would only pay off at much larger volumes.
* The expected VAT rate is a simplified rule (ADR-028); real VAT determination depends on the
  goods or service and place of supply.
* Business-anomaly checks find candidates. Their precision against the planted errors is evaluated
  in a later, controlled stage, not here.
