"""Small, deterministic sample invoice documents for future Stage 5 development.

For a handful of generated invoices this writes:

* ``<invoice_id>.json`` – the document content as printed (seller, buyer, lines, totals)
* ``<invoice_id>.txt``  – a plain-text rendering in German/English layout with German
  date and number formats (stands in for PDF / scanned documents)
* ``<invoice_id>.xml``  – for XRechnung-format invoices only: a *simplified* UBL 2.1
  invoice in the XRechnung style (not validated against the official KoSIT
  schematron; produced with the standard library only)

No PDF, OCR, XRechnung/ZUGFeRD parsing or extraction is implemented here; those
belong to Stage 5. Documents contain exactly what the operational records contain
(including any planted discrepancy) and never contain ground-truth labels.
"""

from __future__ import annotations

import csv
import json
import random
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from typing import Any

from transmutiq.data_generation.stage1.communications import fmt_amount, fmt_date
from transmutiq.data_generation.stage1.identifiers import format_iban
from transmutiq.data_generation.stage1.models import InvoiceFormat, Stage1Dataset

UNIT_CODES = {"Stk": "H87", "kg": "KGM", "t": "TNE", "m": "MTR", "Std": "HUR", "Monat": "MON", "MWh": "MWH",
              "l": "LTR", "Paar": "PR", "Satz": "SET"}
NS = {
    "": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}


def select_samples(ds: Stage1Dataset, count: int, seed: int) -> list[str]:
    """Deterministically pick invoices, cycling through the four formats."""
    rng = random.Random(f"transmutiq-stage1:{seed}:sample-documents")
    by_format: dict[InvoiceFormat, list[str]] = {f: [] for f in InvoiceFormat}
    for inv in ds.invoices:
        by_format[inv.invoice_format].append(inv.invoice_id)
    chosen: list[str] = []
    formats = list(InvoiceFormat)
    i = 0
    while len(chosen) < count and any(by_format.values()):
        pool = [x for x in by_format[formats[i % len(formats)]] if x not in chosen]
        if pool:
            chosen.append(rng.choice(pool))
        i += 1
        if i > count * 8:
            break
    return sorted(chosen)


def document_content(ds: Stage1Dataset, invoice_id: str) -> dict[str, Any]:
    inv = next(i for i in ds.invoices if i.invoice_id == invoice_id)
    sup = next(s for s in ds.suppliers if s.supplier_id == inv.supplier_id)
    company = ds.company[0]
    lines = [ln for ln in ds.invoice_line_items if ln.invoice_id == invoice_id]
    return {
        "document_type": "invoice",
        "synthetic": True,
        "format": inv.invoice_format.value,
        "language": inv.language.value,
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date.isoformat(),
        "due_date": inv.due_date.isoformat(),
        "currency": inv.currency.value,
        "seller": {"name": inv.supplier_name_on_invoice, "street": sup.street, "postal_code": sup.postal_code,
                   "city": sup.city, "country": sup.country, "vat_id": inv.supplier_vat_id_on_invoice,
                   "iban": inv.supplier_iban_on_invoice, "bic": sup.bic, "bank": sup.bank_name,
                   "contact_email": sup.contact_email},
        "buyer": {"name": company.legal_name, "street": company.street, "postal_code": company.postal_code,
                  "city": company.city, "country": company.country, "vat_id": company.vat_id},
        "purchase_order_reference": inv.po_reference,
        "delivery_note_reference": inv.delivery_note_reference,
        "payment_terms": inv.payment_terms_text,
        "lines": [{"position": ln.line_number, "description": ln.description, "quantity": str(ln.quantity),
                   "unit": ln.unit, "unit_price": str(ln.unit_price), "net_amount": str(ln.net_amount),
                   "vat_rate": str(ln.vat_rate), "vat_amount": str(ln.vat_amount),
                   "gross_amount": str(ln.gross_amount)} for ln in lines],
        "totals": {"net_amount": str(inv.net_amount), "vat_rate": str(inv.vat_rate),
                   "vat_amount": str(inv.vat_amount), "gross_amount": str(inv.gross_amount)},
    }


