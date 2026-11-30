# Bronze layer

Bronze has no SQL files. Landing is done in Python by `src/transmutiq/data_platform/bronze.py`,
because it needs file-level work that SQL cannot do on its own: manifest-driven discovery, SHA-256
checksums, refusal of protected label folders, an independent record count and the ingestion log.

Each source file is landed with one DuckDB statement of this shape (CSV example):

```sql
CREATE OR REPLACE TABLE bronze.invoices AS
SELECT "invoice_id", ..., row_number() OVER () AS _source_row_number,
       'data/raw/invoices/invoices.csv' AS _source_file, 'csv' AS _source_format,
       '<sha256>' AS _source_checksum, '<ingestion id>' AS _ingestion_id, ? AS _ingested_at
FROM read_csv('<path>', header = true, auto_detect = false, columns = {'invoice_id': 'VARCHAR', ...});
```

See `docs/architecture/STAGE_2_DATA_PLATFORM.md` and, for Databricks, `sql/databricks/01_bronze_ingest.sql`.
