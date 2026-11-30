-- =============================================================================
-- Silver helper macros (DuckDB). Reused by every Silver transformation.
-- Databricks equivalents: sql/databricks/02_silver_functions.sql
-- =============================================================================

-- Text: trim, empty string -> NULL (explicit null handling). Works for VARCHAR and typed input.
CREATE OR REPLACE MACRO silver.std_text(x) AS NULLIF(trim(CAST(x AS VARCHAR)), '');

-- Long free text: as std_text, plus CRLF -> LF (Windows checkouts, ADR-019).
CREATE OR REPLACE MACRO silver.std_long_text(x) AS
    NULLIF(trim(replace(CAST(x AS VARCHAR), chr(13) || chr(10), chr(10))), '');

-- Code-like categorical values: lower-case snake case (e.g. 'Paid ' -> 'paid').
CREATE OR REPLACE MACRO silver.std_code(x) AS lower(silver.std_text(x));

-- Business identifiers (SUP-0001, INV-000001, ...): trimmed, upper case, no inner whitespace.
CREATE OR REPLACE MACRO silver.std_id(x) AS
    upper(regexp_replace(silver.std_text(x), '\s+', '', 'g'));

-- ISO 4217 currency code.
CREATE OR REPLACE MACRO silver.std_currency(x) AS upper(silver.std_text(x));

-- IBAN in electronic format: upper case, no spaces.
CREATE OR REPLACE MACRO silver.std_iban(x) AS
    upper(regexp_replace(silver.std_text(x), '\s+', '', 'g'));

-- VAT ID as printed (trimmed, upper case) and a comparison key without separators.
CREATE OR REPLACE MACRO silver.std_vat_id(x) AS upper(silver.std_text(x));
CREATE OR REPLACE MACRO silver.vat_id_key(x) AS
    upper(regexp_replace(silver.std_text(x), '[\s.\-]', '', 'g'));

-- Invoice number comparison key: upper case, letters and digits only
-- ('RE-2025/00852' and 're 2025 00852' -> 'RE202500852'). Used for duplicate detection.
CREATE OR REPLACE MACRO silver.invoice_number_key(x) AS
    upper(regexp_replace(silver.std_text(x), '[^0-9A-Za-z]', '', 'g'));

-- -----------------------------------------------------------------------------
-- IBAN validation (ISO 13616): structure, national length, mod-97 = 1.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE MACRO silver.iban_expected_length(country) AS
    CASE country
        WHEN 'DE' THEN 22 WHEN 'AT' THEN 20 WHEN 'NL' THEN 18 WHEN 'FR' THEN 27 WHEN 'IT' THEN 27
        WHEN 'PL' THEN 28 WHEN 'CZ' THEN 24 WHEN 'DK' THEN 18 WHEN 'CH' THEN 21 WHEN 'GB' THEN 22
        WHEN 'BE' THEN 16 WHEN 'ES' THEN 24 WHEN 'LU' THEN 20 WHEN 'SE' THEN 24
        ELSE NULL
    END;

-- Remainder of the rearranged IBAN modulo 97, computed digit by digit (no big integers needed).
CREATE OR REPLACE MACRO silver.iban_mod97(iban) AS
    list_reduce(
        list_prepend(0, list_transform(
            string_split(
                array_to_string(
                    list_transform(string_split(substr(iban, 5) || substr(iban, 1, 4), ''),
                        lambda ch: CASE WHEN ch BETWEEN '0' AND '9' THEN ch
                                        ELSE CAST(ascii(ch) - 55 AS VARCHAR) END),
                    ''),
                ''),
            lambda d: CAST(d AS INTEGER))),
        lambda acc, d: (acc * 10 + d) % 97);

CREATE OR REPLACE MACRO silver.iban_is_valid(iban) AS
    CASE
        WHEN iban IS NULL THEN NULL
        WHEN NOT regexp_full_match(iban, '[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}') THEN FALSE
        WHEN silver.iban_expected_length(substr(iban, 1, 2)) IS NOT NULL
             AND length(iban) <> silver.iban_expected_length(substr(iban, 1, 2)) THEN FALSE
        ELSE silver.iban_mod97(iban) = 1
    END;

-- -----------------------------------------------------------------------------
-- VAT ID validation. The format is checked against the VAT ID's own country
-- prefix (suppliers are not assumed to be German). German IDs also get the
-- ISO 7064 MOD 11,10 check digit. Unknown prefixes return NULL (not validated).
-- -----------------------------------------------------------------------------
CREATE OR REPLACE MACRO silver.german_vat_check_digit_ok(v) AS
    (11 - list_reduce(
            list_prepend(10, list_transform(string_split(substr(v, 3, 8), ''), lambda d: CAST(d AS INTEGER))),
            lambda p, d: (2 * CASE WHEN (d + p) % 10 = 0 THEN 10 ELSE (d + p) % 10 END) % 11)
    ) % 10 = CAST(substr(v, 11, 1) AS INTEGER);

CREATE OR REPLACE MACRO silver.vat_id_format_valid(v) AS
    CASE
        WHEN v IS NULL THEN NULL
        WHEN v LIKE 'DE%' THEN regexp_full_match(v, 'DE[0-9]{9}') AND silver.german_vat_check_digit_ok(v)
        WHEN v LIKE 'AT%' THEN regexp_full_match(v, 'ATU[0-9]{8}')
        WHEN v LIKE 'NL%' THEN regexp_full_match(v, 'NL[0-9]{9}B[0-9]{2}')
        WHEN v LIKE 'FR%' THEN regexp_full_match(v, 'FR[0-9A-Z]{2}[0-9]{9}')
        WHEN v LIKE 'IT%' THEN regexp_full_match(v, 'IT[0-9]{11}')
        WHEN v LIKE 'PL%' THEN regexp_full_match(v, 'PL[0-9]{10}')
        WHEN v LIKE 'CZ%' THEN regexp_full_match(v, 'CZ[0-9]{8,10}')
        WHEN v LIKE 'DK%' THEN regexp_full_match(v, 'DK[0-9]{8}')
        WHEN v LIKE 'GB%' THEN regexp_full_match(v, 'GB([0-9]{9}|[0-9]{12})')
        WHEN v LIKE 'CHE%' THEN regexp_full_match(v, 'CHE-?[0-9]{3}\.?[0-9]{3}\.?[0-9]{3} ?(MWST|TVA|IVA)')
        ELSE NULL
    END;

-- Country prefix of a VAT ID ('CHE...' -> 'CH').
CREATE OR REPLACE MACRO silver.vat_id_country(v) AS
    CASE WHEN v LIKE 'CHE%' THEN 'CH' ELSE substr(v, 1, 2) END;

-- -----------------------------------------------------------------------------
-- Expected VAT rate on a supplier invoice to NordWerk (simplified German rules):
--   German supplier: 7 % for food / catering, otherwise 19 %.
--   Foreign supplier: 0 % on the invoice (EU reverse charge, or non-EU supply).
-- -----------------------------------------------------------------------------
CREATE OR REPLACE MACRO silver.expected_vat_rate(country, category) AS
    CASE
        WHEN country = 'DE' AND category = 'catering' THEN CAST(0.07 AS DECIMAL(18, 4))
        WHEN country = 'DE' THEN CAST(0.19 AS DECIMAL(18, 4))
        WHEN country IS NULL THEN NULL
        ELSE CAST(0.00 AS DECIMAL(18, 4))
    END;

-- Commercial rounding to cents (DuckDB rounds DECIMAL half away from zero).
CREATE OR REPLACE MACRO silver.money(x) AS CAST(round(x, 2) AS DECIMAL(18, 2));
