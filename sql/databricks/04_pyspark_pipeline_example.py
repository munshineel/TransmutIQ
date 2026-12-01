# Databricks notebook source
# =============================================================================
# TransmutIQ - PySpark orchestration example for Databricks (Stage 9).
# STATUS: prepared example. NOT executed on Databricks; PySpark is not a project dependency.
# The tested implementation is the local DuckDB pipeline (src/transmutiq/data_platform/).
#
# What it shows: the orchestration pattern from sql/databricks/README.md ("PySpark approach"):
#   1. discover the operational sources on a Unity Catalog volume (never data/ground_truth);
#   2. land Bronze as all-STRING Delta tables with lineage columns and a SHA-256 change marker;
#   3. reconcile row counts against manifest.json;
#   4. run Silver/Gold SQL files statement by statement (Gold logic stays in SQL, ADR in DECISIONS.md);
#   5. write data-quality results to transmutiq.metadata.
# Secrets: none are needed inside the workspace. Personal access tokens for external clients belong in
# Databricks secret scopes (dbutils.secrets.get), never in this file or in Git.
# =============================================================================

# COMMAND ----------

import hashlib
import json
import uuid
from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

spark = SparkSession.builder.getOrCreate()  # provided by Databricks; kept for local linting

CATALOG = "transmutiq"
LANDING = "/Volumes/transmutiq/bronze/landing"  # contents of data/raw incl. manifest.json - NEVER data/ground_truth
SKIP_DIRS = {"stage0"}
RUN_ID = f"DBX-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6].upper()}"

spark.sql(f"USE CATALOG {CATALOG}")

# COMMAND ----------
# 1. Discover sources from the manifest written by the Stage 1 generator.


def read_manifest() -> dict:
    text = "\n".join(r.value for r in spark.read.text(f"{LANDING}/manifest.json").collect())
    return json.loads(text)


def source_tables(manifest: dict) -> dict[str, dict]:
    tables = {}
    for name, entry in manifest["tables"].items():
        path = entry["files"]["csv"]["path"].removeprefix("raw/")  # manifest paths are relative to data/
        if "ground_truth" in path or name in SKIP_DIRS:
            raise ValueError(f"refusing to ingest evaluation or legacy data: {path}")
        tables[name] = {"path": f"{LANDING}/{path}", "rows": entry.get("records")}
    return tables


# COMMAND ----------
# 2. Bronze: all-STRING landing, lineage columns, replace semantics (one snapshot per table).


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path.replace("dbfs:", ""), "rb") as handle:  # volumes are mounted as local paths on DBR
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def land_bronze(name: str, path: str) -> int:
    df = (spark.read.option("header", True).option("inferSchema", False).option("multiLine", True)
          .option("escape", '"').csv(path))
    df = (df.withColumn("_source_row_number", F.monotonically_increasing_id() + 1)
            .withColumn("_source_file", F.lit(path))
            .withColumn("_source_format", F.lit("csv"))
            .withColumn("_source_checksum", F.lit(file_sha256(path)))
            .withColumn("_ingestion_id", F.lit(RUN_ID))
            .withColumn("_ingested_at", F.current_timestamp()))
    df.write.mode("overwrite").option("overwriteSchema", True).saveAsTable(f"{CATALOG}.bronze.{name}")
    return spark.table(f"{CATALOG}.bronze.{name}").count()


# COMMAND ----------
# 3. Reconcile Bronze counts with the manifest (same rule as reconcile_bronze in DuckDB).


def reconcile(tables: dict[str, dict], loaded: dict[str, int]) -> list[dict]:
    rows = []
    for name, meta in tables.items():
        expected, actual = meta["rows"], loaded[name]
        rows.append({"run_id": RUN_ID, "table_name": name, "expected_rows": expected, "actual_rows": actual,
                     "status": "PASS" if expected in (None, actual) else "FAIL"})
    spark.createDataFrame(rows).write.mode("append").saveAsTable(f"{CATALOG}.metadata.bronze_reconciliation")
    return rows


# COMMAND ----------
# 4. Silver and Gold: run the translated SQL files one statement at a time.


def run_sql_file(path: str) -> None:
    text = "\n".join(r.value for r in spark.read.text(path).collect())
    statements = [s.strip() for s in text.split(";") if s.strip() and not s.strip().startswith("--")]
    for statement in statements:
        spark.sql(statement)


# COMMAND ----------
# 5. Orchestrate. Silver/Gold files must first be translated as described in sql/databricks/README.md;
#    only 02_silver_functions.sql and 03_gold_fact_invoice.sql exist today.

if __name__ == "__main__":
    manifest = read_manifest()
    tables = source_tables(manifest)
    loaded = {name: land_bronze(name, meta["path"]) for name, meta in tables.items()}
    results = reconcile(tables, loaded)
    failed = [r for r in results if r["status"] != "PASS"]
    if failed:
        raise RuntimeError(f"Bronze reconciliation failed for {[r['table_name'] for r in failed]}")
    run_sql_file("/Workspace/Repos/TransmutIQ/sql/databricks/02_silver_functions.sql")
    run_sql_file("/Workspace/Repos/TransmutIQ/sql/databricks/03_gold_fact_invoice.sql")
    print(f"{RUN_ID}: {len(loaded)} Bronze tables landed and reconciled; fact_invoice built.")
