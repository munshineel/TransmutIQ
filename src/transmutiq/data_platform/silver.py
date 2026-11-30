"""Silver layer: execute the SQL standardisation files and define the Silver quality checks.

The transformations themselves are SQL (``sql/silver/*.sql``). Python only
orchestrates them and builds the catalogue of quality checks, most of which are
generated from the Stage 1 source contract (``data/raw/manifest.json``) and the
existing Pydantic models (allowed values of every enum column).
"""

from __future__ import annotations

import typing
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from transmutiq.config.logging_config import get_logger
from transmutiq.data_generation.stage1.models import OPERATIONAL_ENTITIES
from transmutiq.data_platform.database import Database, sql_files
from transmutiq.data_platform.ingestion import SourceFile
from transmutiq.data_platform.quality import CheckCategory, QualityCheck, Severity

logger = get_logger(__name__)

# Primary key of every Silver entity table (first identifier column of the Stage 1 schema).
PRIMARY_KEYS: dict[str, str] = {
    "company": "company_id",
    "departments": "department_id",
    "employees": "employee_id",
    "suppliers": "supplier_id",
    "supplier_master_records": "master_record_id",
    "purchase_orders": "po_id",
    "purchase_order_line_items": "po_line_id",
    "goods_receipts": "gr_id",
    "goods_receipt_line_items": "gr_line_id",
    "invoices": "invoice_id",
    "invoice_line_items": "line_id",
    "approvals": "approval_id",
    "payments": "payment_id",
    "emails": "email_id",
    "support_tickets": "ticket_id",
    "process_events": "event_id",
}
DERIVED_TABLES: tuple[str, ...] = ("invoice_validation",)

# Source columns renamed in Silver (``timestamp`` is a reserved word in most SQL dialects).
COLUMN_RENAMES: dict[str, dict[str, str]] = {
    "emails": {"timestamp": "sent_at"},
    "process_events": {"timestamp": "event_timestamp"},
}

DEFAULT_PARAMETERS: dict[str, object] = {
    "approval_sla_days": 5,       # NordWerk approval SLA (working assumption shared with Stage 1)
    "price_tolerance": 0.02,      # relative unit-price tolerance against the PO
}


def silver_column(table: str, source_column: str) -> str:
    return COLUMN_RENAMES.get(table, {}).get(source_column, source_column)


def run_silver(db: Database, sql_dir: Path, parameters: dict[str, object] | None = None) -> list[str]:
    """Execute every Silver SQL file in order; return the Silver tables that exist afterwards."""
    db.set_variables({**DEFAULT_PARAMETERS, **(parameters or {})})
    for path in sql_files(sql_dir):
        logger.info("silver: executing %s", path.name)
        db.execute_sql_file(path)
    tables = db.list_tables("silver")
    logger.info("silver: %d tables built", len(tables))
    return tables


# ---------------------------------------------------------------------------
# Check catalogue
# ---------------------------------------------------------------------------
def _enum_domains() -> dict[str, dict[str, list[str]]]:
    """Allowed values for every enum-typed column, taken from the Stage 1 Pydantic models."""
    out: dict[str, dict[str, list[str]]] = {}
    for table, model in OPERATIONAL_ENTITIES.items():
        for field_name, info in model.model_fields.items():
            for arg in typing.get_args(info.annotation) or (info.annotation,):
                if isinstance(arg, type) and issubclass(arg, Enum):
                    out.setdefault(table, {})[field_name] = [str(e.value) for e in arg]
    return out