def render_text(doc: dict[str, Any]) -> str:
    de = doc["language"] == "de"
    cur = doc["currency"]
    lang = "de" if de else "en"
    s, b = doc["seller"], doc["buyer"]
    out = [
        s["name"], f"{s['street']} · {s['postal_code']} {s['city']} · {s['country']}",
        f"{'USt-IdNr.' if de else 'VAT ID'}: {s['vat_id'] or '–'}", "",
        b["name"], b["street"], f"{b['postal_code']} {b['city']}", "",
        ("RECHNUNG" if de else "INVOICE") + f"  Nr. {doc['invoice_number']}",
        f"{'Rechnungsdatum' if de else 'Invoice date'}: {fmt_date(_d(doc['invoice_date']), lang)}",
        f"{'Fällig am' if de else 'Due date'}: {fmt_date(_d(doc['due_date']), lang)}",
    ]
    if doc["purchase_order_reference"]:
        out.append(f"{'Ihre Bestellung' if de else 'Your order'}: {doc['purchase_order_reference']}")
    if doc["delivery_note_reference"]:
        out.append(f"{'Lieferschein' if de else 'Delivery note'}: {doc['delivery_note_reference']}")
    out += ["", f"{'Pos':<4}{'Bezeichnung' if de else 'Description':<44}{'Menge' if de else 'Qty':>12}"
                f"{'Einzelpreis' if de else 'Unit price':>16}{'Netto' if de else 'Net':>18}"]
    for ln in doc["lines"]:
        qty_text = f"{Decimal(ln['quantity']).normalize()} {ln['unit']}"
        out.append(f"{ln['position']:<4}{ln['description'][:43]:<44}{qty_text:>12}"
                   f"{fmt_amount(Decimal(ln['unit_price']), cur, lang):>16}{fmt_amount(Decimal(ln['net_amount']), cur, lang):>18}")
    t = doc["totals"]
    rate = (Decimal(t["vat_rate"]) * 100).normalize()
    out += ["",
            f"{'Nettobetrag' if de else 'Net amount':>60}{fmt_amount(Decimal(t['net_amount']), cur, lang):>18}",
            f"{('USt.' if de else 'VAT') + f' {rate} %':>60}{fmt_amount(Decimal(t['vat_amount']), cur, lang):>18}",
            f"{'Rechnungsbetrag' if de else 'Total':>60}{fmt_amount(Decimal(t['gross_amount']), cur, lang):>18}",
            "", doc["payment_terms"],
            f"{'Bankverbindung' if de else 'Bank details'}: {s['bank']} · IBAN {format_iban(s['iban'])} · BIC {s['bic']}"]
    if Decimal(t["vat_rate"]) == 0 and s["country"] != "DE":
        out.append("Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge)" if de
                   else "Reverse charge: VAT to be accounted for by the recipient")
    out += ["", "-- Synthetic document generated for the fictional company NordWerk GmbH --"]
    return "\n".join(out) + "\n"


def _d(iso: str) -> Any:
    from datetime import date

    return date.fromisoformat(iso)


