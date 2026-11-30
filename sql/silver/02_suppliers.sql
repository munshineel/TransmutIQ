-- =============================================================================
-- Silver: suppliers (registered supplier onboarding record) and
--         supplier_master_records (ERP vendor master, may drift or have gaps).
-- Grain: one row per source record. Business anomalies are flagged (dq_*), never fixed.
-- =============================================================================

CREATE OR REPLACE TABLE silver.suppliers AS
WITH s AS (
    SELECT
        silver.std_id(supplier_id)                     AS supplier_id,
        silver.std_text(legal_name)                    AS legal_name,
        silver.std_text(trading_name)                  AS trading_name,
        silver.std_text(legal_form)                    AS legal_form,
        TRY_CAST(is_domestic AS BOOLEAN)               AS is_domestic,
        silver.std_vat_id(vat_id)                      AS vat_id,
        silver.std_iban(iban)                          AS iban,
        upper(silver.std_text(bic))                    AS bic,
        silver.std_text(bank_name)                     AS bank_name,
        silver.std_currency(currency)                  AS currency,
        upper(silver.std_text(payment_terms_code))     AS payment_terms_code,
        TRY_CAST(payment_terms_days AS INTEGER)        AS payment_terms_days,
        TRY_CAST(discount_percent AS DECIMAL(18, 4))   AS discount_percent,
        TRY_CAST(discount_days AS INTEGER)             AS discount_days,
        silver.std_code(category)                      AS category,
        silver.std_code(status)                        AS status,
        silver.std_code(risk_class)                    AS risk_class,
        TRY_CAST(created_date AS DATE)                 AS created_date,
        silver.std_text(contact_name)                  AS contact_name,
        lower(silver.std_text(contact_email))          AS contact_email,
        silver.std_text(contact_phone)                 AS contact_phone,
        silver.std_code(preferred_language)            AS preferred_language,
        silver.std_text(street)                        AS street,
        silver.std_text(postal_code)                   AS postal_code,
        silver.std_text(city)                          AS city,
        upper(silver.std_text(country))                AS country,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.suppliers
)
SELECT
    s.*,
    coalesce(NOT silver.vat_id_format_valid(vat_id), FALSE)              AS dq_vat_id_format_invalid,
    coalesce(silver.vat_id_country(vat_id) <> country, FALSE)            AS dq_vat_id_country_mismatch,
    coalesce(NOT silver.iban_is_valid(iban), FALSE)                      AS dq_iban_invalid,
    coalesce(status <> 'active', FALSE)                                  AS dq_not_active
FROM s;

CREATE OR REPLACE TABLE silver.supplier_master_records AS
WITH m AS (
    SELECT
        silver.std_id(master_record_id)                AS master_record_id,
        silver.std_id(supplier_id)                     AS supplier_id,
        silver.std_text(vendor_account)                AS vendor_account,
        upper(silver.std_text(company_code))           AS company_code,
        silver.std_text(reconciliation_account)        AS reconciliation_account,
        silver.std_text(legal_name)                    AS legal_name,
        silver.std_vat_id(vat_id)                      AS vat_id,
        silver.std_iban(iban)                          AS iban,
        upper(silver.std_text(bic))                    AS bic,
        silver.std_text(bank_name)                     AS bank_name,
        silver.std_currency(currency)                  AS currency,
        upper(silver.std_text(payment_terms_code))     AS payment_terms_code,
        silver.std_code(payment_method)                AS payment_method,
        TRY_CAST(payment_block AS BOOLEAN)             AS payment_block,
        TRY_CAST(created_date AS DATE)                 AS created_date,
        TRY_CAST(last_changed_date AS DATE)            AS last_changed_date,
        silver.std_id(last_changed_by)                 AS last_changed_by,
        silver.std_text(street)                        AS street,
        silver.std_text(postal_code)                   AS postal_code,
        silver.std_text(city)                          AS city,
        upper(silver.std_text(country))                AS country,
        _source_row_number                             AS _bronze_row_id,
        _ingestion_id
    FROM bronze.supplier_master_records
)
SELECT
    m.*,
    m.vat_id IS NULL                                                     AS dq_missing_vat_id,
    m.iban IS NULL                                                       AS dq_missing_iban,
    m.payment_terms_code IS NULL                                         AS dq_missing_payment_terms,
    -- A BIC is only required for cross-border payments (SEPA domestic transfers need the IBAN only).
    (m.bic IS NULL AND coalesce(m.country, '') <> 'DE')                  AS dq_missing_bic,
    (m.vat_id IS NULL OR m.iban IS NULL OR m.payment_terms_code IS NULL
        OR (m.bic IS NULL AND coalesce(m.country, '') <> 'DE'))          AS dq_master_data_incomplete,
    coalesce(NOT silver.vat_id_format_valid(m.vat_id), FALSE)            AS dq_vat_id_format_invalid,
    coalesce(NOT silver.iban_is_valid(m.iban), FALSE)                    AS dq_iban_invalid,
    -- Valid master IBAN that differs from the IBAN registered at supplier onboarding.
    coalesce(silver.iban_is_valid(m.iban) AND m.iban <> s.iban, FALSE)   AS dq_iban_differs_from_supplier,
    coalesce(m.legal_name <> s.legal_name, FALSE)                        AS dq_name_differs_from_supplier,
    coalesce(silver.vat_id_key(m.vat_id) <> silver.vat_id_key(s.vat_id), FALSE)
                                                                         AS dq_vat_id_differs_from_supplier,
    coalesce(m.payment_block, FALSE)                                     AS dq_payment_block
FROM m
LEFT JOIN silver.suppliers s ON s.supplier_id = m.supplier_id;
