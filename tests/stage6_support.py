"""Helpers for the Stage 6 tests: a small hand-built reference dataset and invoice-input builders."""

from __future__ import annotations

import random
import shutil
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from transmutiq.agents.config import AgentConfig
from transmutiq.agents.exception_agent import ExceptionAgent
from transmutiq.agents.pipeline import AgentRunOptions, AgentRunResult, run_agent
from transmutiq.agents.repository import ReferenceData, _build_identity_index
from transmutiq.agents.schemas import AgentInvoiceInput, InputSource, InvoiceAssessment, InvoiceLine, field
from transmutiq.config.settings import Settings
from transmutiq.data_generation.stage1.identifiers import iban_with_checksum, make_vat_id

ROOT = Path(__file__).resolve().parents[1]
D = Decimal
SNAPSHOT = date(2026, 6, 30)
PROCESSED_AT = datetime(2026, 7, 1, 8, 0, 0)

_rng = random.Random(6)
IBAN_1 = iban_with_checksum("DE", "37040044" + "0532013000")
IBAN_1_NEW = iban_with_checksum("DE", "50010517" + "5407324931")
IBAN_2 = iban_with_checksum("DE", "10010010" + "0123456789")
IBAN_AT = iban_with_checksum("AT", "19043" + "00234573201")
VAT_1 = make_vat_id(_rng, "DE")
VAT_2 = make_vat_id(_rng, "DE")
VAT_AT = make_vat_id(_rng, "AT")


def supplier(sid: str, name: str, *, country: str = "DE", vat: str | None = None, iban: str | None = None,
             category: str = "components", status: str = "active", currency: str = "EUR") -> dict[str, Any]:
    return {"supplier_id": sid, "legal_name": name, "trading_name": None, "legal_form": name.split()[-1],
            "is_domestic": country == "DE", "vat_id": vat, "iban": iban, "bic": ("COBADEFFXXX" if country == "DE"
                                                                             else "BKAUATWWXXX"),
            "currency": currency, "payment_terms_code": "NET30", "payment_terms_days": 30, "category": category,
            "status": status, "contact_name": "Erika Muster", "contact_email": "ap@example.invalid",
            "preferred_language": "de", "street": "Hauptstraße 1", "postal_code": "10115", "city": "Berlin",
            "country": country, "created_date": date(2024, 1, 1)}


def master(s: dict[str, Any], **over: Any) -> dict[str, Any]:
    row = {"master_record_id": "SMR-" + s["supplier_id"][4:], "supplier_id": s["supplier_id"], "vendor_account": "7001",
           "legal_name": s["legal_name"], "vat_id": s["vat_id"], "iban": s["iban"], "bic": s["bic"], "bank_name": "Bank",
           "currency": s["currency"], "payment_terms_code": "NET30", "payment_method": "SEPA", "payment_block": False,
           "created_date": date(2024, 1, 1), "last_changed_date": date(2024, 1, 1), "last_changed_by": "EMP-0001",
           "street": s["street"], "postal_code": s["postal_code"], "city": s["city"], "country": s["country"]}
    row.update(over)
    return row


def recorded(iid: str, sid: str, number: str, inv_date: date, gross: str, *, po: str | None = "4500000001",
             received: date | None = None, status: str = "paid", net: str | None = None) -> dict[str, Any]:
    g = D(gross)
    n = D(net) if net else (g / D("1.19")).quantize(D("0.01"))
    return {"invoice_id": iid, "invoice_number": number, "invoice_number_normalized": number.replace("-", "").upper(),
            "supplier_id": sid, "invoice_date": inv_date, "received_date": received or inv_date, "due_date": inv_date,
            "currency": "EUR", "net_amount": n, "vat_rate": D("0.19"), "vat_amount": g - n, "gross_amount": g,
            "po_reference": po, "delivery_note_reference": None, "supplier_name_on_invoice": None,
            "supplier_vat_id_on_invoice": None, "supplier_iban_on_invoice": None, "payment_terms_code": "NET30",
            "invoice_format": "pdf", "language": "de", "processing_status": status, "approval_status": "approved",
            "payment_status": "paid"}


