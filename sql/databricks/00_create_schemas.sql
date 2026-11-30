-- =============================================================================
-- Databricks (Unity Catalog) schemas for the TransmutIQ Medallion warehouse.
-- STATUS: migration-ready draft. NOT executed or tested on Databricks.
-- The DuckDB schemas bronze / silver / gold / metadata map 1:1 to Unity Catalog
-- schemas inside one catalog. Change the catalog name to your workspace's.
-- =============================================================================

CREATE CATALOG IF NOT EXISTS transmutiq;
USE CATALOG transmutiq;

CREATE SCHEMA IF NOT EXISTS bronze   COMMENT 'Stage 1 operational source files as delivered, plus lineage columns';
CREATE SCHEMA IF NOT EXISTS silver   COMMENT 'Standardised, typed and validated records with data-quality flags';
CREATE SCHEMA IF NOT EXISTS gold     COMMENT 'Business-ready analytical datasets (fact, dimensions, KPIs)';
CREATE SCHEMA IF NOT EXISTS metadata COMMENT 'Ingestion log, reconciliation, quality results, pipeline runs';

-- Raw files are expected in a Unity Catalog volume with the same layout as the repo:
--   /Volumes/transmutiq/bronze/landing/<table>/<table>.csv   (or .parquet)
-- The evaluation-only label folder (data/ground_truth) must NEVER be uploaded to this volume.
CREATE VOLUME IF NOT EXISTS bronze.landing COMMENT 'Stage 1 operational source files (data/raw only)';

-- Parameters used by Silver and Gold (DuckDB: SET VARIABLE / getvariable()).
-- Databricks SQL session variables (DBR 14.1+):
DECLARE OR REPLACE VARIABLE approval_sla_days INT DEFAULT 5;
DECLARE OR REPLACE VARIABLE price_tolerance DECIMAL(18, 4) DEFAULT 0.02;
