-- =============================================================================
-- Databricks Bronze landing for one table (invoices), as a template for all 16.
-- STATUS: migration-ready draft. NOT executed or tested on Databricks.
--
-- Mirrors transmutiq.data_platform.bronze:
--   * CSV columns are landed as STRING (no inference, no trimming, no casting);
--   * lineage columns record file, format, checksum, ingestion id and time;
--   * one snapshot per table (CREATE OR REPLACE), never appended -> no duplicates.
-- Differences to note:
--   * Databricks does not compute a file SHA-256 in SQL. _metadata.file_modification_time
--     and file_size are used as the change marker; compute SHA-256 in a notebook
--     (hashlib) if exact checksum parity with metadata.ingestion_log is required.
--   * row_number() OVER () has no guaranteed file order on a distributed engine;
--     _metadata.file_block_start / row index can be used where exact positions matter.
-- =============================================================================

USE CATALOG transmutiq;

CREATE OR REPLACE TABLE bronze.invoices AS
SELECT
    src.* EXCEPT (_metadata),
    row_number() OVER (ORDER BY src._metadata.file_block_start)   AS _source_row_number,
    src._metadata.file_path                                        AS _source_file,
    'csv'                                                          AS _source_format,
    concat_ws(':', CAST(src._metadata.file_size AS STRING),
              CAST(src._metadata.file_modification_time AS STRING)) AS _source_checksum,
    uuid()                                                         AS _ingestion_id,
    current_timestamp()                                            AS _ingested_at
FROM read_files(
    '/Volumes/transmutiq/bronze/landing/invoices/invoices.csv',
    format => 'csv',
    header => true,
    inferSchema => false,        -- every column STRING, as in DuckDB Bronze
    multiLine => true,           -- free-text fields can contain line breaks
    escape => '"'
) AS src;
-- Note: _ingestion_id must be one value per load. In a job, pass it as a parameter
-- (e.g. :ingestion_id) instead of uuid(), which is evaluated per row.

-- Parquet variant (stored types kept):
-- CREATE OR REPLACE TABLE bronze.invoices AS
-- SELECT *, ... lineage ... FROM read_files('/Volumes/.../invoices/invoices.parquet', format => 'parquet');

-- Incremental alternative: COPY INTO is idempotent per file (already-loaded files are skipped),
-- which matches the "skip unchanged source" rule. Because Stage 1 files are full extracts,
-- replace semantics (above) remain the default.
-- COPY INTO bronze.invoices
-- FROM '/Volumes/transmutiq/bronze/landing/invoices/'
-- FILEFORMAT = CSV
-- FORMAT_OPTIONS ('header' = 'true', 'inferSchema' = 'false', 'multiLine' = 'true');

-- Reconciliation (metadata.bronze_reconciliation in DuckDB): compare with the manifest count.
-- SELECT count(*) = 720 AS record_count_matches_manifest FROM bronze.invoices;
