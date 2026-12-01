"""Read-only access to the operational data the agent needs (Stage 2 Silver tables in DuckDB).

Every statement is a constant SQL string defined in this module; values are passed as bound parameters.
No SQL is ever built from invoice content or LLM output. The connection is opened ``read_only`` when the
agent only reads; Stage 6 tables are written through :mod:`transmutiq.agents.store` instead.

For batch runs the reference tables are loaded once into memory (a few thousand rows) and indexed;
single lookups use parameterised queries.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import duckdb

Row = dict[str, Any]

#: Constant queries (no string formatting anywhere). Keys are referenced by name only.
QUERIES: dict[str, str] = {
    "company": "SELECT company_id, legal_name, vat_id, snapshot_date FROM silver.company LIMIT 1",
    "suppliers": (
        "SELECT supplier_id, legal_name, trading_name, legal_form, is_domestic, vat_id, iban, bic, currency, "
        "payment_terms_code, payment_terms_days, category, status, contact_name, contact_email, "
        "preferred_language, street, postal_code, city, country, created_date FROM silver.suppliers"),
    "masters": (
        "SELECT master_record_id, supplier_id, vendor_account, legal_name, vat_id, iban, bic, bank_name, currency, "
        "payment_terms_code, payment_method, payment_block, created_date, last_changed_date, last_changed_by, "
        "street, postal_code, city, country FROM silver.supplier_master_records"),
    "purchase_orders": (
        "SELECT po_id, po_number, supplier_id, po_type, order_date, expected_delivery_date, status, currency, "
        "net_amount, vat_amount, gross_amount, payment_terms_code FROM silver.purchase_orders"),
    "po_lines": (
        "SELECT po_line_id, po_id, line_number, material_number, description, quantity, unit, unit_price, "
        "net_amount, vat_rate, vat_amount, gross_amount FROM silver.purchase_order_line_items"),
    "goods_receipts": (
        "SELECT gr_id, gr_number, po_id, supplier_id, delivery_note_number, receipt_date, posting_date, "
        "inspection_status, total_received_quantity, total_accepted_quantity, total_rejected_quantity "
        "FROM silver.goods_receipts"),
    "gr_lines": (
        "SELECT gr_line_id, gr_id, po_line_id, line_number, unit, received_quantity, accepted_quantity, "
        "rejected_quantity FROM silver.goods_receipt_line_items"),
    "invoices": (
        "SELECT invoice_id, invoice_number, invoice_number_normalized, supplier_id, invoice_date, received_date, "
        "due_date, currency, net_amount, vat_rate, vat_amount, gross_amount, po_reference, delivery_note_reference, "
        "supplier_name_on_invoice, supplier_vat_id_on_invoice, supplier_iban_on_invoice, payment_terms_code, "
        "invoice_format, language, processing_status, approval_status, payment_status "
        "FROM silver.invoices ORDER BY received_date, invoice_id"),
    "invoice_lines": (
        "SELECT line_id, invoice_id, po_line_number, line_number, description, quantity, unit, unit_price, "
        "net_amount, vat_rate, vat_amount, gross_amount FROM silver.invoice_line_items "
        "ORDER BY invoice_id, line_number"),
    "payments": (
        "SELECT payment_id, invoice_id, supplier_id, payment_run_id, payment_reference, scheduled_date, "
        "payment_date, amount, discount_amount, currency, status, iban_used FROM silver.payments "
        "ORDER BY scheduled_date, payment_id"),
    "approvals": (
        "SELECT approval_id, invoice_id, employee_id, approval_role, approval_level, step_number, assigned_at, "
        "decided_at, outcome, escalation_status FROM silver.approvals ORDER BY invoice_id, step_number"),
    "invoice_by_id": (
        "SELECT invoice_id, invoice_number, supplier_id, invoice_date, received_date, currency, gross_amount "
        "FROM silver.invoices WHERE invoice_id = ?"),
}

REQUIRED_TABLES = ("suppliers", "supplier_master_records", "purchase_orders", "purchase_order_line_items",
                   "goods_receipts", "goods_receipt_line_items", "invoices", "invoice_line_items", "payments",
                   "approvals", "company")


class RepositoryError(RuntimeError):
    """The operational warehouse is missing or incomplete (run the Stage 2 pipeline first)."""


def _rows(con: duckdb.DuckDBPyConnection, key: str, params: list[Any] | None = None) -> list[Row]:
    cur = con.execute(QUERIES[key], params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


_LEGAL_NOISE = re.compile(r"[^0-9a-z& ]+")


def normalize_name(name: str | None) -> str:
    """Case-, accent- and punctuation-insensitive comparison key (legal forms are kept: they matter)."""
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    text = text.replace("+", "&")
    text = _LEGAL_NOISE.sub(" ", text)
    return " ".join(text.split())


def vat_key(value: str | None) -> str:
    return re.sub(r"[\s.\-]", "", value or "").upper()


def iban_key(value: str | None) -> str:
    return re.sub(r"\s", "", value or "").upper()


def invoice_number_key(value: str | None) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", value or "").upper()


@dataclass
class ReferenceData:
    """In-memory, indexed snapshot of the operational tables (read once per run)."""

    snapshot_date: date | None
    company: Row
    suppliers: dict[str, Row]
    masters: dict[str, Row]
    purchase_orders: dict[str, Row]
    pos_by_number: dict[str, list[Row]]
    po_lines: dict[str, dict[int, Row]]
    goods_receipts: dict[str, list[Row]]
    gr_lines: dict[str, list[Row]]
    invoices: list[Row]
    invoices_by_id: dict[str, Row]
    invoices_by_supplier: dict[str, list[Row]]
    invoice_lines: dict[str, list[Row]]
    payments_by_invoice: dict[str, list[Row]]
    payments: list[Row]
    approvals_by_invoice: dict[str, list[Row]]
    by_vat: dict[str, set[str]] = field(default_factory=dict)
    by_iban: dict[str, set[str]] = field(default_factory=dict)
    by_name: dict[str, set[str]] = field(default_factory=dict)

    def supplier_invoices_before(self, supplier_id: str, key: tuple[date, str] | None) -> list[Row]:
        rows = self.invoices_by_supplier.get(supplier_id, [])
        if key is None:
            return list(rows)
        return [r for r in rows if (r["received_date"], r["invoice_id"]) < key]


def open_read_only(db_path: Path) -> duckdb.DuckDBPyConnection:
    if not Path(db_path).exists():
        raise RepositoryError(f"DuckDB warehouse not found: {db_path}. Run scripts/run_data_pipeline.py first.")
    return duckdb.connect(str(db_path), read_only=True)


def check_tables(con: duckdb.DuckDBPyConnection) -> None:
    present = {r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'silver'").fetchall()}
    missing = [t for t in REQUIRED_TABLES if t not in present]
    if missing:
        raise RepositoryError(f"silver tables missing: {missing}. Run scripts/run_data_pipeline.py --full-refresh.")


def load_reference_data(con: duckdb.DuckDBPyConnection) -> ReferenceData:
    check_tables(con)
    company_rows = _rows(con, "company")
    company = company_rows[0] if company_rows else {}
    suppliers = {r["supplier_id"]: r for r in _rows(con, "suppliers")}
    masters = {r["supplier_id"]: r for r in _rows(con, "masters")}
    pos = {r["po_id"]: r for r in _rows(con, "purchase_orders")}
    pos_by_number: dict[str, list[Row]] = defaultdict(list)
    for r in pos.values():
        pos_by_number[str(r["po_number"]).strip()].append(r)
    po_lines: dict[str, dict[int, Row]] = defaultdict(dict)
    for r in _rows(con, "po_lines"):
        po_lines[r["po_id"]][int(r["line_number"])] = r
    grs: dict[str, list[Row]] = defaultdict(list)
    for r in sorted(_rows(con, "goods_receipts"), key=lambda x: (x["receipt_date"], x["gr_id"])):
        grs[r["po_id"]].append(r)
    gr_lines: dict[str, list[Row]] = defaultdict(list)
    for r in _rows(con, "gr_lines"):
        gr_lines[r["gr_id"]].append(r)
    invoices = _rows(con, "invoices")
    by_supplier: dict[str, list[Row]] = defaultdict(list)
    for r in invoices:
        by_supplier[r["supplier_id"]].append(r)
    inv_lines: dict[str, list[Row]] = defaultdict(list)
    for r in _rows(con, "invoice_lines"):
        inv_lines[r["invoice_id"]].append(r)
    payments = _rows(con, "payments")
    pay_by_inv: dict[str, list[Row]] = defaultdict(list)
    for r in payments:
        pay_by_inv[r["invoice_id"]].append(r)
    appr: dict[str, list[Row]] = defaultdict(list)
    for r in _rows(con, "approvals"):
        appr[r["invoice_id"]].append(r)
    ref = ReferenceData(
        snapshot_date=company.get("snapshot_date"), company=company, suppliers=suppliers, masters=masters,
        purchase_orders=pos, pos_by_number=dict(pos_by_number), po_lines=dict(po_lines), goods_receipts=dict(grs),
        gr_lines=dict(gr_lines), invoices=invoices, invoices_by_id={r["invoice_id"]: r for r in invoices},
        invoices_by_supplier=dict(by_supplier), invoice_lines=dict(inv_lines), payments_by_invoice=dict(pay_by_inv),
        payments=payments, approvals_by_invoice=dict(appr),
    )
    _build_identity_index(ref)
    return ref


def _build_identity_index(ref: ReferenceData) -> None:
    by_vat: dict[str, set[str]] = defaultdict(set)
    by_iban: dict[str, set[str]] = defaultdict(set)
    by_name: dict[str, set[str]] = defaultdict(set)
    for sid, s in ref.suppliers.items():
        m = ref.masters.get(sid, {})
        for v in (s.get("vat_id"), m.get("vat_id")):
            if vat_key(v):
                by_vat[vat_key(v)].add(sid)
        for v in (s.get("iban"), m.get("iban")):
            if iban_key(v):
                by_iban[iban_key(v)].add(sid)
        for v in (s.get("legal_name"), s.get("trading_name"), m.get("legal_name")):
            if normalize_name(v):
                by_name[normalize_name(v)].add(sid)
    ref.by_vat, ref.by_iban, ref.by_name = dict(by_vat), dict(by_iban), dict(by_name)


def fetch_invoice_header(con: duckdb.DuckDBPyConnection, invoice_id: str) -> Row | None:
    """Parameterised single-record lookup (used by the CLI and the tests of query safety)."""
    rows = _rows(con, "invoice_by_id", [invoice_id])
    return rows[0] if rows else None
