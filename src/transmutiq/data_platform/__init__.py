"""Stage 2 - Bronze/Silver/Gold medallion data platform (DuckDB + SQL).

Modules: ``database`` (connections, schemas, SQL files), ``ingestion`` (source
discovery, ground-truth guard, checksums), ``bronze`` (landing + metadata),
``silver`` (SQL standardisation + quality-check catalogue), ``gold`` (SQL
warehouse + validation), ``quality`` (check framework and reports),
``exports`` (CSV/Parquet/Power BI), ``pipeline`` (orchestration), ``cli``.

Run:  python scripts/run_data_pipeline.py --help
"""
