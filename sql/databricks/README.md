# Databricks migration preparation (Stage 2)

> **Status: prepared, not tested.** Nothing in this folder has been executed on Databricks,
> and PySpark is not a project dependency. The local, tested implementation is DuckDB
> (`src/transmutiq/data_platform/`, `sql/silver/`, `sql/gold/`). Databricks is optional for
> TransmutIQ. This folder shows how the same warehouse would move to Databricks with as few
> changes as possible.

## Files

| File | Purpose |
|---|---|
| `00_create_schemas.sql` | Unity Catalog catalog, the four schemas, a landing volume, and the pipeline parameters as session variables |
| `01_bronze_ingest.sql` | Bronze landing template for one table (`read_files`, all-STRING CSV, lineage columns, replace semantics), plus a `COPY INTO` alternative |
| `02_silver_functions.sql` | SQL UDF equivalents of every DuckDB macro in `sql/silver/00_macros.sql` (IBAN mod-97, VAT ID checks, standardisation) |
| `03_gold_fact_invoice.sql` | `sql/gold/02_fact_invoice.sql` translated to Databricks SQL, as the pattern for the other Gold files |

## Schema mapping

| DuckDB (`data/transmutiq.duckdb`) | Databricks Unity Catalog | Notes |
|---|---|---|
| `bronze.<table>` | `transmutiq.bronze.<table>` | Delta table, one snapshot per source file |
| `silver.<table>` | `transmutiq.silver.<table>` | Delta table; macros become SQL UDFs in the same schema |
| `gold.<dataset>` | `transmutiq.gold.<dataset>` | Delta table; same names and grains |
| `metadata.*` | `transmutiq.metadata.*` | Same DDL as `bronze.py` / `quality.py` / `pipeline.py` (types: VARCHAR→STRING, DOUBLE→DOUBLE) |
| `data/raw/<table>/<table>.csv` | `/Volumes/transmutiq/bronze/landing/<table>/<table>.csv` | Upload `data/raw` only, never `data/ground_truth` |
| `exports/parquet/*.parquet` | not needed | Power BI connects to the Gold Delta tables (Databricks SQL warehouse connector) |

## DuckDB-specific SQL and its Databricks equivalent

The Silver and Gold SQL is mostly ANSI SQL. These are the DuckDB constructs it uses:

| DuckDB construct (where used) | Databricks SQL equivalent |
|---|---|
| `CREATE MACRO` (Silver helpers) | `CREATE FUNCTION ... RETURN ...` (SQL UDF), see `02_silver_functions.sql` |
| `list_reduce` / `list_transform` with `lambda x: ...` (IBAN, VAT ID check digits) | `aggregate(array, start, (acc, x) -> ...)` / `transform(array, x -> ...)` |
| `string_split(x, '')`, `array_to_string` | `split(x, '')` (filter the empty trailing element), `array_join` |
| `regexp_full_match(x, p)` | `x RLIKE '^p$'` |
| `regexp_replace(x, p, r, 'g')` | `regexp_replace(x, p, r)` (always global); escape backslashes as `\\s` |
| `TRY_CAST(x AS T)` | `try_cast(x AS T)` |
| `SET VARIABLE n = v` / `getvariable('n')` (approval SLA, price tolerance) | `DECLARE VARIABLE n ...` / `n` (DBR 14.1+), or job parameters `:n` |
| `date_diff('day', a, b)` | `datediff(DAY, a, b)` |
| `date_diff('second', a, b)` | `timestampdiff(SECOND, a, b)` |
| `strftime(d, '%Y-%m')`, `strftime(d, '%B')` (`dim_date`) | `date_format(d, 'yyyy-MM')`, `date_format(d, 'MMMM')` |
| `isodow(d)` (`dim_date`) | `extract(DAYOFWEEK_ISO FROM d)` |
| `range(start, stop, INTERVAL 1 DAY)` (`dim_date`) | `explode(sequence(start, stop, INTERVAL 1 DAY))` (note: `sequence` includes `stop`) |
| `QUALIFY` (PO matching, duplicate rule) | `QUALIFY` is supported in Databricks SQL |
| `SELECT * EXCLUDE (a, b)` (`silver.payments`) | `SELECT * EXCEPT (a, b)` |
| `ORDER BY ALL` (exports) | `ORDER BY ALL` is supported (DBR 12.2+) |
| `any_value(x)` | `any_value(x)` |
| `bool_or(x)` | `bool_or(x)` |
| `percentile_cont(p) WITHIN GROUP (ORDER BY x)` | supported as written |
| `median(x)` | `median(x)` (DBR 11.3+) or `percentile_cont(0.5) WITHIN GROUP (ORDER BY x)` |
| `UNPIVOT` (`ap_kpis` sources) | supported as written (DBR 12.2+) |
| `CAST(... AS DECIMAL(18,2))`, `round` | same; Spark rounds DECIMAL `HALF_UP` like DuckDB |
| `count(CASE WHEN ... THEN 1 END)` | same (used instead of `sum(bool)` to keep BIGINT types) |

