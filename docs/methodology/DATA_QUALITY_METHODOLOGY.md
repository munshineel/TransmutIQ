# Data quality methodology (Stage 2)

> All data describes the fictional company NordWerk GmbH and is synthetic.

The Stage 2 pipeline checks data at every layer and keeps two kinds of finding strictly apart:

| | Technical defect | Business anomaly |
|---|---|---|
| Meaning | The pipeline or the data delivery is broken: rows lost or duplicated, keys not unique, references dangling, values that cannot be typed, Gold not reconciling | The data is technically sound but describes a suspicious or non-compliant business event: a duplicate invoice, a wrong VAT amount, a payment to an unexpected IBAN |
| Category value | `technical_defect` | `business_anomaly` |
| Status when found | `fail` | `flagged` |
| Effect | **Blocking** if severity is `high` or `critical`: the run stops, status `FAIL`, CLI exit code 1. Medium findings give `WARN` | Never blocking. Reported, counted and carried into Gold as flags |
| Correction | Fix the source or the pipeline | **None.** Records are never corrected, removed or deduplicated |

Business anomalies are the raw material of TransmutIQ: Stage 3 to Stage 8 analyse and automate
exactly these cases. Correcting them in Silver would destroy the evidence. So Silver adds flags next
to the original values, and every flag is visible in Gold (`fact_invoice`, `invoice_exceptions`,
`exception_summary`).

## How a check works

Each check is one SQL query that returns the IDs of affected records (empty = pass). The result
carries a check ID (`<layer>.<dataset>.<name>`), layer, dataset, category, severity (`info`, `low`,
`medium`, `high`, `critical`), description, affected count, up to 500 example IDs, status, blocking
flag, execution ID and timestamp. Results are stored in `metadata.data_quality_results` and written
to `exports/reports/data_quality_report.json` and `.md`.

Overall status of a run: `FAIL` if any blocking defect exists, `WARN` if a non-blocking technical
defect exists, otherwise `PASS`. Business anomalies never change the status. The report is written
even when a run fails, so a blocking defect can always be diagnosed.

## Technical checks

### Bronze (source to Bronze reconciliation)

* `record_count_reconciliation` (critical): Bronze rows = records counted independently with Python's
  `csv` module (or Parquet metadata) = the manifest count.
* `single_snapshot` (critical): all rows come from one ingestion of the current file (no appends).
* `manifest_checksum` (medium): file SHA-256 equals the manifest. A mismatch normally means a CRLF
  checkout on Windows (ADR-019); Silver normalises line endings, so it is reported, not blocking.
* Before landing: column names and order must equal the manifest schema; the landed row count must
  equal the manifest count; protected label paths are refused.

### Silver

| Check | Severity | Rule |
|---|---|---|
| `row_count_matches_bronze` | critical | Silver keeps every Bronze row (nothing filtered) |
| `bronze_lineage` | critical | every Silver row points back to a Bronze row of the same ingestion |
| `primary_key_unique` | critical | the business key (for example `invoice_id`) is present and unique |
| `required_values_present` | high | columns the Stage 1 contract marks non-nullable are not NULL after standardisation |
| `type_cast_failures` | high | a non-empty source value did not survive `TRY_CAST` to its contract type |
| `domain_<column>` | high | categorical values belong to the domain defined by the Stage 1 Pydantic models |
| `fk_<column>` (32 references) | high | every reference resolves (invoice→supplier, payment→invoice, approval→employee, …) |
| `po_number_unique`, `gr_number_unique`, `line_number_unique` | high | business numbers are unique |
| `has_line_items`, `has_process_case` | medium | every invoice has line items and a process case |
| `case_maps_to_one_invoice` | high | a process case belongs to exactly one invoice |
| `grain_one_row_per_invoice` | critical | `silver.invoice_validation` has exactly one row per invoice |
| `decided_before_assigned`, `event_after_snapshot` | high | impossible time orders |
| `closed_before_created`, `outcome_inconsistent`, `exception_without_category` | medium | inconsistent ticket times, outcomes and exception events |

### Gold

| Check | Rule |
|---|---|
| `grain` | the declared grain columns are unique; invoice-level tables have exactly one row per Silver invoice |
| `reconciles_with_silver` | invoice counts and gross amounts per currency equal Silver (and Bronze) |
| `paid_amount_reconciles_with_payments` | paid amounts equal the executed payments in Silver |
| `value_split`, `value_split_reconciles` | paid + outstanding + rejected = total, per currency |
| `reconciles_with_fact_invoice` | monthly, supplier and KPI datasets sum back to `fact_invoice` per currency |
| `monetary_kpis_have_currency`, `currency_column_present` | no monetary figure without its currency |
| `non_negative_durations` | durations and day counts are not negative |
| `portable_column_types` | no HUGEINT or other types that Parquet / Power BI cannot read back |
| `no_label_columns` | no column name looks like an evaluation label (ground-truth protection) |

