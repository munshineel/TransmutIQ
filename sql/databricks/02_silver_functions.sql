-- =============================================================================
-- Databricks SQL UDF equivalents of the DuckDB macros in sql/silver/00_macros.sql.
-- STATUS: migration-ready draft. NOT executed or tested on Databricks.
-- DuckDB list_reduce / list_transform with lambda -> Spark aggregate / transform.
-- DuckDB regexp_full_match(x, p) -> x RLIKE '^p$'. string_split(x, '') -> split(x, '').
-- =============================================================================

USE CATALOG transmutiq;

CREATE OR REPLACE FUNCTION silver.std_text(x STRING) RETURNS STRING
    RETURN NULLIF(trim(x), '');

CREATE OR REPLACE FUNCTION silver.std_long_text(x STRING) RETURNS STRING
    RETURN NULLIF(trim(replace(x, '\r\n', '\n')), '');

CREATE OR REPLACE FUNCTION silver.std_code(x STRING) RETURNS STRING
    RETURN lower(silver.std_text(x));

CREATE OR REPLACE FUNCTION silver.std_id(x STRING) RETURNS STRING
    RETURN upper(regexp_replace(silver.std_text(x), '\\s+', ''));

CREATE OR REPLACE FUNCTION silver.std_currency(x STRING) RETURNS STRING
    RETURN upper(silver.std_text(x));

CREATE OR REPLACE FUNCTION silver.std_iban(x STRING) RETURNS STRING
    RETURN upper(regexp_replace(silver.std_text(x), '\\s+', ''));

CREATE OR REPLACE FUNCTION silver.std_vat_id(x STRING) RETURNS STRING
    RETURN upper(silver.std_text(x));

CREATE OR REPLACE FUNCTION silver.vat_id_key(x STRING) RETURNS STRING
    RETURN upper(regexp_replace(silver.std_text(x), '[\\s.\\-]', ''));

CREATE OR REPLACE FUNCTION silver.invoice_number_key(x STRING) RETURNS STRING
    RETURN upper(regexp_replace(silver.std_text(x), '[^0-9A-Za-z]', ''));

CREATE OR REPLACE FUNCTION silver.iban_expected_length(country STRING) RETURNS INT
    RETURN CASE country
        WHEN 'DE' THEN 22 WHEN 'AT' THEN 20 WHEN 'NL' THEN 18 WHEN 'FR' THEN 27 WHEN 'IT' THEN 27
        WHEN 'PL' THEN 28 WHEN 'CZ' THEN 24 WHEN 'DK' THEN 18 WHEN 'CH' THEN 21 WHEN 'GB' THEN 22
        WHEN 'BE' THEN 16 WHEN 'ES' THEN 24 WHEN 'LU' THEN 20 WHEN 'SE' THEN 24 END;

-- mod-97 of the rearranged IBAN, digit by digit (avoids big integers).
-- Letters become two digits (A=10 ... Z=35); split('') yields a trailing empty
-- element on some Spark versions, hence the filter.
CREATE OR REPLACE FUNCTION silver.iban_mod97(iban STRING) RETURNS INT
    RETURN aggregate(
        filter(split(
            array_join(transform(split(concat(substr(iban, 5), substr(iban, 1, 4)), ''),
                ch -> CASE WHEN ch BETWEEN '0' AND '9' THEN ch ELSE CAST(ascii(ch) - 55 AS STRING) END), ''),
            ''), d -> d <> ''),
        0,
        (acc, d) -> (acc * 10 + CAST(d AS INT)) % 97);

CREATE OR REPLACE FUNCTION silver.iban_is_valid(iban STRING) RETURNS BOOLEAN
    RETURN CASE
        WHEN iban IS NULL THEN NULL
        WHEN NOT iban RLIKE '^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$' THEN FALSE
        WHEN silver.iban_expected_length(substr(iban, 1, 2)) IS NOT NULL
             AND length(iban) <> silver.iban_expected_length(substr(iban, 1, 2)) THEN FALSE
        ELSE silver.iban_mod97(iban) = 1 END;

-- ISO 7064 MOD 11,10 check digit of a German VAT ID (DE + 9 digits).
CREATE OR REPLACE FUNCTION silver.german_vat_check_digit_ok(v STRING) RETURNS BOOLEAN
    RETURN (11 - aggregate(
                filter(split(substr(v, 3, 8), ''), d -> d <> ''),
                10,
                (p, d) -> (2 * CASE WHEN (CAST(d AS INT) + p) % 10 = 0 THEN 10
                                    ELSE (CAST(d AS INT) + p) % 10 END) % 11)
           ) % 10 = CAST(substr(v, 11, 1) AS INT);

CREATE OR REPLACE FUNCTION silver.vat_id_format_valid(v STRING) RETURNS BOOLEAN
    RETURN CASE
        WHEN v IS NULL THEN NULL
        WHEN v LIKE 'DE%' THEN v RLIKE '^DE[0-9]{9}$' AND silver.german_vat_check_digit_ok(v)
        WHEN v LIKE 'AT%' THEN v RLIKE '^ATU[0-9]{8}$'
        WHEN v LIKE 'NL%' THEN v RLIKE '^NL[0-9]{9}B[0-9]{2}$'
        WHEN v LIKE 'FR%' THEN v RLIKE '^FR[0-9A-Z]{2}[0-9]{9}$'
        WHEN v LIKE 'IT%' THEN v RLIKE '^IT[0-9]{11}$'
        WHEN v LIKE 'PL%' THEN v RLIKE '^PL[0-9]{10}$'
        WHEN v LIKE 'CZ%' THEN v RLIKE '^CZ[0-9]{8,10}$'
        WHEN v LIKE 'DK%' THEN v RLIKE '^DK[0-9]{8}$'
        WHEN v LIKE 'GB%' THEN v RLIKE '^GB([0-9]{9}|[0-9]{12})$'
        WHEN v LIKE 'CHE%' THEN v RLIKE '^CHE-?[0-9]{3}\\.?[0-9]{3}\\.?[0-9]{3} ?(MWST|TVA|IVA)$'
        ELSE NULL END;

CREATE OR REPLACE FUNCTION silver.vat_id_country(v STRING) RETURNS STRING
    RETURN CASE WHEN v LIKE 'CHE%' THEN 'CH' ELSE substr(v, 1, 2) END;

CREATE OR REPLACE FUNCTION silver.expected_vat_rate(country STRING, category STRING) RETURNS DECIMAL(18, 4)
    RETURN CASE
        WHEN country = 'DE' AND category = 'catering' THEN 0.07
        WHEN country = 'DE' THEN 0.19
        WHEN country IS NULL THEN NULL
        ELSE 0.00 END;

-- Spark round() on DECIMAL is HALF_UP, matching DuckDB's half-away-from-zero for positive amounts.
CREATE OR REPLACE FUNCTION silver.money(x DECIMAL(38, 6)) RETURNS DECIMAL(18, 2)
    RETURN CAST(round(x, 2) AS DECIMAL(18, 2));

-- Silver table example (silver.invoices, first columns). DuckDB TRY_CAST -> try_cast.
-- CREATE OR REPLACE TABLE silver.invoices AS
-- SELECT silver.std_id(invoice_id) AS invoice_id,
--        silver.std_text(invoice_number) AS invoice_number,
--        silver.invoice_number_key(invoice_number) AS invoice_number_normalized,
--        try_cast(invoice_date AS DATE) AS invoice_date,
--        try_cast(net_amount AS DECIMAL(18, 2)) AS net_amount, ...
-- FROM bronze.invoices;