## Parquet and Delta considerations

* Gold tables become Delta tables. Delta keeps table history (`DESCRIBE HISTORY`), which replaces
  the local `metadata.pipeline_runs` audit only partly; keep the metadata tables for quality results.
* DECIMAL(18,2) money columns map 1:1. DuckDB `TIMESTAMP` (no zone) maps to `TIMESTAMP_NTZ`; using
  `TIMESTAMP` instead would apply the session time zone.
* Bronze CSV landing must keep `inferSchema => false`; otherwise Spark would cast values and hide
  the type defects that Silver is meant to flag.
* `multiLine => true` is needed because email bodies and comments contain line breaks. Silver
  normalises CRLF to LF exactly as in DuckDB (ADR-019).
* The local Parquet exports are not needed on Databricks. If they are, write them with
  `COPY`-style `INSERT OVERWRITE DIRECTORY ... USING PARQUET` or a notebook `df.write.parquet`.

## PySpark approach (alternative to SQL-only)

The project rule is that Gold logic lives in SQL. A PySpark job would therefore only orchestrate:

1. **Discover sources** from `manifest.json` on the volume (same rules as `ingestion.py`: never a
   path containing `ground_truth`, skip `stage0`).
2. **Bronze**: `spark.read.option("header", True).option("inferSchema", False).option("multiLine", True).csv(path)`,
   add lineage columns with `F.lit(...)` / `F.monotonically_increasing_id()`, compute the file SHA-256
   with `hashlib` on the driver, and `df.write.mode("overwrite").saveAsTable("transmutiq.bronze.<t>")`.
   Skip a table when its SHA-256 equals the last `loaded` row in `metadata.ingestion_log`.
3. **Reconcile** counts against the manifest (`df.count()`), as `reconcile_bronze` does.
4. **Silver and Gold**: run the SQL files in order with `spark.sql(...)`, one statement at a time,
   after creating the UDFs from `02_silver_functions.sql` and declaring the variables.
5. **Quality checks**: the check queries in `silver.py` / `gold.py` are plain SQL that returns the
   affected IDs; run them with `spark.sql` and write the results to `metadata.data_quality_results`.
6. **Schedule** as a Databricks Job (one task per layer) or Delta Live Tables, where the Silver
   `dq_` flags could also be expressed as DLT expectations in `warn` mode (never `drop`, because
   business anomalies must be kept).

## What has not been verified

* None of these statements has been run on Databricks; syntax follows Databricks SQL documentation
  for DBR 14.x.
* Only `fact_invoice` was translated. The other nine Gold files need the substitutions in the table
  above (mainly `date_diff('second', ...)`, `strftime`, `range`, `isodow`).
* Exact parity checks (row counts and amounts equal to the DuckDB build) would be the first task of
  any real migration.