## Business-anomaly checks (Silver)

69 checks; in the reference build 42 flag 1,439 records. Main groups and their financial control:

| Control | Flags (examples) | Rule |
|---|---|---|
| Duplicate payments | `duplicate_candidate` (critical) | same supplier and same normalised invoice number (letters and digits only, upper case), or same supplier, gross amount and invoice date; the earliest received invoice is the original, later ones are flagged with `duplicate_of_invoice_id` and `duplicate_match_rule` |
| | `duplicate_payment_reference` | the same payment reference used by more than one payment |
| VAT correctness | `vat_amount_mismatch`, `gross_amount_mismatch` | VAT ≠ round(net × rate, 2); gross ≠ net + VAT |
| | `vat_rate_unexpected` | rate differs from the expected rate (simplified: German supplier 19 %, 7 % catering; foreign supplier 0 %, ADR-028) |
| | `vat_id_format_invalid`, `vat_id_mismatch` | VAT ID format by its own country prefix (German MOD 11,10 check digit); invoice VAT ID differs from the master record |
| Supplier master and bank data | `iban_invalid` | IBAN fails ISO 13616 structure, national length or mod-97 |
| | `iban_mismatch_master`, `iban_differs_from_master` | invoice or payment IBAN differs from the supplier master record (potential payment fraud) |
| | `supplier_unknown`, `supplier_not_active`, `supplier_master_incomplete`, `missing_iban`, `missing_vat_id`, `payment_block` | supplier not registered, inactive or blocked, or master data incomplete |
| Three-way match | `po_reference_missing`, `po_not_found`, `po_supplier_mismatch` | invoice without PO, with an unknown PO, or with another supplier's PO |
| | `price_variance` | invoice unit price differs from the PO price by more than the tolerance (default 2 %) |
| | `goods_receipt_missing`, `quantity_exceeds_accepted` | goods PO billed without receipt, or billed quantity above the accepted quantity |
| | `po_overbilled` | cumulative invoiced net amount exceeds the PO net amount plus tolerance; only the invoice that crosses the limit is flagged |
| Arithmetic | `line_arithmetic_error`, `line_total_mismatch`, `net_amount_mismatch` | quantity × price ≠ line net; sum of lines ≠ header net |
| Approval | `sla_breached`, `approval_sla_breached`, `pending`, `approval_status_inconsistent` | approval step open or decided after more than the SLA (default 5 days) |
| Payment | `amount_differs_from_invoice`, `currency_differs_from_invoice`, `returned`, `overdue`, `payment_status_inconsistent` | payment does not match the invoice, was returned, or the invoice is overdue at the snapshot date |
| Process | `rework_case`, `exception_event`, `on_hold`, `partial_delivery` | repeated activities, exception events and holds (informational, for Stage 3) |

Every flag is a boolean column (`dq_*` on entity tables, `flag_*` on `silver.invoice_validation`).
`exception_flag_count` counts the invoice-level flags; `gold.invoice_exceptions` lists them in long
format.

Missing values are treated explicitly: empty strings become NULL, and every flag is written as
`coalesce(<condition>, FALSE)`, so a flag is always TRUE or FALSE, never NULL. Because a NULL input
therefore cannot raise the comparison flag, a separate flag reports the missing value itself (for
example `missing_vat_id`, `missing_po_reference`, `missing_iban`).

## Referential integrity

The 32 foreign keys of the Stage 1 model are checked as technical defects (`fk_*`). A reference to a
record that is absent from the delivery breaks joins and makes Gold incomplete, so it blocks the run.
Business-level mismatches between existing records (an invoice referencing a PO of another supplier,
a payment to another supplier) are business anomalies instead, because both records are valid on
their own.

## Reading the report

`exports/reports/data_quality_report.md` lists:

1. The overall status and counts (checks, technical failures, blocking failures, business checks
   with findings, flagged records).
2. Technical failures first, with severity, affected count and example IDs. Any `critical` or `high`
   row here explains a `FAIL`.
3. Business anomalies by dataset and severity, with example IDs to look up in Silver or in
   `gold.invoice_exceptions`.

`metadata.data_quality_results` keeps every run's results, so trends can be compared across runs by
`execution_id`.

## Limitations

* Business checks find **candidates**. A duplicate candidate can be a legitimate second invoice;
  an IBAN change can be a genuine bank change. Review and automation come in Stages 5 and 6.
* The precision and recall of these checks against the planted errors are deliberately not measured
  in Stage 2: the ground-truth labels are reserved for a later, controlled evaluation and are never
  read by the pipeline (ADR-014, ADR-024).
* The expected VAT rate rule is simplified (no reduced-rate goods beyond catering, no place-of-supply
  logic).
* VAT ID validation checks format and, for Germany, the check digit. It does not query VIES.
* Thresholds (approval SLA, price tolerance) are parameters, not learned values.