def _sql_list(values: list[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


@dataclass(frozen=True)
class Reference:
    child: str
    column: str
    parent: str
    parent_column: str


# Hard references maintained by NordWerk's own systems: a break is a technical defect.
# Soft references printed by suppliers (PO number, delivery note) are business checks instead.
HARD_REFERENCES: tuple[Reference, ...] = (
    Reference("departments", "head_employee_id", "employees", "employee_id"),
    Reference("employees", "department_id", "departments", "department_id"),
    Reference("employees", "manager_id", "employees", "employee_id"),
    Reference("supplier_master_records", "supplier_id", "suppliers", "supplier_id"),
    Reference("purchase_orders", "supplier_id", "suppliers", "supplier_id"),
    Reference("purchase_orders", "buyer_employee_id", "employees", "employee_id"),
    Reference("purchase_orders", "requester_employee_id", "employees", "employee_id"),
    Reference("purchase_orders", "department_id", "departments", "department_id"),
    Reference("purchase_order_line_items", "po_id", "purchase_orders", "po_id"),
    Reference("goods_receipts", "po_id", "purchase_orders", "po_id"),
    Reference("goods_receipts", "supplier_id", "suppliers", "supplier_id"),
    Reference("goods_receipts", "receiving_employee_id", "employees", "employee_id"),
    Reference("goods_receipt_line_items", "gr_id", "goods_receipts", "gr_id"),
    Reference("goods_receipt_line_items", "po_line_id", "purchase_order_line_items", "po_line_id"),
    Reference("invoices", "supplier_id", "suppliers", "supplier_id"),
    Reference("invoice_line_items", "invoice_id", "invoices", "invoice_id"),
    Reference("approvals", "invoice_id", "invoices", "invoice_id"),
    Reference("approvals", "employee_id", "employees", "employee_id"),
    Reference("approvals", "escalated_to_employee_id", "employees", "employee_id"),
    Reference("payments", "invoice_id", "invoices", "invoice_id"),
    Reference("payments", "supplier_id", "suppliers", "supplier_id"),
    Reference("emails", "department_id", "departments", "department_id"),
    Reference("emails", "related_supplier_id", "suppliers", "supplier_id"),
    Reference("emails", "related_invoice_id", "invoices", "invoice_id"),
    Reference("support_tickets", "department_id", "departments", "department_id"),
    Reference("support_tickets", "assigned_employee_id", "employees", "employee_id"),
    Reference("support_tickets", "related_invoice_id", "invoices", "invoice_id"),
    Reference("support_tickets", "related_supplier_id", "suppliers", "supplier_id"),
    Reference("process_events", "invoice_id", "invoices", "invoice_id"),
    Reference("process_events", "employee_id", "employees", "employee_id"),
    Reference("process_events", "department_id", "departments", "department_id"),
    Reference("process_events", "supplier_id", "suppliers", "supplier_id"),
)

T = CheckCategory.TECHNICAL_DEFECT
B = CheckCategory.BUSINESS_ANOMALY


def _check(table: str, name: str, category: CheckCategory, severity: Severity, description: str,
           sql: str) -> QualityCheck:
    return QualityCheck(check_id=f"silver.{table}.{name}", layer="silver", dataset=f"silver.{table}", name=name,
                        category=category, severity=severity, description=description, sql=sql)


def technical_checks(sources: list[SourceFile]) -> list[QualityCheck]:
    """Structural checks generated from the source contract. Expected result: zero findings."""
    domains = _enum_domains()
    checks: list[QualityCheck] = []
    for src in sources:
        table = src.dataset
        pk = PRIMARY_KEYS.get(table)
        if pk is None:
            continue
        checks.append(_check(table, "row_count_matches_bronze", T, Severity.CRITICAL,
                             "Silver keeps every Bronze record (no record is removed or duplicated)",
                             f"SELECT 'bronze=' || (SELECT count(*) FROM bronze.{table}) || '; silver=' || "
                             f"(SELECT count(*) FROM silver.{table}) WHERE (SELECT count(*) FROM bronze.{table}) "
                             f"<> (SELECT count(*) FROM silver.{table})"))
        checks.append(_check(table, "bronze_lineage", T, Severity.CRITICAL,
                             "Every Silver record traces back to exactly one Bronze record (_bronze_row_id)",
                             f"SELECT coalesce(CAST(s._bronze_row_id AS VARCHAR), 'NULL') FROM silver.{table} s "
                             f"LEFT JOIN bronze.{table} b ON b._source_row_number = s._bronze_row_id "
                             f"WHERE b._source_row_number IS NULL OR s._bronze_row_id IN (SELECT _bronze_row_id "
                             f"FROM silver.{table} GROUP BY 1 HAVING count(*) > 1)"))
        checks.append(_check(table, "primary_key_unique", T, Severity.CRITICAL,
                             f"{pk} is unique and not null",
                             f"SELECT coalesce({pk}, 'NULL') FROM silver.{table} GROUP BY {pk} "
                             f"HAVING count(*) > 1 OR {pk} IS NULL"))
        required = [silver_column(table, c.name) for c in src.columns if not c.nullable]
        if required:
            cond = " OR ".join(f'"{c}" IS NULL' for c in required)
            cases = " || ".join(f"CASE WHEN \"{c}\" IS NULL THEN ':{c}' ELSE '' END" for c in required)
            checks.append(_check(table, "required_values_present", T, Severity.HIGH,
                                 "Columns declared non-nullable in the Stage 1 schema have a value",
                                 f"SELECT coalesce(CAST({pk} AS VARCHAR), 'NULL') || {cases} "
                                 f"FROM silver.{table} WHERE {cond}"))
        typed = [c for c in src.columns if c.logical_type not in ("string", "string(enum)")]
        if typed:
            conds = " OR ".join(
                f"(b.\"{c.name}\" IS NOT NULL AND trim(CAST(b.\"{c.name}\" AS VARCHAR)) <> '' "
                f"AND s.\"{silver_column(table, c.name)}\" IS NULL)" for c in typed)
            checks.append(_check(table, "type_cast_failures", T, Severity.HIGH,
                                 "Every non-empty Bronze value converts to its Silver data type "
                                 "(dates, timestamps, decimals, integers, booleans)",
                                 f"SELECT coalesce(s.{pk}, 'NULL') FROM silver.{table} s JOIN bronze.{table} b "
                                 f"ON b._source_row_number = s._bronze_row_id WHERE {conds}"))
        for column, values in domains.get(table, {}).items():
            col = silver_column(table, column)
            checks.append(_check(table, f"domain_{col}", T, Severity.HIGH,
                                 f"{col} holds one of the values allowed by the Stage 1 model",
                                 f"SELECT {pk} FROM silver.{table} WHERE \"{col}\" IS NOT NULL "
                                 f"AND \"{col}\" NOT IN ({_sql_list(values)})"))

    for ref in HARD_REFERENCES:
        pk = PRIMARY_KEYS[ref.child]
        checks.append(_check(ref.child, f"fk_{ref.column}", T, Severity.HIGH,
                             f"{ref.child}.{ref.column} references an existing {ref.parent}.{ref.parent_column}",
                             f"SELECT c.{pk} FROM silver.{ref.child} c LEFT JOIN silver.{ref.parent} p "
                             f"ON p.{ref.parent_column} = c.{ref.column} "
                             f"WHERE c.{ref.column} IS NOT NULL AND p.{ref.parent_column} IS NULL"))

    checks += [
        _check("purchase_orders", "po_number_unique", T, Severity.HIGH, "PO numbers are unique",
               "SELECT po_number FROM silver.purchase_orders GROUP BY po_number HAVING count(*) > 1"),
        _check("goods_receipts", "gr_number_unique", T, Severity.HIGH, "Goods receipt numbers are unique",
               "SELECT gr_number FROM silver.goods_receipts GROUP BY gr_number HAVING count(*) > 1"),
        _check("invoice_line_items", "line_number_unique", T, Severity.HIGH,
               "Line numbers are unique within an invoice",
               "SELECT invoice_id || '#' || line_number FROM silver.invoice_line_items "
               "GROUP BY invoice_id, line_number HAVING count(*) > 1"),
        _check("invoices", "has_line_items", T, Severity.MEDIUM, "Every invoice has at least one line item",
               "SELECT i.invoice_id FROM silver.invoices i WHERE NOT EXISTS "
               "(SELECT 1 FROM silver.invoice_line_items l WHERE l.invoice_id = i.invoice_id)"),
        _check("invoices", "has_process_case", T, Severity.MEDIUM, "Every invoice has a process case",
               "SELECT i.invoice_id FROM silver.invoices i WHERE NOT EXISTS "
               "(SELECT 1 FROM silver.process_events e WHERE e.invoice_id = i.invoice_id)"),
        _check("process_events", "case_maps_to_one_invoice", T, Severity.HIGH,
               "Each case id belongs to exactly one invoice and each invoice to exactly one case",
               "SELECT case_id FROM silver.process_events GROUP BY case_id HAVING count(DISTINCT invoice_id) > 1 "
               "UNION ALL SELECT invoice_id FROM silver.process_events GROUP BY invoice_id "
               "HAVING count(DISTINCT case_id) > 1"),
        _check("process_events", "exception_without_category", T, Severity.MEDIUM,
               "'Exception detected' events carry an exception category",
               "SELECT event_id FROM silver.process_events WHERE dq_exception_without_category"),
        _check("process_events", "event_after_snapshot", T, Severity.HIGH,
               "No event is later than the data snapshot",
               "SELECT event_id FROM silver.process_events WHERE dq_after_snapshot"),
        _check("approvals", "decided_before_assigned", T, Severity.HIGH,
               "Approval decisions are not earlier than the assignment",
               "SELECT approval_id FROM silver.approvals WHERE dq_decided_before_assigned"),
        _check("approvals", "outcome_inconsistent", T, Severity.MEDIUM,
               "Pending approvals have no decision time; decided approvals are not 'pending'",
               "SELECT approval_id FROM silver.approvals WHERE dq_outcome_inconsistent"),
        _check("support_tickets", "closed_before_created", T, Severity.MEDIUM,
               "Tickets are not closed before they were created",
               "SELECT ticket_id FROM silver.support_tickets WHERE dq_closed_before_created"),
        _check("invoice_validation", "grain_one_row_per_invoice", T, Severity.CRITICAL,
               "invoice_validation has exactly one row per invoice",
               "SELECT coalesce(i.invoice_id, v.invoice_id) FROM silver.invoices i "
               "FULL OUTER JOIN (SELECT invoice_id, count(*) n FROM silver.invoice_validation GROUP BY 1) v "
               "ON v.invoice_id = i.invoice_id WHERE i.invoice_id IS NULL OR v.invoice_id IS NULL OR v.n <> 1"),
    ]
    return checks


# (table, flag column, check name, severity, description)
_BUSINESS_FLAGS: tuple[tuple[str, str, str, Severity, str], ...] = (
    # Supplier and vendor master
    ("suppliers", "dq_vat_id_format_invalid", "vat_id_format_invalid", Severity.MEDIUM,
     "Registered VAT ID does not match its country's format (German IDs: incl. check digit)"),
    ("suppliers", "dq_vat_id_country_mismatch", "vat_id_country_mismatch", Severity.LOW,
     "VAT ID country prefix differs from the supplier's country"),
    ("suppliers", "dq_iban_invalid", "iban_invalid", Severity.HIGH, "Registered IBAN fails length or mod-97 check"),
    ("suppliers", "dq_not_active", "supplier_not_active", Severity.INFO, "Supplier status is inactive or blocked"),
    ("supplier_master_records", "dq_missing_vat_id", "missing_vat_id", Severity.MEDIUM, "Vendor master has no VAT ID"),
    ("supplier_master_records", "dq_missing_iban", "missing_iban", Severity.HIGH, "Vendor master has no IBAN"),
    ("supplier_master_records", "dq_missing_payment_terms", "missing_payment_terms", Severity.MEDIUM,
     "Vendor master has no payment terms"),
    ("supplier_master_records", "dq_missing_bic", "missing_bic", Severity.MEDIUM,
     "Foreign vendor master record has no BIC"),
    ("supplier_master_records", "dq_iban_invalid", "iban_invalid", Severity.HIGH,
     "Vendor master IBAN fails length or mod-97 check"),
    ("supplier_master_records", "dq_iban_differs_from_supplier", "iban_differs_from_supplier", Severity.HIGH,
     "Valid vendor master IBAN differs from the IBAN registered at onboarding (possible unverified bank change)"),
    ("supplier_master_records", "dq_name_differs_from_supplier", "name_differs_from_supplier", Severity.LOW,
     "Vendor master legal name differs from the registered supplier"),
    ("supplier_master_records", "dq_vat_id_differs_from_supplier", "vat_id_differs_from_supplier", Severity.MEDIUM,
     "Vendor master VAT ID differs from the registered supplier"),
    ("supplier_master_records", "dq_payment_block", "payment_block", Severity.INFO, "Vendor is payment-blocked"),
    # Invoice header (intra-record)
    ("invoices", "dq_vat_amount_mismatch", "vat_amount_mismatch", Severity.HIGH,
     "VAT amount differs from round(net amount x VAT rate, 2)"),
    ("invoices", "dq_gross_amount_mismatch", "gross_amount_mismatch", Severity.HIGH,
     "Gross amount differs from net + VAT"),
    ("invoices", "dq_missing_po_reference", "missing_po_reference", Severity.MEDIUM, "Invoice has no PO reference"),
    ("invoices", "dq_missing_vat_id", "missing_vat_id", Severity.LOW, "Invoice shows no supplier VAT ID"),
    ("invoices", "dq_vat_id_format_invalid", "vat_id_format_invalid", Severity.MEDIUM,
     "Supplier VAT ID on the invoice does not match its country's format"),
    ("invoices", "dq_iban_invalid", "iban_invalid", Severity.HIGH, "IBAN on the invoice fails length or mod-97 check"),
    ("invoices", "dq_due_before_invoice_date", "due_before_invoice_date", Severity.MEDIUM,
     "Due date is before the invoice date"),
    ("invoices", "dq_received_before_invoice_date", "received_before_invoice_date", Severity.LOW,
     "Invoice was received before its invoice date"),
    ("invoices", "dq_non_positive_amount", "non_positive_amount", Severity.MEDIUM, "Net or gross amount is not positive"),
    ("invoice_line_items", "dq_net_amount_mismatch", "net_amount_mismatch", Severity.HIGH,
     "Line net amount differs from round(quantity x unit price, 2)"),
    ("invoice_line_items", "dq_vat_amount_mismatch", "vat_amount_mismatch", Severity.HIGH,
     "Line VAT amount differs from round(line net x VAT rate, 2)"),
    ("invoice_line_items", "dq_gross_amount_mismatch", "gross_amount_mismatch", Severity.HIGH,
     "Line gross amount differs from line net + VAT"),
    # Invoice cross-table checks
    ("invoice_validation", "flag_supplier_unknown", "supplier_unknown", Severity.CRITICAL,
     "Invoice supplier is not a registered supplier"),
    ("invoice_validation", "flag_supplier_not_active", "supplier_not_active", Severity.HIGH,
     "Invoice from an inactive or blocked supplier"),
    ("invoice_validation", "flag_supplier_master_incomplete", "supplier_master_incomplete", Severity.MEDIUM,
     "Invoice supplier's vendor master record is incomplete"),
    ("invoice_validation", "flag_supplier_name_mismatch", "supplier_name_mismatch", Severity.MEDIUM,
     "Supplier name on the invoice differs from the vendor master"),
    ("invoice_validation", "flag_vat_id_mismatch", "vat_id_mismatch", Severity.HIGH,
     "Supplier VAT ID on the invoice differs from the vendor master"),
    ("invoice_validation", "flag_iban_mismatch_master", "iban_mismatch_master", Severity.HIGH,
     "Valid IBAN on the invoice differs from the valid vendor master IBAN"),
    ("invoice_validation", "flag_vat_rate_unexpected", "vat_rate_unexpected", Severity.HIGH,
     "Header or line VAT rate differs from the expected rate (DE: 19 %, 7 % for catering; foreign: 0 %)"),
    ("invoice_validation", "flag_line_total_mismatch", "line_total_mismatch", Severity.HIGH,
     "Invoice net amount differs from the sum of its line net amounts"),
    ("invoice_validation", "flag_line_arithmetic_error", "line_arithmetic_error", Severity.HIGH,
     "At least one invoice line has an arithmetic error"),
    ("invoice_validation", "flag_currency_differs_from_supplier", "currency_differs_from_supplier", Severity.MEDIUM,
     "Invoice currency differs from the supplier's currency"),
    ("invoice_validation", "flag_currency_differs_from_po", "currency_differs_from_po", Severity.MEDIUM,
     "Invoice currency differs from the referenced PO's currency"),
    ("invoice_validation", "flag_po_not_found", "po_not_found", Severity.HIGH,
     "PO reference does not match any purchase order"),
    ("invoice_validation", "flag_po_supplier_mismatch", "po_supplier_mismatch", Severity.HIGH,
     "Referenced PO belongs to a different supplier"),
    ("invoice_validation", "flag_price_variance", "price_variance", Severity.HIGH,
     "Invoice unit price outside the PO unit price +/- tolerance"),
    ("invoice_validation", "flag_line_without_po_line", "line_without_po_line", Severity.MEDIUM,
     "Invoice line has no matching PO line (e.g. unordered surcharge)"),
    ("invoice_validation", "flag_po_overbilled", "po_overbilled", Severity.MEDIUM,
     "Invoice pushes the running invoiced net amount of its PO above the PO net amount + tolerance"),
    ("invoice_validation", "flag_goods_receipt_missing", "goods_receipt_missing", Severity.HIGH,
     "Goods PO invoice whose delivery has no goods receipt"),
    ("invoice_validation", "flag_quantity_exceeds_accepted", "quantity_exceeds_accepted", Severity.HIGH,
     "Invoiced quantity exceeds the accepted goods receipt quantity"),
    ("invoice_validation", "flag_partial_delivery", "partial_delivery", Severity.INFO,
     "Billed delivery was a partial delivery of the PO line (informational)"),
    ("invoice_validation", "flag_duplicate_candidate", "duplicate_candidate", Severity.CRITICAL,
     "Earlier invoice of the same supplier with the same normalised number, or same gross amount and date"),
    ("invoice_validation", "flag_overdue", "overdue", Severity.MEDIUM,
     "Paid after the due date, or unpaid and past due at the snapshot"),
    ("invoice_validation", "flag_approval_sla_breached", "approval_sla_breached", Severity.MEDIUM,
     "At least one approval step exceeded the approval SLA"),
    ("invoice_validation", "flag_approval_status_inconsistent", "approval_status_inconsistent", Severity.MEDIUM,
     "Invoice approval status does not agree with its approval records"),
    ("invoice_validation", "flag_payment_status_inconsistent", "payment_status_inconsistent", Severity.MEDIUM,
     "Invoice payment status does not agree with its payment records"),
    # Procurement
    ("purchase_order_line_items", "dq_line_arithmetic_error", "line_arithmetic_error", Severity.MEDIUM,
     "PO line amounts do not add up"),
    ("goods_receipts", "dq_quantity_inconsistent", "quantity_inconsistent", Severity.MEDIUM,
     "Received quantity differs from accepted + rejected"),
    ("goods_receipts", "dq_supplier_differs_from_po", "supplier_differs_from_po", Severity.HIGH,
     "Goods receipt supplier differs from the PO supplier"),
    ("goods_receipts", "dq_has_rejections", "has_rejections", Severity.INFO, "Goods receipt with rejected quantity"),
    ("goods_receipt_line_items", "dq_quantity_inconsistent", "quantity_inconsistent", Severity.MEDIUM,
     "Received quantity differs from accepted + rejected"),
    ("goods_receipt_line_items", "dq_partial_delivery", "partial_delivery", Severity.INFO,
     "Receipt line delivered less than the PO line quantity"),
    # Approvals and payments
    ("approvals", "dq_sla_breached", "sla_breached", Severity.MEDIUM,
     "Approval step open longer than the SLA (decided late, or still pending at the snapshot)"),
    ("approvals", "is_pending", "pending", Severity.INFO, "Approval step still pending at the snapshot"),
    ("payments", "dq_duplicate_payment_reference", "duplicate_payment_reference", Severity.HIGH,
     "Payment reference already used by an earlier payment"),
    ("payments", "dq_iban_invalid", "iban_invalid", Severity.HIGH, "Payment IBAN fails length or mod-97 check"),
    ("payments", "dq_iban_differs_from_master", "iban_differs_from_master", Severity.HIGH,
     "Payment IBAN differs from the vendor master IBAN"),
    ("payments", "dq_returned", "returned", Severity.MEDIUM, "Payment was returned by the (simulated) bank"),
    ("payments", "dq_amount_differs_from_invoice", "amount_differs_from_invoice", Severity.HIGH,
     "Amount paid + discount differs from the invoice gross amount"),
    ("payments", "dq_supplier_differs_from_invoice", "supplier_differs_from_invoice", Severity.HIGH,
     "Payment supplier differs from the invoice supplier"),
    ("payments", "dq_currency_differs_from_invoice", "currency_differs_from_invoice", Severity.HIGH,
     "Payment currency differs from the invoice currency"),
    ("payments", "dq_paid_before_scheduled", "paid_before_scheduled", Severity.LOW,
     "Payment date is before the scheduled date"),
    # Process events
    ("process_events", "dq_supplier_differs_from_invoice", "supplier_differs_from_invoice", Severity.MEDIUM,
     "Event supplier differs from the invoice supplier"),
)


def business_checks() -> list[QualityCheck]:
    """Business-anomaly checks over the Silver flags. Findings are expected and never block."""
    checks: list[QualityCheck] = []
    for table, flag, name, severity, description in _BUSINESS_FLAGS:
        pk = "invoice_id" if table == "invoice_validation" else PRIMARY_KEYS[table]
        checks.append(_check(table, name, B, severity, description,
                             f"SELECT {pk} FROM silver.{table} WHERE {flag}"))
    checks += [
        _check("process_events", "rework_case", B, Severity.LOW,
               "Case in which 'Invoice validated' occurs more than once (rework loop)",
               "SELECT case_id FROM silver.process_events WHERE activity = 'Invoice validated' "
               "AND activity_occurrence > 1"),
        _check("process_events", "exception_event", B, Severity.INFO,
               "Case with at least one 'Exception detected' event",
               "SELECT case_id FROM silver.process_events WHERE activity = 'Exception detected'"),
        _check("invoices", "on_hold", B, Severity.INFO, "Invoice on hold at the snapshot",
               "SELECT invoice_id FROM silver.invoices WHERE processing_status = 'on_hold'"),
    ]
    return checks


def silver_checks(sources: list[SourceFile]) -> list[QualityCheck]:
    return technical_checks(sources) + business_checks()
