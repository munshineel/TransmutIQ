-- =============================================================================
-- Gold dimensions (star-schema helpers for Power BI and later stages).
-- =============================================================================

-- dataset: gold.dim_date
-- description: Calendar covering every invoice, due, posting and payment date in the data.
-- grain: one row per calendar day
CREATE OR REPLACE TABLE gold.dim_date AS
WITH bounds AS (
    SELECT least(min(invoice_date), min(received_date)) AS first_day,
           greatest(max(due_date), max(coalesce(payment_date, due_date)), max(coalesce(posting_date, due_date)),
                    (SELECT max(snapshot_date) FROM silver.company)) AS last_day
    FROM silver.invoices
),
days AS (
    SELECT CAST(d AS DATE) AS date_key
    FROM bounds, range(CAST(bounds.first_day AS TIMESTAMP), CAST(bounds.last_day AS TIMESTAMP) + INTERVAL 1 DAY,
                       INTERVAL 1 DAY) AS r(d)
)
SELECT
    d.date_key,
    CAST(year(d.date_key) AS INTEGER)                              AS year,
    CAST(quarter(d.date_key) AS INTEGER)                           AS quarter,
    CAST(month(d.date_key) AS INTEGER)                             AS month,
    strftime(d.date_key, '%Y-%m')                                  AS year_month,
    CAST(date_trunc('month', d.date_key) AS DATE)                  AS month_start,
    strftime(d.date_key, '%B')                                     AS month_name,
    CAST(isodow(d.date_key) AS INTEGER)                            AS iso_day_of_week,
    CAST(weekofyear(d.date_key) AS INTEGER)                        AS iso_week,
    isodow(d.date_key) IN (6, 7)                                   AS is_weekend,
    d.date_key BETWEEN c.data_period_start AND c.data_period_end   AS is_in_data_period
FROM days d CROSS JOIN (SELECT data_period_start, data_period_end FROM silver.company LIMIT 1) c;

-- dataset: gold.dim_supplier
-- description: Supplier dimension combining the registered supplier and its vendor master record.
-- grain: one row per supplier
CREATE OR REPLACE TABLE gold.dim_supplier AS
SELECT
    s.supplier_id,
    s.legal_name                                   AS supplier_name,
    s.trading_name,
    s.country                                      AS supplier_country,
    s.is_domestic,
    s.category                                     AS supplier_category,
    s.status                                       AS supplier_status,
    s.risk_class,
    s.currency                                     AS supplier_currency,
    s.payment_terms_code,
    s.payment_terms_days,
    s.preferred_language,
    m.vendor_account,
    m.payment_method,
    coalesce(m.payment_block, FALSE)               AS payment_block,
    coalesce(m.dq_master_data_incomplete, TRUE)    AS master_data_incomplete
FROM silver.suppliers s
LEFT JOIN silver.supplier_master_records m ON m.supplier_id = s.supplier_id;

-- dataset: gold.dim_employee
-- description: Employee dimension with department and approval authority.
-- grain: one row per employee
CREATE OR REPLACE TABLE gold.dim_employee AS
SELECT
    e.employee_id,
    e.first_name || ' ' || e.last_name             AS employee_name,
    e.department_id,
    d.name                                         AS department_name,
    d.name_de                                      AS department_name_de,
    d.cost_center                                  AS department_cost_center,
    e.role,
    e.job_title,
    e.approval_level,
    e.approval_limit_eur,
    e.is_active
FROM silver.employees e
LEFT JOIN silver.departments d ON d.department_id = e.department_id;
