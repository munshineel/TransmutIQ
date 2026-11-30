-- =============================================================================
-- Silver: company, departments, employees
-- Grain: one row per source record (no rows are removed). Lineage: _bronze_row_id.
-- =============================================================================

CREATE OR REPLACE TABLE silver.company AS
SELECT
    silver.std_id(company_id)                          AS company_id,
    silver.std_text(legal_name)                        AS legal_name,
    silver.std_text(legal_form)                        AS legal_form,
    silver.std_text(street)                            AS street,
    silver.std_text(postal_code)                       AS postal_code,
    silver.std_text(city)                              AS city,
    upper(silver.std_text(country))                    AS country,
    silver.std_vat_id(vat_id)                          AS vat_id,
    silver.std_text(commercial_register)               AS commercial_register,
    silver.std_text(industry_code)                     AS industry_code,
    silver.std_text(industry_description)              AS industry_description,
    TRY_CAST(founded_year AS INTEGER)                  AS founded_year,
    TRY_CAST(employees_total AS INTEGER)               AS employees_total,
    silver.std_currency(base_currency)                 AS base_currency,
    lower(silver.std_text(email_domain))               AS email_domain,
    TRY_CAST(data_period_start AS DATE)                AS data_period_start,
    TRY_CAST(data_period_end AS DATE)                  AS data_period_end,
    TRY_CAST(snapshot_date AS DATE)                    AS snapshot_date,
    silver.std_text(disclaimer)                        AS disclaimer,
    _source_row_number                                 AS _bronze_row_id,
    _ingestion_id
FROM bronze.company;

CREATE OR REPLACE TABLE silver.departments AS
SELECT
    silver.std_id(department_id)                       AS department_id,
    silver.std_text(name)                              AS name,
    silver.std_text(name_de)                           AS name_de,
    silver.std_id(cost_center)                         AS cost_center,
    silver.std_id(head_employee_id)                    AS head_employee_id,
    silver.std_text(location)                          AS location,
    _source_row_number                                 AS _bronze_row_id,
    _ingestion_id
FROM bronze.departments;

CREATE OR REPLACE TABLE silver.employees AS
SELECT
    silver.std_id(employee_id)                         AS employee_id,
    silver.std_text(first_name)                        AS first_name,
    silver.std_text(last_name)                         AS last_name,
    lower(silver.std_text(email))                      AS email,
    silver.std_text(phone)                             AS phone,
    silver.std_id(department_id)                       AS department_id,
    silver.std_code(role)                              AS role,
    silver.std_text(job_title)                         AS job_title,
    silver.std_id(manager_id)                          AS manager_id,
    TRY_CAST(approval_level AS INTEGER)                AS approval_level,
    TRY_CAST(approval_limit_eur AS DECIMAL(18, 2))     AS approval_limit_eur,
    TRY_CAST(hire_date AS DATE)                        AS hire_date,
    TRY_CAST(is_active AS BOOLEAN)                     AS is_active,
    silver.std_text(location)                          AS location,
    _source_row_number                                 AS _bronze_row_id,
    _ingestion_id
FROM bronze.employees;
