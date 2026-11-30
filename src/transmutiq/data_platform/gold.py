"""Gold layer: execute the SQL warehouse files and validate their outputs.

All Gold business logic lives in ``sql/gold/*.sql`` and is executed by DuckDB.
This module only runs the files in order, reads the dataset metadata from their
header comments (``-- dataset:``, ``-- description:``, ``-- grain:``) and runs
technical validation queries (grain, financial reconciliation, currency
separation, ground-truth absence).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from transmutiq.config.logging_config import get_logger
from transmutiq.config.data_access import EVALUATION_ONLY_TABLES, LABEL_COLUMN_NAMES, LABEL_NAME_FRAGMENTS
from transmutiq.data_platform.database import Database, DataPlatformError, referenced_tables, sql_files
from transmutiq.data_platform.quality import CheckCategory, QualityCheck, Severity

logger = get_logger(__name__)

_HEADER_RE = re.compile(r"^--\s*(dataset|description|grain):\s*(.+?)\s*$", re.M)
_STATEMENT_SPLIT_RE = re.compile(r"(?=^--\s*dataset:)", re.M)

#: SQL folders (siblings of sql/gold) whose files declare Gold datasets owned by later stages.
LATER_STAGE_GOLD_DIRS: tuple[str, ...] = ("discovery", "prioritization")

# Column or table names that would indicate label leakage into analytical outputs.
LABEL_MARKERS: frozenset[str] = LABEL_COLUMN_NAMES | EVALUATION_ONLY_TABLES


@dataclass(frozen=True)
class GoldDataset:
    """Metadata of one Gold table, parsed from its SQL file header."""

    table: str            # gold.<name>
    description: str
    grain: str
    sql_file: Path
    source_tables: tuple[str, ...] = field(default_factory=tuple)

    @property
    def name(self) -> str:
        return self.table.split(".", 1)[1]


def parse_gold_datasets(sql_dir: Path) -> list[GoldDataset]:
    """Read ``-- dataset/description/grain`` headers; source tables come from each statement's FROM/JOINs."""
    datasets: list[GoldDataset] = []
    for path in sql_files(sql_dir):
        text = path.read_text(encoding="utf-8")
        for block in _STATEMENT_SPLIT_RE.split(text):
            meta = {k: v for k, v in _HEADER_RE.findall(block)}
            if "dataset" not in meta:
                continue
            table = meta["dataset"].lower()
            sources = tuple(t for t in referenced_tables(block) if t != table)
            datasets.append(GoldDataset(table=table, description=meta.get("description", ""),
                                        grain=meta.get("grain", ""), sql_file=path, source_tables=sources))
    names = [d.table for d in datasets]
    if len(set(names)) != len(names):
        raise DataPlatformError(f"duplicate Gold dataset declarations in {sql_dir}")
    return datasets


def run_gold(db: Database, sql_dir: Path) -> list[GoldDataset]:
    datasets = parse_gold_datasets(sql_dir)
    for path in sql_files(sql_dir):
        logger.info("gold: executing %s", path.name)
        db.execute_sql_file(path)
    missing = [d.table for d in datasets if not db.table_exists("gold", d.name)]
    if missing:
        raise DataPlatformError(f"Gold SQL declared datasets that were not created: {missing}")
    # Gold tables of later stages (Stage 3: sql/discovery, Stage 4: sql/prioritization) are declared in their own SQL folders and are
    # rebuilt by their own pipelines; they are not "undeclared" and are left untouched here.
    later_stage = {d.name for sub in LATER_STAGE_GOLD_DIRS if (sql_dir.parent / sub).is_dir()
                   for d in parse_gold_datasets(sql_dir.parent / sub)}
    undeclared = sorted(set(db.list_tables("gold")) - {d.name for d in datasets} - later_stage)
    if undeclared:
        raise DataPlatformError(f"Gold tables without a '-- dataset:' header: {undeclared}")
    logger.info("gold: %d datasets built", len(datasets))
    return datasets


T = CheckCategory.TECHNICAL_DEFECT


def _check(name: str, dataset: str, severity: Severity, description: str, sql: str) -> QualityCheck:
    return QualityCheck(check_id=f"{dataset}.{name}", layer="gold", dataset=dataset, name=name, category=T,
                        severity=severity, description=description, sql=sql)


def _grain(table: str, keys: str, expected_rows_sql: str | None = None) -> QualityCheck:
    sql = f"SELECT concat_ws('|', {keys}) FROM gold.{table} GROUP BY {keys} HAVING count(*) > 1"
    if expected_rows_sql:
        sql += (f" UNION ALL SELECT 'rows=' || (SELECT count(*) FROM gold.{table}) || '; expected=' || "
                f"({expected_rows_sql}) WHERE (SELECT count(*) FROM gold.{table}) <> ({expected_rows_sql})")
    return _check("grain", f"gold.{table}", Severity.CRITICAL, f"Exactly one row per {keys}", sql)