def make_ref(**changes: Any) -> ReferenceData:
    s1 = supplier("SUP-0001", "Muster Antriebstechnik GmbH", vat=VAT_1, iban=IBAN_1)
    s2 = supplier("SUP-0002", "Kantine Nord GmbH", vat=VAT_2, iban=IBAN_2, category="catering")
    s3 = supplier("SUP-0003", "Alpen Logistik GmbH", country="AT", vat=VAT_AT, iban=IBAN_AT)
    s4 = supplier("SUP-0004", "Ruhend Handels GmbH", vat=make_vat_id(_rng, "DE"),
                  iban=iban_with_checksum("DE", "20050550" + "1234567890"), status="inactive")
    s5 = supplier("SUP-0005", "Gesperrt Bau GmbH", vat=make_vat_id(_rng, "DE"),
                  iban=iban_with_checksum("DE", "30050110" + "1234567890"), status="blocked")
    suppliers = {s["supplier_id"]: s for s in (s1, s2, s3, s4, s5)}
    masters = {sid: master(s) for sid, s in suppliers.items()}
    for sid, over in changes.pop("master_changes", {}).items():
        masters[sid].update(over)
    for sid, over in changes.pop("supplier_changes", {}).items():
        suppliers[sid].update(over)
    pos = {
        "PO-000001": {"po_id": "PO-000001", "po_number": "4500000001", "supplier_id": "SUP-0001", "po_type": "goods",
                      "order_date": date(2026, 5, 1), "expected_delivery_date": date(2026, 5, 20), "status": "open",
                      "currency": "EUR", "net_amount": D("1500.00"), "vat_amount": D("285.00"),
                      "gross_amount": D("1785.00"), "payment_terms_code": "NET30"},
        "PO-000002": {"po_id": "PO-000002", "po_number": "4500000002", "supplier_id": "SUP-0001", "po_type": "services",
                      "order_date": date(2026, 5, 1), "expected_delivery_date": date(2026, 5, 20), "status": "open",
                      "currency": "EUR", "net_amount": D("1000.00"), "vat_amount": D("190.00"),
                      "gross_amount": D("1190.00"), "payment_terms_code": "NET30"},
        "PO-000003": {"po_id": "PO-000003", "po_number": "4500000003", "supplier_id": "SUP-0003", "po_type": "goods",
                      "order_date": date(2026, 5, 1), "expected_delivery_date": date(2026, 5, 20), "status": "open",
                      "currency": "EUR", "net_amount": D("500.00"), "vat_amount": D("0.00"),
                      "gross_amount": D("500.00"), "payment_terms_code": "NET30"},
    }
    pol = lambda po, n, desc, qty, price: {"po_line_id": f"{po}-L{n:02d}", "po_id": po, "line_number": n,  # noqa: E731
                                           "material_number": f"M{n}", "description": desc, "quantity": D(qty),
                                           "unit": "Stk", "unit_price": D(price), "net_amount": D(qty) * D(price),
                                           "vat_rate": D("0.19"), "vat_amount": None, "gross_amount": None}
    po_lines = {"PO-000001": {1: pol("PO-000001", 1, "Kugellager 6204-2RS", "100", "10.00"),
                              2: pol("PO-000001", 2, "Steuerplatine Typ K7", "10", "50.00")},
                "PO-000002": {1: pol("PO-000002", 1, "Wartung Pressenlinie", "1", "1000.00")},
                "PO-000003": {1: pol("PO-000003", 1, "Transportpalette", "50", "10.00")}}
    grs = {"PO-000001": [{"gr_id": "GR-000001", "gr_number": "WE1", "po_id": "PO-000001", "supplier_id": "SUP-0001",
                          "delivery_note_number": "LS-1", "receipt_date": date(2026, 5, 20),
                          "posting_date": date(2026, 5, 20), "inspection_status": "partially_rejected",
                          "total_received_quantity": D("110"), "total_accepted_quantity": D("108"),
                          "total_rejected_quantity": D("2")}],
           "PO-000003": [{"gr_id": "GR-000003", "gr_number": "WE3", "po_id": "PO-000003", "supplier_id": "SUP-0003",
                          "delivery_note_number": "LS-3", "receipt_date": date(2026, 5, 20),
                          "posting_date": date(2026, 5, 20), "inspection_status": "passed",
                          "total_received_quantity": D("50"), "total_accepted_quantity": D("50"),
                          "total_rejected_quantity": D("0")}]}
    grl = lambda gr, pl, rec, acc, rej: {"gr_line_id": f"{gr}-{pl}", "gr_id": gr, "po_line_id": pl,  # noqa: E731
                                         "line_number": 1, "unit": "Stk", "received_quantity": D(rec),
                                         "accepted_quantity": D(acc), "rejected_quantity": D(rej)}
    gr_lines = {"GR-000001": [grl("GR-000001", "PO-000001-L01", "100", "100", "0"),
                              grl("GR-000001", "PO-000001-L02", "10", "8", "2")],
                "GR-000003": [grl("GR-000003", "PO-000003-L01", "50", "50", "0")]}
    invoices = changes.pop("invoices", [recorded("INV-000900", "SUP-0001", "RE-2026-0100", date(2026, 3, 2),
                                                 "595.00", po=None)])
    for gr_id, rows in changes.pop("extra_gr_lines", {}).items():
        gr_lines.setdefault(gr_id, []).extend(rows)
    for po_id, rows in changes.pop("extra_grs", {}).items():
        grs.setdefault(po_id, []).extend(rows)
    payments = changes.pop("payments", [])
    by_supplier: dict[str, list] = {}
    for r in sorted(invoices, key=lambda r: (r["received_date"], r["invoice_id"])):
        by_supplier.setdefault(r["supplier_id"], []).append(r)
    ref = ReferenceData(
        snapshot_date=SNAPSHOT, company={"company_id": "NW", "snapshot_date": SNAPSHOT}, suppliers=suppliers,
        masters=masters, purchase_orders=pos, pos_by_number={p["po_number"]: [p] for p in pos.values()},
        po_lines=po_lines, goods_receipts=grs, gr_lines=gr_lines,
        invoices=sorted(invoices, key=lambda r: (r["received_date"], r["invoice_id"])),
        invoices_by_id={r["invoice_id"]: r for r in invoices}, invoices_by_supplier=by_supplier,
        invoice_lines=changes.pop("invoice_lines", {}),
        payments_by_invoice={p["invoice_id"]: [x for x in payments if x["invoice_id"] == p["invoice_id"]]
                             for p in payments},
        payments=payments, approvals_by_invoice={})
    assert not changes, f"unknown changes {changes}"
    _build_identity_index(ref)
    return ref