def render_ubl(doc: dict[str, Any]) -> str:
    """Simplified XRechnung-style UBL 2.1 invoice (illustrative, not schema-validated)."""
    for prefix, uri in NS.items():
        ET.register_namespace(prefix, uri)
    cbc = lambda tag: f"{{{NS['cbc']}}}{tag}"  # noqa: E731
    cac = lambda tag: f"{{{NS['cac']}}}{tag}"  # noqa: E731
    cur = doc["currency"]
    root = ET.Element(f"{{{NS['']}}}Invoice")
    ET.SubElement(root, cbc("CustomizationID")).text = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
    ET.SubElement(root, cbc("ID")).text = doc["invoice_number"]
    ET.SubElement(root, cbc("IssueDate")).text = doc["invoice_date"]
    ET.SubElement(root, cbc("DueDate")).text = doc["due_date"]
    ET.SubElement(root, cbc("InvoiceTypeCode")).text = "380"
    ET.SubElement(root, cbc("Note")).text = "Synthetic document – fictional company NordWerk GmbH"
    ET.SubElement(root, cbc("DocumentCurrencyCode")).text = cur
    ET.SubElement(root, cbc("BuyerReference")).text = "NW01-KREDITOREN"
    if doc["purchase_order_reference"]:
        ET.SubElement(ET.SubElement(root, cac("OrderReference")), cbc("ID")).text = doc["purchase_order_reference"]
    if doc["delivery_note_reference"]:
        ET.SubElement(ET.SubElement(root, cac("DespatchDocumentReference")), cbc("ID")).text = doc["delivery_note_reference"]
    for role, party in (("AccountingSupplierParty", doc["seller"]), ("AccountingCustomerParty", doc["buyer"])):
        p = ET.SubElement(ET.SubElement(root, cac(role)), cac("Party"))
        ET.SubElement(ET.SubElement(p, cac("PartyName")), cbc("Name")).text = party["name"]
        addr = ET.SubElement(p, cac("PostalAddress"))
        ET.SubElement(addr, cbc("StreetName")).text = party["street"]
        ET.SubElement(addr, cbc("CityName")).text = party["city"]
        ET.SubElement(addr, cbc("PostalZone")).text = party["postal_code"]
        ET.SubElement(ET.SubElement(addr, cac("Country")), cbc("IdentificationCode")).text = party["country"]
        if party.get("vat_id"):
            tax = ET.SubElement(p, cac("PartyTaxScheme"))
            ET.SubElement(tax, cbc("CompanyID")).text = party["vat_id"]
            ET.SubElement(ET.SubElement(tax, cac("TaxScheme")), cbc("ID")).text = "VAT"
        ET.SubElement(ET.SubElement(p, cac("PartyLegalEntity")), cbc("RegistrationName")).text = party["name"]
    pm = ET.SubElement(root, cac("PaymentMeans"))
    ET.SubElement(pm, cbc("PaymentMeansCode")).text = "58"
    ET.SubElement(ET.SubElement(pm, cac("PayeeFinancialAccount")), cbc("ID")).text = doc["seller"]["iban"]
    ET.SubElement(ET.SubElement(root, cac("PaymentTerms")), cbc("Note")).text = doc["payment_terms"]
    t = doc["totals"]
    tax_total = ET.SubElement(root, cac("TaxTotal"))
    ET.SubElement(tax_total, cbc("TaxAmount"), currencyID=cur).text = t["vat_amount"]
    sub = ET.SubElement(tax_total, cac("TaxSubtotal"))
    ET.SubElement(sub, cbc("TaxableAmount"), currencyID=cur).text = t["net_amount"]
    ET.SubElement(sub, cbc("TaxAmount"), currencyID=cur).text = t["vat_amount"]
    cat = ET.SubElement(sub, cac("TaxCategory"))
    ET.SubElement(cat, cbc("ID")).text = "S" if Decimal(t["vat_rate"]) > 0 else "AE"
    ET.SubElement(cat, cbc("Percent")).text = str((Decimal(t["vat_rate"]) * 100).normalize())
    ET.SubElement(ET.SubElement(cat, cac("TaxScheme")), cbc("ID")).text = "VAT"
    mt = ET.SubElement(root, cac("LegalMonetaryTotal"))
    line_sum = sum((Decimal(ln["net_amount"]) for ln in doc["lines"]), Decimal(0))
    ET.SubElement(mt, cbc("LineExtensionAmount"), currencyID=cur).text = str(line_sum)
    ET.SubElement(mt, cbc("TaxExclusiveAmount"), currencyID=cur).text = t["net_amount"]
    ET.SubElement(mt, cbc("TaxInclusiveAmount"), currencyID=cur).text = t["gross_amount"]
    ET.SubElement(mt, cbc("PayableAmount"), currencyID=cur).text = t["gross_amount"]
    for ln in doc["lines"]:
        il = ET.SubElement(root, cac("InvoiceLine"))
        ET.SubElement(il, cbc("ID")).text = str(ln["position"])
        ET.SubElement(il, cbc("InvoicedQuantity"), unitCode=UNIT_CODES.get(ln["unit"], "C62")).text = ln["quantity"]
        ET.SubElement(il, cbc("LineExtensionAmount"), currencyID=cur).text = ln["net_amount"]
        item = ET.SubElement(il, cac("Item"))
        ET.SubElement(item, cbc("Name")).text = ln["description"]
        ctc = ET.SubElement(item, cac("ClassifiedTaxCategory"))
        ET.SubElement(ctc, cbc("ID")).text = "S" if Decimal(ln["vat_rate"]) > 0 else "AE"
        ET.SubElement(ctc, cbc("Percent")).text = str((Decimal(ln["vat_rate"]) * 100).normalize())
        ET.SubElement(ET.SubElement(ctc, cac("TaxScheme")), cbc("ID")).text = "VAT"
        ET.SubElement(ET.SubElement(il, cac("Price")), cbc("PriceAmount"), currencyID=cur).text = ln["unit_price"]
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def write_sample_documents(ds: Stage1Dataset, out_dir: Path, count: int, seed: int) -> list[dict[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    index = []
    for invoice_id in select_samples(ds, count, seed):
        doc = document_content(ds, invoice_id)
        files = [f"{invoice_id}.json", f"{invoice_id}.txt"]
        (out_dir / files[0]).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out_dir / files[1]).write_text(render_text(doc), encoding="utf-8")
        if doc["format"] == InvoiceFormat.XRECHNUNG.value:
            files.append(f"{invoice_id}.xml")
            (out_dir / files[2]).write_text(render_ubl(doc), encoding="utf-8")
        index.append({"invoice_id": invoice_id, "format": doc["format"], "files": ";".join(files)})
    with (out_dir / "samples_index.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["invoice_id", "format", "files"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(index)
    return index
