"""Synthetic Stage 5 invoice documents for NordWerk GmbH (fictional data only).

Sources: the Stage 1 *operational* tables in ``data/raw`` (invoices, invoice lines, suppliers,
company). Labels are never read. Every document carries a visible "synthetic / fictional"
notice. Bank details and VAT IDs are the generator's fictional, checksum-valid identifiers.

Generated set (``data/invoices/stage5_samples/``):

* XRechnung 3.0 UBL (reuses the Stage 1 UBL renderer) and XRechnung 3.0 CII
* ZUGFeRD 2.x / Factur-X PDFs (EN 16931 and BASIC profiles) with embedded ``factur-x.xml``,
  including one whose visible total disagrees with its XML (discrepancy test)
* ordinary digital PDFs in three layouts (German table, English, German with two VAT rates)
* scanned-style, image-only PDFs (rendered, rotated, noisy, JPEG-compressed)
* edge cases: empty, corrupt, invalid XML, XXE attempt, encrypted (with and without a user
  password), unsupported formats, mislabelled extension, several and missing embedded XML,
  a UBL invoice with deliberate arithmetic / IBAN errors

The expected content of each sample (taken from the same operational rows, not from labels)
is written to ``tests/fixtures/document_intelligence/sample_expectations.json`` for tests only;
the processing pipeline never reads it.

Requires ``reportlab`` (development dependency) and ``factur-x``.
"""

from __future__ import annotations

import csv
import io
import json
import random
import zipfile
from copy import deepcopy
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from lxml import etree

from transmutiq.data_generation.stage1.communications import fmt_amount, fmt_date
from transmutiq.data_generation.stage1.documents import UNIT_CODES, render_ubl
from transmutiq.data_generation.stage1.identifiers import corrupt_iban_checksum, format_iban

SYNTHETIC_NOTE = "Synthetic document – fictional company NordWerk GmbH. Not a real invoice."
SYNTHETIC_FOOTER = "-- Synthetic document generated for the fictional company NordWerk GmbH --"
CENT = Decimal("0.01")

CII = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
RAM = "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
UDT = "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100"
QDT = "urn:un:unece:uncefact:data:standard:QualifiedDataType:100"
CII_GUIDELINES = {
    "en16931": "urn:cen.eu:en16931:2017",
    "basic": "urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic",
    "xrechnung": "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0",
}