def _currency_reconciliation(table: str, count_col: str | None, amount_col: str) -> QualityCheck:
    count_expr = f"sum({count_col})" if count_col else "count(*)"
    return _check(
        "reconciles_with_fact_invoice", f"gold.{table}", Severity.CRITICAL,
        "Invoice count and gross amount per currency equal gold.fact_invoice",
        f"WITH a AS (SELECT currency, {count_expr} AS n, sum({amount_col}) AS amt FROM gold.{table} GROUP BY currency), "
        "b AS (SELECT currency, count(*) AS n, sum(gross_amount) AS amt FROM gold.fact_invoice GROUP BY currency) "
        "SELECT coalesce(a.currency, b.currency) FROM a FULL OUTER JOIN b ON a.currency = b.currency "
        "WHERE a.n IS DISTINCT FROM b.n OR a.amt IS DISTINCT FROM b.amt",
    )


def gold_checks() -> list[QualityCheck]:
    gt_names = ", ".join(f"'{m}'" for m in sorted(LABEL_MARKERS))
    fragments = " OR ".join(f"lower(table_name) LIKE '%{f}%'" for f in LABEL_NAME_FRAGMENTS)
    return [
        _grain("fact_invoice", "invoice_id", "SELECT count(*) FROM silver.invoices"),
        _grain("invoice_processing_times", "invoice_id", "SELECT count(*) FROM silver.invoices"),
        _grain("approval_performance", "approval_id", "SELECT count(*) FROM silver.approvals"),
        _grain("dim_supplier", "supplier_id", "SELECT count(*) FROM silver.suppliers"),
        _grain("dim_employee", "employee_id", "SELECT count(*) FROM silver.employees"),
        _grain("dim_date", "date_key"),
        _grain("supplier_performance", "supplier_id, currency"),
        _grain("supplier_monthly_activity", "supplier_id, invoice_month, currency"),
        _grain("approval_summary", "approver_department_id, approval_role, approval_level"),
        _grain("invoice_exceptions", "invoice_id, exception_source, exception_type"),
        _grain("exception_summary", "exception_source, exception_type, currency"),
        _grain("activity_statistics", "activity"),
        _grain("activity_monthly", "activity, event_month"),
        _grain("automation_activity_inputs", "activity"),
        _grain("supplier_workload", "supplier_id", "SELECT count(*) FROM silver.suppliers"),
        _grain("automation_process_inputs", "metric"),
        _grain("monthly_finance", "invoice_month, currency"),
        _grain("monthly_payments", "payment_month, currency"),
        _grain("processing_time_summary", "stage"),
        _grain("ap_kpis", "kpi_id, coalesce(dimension_value, ''), coalesce(currency, '')"),
        _check("reconciles_with_silver", "gold.fact_invoice", Severity.CRITICAL,
               "Net, VAT and gross totals per currency equal silver.invoices and bronze.invoices",
               "WITH g AS (SELECT currency, count(*) n, sum(net_amount) net, sum(vat_amount) vat, sum(gross_amount) gross "
               "FROM gold.fact_invoice GROUP BY currency), "
               "s AS (SELECT currency, count(*) n, sum(net_amount) net, sum(vat_amount) vat, sum(gross_amount) gross "
               "FROM silver.invoices GROUP BY currency), "
               "b AS (SELECT upper(trim(CAST(currency AS VARCHAR))) currency, count(*) n, "
               "sum(CAST(net_amount AS DECIMAL(18, 2))) net, sum(CAST(vat_amount AS DECIMAL(18, 2))) vat, "
               "sum(CAST(gross_amount AS DECIMAL(18, 2))) gross FROM bronze.invoices GROUP BY 1) "
               "SELECT coalesce(g.currency, s.currency, b.currency) FROM g "
               "FULL OUTER JOIN s ON s.currency = g.currency FULL OUTER JOIN b ON b.currency = coalesce(g.currency, s.currency) "
               "WHERE g.n IS DISTINCT FROM s.n OR g.n IS DISTINCT FROM b.n OR g.net IS DISTINCT FROM s.net "
               "OR g.net IS DISTINCT FROM b.net OR g.vat IS DISTINCT FROM b.vat OR g.gross IS DISTINCT FROM s.gross "
               "OR g.gross IS DISTINCT FROM b.gross"),
        _check("paid_amount_reconciles_with_payments", "gold.fact_invoice", Severity.CRITICAL,
               "Amount paid per currency equals the executed payments in silver.payments",
               "WITH f AS (SELECT currency, sum(amount_paid) amt FROM gold.fact_invoice GROUP BY currency), "
               "p AS (SELECT i.currency, sum(p.amount) amt FROM silver.payments p JOIN silver.invoices i USING (invoice_id) "
               "WHERE p.status = 'executed' GROUP BY i.currency) "
               "SELECT coalesce(f.currency, p.currency) FROM f FULL OUTER JOIN p ON p.currency = f.currency "
               "WHERE coalesce(f.amt, 0) <> coalesce(p.amt, 0)"),
        _check("value_split", "gold.fact_invoice", Severity.HIGH,
               "Every invoice is exactly one of paid, rejected or open",
               "SELECT invoice_id FROM gold.fact_invoice WHERE (CAST(is_paid AS INTEGER) + CAST(is_rejected AS INTEGER) "
               "+ CAST(is_open AS INTEGER)) <> 1"),
        _currency_reconciliation("monthly_finance", "invoice_count", "gross_amount"),
        _currency_reconciliation("supplier_performance", "invoice_count", "total_gross_amount"),
        _currency_reconciliation("supplier_monthly_activity", "invoice_count", "total_gross_amount"),
        _check("value_split_reconciles", "gold.monthly_finance", Severity.CRITICAL,
               "Paid + outstanding + rejected gross equals total gross per month and currency",
               "SELECT strftime(invoice_month, '%Y-%m') || ' ' || currency FROM gold.monthly_finance "
               "WHERE paid_gross_amount + outstanding_gross_amount + rejected_gross_amount <> gross_amount"),
        _check("reconciles_with_fact_invoice", "gold.ap_kpis", Severity.CRITICAL,
               "Total invoices and total invoice value per currency equal gold.fact_invoice",
               "SELECT 'total_invoices' FROM gold.ap_kpis WHERE kpi_id = 'total_invoices' "
               "AND value <> (SELECT count(*) FROM gold.fact_invoice) "
               "UNION ALL SELECT k.currency FROM gold.ap_kpis k JOIN (SELECT currency, CAST(sum(gross_amount) AS DOUBLE) v "
               "FROM gold.fact_invoice GROUP BY currency) f ON f.currency = k.currency "
               "WHERE k.kpi_id = 'total_invoice_value' AND abs(k.value - f.v) > 0.005"),
        _check("monetary_kpis_have_currency", "gold.ap_kpis", Severity.CRITICAL,
               "Every monetary KPI row carries exactly one currency (no cross-currency totals)",
               "SELECT kpi_id FROM gold.ap_kpis WHERE kpi_id LIKE '%value%' AND (currency IS NULL OR unit <> currency)"),
        _check("currency_column_present", "gold", Severity.CRITICAL,
               "Gold tables with monetary amount columns also have a currency column",
               "SELECT table_name FROM information_schema.columns WHERE table_schema = 'gold' "
               "AND (column_name LIKE '%gross_amount%' OR column_name LIKE '%net_amount%' OR column_name = 'amount_paid') "
               "AND table_name NOT IN (SELECT table_name FROM information_schema.columns "
               "WHERE table_schema = 'gold' AND column_name = 'currency') GROUP BY table_name"),
        _check("portable_column_types", "gold", Severity.HIGH,
               "Gold columns use types that Parquet, Power BI and Databricks support (no HUGEINT, lists or structs)",
               "SELECT table_name || '.' || column_name || ' ' || data_type FROM information_schema.columns "
               "WHERE table_schema = 'gold' AND (data_type IN ('HUGEINT', 'UHUGEINT', 'INTERVAL') "
               "OR data_type LIKE '%[]' OR data_type LIKE 'STRUCT%' OR data_type LIKE 'MAP%')"),
        _check("non_negative_durations", "gold.invoice_processing_times", Severity.MEDIUM,
               "Stage durations are not negative",
               "SELECT invoice_id FROM gold.invoice_processing_times WHERE receipt_to_registration_hours < 0 "
               "OR registration_to_validation_hours < 0 OR validation_to_approval_hours < 0 "
               "OR approval_to_posting_hours < 0 OR validation_to_posting_hours < 0 OR posting_to_payment_hours < 0 "
               "OR receipt_to_payment_hours < 0 OR total_observed_hours < 0"),
        _check("non_negative_durations", "gold.approval_performance", Severity.MEDIUM,
               "Approval durations are not negative",
               "SELECT approval_id FROM gold.approval_performance WHERE duration_hours < 0 OR open_age_hours < 0"),
        _check("no_label_columns", "gold", Severity.CRITICAL,
               "No Gold, Silver or Bronze table has a ground-truth label column or name",
               "SELECT table_schema || '.' || table_name || '.' || column_name FROM information_schema.columns "
               f"WHERE table_schema IN ('bronze', 'silver', 'gold') AND lower(column_name) IN ({gt_names}) "
               "UNION ALL SELECT table_schema || '.' || table_name FROM information_schema.tables "
               "WHERE table_schema IN ('bronze', 'silver', 'gold', 'metadata') "
               f"AND ({fragments} OR lower(table_name) IN ({gt_names}))"),
    ]