def line(n: int, qty: str, price: str, *, po_line: int | None = None, rate: str = "19", net: str | None = None,
         desc: str = "") -> InvoiceLine:
    net_d = D(net) if net else (D(qty) * D(price)).quantize(D("0.01"))
    return InvoiceLine(line_number=n, description=desc or f"Pos {n}", po_line_number=po_line if po_line is not None else n,
                       quantity=D(qty), unit="Stk", unit_price=D(price), net_amount=net_d, vat_rate=D(rate))


def make_input(key: str = "INV-TEST-1", *, supplier_id: str | None = "SUP-0001", name: str = "Muster Antriebstechnik GmbH",
               vat: str | None = VAT_1, iban: str | None = IBAN_1, number: str = "RE-2026-0200",
               inv_date: str = "2026-06-01", received: str | None = "2026-06-02", due: str | None = "2026-07-01",
               currency: str = "EUR", net: str | None = "1400.00", rate: str | None = "19",
               vat_amount: str | None = "266.00", gross: str | None = "1666.00", po: str | None = "4500000001",
               delivery_note: str | None = "LS-1", terms: str | None = "NET30", lines: list[InvoiceLine] | None = None,
               source: InputSource = InputSource.OPERATIONAL_RECORD, fingerprint: str | None = None,
               **extra: Any) -> AgentInvoiceInput:
    if lines is None:
        lines = [line(1, "100", "10.00"), line(2, "8", "50.00")]
    return AgentInvoiceInput(
        invoice_key=key, source=source, recorded_invoice_id=key if source is InputSource.OPERATIONAL_RECORD else None,
        document_fingerprint=fingerprint, source_document_id=None if source is InputSource.OPERATIONAL_RECORD else key,
        supplier_id=field("supplier_id", supplier_id), supplier_name=field("supplier_name", name),
        supplier_vat_id=field("supplier_vat_id", vat), supplier_iban=field("supplier_iban", iban),
        invoice_number=field("invoice_number", number), invoice_date=field("invoice_date", inv_date),
        received_date=field("received_date", received), due_date=field("due_date", due),
        currency=field("currency", currency), net_amount=field("net_amount", net), vat_rate=field("vat_rate", rate),
        vat_amount=field("vat_amount", vat_amount), gross_amount=field("gross_amount", gross),
        po_reference=field("po_reference", po), delivery_note_reference=field("delivery_note_reference", delivery_note),
        payment_terms_code=field("payment_terms_code", terms), line_items=lines, **extra)


def assess(inv: AgentInvoiceInput, ref: ReferenceData | None = None, cfg: AgentConfig | None = None,
           **kwargs: Any) -> InvoiceAssessment:
    agent = ExceptionAgent(cfg or AgentConfig(), ref or make_ref())
    return agent.assess(inv, run_id="RUN-TEST", processed_at=PROCESSED_AT, **kwargs)


def rules(a: InvoiceAssessment) -> set[str]:
    return {f.rule for f in a.findings}


def finding(a: InvoiceAssessment, rule: str):  # type: ignore[no-untyped-def]
    return next(f for f in a.findings if f.rule == rule)


def match(a: InvoiceAssessment, kind: str):  # type: ignore[no-untyped-def]
    return next(m for m in a.matches if m.match_type == kind)


# ------------------------------------------------------------------------------------------- warehouse runs
@dataclass
class AgentRun:
    root: Path
    db_path: Path
    output_dir: Path
    result: AgentRunResult


def settings_for(root: Path = ROOT) -> Settings:
    return Settings(_env_file=None, project_root=root)  # type: ignore[call-arg]


def copy_db(src: Path, root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    dst = root / "agent.duckdb"
    shutil.copy2(src, dst)
    return dst


def run_operational(db: Path, out: Path, **kwargs: Any) -> AgentRunResult:
    opts = AgentRunOptions(db_path=db, output_dir=out, mode="operational", processed_at=PROCESSED_AT, **kwargs)
    return run_agent(opts, settings_for())