# ---------------------------------------------------------------------------
# Operational data -> document content (same shape as the Stage 1 document_content)
# ---------------------------------------------------------------------------
def _read(raw_dir: Path, table: str) -> list[dict[str, str]]:
    with (raw_dir / table / f"{table}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@dataclass
class RawTables:
    invoices: list[dict[str, str]]
    lines: dict[str, list[dict[str, str]]]
    suppliers: dict[str, dict[str, str]]
    company: dict[str, str]

    @classmethod
    def load(cls, raw_dir: Path) -> RawTables:
        lines: dict[str, list[dict[str, str]]] = {}
        for row in _read(raw_dir, "invoice_line_items"):
            lines.setdefault(row["invoice_id"], []).append(row)
        for rows in lines.values():
            rows.sort(key=lambda r: int(r["line_number"]))
        return cls(invoices=_read(raw_dir, "invoices"), lines=lines,
                   suppliers={r["supplier_id"]: r for r in _read(raw_dir, "suppliers")},
                   company=_read(raw_dir, "company")[0])


def _qty(value: str) -> str:
    dec = Decimal(value)
    return str(dec.quantize(Decimal(1))) if dec == dec.to_integral() else format(dec.normalize(), "f")


def document_from_raw(t: RawTables, invoice_id: str) -> dict[str, Any]:
    inv = next(i for i in t.invoices if i["invoice_id"] == invoice_id)
    sup, company = t.suppliers[inv["supplier_id"]], t.company
    return {
        "document_type": "invoice", "synthetic": True, "source_invoice_id": invoice_id,
        "format": inv["invoice_format"], "language": inv["language"], "invoice_number": inv["invoice_number"],
        "invoice_date": inv["invoice_date"], "due_date": inv["due_date"], "currency": inv["currency"],
        "seller": {"name": inv["supplier_name_on_invoice"], "street": sup["street"], "postal_code": sup["postal_code"],
                   "city": sup["city"], "country": sup["country"], "vat_id": inv["supplier_vat_id_on_invoice"],
                   "iban": inv["supplier_iban_on_invoice"], "bic": sup["bic"], "bank": sup["bank_name"],
                   "contact_email": sup["contact_email"]},
        "buyer": {"name": company["legal_name"], "street": company["street"], "postal_code": company["postal_code"],
                  "city": company["city"], "country": company["country"], "vat_id": company["vat_id"]},
        "purchase_order_reference": inv["po_reference"] or None,
        "delivery_note_reference": inv["delivery_note_reference"] or None,
        "payment_terms": inv["payment_terms_text"],
        "lines": [{"position": int(ln["line_number"]), "description": ln["description"], "quantity": _qty(ln["quantity"]),
                   "unit": ln["unit"], "unit_price": ln["unit_price"], "net_amount": ln["net_amount"],
                   "vat_rate": ln["vat_rate"], "vat_amount": ln["vat_amount"], "gross_amount": ln["gross_amount"]}
                  for ln in t.lines.get(invoice_id, [])],
        "totals": {"net_amount": inv["net_amount"], "vat_rate": inv["vat_rate"], "vat_amount": inv["vat_amount"],
                   "gross_amount": inv["gross_amount"]},
    }


def tax_groups(doc: dict[str, Any]) -> list[dict[str, Decimal]]:
    """VAT breakdown per rate: taxable = sum of line nets, tax = stated header VAT when one rate, else rounded."""
    groups: dict[Decimal, Decimal] = {}
    for ln in doc["lines"]:
        groups[Decimal(ln["vat_rate"])] = groups.get(Decimal(ln["vat_rate"]), Decimal(0)) + Decimal(ln["net_amount"])
    if len(groups) == 1:
        rate = next(iter(groups))
        return [{"rate": rate, "taxable": Decimal(doc["totals"]["net_amount"]),
                 "tax": Decimal(doc["totals"]["vat_amount"])}]
    return [{"rate": r, "taxable": b, "tax": (b * r).quantize(CENT, ROUND_HALF_UP)} for r, b in sorted(groups.items(),
                                                                                                   reverse=True)]


def _pct(rate: Decimal) -> str:
    value = (rate * 100).normalize()
    return str(value.quantize(Decimal(1))) if value == value.to_integral() else str(value)


# ---------------------------------------------------------------------------
# CII (Factur-X / ZUGFeRD 2.x / XRechnung CII)
# ---------------------------------------------------------------------------
def render_cii(doc: dict[str, Any], profile: str = "en16931") -> bytes:
    """UN/CEFACT CII D16B invoice; element order follows the Factur-X 1.0 XSD."""
    nsmap = {"rsm": CII, "ram": RAM, "udt": UDT, "qdt": QDT}
    R = lambda tag: f"{{{RAM}}}{tag}"  # noqa: E731
    cur = doc["currency"]

    def sub(parent: Any, tag: str, text: str | None = None, **attrib: str) -> Any:
        el = etree.SubElement(parent, R(tag), attrib)
        if text is not None:
            el.text = text
        return el

    def date102(parent: Any, tag: str, iso: str) -> None:
        holder = sub(parent, tag)
        el = etree.SubElement(holder, f"{{{UDT}}}DateTimeString", format="102")
        el.text = iso.replace("-", "")

    root = etree.Element(f"{{{CII}}}CrossIndustryInvoice", nsmap=nsmap)
    ctx = etree.SubElement(root, f"{{{CII}}}ExchangedDocumentContext")
    if profile == "xrechnung":
        sub(sub(ctx, "BusinessProcessSpecifiedDocumentContextParameter"), "ID",
            "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0")
    sub(sub(ctx, "GuidelineSpecifiedDocumentContextParameter"), "ID", CII_GUIDELINES[profile])
    hdr = etree.SubElement(root, f"{{{CII}}}ExchangedDocument")
    sub(hdr, "ID", doc["invoice_number"])
    sub(hdr, "TypeCode", "380")
    date102(hdr, "IssueDateTime", doc["invoice_date"])
    sub(sub(hdr, "IncludedNote"), "Content", SYNTHETIC_NOTE)
    trade = etree.SubElement(root, f"{{{CII}}}SupplyChainTradeTransaction")
    for ln in doc["lines"]:
        item = sub(trade, "IncludedSupplyChainTradeLineItem")
        sub(sub(item, "AssociatedDocumentLineDocument"), "LineID", str(ln["position"]))
        sub(sub(item, "SpecifiedTradeProduct"), "Name", ln["description"])
        sub(sub(sub(item, "SpecifiedLineTradeAgreement"), "NetPriceProductTradePrice"), "ChargeAmount", ln["unit_price"])
        sub(sub(item, "SpecifiedLineTradeDelivery"), "BilledQuantity", ln["quantity"],
            unitCode=UNIT_CODES.get(ln["unit"], "C62"))
        settle = sub(item, "SpecifiedLineTradeSettlement")
        tax = sub(settle, "ApplicableTradeTax")
        sub(tax, "TypeCode", "VAT")
        sub(tax, "CategoryCode", "S" if Decimal(ln["vat_rate"]) > 0 else "AE")
        sub(tax, "RateApplicablePercent", _pct(Decimal(ln["vat_rate"])))
        sub(sub(settle, "SpecifiedTradeSettlementLineMonetarySummation"), "LineTotalAmount", ln["net_amount"])
    agr = sub(trade, "ApplicableHeaderTradeAgreement")
    sub(agr, "BuyerReference", "NW01-KREDITOREN")
    for role, party in (("SellerTradeParty", doc["seller"]), ("BuyerTradeParty", doc["buyer"])):
        p = sub(agr, role)
        sub(p, "Name", party["name"])
        addr = sub(p, "PostalTradeAddress")
        sub(addr, "PostcodeCode", party["postal_code"])
        sub(addr, "LineOne", party["street"])
        sub(addr, "CityName", party["city"])
        sub(addr, "CountryID", party["country"])
        if party.get("vat_id"):
            sub(sub(p, "SpecifiedTaxRegistration"), "ID", party["vat_id"], schemeID="VA")
    if doc["purchase_order_reference"]:
        sub(sub(agr, "BuyerOrderReferencedDocument"), "IssuerAssignedID", doc["purchase_order_reference"])
    dlv = sub(trade, "ApplicableHeaderTradeDelivery")
    if doc["delivery_note_reference"] and profile != "basic":
        sub(sub(dlv, "DespatchAdviceReferencedDocument"), "IssuerAssignedID", doc["delivery_note_reference"])
    stl = sub(trade, "ApplicableHeaderTradeSettlement")
    sub(stl, "InvoiceCurrencyCode", cur)
    pm = sub(stl, "SpecifiedTradeSettlementPaymentMeans")
    sub(pm, "TypeCode", "58")
    sub(sub(pm, "PayeePartyCreditorFinancialAccount"), "IBANID", doc["seller"]["iban"])
    for g in tax_groups(doc):
        tax = sub(stl, "ApplicableTradeTax")
        sub(tax, "CalculatedAmount", str(g["tax"]))
        sub(tax, "TypeCode", "VAT")
        if g["rate"] == 0:
            sub(tax, "ExemptionReason", "Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge)")
        sub(tax, "BasisAmount", str(g["taxable"]))
        sub(tax, "CategoryCode", "S" if g["rate"] > 0 else "AE")
        sub(tax, "RateApplicablePercent", _pct(g["rate"]))
    terms = sub(stl, "SpecifiedTradePaymentTerms")
    sub(terms, "Description", doc["payment_terms"])
    date102(terms, "DueDateDateTime", doc["due_date"])
    t = doc["totals"]
    summ = sub(stl, "SpecifiedTradeSettlementHeaderMonetarySummation")
    line_sum = sum((Decimal(ln["net_amount"]) for ln in doc["lines"]), Decimal(0))
    sub(summ, "LineTotalAmount", str(line_sum))
    sub(summ, "TaxBasisTotalAmount", t["net_amount"])
    sub(summ, "TaxTotalAmount", t["vat_amount"], currencyID=cur)
    sub(summ, "GrandTotalAmount", t["gross_amount"])
    sub(summ, "DuePayableAmount", t["gross_amount"])
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


# ---------------------------------------------------------------------------
# Visible PDF rendering (reportlab, deterministic with invariant=1)
# ---------------------------------------------------------------------------
def _canvas(buffer: io.BytesIO, title: str):  # type: ignore[no-untyped-def]
    from reportlab.lib.pagesizes import A4  # noqa: PLC0415
    from reportlab.pdfgen import canvas  # noqa: PLC0415

    c = canvas.Canvas(buffer, pagesize=A4, invariant=1, pageCompression=1)
    c.setTitle(title)
    c.setAuthor("TransmutIQ synthetic sample generator")
    c.setSubject("Synthetic invoice for the fictional company NordWerk GmbH")
    return c, A4


def _amount(value: str | Decimal, cur: str, lang: str) -> str:
    return fmt_amount(Decimal(str(value)), cur, lang)


def render_pdf(doc: dict[str, Any], layout: str, *, visible_overrides: dict[str, str] | None = None) -> bytes:
    """Render the visible invoice. ``visible_overrides`` changes printed values only (discrepancy samples)."""
    ov = visible_overrides or {}
    buffer = io.BytesIO()
    c, (width, height) = _canvas(buffer, f"Invoice {doc['invoice_number']}")
    s, b, t, cur = doc["seller"], doc["buyer"], doc["totals"], doc["currency"]
    lang = "en" if layout == "en_modern" else "de"
    de = lang == "de"
    y = height - 50

    def text(x: float, yy: float, value: str, size: float = 10, bold: bool = False, right: bool = False) -> None:
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        (c.drawRightString if right else c.drawString)(x, yy, value)

    if layout == "en_modern":
        text(50, y, s["name"], 14, True)
        text(50, y - 16, f"{s['street']} | {s['postal_code']} {s['city']} | {s['country']}", 9)
        text(50, y - 28, f"VAT ID: {s['vat_id'] or '-'}", 9)
        text(width - 50, y, "INVOICE", 20, True, right=True)
        y -= 70
        text(50, y, "Bill to:", 9, True)
        text(50, y - 13, b["name"])
        text(50, y - 26, b["street"])
        text(50, y - 39, f"{b['postal_code']} {b['city']}")
        text(50, y - 52, f"Customer VAT ID: {b['vat_id']}", 9)
        info = [("Invoice No:", doc["invoice_number"]),
                ("Invoice date:", fmt_date(_iso(doc["invoice_date"]), "en")),
                ("Due date:", ov.get("due_date_text", _slash(doc["due_date"])))]
        if doc["purchase_order_reference"]:
            info.append(("Purchase order:", doc["purchase_order_reference"]))
        for i, (k, v) in enumerate(info):
            text(330, y - 13 * i, k, 9, True)
            text(width - 50, y - 13 * i, v, 9, right=True)
        y -= 85
        cols = [(50, "Description", False), (330, "Qty", True), (420, "Unit price", True), (470, "VAT", True),
                (width - 50, "Amount", True)]
        for x, label, right in cols:
            text(x, y, label, 9, True, right)
        c.line(50, y - 4, width - 50, y - 4)
        y -= 18
        for ln in doc["lines"]:
            text(50, y, ln["description"][:48], 9)
            text(330, y, f"{ln['quantity']} {ln['unit']}", 9, right=True)
            text(420, y, _amount(ln["unit_price"], cur, "en"), 9, right=True)
            text(470, y, f"{_pct(Decimal(ln['vat_rate']))}%", 9, right=True)
            text(width - 50, y, _amount(ln["net_amount"], cur, "en"), 9, right=True)
            y -= 14
        y -= 10
        c.line(330, y + 12, width - 50, y + 12)
        rows = [("Subtotal", _amount(t["net_amount"], cur, "en"))]
        for g in tax_groups(doc):
            rows.append((f"VAT {_pct(g['rate'])}% on {_amount(g['taxable'], cur, 'en')}", _amount(g["tax"], cur, "en")))
        rows.append(("Total due", ov.get("gross_text", _amount(t["gross_amount"], cur, "en"))))
        for i, (k, v) in enumerate(rows):
            text(330, y - 14 * i, k, 9, i == len(rows) - 1)
            text(width - 50, y - 14 * i, v, 9, i == len(rows) - 1, right=True)
        y -= 14 * len(rows) + 20
        text(50, y, "Payment terms: " + doc["payment_terms"], 9)
        text(50, y - 13, f"Bank: {s['bank']} | IBAN {format_iban(s['iban'])} | BIC {s['bic']}", 9)
        if Decimal(t["vat_rate"]) == 0 and s["country"] != "DE":
            text(50, y - 26, "Reverse charge: VAT to be accounted for by the recipient", 9)
    else:
        text(50, y, s["name"], 13, True)
        text(50, y - 14, f"{s['street']} · {s['postal_code']} {s['city']} · {s['country']}", 9)
        text(50, y - 26, f"USt-IdNr.: {s['vat_id'] or '–'}", 9)
        y -= 64
        text(50, y, b["name"])
        text(50, y - 13, b["street"])
        text(50, y - 26, f"{b['postal_code']} {b['city']}")
        y -= 60
        text(50, y, f"RECHNUNG  Nr. {doc['invoice_number']}", 14, True)
        y -= 20
        meta = [f"Rechnungsdatum: {fmt_date(_iso(doc['invoice_date']), 'de')}",
                f"Fällig am: {ov.get('due_date_text', fmt_date(_iso(doc['due_date']), 'de'))}"]
        if doc["purchase_order_reference"]:
            meta.append(f"Ihre Bestellung: {doc['purchase_order_reference']}")
        if doc["delivery_note_reference"]:
            meta.append(f"Lieferschein: {doc['delivery_note_reference']}")
        for i, line in enumerate(meta):
            text(50, y - 13 * i, line, 9)
        y -= 13 * len(meta) + 18
        multi = layout == "de_multivat"
        cols = [(50, "Pos", False), (75, "Bezeichnung", False), (340, "Menge", True), (420, "Einzelpreis", True)]
        if multi:
            cols.append((462, "USt.", True))
        cols.append((width - 50, "Netto", True))
        for x, label, right in cols:
            text(x, y, label, 9, True, right)
        c.line(50, y - 4, width - 50, y - 4)
        y -= 18
        for ln in doc["lines"]:
            text(50, y, str(ln["position"]), 9)
            text(75, y, ln["description"][:44], 9)
            text(340, y, f"{ln['quantity']} {ln['unit']}", 9, right=True)
            text(420, y, _amount(ln["unit_price"], cur, "de"), 9, right=True)
            if multi:
                text(462, y, f"{_pct(Decimal(ln['vat_rate']))} %", 9, right=True)
            text(width - 50, y, _amount(ln["net_amount"], cur, "de"), 9, right=True)
            y -= 14
        y -= 10
        c.line(300, y + 12, width - 50, y + 12)
        rows = [("Nettobetrag", _amount(t["net_amount"], cur, "de"))]
        groups = tax_groups(doc)
        for g in groups:
            label = f"USt. {_pct(g['rate'])} % auf {_amount(g['taxable'], cur, 'de')}" if multi else \
                f"USt. {_pct(g['rate'])} %"
            rows.append((label, _amount(g["tax"], cur, "de")))
        if multi:
            rows.append(("Summe USt.", _amount(t["vat_amount"], cur, "de")))
        rows.append(("Rechnungsbetrag", ov.get("gross_text", _amount(t["gross_amount"], cur, "de"))))
        for i, (k, v) in enumerate(rows):
            text(300, y - 14 * i, k, 9, i == len(rows) - 1)
            text(width - 50, y - 14 * i, v, 9, i == len(rows) - 1, right=True)
        y -= 14 * len(rows) + 20
        text(50, y, doc["payment_terms"], 9)
        text(50, y - 13, f"Bankverbindung: {s['bank']} · IBAN {format_iban(s['iban'])} · BIC {s['bic']}", 9)
        if Decimal(t["vat_rate"]) == 0 and s["country"] != "DE":
            text(50, y - 26, "Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge)", 9)
    text(50, 40, SYNTHETIC_FOOTER, 8)
    c.showPage()
    c.save()
    return buffer.getvalue()


def _iso(value: str):  # type: ignore[no-untyped-def]
    from datetime import date  # noqa: PLC0415

    return date.fromisoformat(value)


def _slash(iso: str) -> str:
    d = _iso(iso)
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def make_facturx(pdf: bytes, xml: bytes, level: str, attachments: dict[str, bytes] | None = None) -> bytes:
    import facturx  # noqa: PLC0415

    extra = {name: {"filedata": data, "description": "Synthetic supplementary file"}
             for name, data in (attachments or {}).items()}
    return facturx.generate_from_binary(pdf, xml, flavor="factur-x", level=level, check_xsd=True, lang="de-DE",
                                        attachments=extra or None,
                                        pdf_metadata={"author": "TransmutIQ synthetic sample generator",
                                                      "keywords": "Factur-X, synthetic", "title": "Synthetic invoice",
                                                      "subject": "Fictional company NordWerk GmbH"})


def make_scanned_pdf(pdf: bytes, *, seed: int, dpi: int = 200, angle: float = 0.35) -> bytes:
    """Image-only PDF that looks scanned: rasterised, slightly rotated, noisy, JPEG-compressed."""
    from PIL import Image, ImageFilter  # noqa: PLC0415

    from transmutiq.document_intelligence.ocr import render_pdf_pages  # noqa: PLC0415

    images, _ = render_pdf_pages(pdf, dpi=dpi, max_pages=1)
    img = images[0].convert("L")
    img = img.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=255)
    rng = random.Random(seed)
    pixels = img.load()
    w, h = img.size
    for _ in range(w * h // 400):  # sparse speckle noise
        x, y = rng.randrange(w), rng.randrange(h)
        pixels[x, y] = rng.choice((90, 140, 200))
    img = img.filter(ImageFilter.GaussianBlur(radius=0.5))
    jpeg = io.BytesIO()
    img.save(jpeg, format="JPEG", quality=55, optimize=True)
    out = io.BytesIO()
    Image.open(io.BytesIO(jpeg.getvalue())).save(out, format="PDF", resolution=dpi,
                                                title="Synthetic scanned invoice", author="TransmutIQ")
    return out.getvalue()


# ---------------------------------------------------------------------------
# Sample selection and writing
# ---------------------------------------------------------------------------
def _pick(t: RawTables, fmt: str | None, *, language: str | None = None, currency: str | None = None, foreign: bool | None = None,
          min_lines: int = 1, exclude: set[str]) -> str:
    for inv in sorted(t.invoices, key=lambda r: r["invoice_id"]):
        if inv["invoice_id"] in exclude or (fmt is not None and inv["invoice_format"] != fmt):
            continue
        if language and inv["language"] != language:
            continue
        if currency and inv["currency"] != currency:
            continue
        if foreign is not None and (t.suppliers[inv["supplier_id"]]["country"] != "DE") != foreign:
            continue
        if len(t.lines.get(inv["invoice_id"], [])) < min_lines or not inv["po_reference"]:
            continue
        exclude.add(inv["invoice_id"])
        return inv["invoice_id"]
    raise LookupError(f"no invoice for {fmt} {language} {currency} {foreign}")


def multivat_document(t: RawTables) -> dict[str, Any]:
    """Constructed (fictional) canteen invoice with 7 % food and 19 % service lines (not in the operational data)."""
    sup = next(s for s in sorted(t.suppliers.values(), key=lambda r: r["supplier_id"])
               if s["category"] == "catering" and s["country"] == "DE")
    lines = [("Kantinenlebensmittel Frischware", "18", "Lieferung", "214.35", "0.07"),
             ("Brot- und Backwaren Kantine", "22", "Lieferung", "48.90", "0.07"),
             ("Reinigung Kantinenküche", "6", "Std", "52.40", "0.19"),
             ("Leihgebühr Warmhaltebehälter", "4", "Stk", "17.25", "0.19")]
    out_lines, net, vat = [], Decimal(0), Decimal(0)
    for pos, (desc, qty, unit, price, rate) in enumerate(lines, start=1):
        line_net = (Decimal(qty) * Decimal(price)).quantize(CENT, ROUND_HALF_UP)
        line_vat = (line_net * Decimal(rate)).quantize(CENT, ROUND_HALF_UP)
        out_lines.append({"position": pos, "description": desc, "quantity": qty, "unit": unit, "unit_price": price,
                          "net_amount": str(line_net), "vat_rate": rate, "vat_amount": str(line_vat),
                          "gross_amount": str(line_net + line_vat)})
        net += line_net
    doc = {"document_type": "invoice", "synthetic": True, "source_invoice_id": None, "format": "pdf", "language": "de",
           "invoice_number": "KR-2026-0417", "invoice_date": "2026-04-17", "due_date": "2026-05-17", "currency": "EUR",
           "seller": {"name": sup["legal_name"], "street": sup["street"], "postal_code": sup["postal_code"],
                      "city": sup["city"], "country": sup["country"], "vat_id": sup["vat_id"], "iban": sup["iban"],
                      "bic": sup["bic"], "bank": sup["bank_name"], "contact_email": sup["contact_email"]},
           "buyer": {"name": t.company["legal_name"], "street": t.company["street"],
                     "postal_code": t.company["postal_code"], "city": t.company["city"],
                     "country": t.company["country"], "vat_id": t.company["vat_id"]},
           "purchase_order_reference": "4500099417", "delivery_note_reference": None,
           "payment_terms": "Zahlbar innerhalb von 30 Tagen ohne Abzug", "lines": out_lines,
           "totals": {"net_amount": str(net), "vat_rate": "0.19", "vat_amount": "0", "gross_amount": "0"}}
    for g in tax_groups(doc):
        vat += g["tax"]
    doc["totals"]["vat_amount"] = str(vat)
    doc["totals"]["gross_amount"] = str(net + vat)
    return doc


def expected_fields(doc: dict[str, Any], layout: str | None = None) -> dict[str, Any]:
    """Values printed in / encoded by the document. German PDF layouts do not print the buyer's VAT ID."""
    t = doc["totals"]
    groups = tax_groups(doc)
    return {
        "invoice.invoice_number": doc["invoice_number"], "invoice.invoice_date": doc["invoice_date"],
        "invoice.due_date": doc["due_date"], "invoice.currency": doc["currency"],
        "invoice.purchase_order_reference": doc["purchase_order_reference"],
        "invoice.net_amount": str(Decimal(t["net_amount"])), "invoice.vat_amount": str(Decimal(t["vat_amount"])),
        "invoice.gross_amount": str(Decimal(t["gross_amount"])), "supplier.name": doc["seller"]["name"],
        "supplier.vat_id": doc["seller"]["vat_id"], "supplier.iban": doc["seller"]["iban"],
        "customer.name": doc["buyer"]["name"],
        "customer.vat_id": None if layout in ("de_classic", "de_multivat") else doc["buyer"]["vat_id"],
        "line_count": len(doc["lines"]), "vat_rates": [_pct(g["rate"]) for g in groups],
    }


def generate_samples(raw_dir: Path, out_dir: Path, expectations_path: Path | None = None) -> list[dict[str, Any]]:
    t = RawTables.load(raw_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    edge_dir = out_dir / "edge_cases"
    edge_dir.mkdir(exist_ok=True)
    used: set[str] = set()
    manifest: list[dict[str, Any]] = []

    def record(path: Path, kind: str, doc: dict[str, Any] | None, expect: dict[str, Any], note: str,
               layout: str | None = None) -> None:
        manifest.append({"file": path.relative_to(out_dir).as_posix(), "kind": kind, "layout": layout,
                         "source_invoice_id": doc.get("source_invoice_id") if doc else None,
                         "expected": {**(expected_fields(doc, layout) if doc else {}), **expect}, "note": note})

    def write(path: Path, data: bytes) -> Path:
        path.write_bytes(data)
        return path

    # --- XRechnung UBL (Stage 1 renderer reused) ---
    xr1 = document_from_raw(t, _pick(t, "xrechnung_xml", language="de", min_lines=2, foreign=False, exclude=used))
    p = write(out_dir / "xrechnung_ubl_de.xml", render_ubl(xr1).encode("utf-8"))
    record(p, "xrechnung_ubl", xr1, {"format": "xrechnung_ubl", "profile": "XRechnung 3.0"},
           "XRechnung 3.0 UBL rendered with the Stage 1 renderer")
    xr2 = document_from_raw(t, _pick(t, None, foreign=True, min_lines=2, exclude=used))  # foreign suppliers rarely send XRechnung
    p = write(out_dir / "xrechnung_ubl_foreign_supplier.xml", render_ubl(xr2).encode("utf-8"))
    record(p, "xrechnung_ubl", xr2, {"format": "xrechnung_ubl", "profile": "XRechnung 3.0"},
           "foreign supplier (non-German VAT rules); operational record is not an XRechnung invoice, rendered as one")
    # --- XRechnung CII ---
    xr3 = document_from_raw(t, _pick(t, "xrechnung_xml", language="de", min_lines=2, foreign=False, exclude=used))
    p = write(out_dir / "xrechnung_cii_de.xml", render_cii(xr3, "xrechnung"))
    record(p, "xrechnung_cii", xr3, {"format": "xrechnung_cii", "profile": "XRechnung 3.0"}, "XRechnung 3.0 CII syntax")

    # --- ZUGFeRD / Factur-X ---
    z1 = document_from_raw(t, _pick(t, "zugferd_pdf", language="de", min_lines=2, exclude=used))
    p = write(out_dir / "zugferd_en16931_de.pdf", make_facturx(render_pdf(z1, "de_classic"), render_cii(z1, "en16931"),
                                                               "en16931"))
    record(p, "zugferd_facturx_pdf", z1, {"format": "zugferd_facturx_pdf",
                                          "profile": "EN 16931 (Factur-X/ZUGFeRD EN 16931 / COMFORT)"},
           "Factur-X EN 16931 with embedded factur-x.xml; visible text agrees with the XML")
    try:
        z2_id = _pick(t, "zugferd_pdf", language="en", currency="GBP", exclude=used)
    except LookupError:
        z2_id = _pick(t, "zugferd_pdf", language="en", exclude=used)
    z2 = document_from_raw(t, z2_id)
    p = write(out_dir / "zugferd_basic_en.pdf", make_facturx(render_pdf(z2, "en_modern"), render_cii(z2, "basic"), "basic"))
    record(p, "zugferd_facturx_pdf", z2, {"format": "zugferd_facturx_pdf", "profile": "Factur-X/ZUGFeRD BASIC"},
           "Factur-X BASIC, English layout")
    z3 = document_from_raw(t, _pick(t, "zugferd_pdf", language="de", exclude=used))
    gross = Decimal(z3["totals"]["gross_amount"])
    shown = (gross + Decimal("90.00")).quantize(CENT)
    p = write(out_dir / "zugferd_text_xml_discrepancy.pdf",
              make_facturx(render_pdf(z3, "de_classic", visible_overrides={"gross_text": _amount(shown, z3["currency"], "de")}),
                           render_cii(z3, "en16931"), "en16931"))
    record(p, "zugferd_facturx_pdf", z3, {"format": "zugferd_facturx_pdf", "discrepancy_field": "invoice.gross_amount",
                                          "visible_gross_amount": str(shown)},
           "visible PDF total is 90.00 higher than the embedded XML GrandTotalAmount")

    # --- ordinary digital PDFs ---
    d1 = document_from_raw(t, _pick(t, "pdf", language="de", min_lines=2, foreign=False, exclude=used))
    p = write(out_dir / "digital_de_classic.pdf", render_pdf(d1, "de_classic"))
    record(p, "digital_pdf", d1, {"format": "digital_pdf"}, "German table layout", "de_classic")
    d2 = document_from_raw(t, _pick(t, "pdf", language="en", exclude=used))
    p = write(out_dir / "digital_en_modern.pdf", render_pdf(d2, "en_modern"))
    record(p, "digital_pdf", d2, {"format": "digital_pdf"}, "English layout (labels, slash dates, Bill to)",
           "en_modern")
    d3 = multivat_document(t)
    p = write(out_dir / "digital_de_multivat.pdf", render_pdf(d3, "de_multivat"))
    record(p, "digital_pdf", d3, {"format": "digital_pdf"},
           "constructed fictional canteen invoice with 7 % and 19 % VAT (not in the operational data)", "de_multivat")

    # --- scanned-style PDFs ---
    s1 = document_from_raw(t, _pick(t, "scanned_pdf", language="de", min_lines=2, foreign=False, exclude=used))
    p = write(out_dir / "scanned_de.pdf", make_scanned_pdf(render_pdf(s1, "de_classic"), seed=501))
    record(p, "scanned_pdf", s1, {"format": "scanned_pdf"}, "image-only PDF, 200 dpi, rotated 0.35°, speckle noise",
           "de_classic")
    s2 = document_from_raw(t, _pick(t, "scanned_pdf", language="en", exclude=used))
    p = write(out_dir / "scanned_en.pdf", make_scanned_pdf(render_pdf(s2, "en_modern"), seed=502, angle=-0.25))
    record(p, "scanned_pdf", s2, {"format": "scanned_pdf"}, "image-only PDF, English layout", "en_modern")

    # --- edge cases ---
    write(edge_dir / "empty_invoice.pdf", b"")
    record(edge_dir / "empty_invoice.pdf", "edge_case", None, {"status": "rejected"}, "zero bytes")
    write(edge_dir / "corrupt_invoice.pdf", render_pdf(d1, "de_classic")[:700] + b"\n%%garbage\x00\x01 not a pdf body")
    record(edge_dir / "corrupt_invoice.pdf", "edge_case", None, {"status": "rejected"}, "truncated PDF")
    ubl_bytes = render_ubl(xr1).encode("utf-8")
    write(edge_dir / "invalid_xml_invoice.xml", ubl_bytes[: len(ubl_bytes) // 2])
    record(edge_dir / "invalid_xml_invoice.xml", "edge_case", None, {"status": "rejected"}, "truncated, not well-formed")
    xxe = (b'<?xml version="1.0"?>\n<!DOCTYPE Invoice [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>\n'
           b'<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"><ID>&xxe;</ID></Invoice>\n')
    write(edge_dir / "xxe_attempt.xml", xxe)
    record(edge_dir / "xxe_attempt.xml", "edge_case", None, {"status": "rejected"}, "external entity (XXE) attempt")
    write(edge_dir / "not_an_invoice.xml", b'<?xml version="1.0"?>\n<order><id>4500012345</id></order>\n')
    record(edge_dir / "not_an_invoice.xml", "edge_case", None, {"status": "unsupported"}, "well-formed, not an invoice")
    write(edge_dir / "xrechnung_saved_as.pdf", render_ubl(xr2).encode("utf-8"))
    record(edge_dir / "xrechnung_saved_as.pdf", "edge_case", xr2, {"format": "xrechnung_ubl"},
           "UBL XML with a .pdf extension: content wins over the extension")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo("invoice.txt", date_time=(2026, 1, 1, 0, 0, 0))
        zf.writestr(info, "Synthetic archive content")
    write(edge_dir / "invoice_archive.zip", buf.getvalue())
    record(edge_dir / "invoice_archive.zip", "edge_case", None, {"status": "unsupported"}, "ZIP container")
    write(edge_dir / "invoice_notes.txt", ("Rechnung 100186 – synthetic note, not an invoice document\n").encode("utf-8"))
    record(edge_dir / "invoice_notes.txt", "edge_case", None, {"status": "unsupported"}, "plain text")
    _encrypted(edge_dir, d1, record, write)
    # several / missing embedded XML
    alt = deepcopy(z1)
    alt["invoice_number"] = alt["invoice_number"] + "-ALT"
    p = write(edge_dir / "zugferd_multiple_xml.pdf",
              make_facturx(render_pdf(z1, "de_classic"), render_cii(z1, "en16931"), "en16931",
                           attachments={"invoice_copy.xml": render_cii(alt, "en16931"),
                                        "lieferschein.csv": b"position;menge\n1;10\n"}))
    record(p, "edge_case", z1, {"format": "zugferd_facturx_pdf", "embedded_invoice_xml": 2,
                                "selected_attachment": "factur-x.xml"},
           "two embedded invoice XML files and a CSV; the conventional name is selected and a warning raised")
    p = write(edge_dir / "pdf_without_invoice_xml.pdf", _attach_plain(render_pdf(d1, "de_classic"),
                                                                       {"lieferschein.csv": b"position;menge\n1;10\n"}))
    record(p, "edge_case", d1, {"format": "digital_pdf", "missing_embedded_xml": True},
           "PDF with an embedded CSV but no invoice XML: falls back to the text layer with a warning", "de_classic")
    # deliberate arithmetic / IBAN errors
    bad = deepcopy(xr1)
    bad["invoice_number"] = bad["invoice_number"] + "-ERR"
    bad["seller"]["iban"] = corrupt_iban_checksum(bad["seller"]["iban"])
    bad["totals"]["gross_amount"] = str(Decimal(bad["totals"]["gross_amount"]) + Decimal("10.00"))
    bad["lines"][0]["net_amount"] = str(Decimal(bad["lines"][0]["net_amount"]) + Decimal("1.00"))
    p = write(edge_dir / "xrechnung_with_errors.xml", render_ubl(bad).encode("utf-8"))
    record(p, "edge_case", bad, {"format": "xrechnung_ubl",
                                 "validation_errors": ["iban_checksum_invalid", "totals_mismatch", "line_amount_mismatch"]},
           "deliberate errors: IBAN checksum broken, gross +10.00, first line net +1.00")

    (out_dir / "README.md").write_text(_readme(manifest), encoding="utf-8")
    if expectations_path is not None:
        expectations_path.parent.mkdir(parents=True, exist_ok=True)
        expectations_path.write_text(json.dumps({"note": "Expected document content for tests only. Derived from the "
                                                         "same operational rows as the samples; not label data.",
                                                 "samples": manifest}, indent=2, ensure_ascii=False) + "\n",
                                     encoding="utf-8")
    return manifest


def _encrypted(edge_dir: Path, doc: dict[str, Any], record, write) -> None:  # type: ignore[no-untyped-def]
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415

    for name, user, note, status in (("encrypted_with_password.pdf", "geheim", "user password required", "rejected"),
                                     ("encrypted_empty_user_password.pdf", "", "owner password only (permissions)",
                                      "processed")):
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(render_pdf(doc, "de_classic"))))
        writer.encrypt(user_password=user, owner_password="owner-secret", algorithm="RC4-128")
        buf = io.BytesIO()
        writer.write(buf)
        p = write(edge_dir / name, buf.getvalue())
        record(p, "edge_case", doc if status == "processed" else None,
               {"status": status, **({"format": "digital_pdf"} if status == "processed" else {})}, note,
               "de_classic" if status == "processed" else None)


def _attach_plain(pdf: bytes, files: dict[str, bytes]) -> bytes:
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    for name, data in files.items():
        writer.add_attachment(name, data)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _readme(manifest: list[dict[str, Any]]) -> str:
    rows = "\n".join(f"| `{m['file']}` | {m['kind']} | {m['source_invoice_id'] or '–'} | {m['note']} |" for m in manifest)
    return f"""# Stage 5 synthetic invoice samples

**All documents in this folder are synthetic.** They describe the fictional company
NordWerk GmbH and fictional suppliers. Names, addresses, VAT IDs and IBANs are generated
(checksum-valid but fictional); no real company document or bank detail is used. Every
document carries a visible "synthetic / fictional" notice.

Regenerate with `python scripts/generate_invoice_samples.py` (needs the dev extra for reportlab).
The documents are built from the Stage 1 operational tables in `data/raw/` (never from labels),
so a document may contain the same discrepancies as its operational record.

| File | Kind | Source invoice | Note |
|---|---|---|---|
{rows}
"""
