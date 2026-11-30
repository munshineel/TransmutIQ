"""Secure, namespace-aware parsing of UBL 2.1 and UN/CEFACT CII invoice XML (lxml).

Supported syntaxes (see docs/methodology/INVOICE_EXTRACTION_METHODOLOGY.md):

* UBL 2.1 ``Invoice`` and ``CreditNote`` (OASIS), as used by XRechnung (UBL) and Peppol BIS 3.0
* UN/CEFACT Cross Industry Invoice D16B (``CrossIndustryInvoice``), as used by XRechnung (CII)
  and ZUGFeRD 2.x / Factur-X 1.0 (profiles MINIMUM, BASIC WL, BASIC, EN 16931, EXTENDED)
* ZUGFeRD 1.0 (``CrossIndustryDocument``) is *recognised* and reported, not parsed

Security: DOCTYPE/ENTITY declarations are rejected before parsing (XXE, entity expansion),
entities are never resolved, DTDs and network access are disabled, processing instructions
and comments are dropped, and file size and element count are bounded. XML content is
never executed or transformed (no XSLT).

Structure validation: optional XSD validation against the official schemas bundled with the
``factur-x`` package (Factur-X 1.0.7 profile XSDs and OASIS UBL 2.1 Invoice/CreditNote XSDs).
No Schematron (business-rule) validation is performed, so the result is *not* a statement of
XRechnung or EN 16931 conformance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from lxml import etree

from transmutiq.document_intelligence.models import (
    DocumentFormat,
    Evidence,
    ExtractedInvoiceDocument,
    ExtractionMethod,
    FieldStatus,
    FieldValue,
    LineItem,
    TaxBreakdown,
    ValidationFinding,
    Severity,
    XmlSyntax,
)

UBL_INVOICE_NS = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
UBL_CREDIT_NS = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
CII_NS = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
ZUGFERD1_NS = "urn:ferd:CrossIndustryDocument:invoice:1p0"

UBL_NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
CII_NSMAP = {
    "rsm": CII_NS,
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
}

#: Prior confidence of a value read from a well-formed structured XML element (before validation).
XML_BASE_CONFIDENCE = 0.95

_DTD_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


class XmlSecurityError(ValueError):
    """The XML uses a construct that is refused for security reasons (DTD, entities, size)."""


class XmlStructureError(ValueError):
    """The XML is well-formed but is not a supported invoice document."""


# ---------------------------------------------------------------------------
# Secure parsing
# ---------------------------------------------------------------------------
def _safe_parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False,
        huge_tree=False, remove_pis=True, remove_comments=True, recover=False,
    )


def safe_parse_xml(data: bytes, *, max_bytes: int = 10 * 1024 * 1024, max_elements: int = 200_000) -> Any:
    """Parse untrusted XML bytes; raises XmlSecurityError or etree.XMLSyntaxError."""
    if not data or not data.strip():
        raise XmlSecurityError("empty XML document")
    if len(data) > max_bytes:
        raise XmlSecurityError(f"XML larger than the limit ({len(data)} > {max_bytes} bytes)")
    if _DTD_RE.search(data):
        raise XmlSecurityError("DOCTYPE/ENTITY declarations are not allowed in invoice XML (XXE protection)")
    root = etree.fromstring(data, parser=_safe_parser())
    count = 0
    for _ in root.iter():
        count += 1
        if count > max_elements:
            raise XmlSecurityError(f"XML has more than {max_elements} elements")
    return root


def looks_like_xml(data: bytes) -> bool:
    head = data[:512].lstrip(b"\xef\xbb\xbf").lstrip()
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 BOM
        return True
    return head.startswith(b"<?xml") or (head.startswith(b"<") and not head[:5].lower().startswith(b"<html"))


# ---------------------------------------------------------------------------
# Identification
# ---------------------------------------------------------------------------
@dataclass
class XmlIdentity:
    syntax: XmlSyntax
    document_format: DocumentFormat
    root_name: str
    specification_id: str | None = None
    profile: str | None = None
    is_invoice: bool = True
    notes: list[str] = field(default_factory=list)


_FACTURX_PROFILES = {
    "urn:factur-x.eu:1p0:minimum": "Factur-X/ZUGFeRD MINIMUM",
    "urn:factur-x.eu:1p0:basicwl": "Factur-X/ZUGFeRD BASIC WL",
    "urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic": "Factur-X/ZUGFeRD BASIC",
    "urn:cen.eu:en16931:2017": "EN 16931 (Factur-X/ZUGFeRD EN 16931 / COMFORT)",
    "urn:cen.eu:en16931:2017#conformant#urn:factur-x.eu:1p0:extended": "Factur-X/ZUGFeRD EXTENDED",
    "urn:fdc:peppol.eu:2017:poacc:billing:3.0": "Peppol BIS Billing 3.0",
    "urn:zugferd.de:2p0:minimum": "ZUGFeRD 2.0 MINIMUM",
    "urn:zugferd.de:2p0:basicwl": "ZUGFeRD 2.0 BASIC WL",
    "urn:cen.eu:en16931:2017:compliant:factur-x.eu:1p0:basic": "ZUGFeRD 2.0 BASIC",
    "urn:cen.eu:en16931:2017#conformant#urn:zugferd.de:2p0:extended": "ZUGFeRD 2.0 EXTENDED",
}
#: Profiles that German guidance (BMF, 2024) does not accept as an e-invoice on their own.
INSUFFICIENT_PROFILES = {"Factur-X/ZUGFeRD MINIMUM", "Factur-X/ZUGFeRD BASIC WL", "ZUGFeRD 2.0 MINIMUM",
                         "ZUGFeRD 2.0 BASIC WL"}


def profile_from_specification(spec: str | None) -> str | None:
    if not spec:
        return None
    spec_clean = spec.strip()
    match = re.search(r"xrechnung_(\d+(?:\.\d+)*)", spec_clean, re.IGNORECASE)
    if match:
        return f"XRechnung {match.group(1)}"
    if "xrechnung" in spec_clean.lower():
        return "XRechnung"
    return _FACTURX_PROFILES.get(spec_clean, f"unknown ({spec_clean[:80]})")


def _localname(tag: Any) -> str:
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def identify_xml(root: Any) -> XmlIdentity:
    qname = etree.QName(root)
    ns, local = qname.namespace, qname.localname
    if ns in (UBL_INVOICE_NS, UBL_CREDIT_NS) and local in ("Invoice", "CreditNote"):
        spec = _text(root.find("cbc:CustomizationID", UBL_NS))
        profile = profile_from_specification(spec)
        is_xr = bool(profile and profile.startswith("XRechnung"))
        return XmlIdentity(XmlSyntax.UBL, DocumentFormat.XRECHNUNG_UBL if is_xr else DocumentFormat.EN16931_UBL,
                           local, spec, profile)
    if ns == CII_NS and local == "CrossIndustryInvoice":
        spec = _text(root.find("rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID",
                               CII_NSMAP))
        profile = profile_from_specification(spec)
        is_xr = bool(profile and profile.startswith("XRechnung"))
        return XmlIdentity(XmlSyntax.CII, DocumentFormat.XRECHNUNG_CII if is_xr else DocumentFormat.EN16931_CII,
                           local, spec, profile)
    if ns == ZUGFERD1_NS and local == "CrossIndustryDocument":
        return XmlIdentity(XmlSyntax.ZUGFERD_1, DocumentFormat.UNSUPPORTED, local, None, "ZUGFeRD 1.0",
                           is_invoice=True,
                           notes=["ZUGFeRD 1.0 is recognised but not parsed (superseded; Stage 5 parses ZUGFeRD 2.x "
                                  "/ Factur-X CII and UBL)"])
    return XmlIdentity(XmlSyntax.NONE, DocumentFormat.UNSUPPORTED, f"{{{ns}}}{local}" if ns else local,
                       is_invoice=False, notes=[f"XML root element {local!r} is not a supported invoice syntax"])


# ---------------------------------------------------------------------------
# Optional XSD validation (official schemas bundled with the factur-x package)
# ---------------------------------------------------------------------------
_FX_LEVELS = {
    "Factur-X/ZUGFeRD MINIMUM": "minimum", "Factur-X/ZUGFeRD BASIC WL": "basicwl", "Factur-X/ZUGFeRD BASIC": "basic",
    "EN 16931 (Factur-X/ZUGFeRD EN 16931 / COMFORT)": "en16931", "Factur-X/ZUGFeRD EXTENDED": "extended",
}


def xsd_validate(root: Any, identity: XmlIdentity) -> str:
    """Return ``valid: <schema>``, ``invalid: <reason>`` or ``not_available: <reason>``.

    The already securely parsed tree is passed to the validator, so factur-x never parses
    untrusted bytes itself. XRechnung CII is checked against the Factur-X EN 16931 XSD, a
    subset of CII D16B that covers the EN 16931 core (stated in the result).
    """
    try:
        import facturx  # noqa: PLC0415 - optional dependency
    except ImportError:
        return "not_available: factur-x package not installed"
    if identity.syntax is XmlSyntax.UBL:
        flavor = "ubl-2.1-invoice" if identity.root_name == "Invoice" else "ubl-2.1-creditnote"
        level, schema_name = None, f"OASIS UBL 2.1 {identity.root_name} XSD"
    elif identity.syntax is XmlSyntax.CII:
        flavor = "factur-x"
        level = _FX_LEVELS.get(identity.profile or "", "en16931")
        schema_name = f"Factur-X 1.0 {level.upper()} XSD (UN/CEFACT CII D16B subset)"
    else:
        return "not_applicable"
    try:
        facturx.xml_check_xsd(root, flavor=flavor, level=level or "autodetect")
    except Exception as exc:  # factur-x raises a plain Exception with the lxml error text
        message = re.sub(r"\s+", " ", str(exc))
        message = message.split("Here is the error, which may give you an idea on the cause of the problem:")[-1]
        return f"invalid: {schema_name}: {message.strip()[:300]}"
    return f"valid: {schema_name}"


# ---------------------------------------------------------------------------
# Field extraction helpers
# ---------------------------------------------------------------------------
def _text(el: Any) -> str | None:
    if el is None or el.text is None:
        return None
    value = " ".join(el.text.split())
    return value or None


def parse_xml_decimal(text: str | None) -> Decimal | None:
    if text is None:
        return None
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _cii_date(text: str | None, fmt: str | None) -> str | None:
    if not text:
        return None
    text = text.strip()
    if (fmt in (None, "102")) and re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    return None


class _Mapper:
    """Fills an ExtractedInvoiceDocument from one XML tree, recording an XPath per value."""

    def __init__(self, doc: ExtractedInvoiceDocument, root: Any, nsmap: dict[str, str], method: ExtractionMethod,
                 root_label: str, source_label: str) -> None:
        self.doc, self.root, self.ns, self.method = doc, root, nsmap, method
        self.root_label = root_label
        self.source_label = source_label  # e.g. "factur-x.xml" for embedded files
        self.findings: list[ValidationFinding] = []

    def evidence(self, path: str, value: str | None) -> Evidence:
        location = f"{self.source_label}:/{self.root_label}/{path}" if self.source_label else f"/{self.root_label}/{path}"
        return Evidence(source=self.method, location=location[:300], snippet=(value or "")[:300] or None)

    def first(self, *paths: str, base: Any = None) -> tuple[str | None, str | None]:
        node = self.root if base is None else base
        for path in paths:
            for el in node.findall(path, self.ns):
                value = _text(el)
                if value:
                    return value, path
        return None, None

    def set(self, fv: FieldValue, value: str | None, path: str | None, *, note: str | None = None) -> None:
        if value is None:
            return
        if fv.value_type == "decimal":
            dec = parse_xml_decimal(value)
            if dec is None:
                fv.status = FieldStatus.INVALID
                fv.method = self.method
                fv.evidence = [self.evidence(path or "", value)]
                fv.notes.append(f"value {value!r} is not a valid XML decimal")
                return
            value = str(dec)
        fv.value = value
        fv.method = self.method
        fv.status = FieldStatus.EXTRACTED
        fv.confidence = XML_BASE_CONFIDENCE
        fv.evidence = [self.evidence(path or "", value)]
        if note:
            fv.notes.append(note)

    def amount(self, path: str, currency: str | None, base: Any = None) -> tuple[str | None, str | None]:
        """Amount element; prefers the one in the document currency when several exist (UBL TaxTotal)."""
        node = self.root if base is None else base
        elements = node.findall(path, self.ns)
        if not elements:
            return None, None
        chosen = elements[0]
        if currency and len(elements) > 1:
            for el in elements:
                if el.get("currencyID") == currency:
                    chosen = el
                    break
        return _text(chosen), path


def _address(parts: list[str | None]) -> str | None:
    clean = [p for p in parts if p]
    return ", ".join(clean) if clean else None


def _derive_line_tax(line: LineItem) -> None:
    if line.net_amount is not None and line.vat_rate is not None:
        if line.vat_amount is None:
            line.vat_amount = (line.net_amount * line.vat_rate / Decimal(100)).quantize(Decimal("0.01"), ROUND_HALF_UP)
            line.derived_fields.append("vat_amount")
        if line.gross_amount is None:
            line.gross_amount = line.net_amount + line.vat_amount
            line.derived_fields.append("gross_amount")


def _unit_price(price: Decimal | None, base_qty: Decimal | None) -> Decimal | None:
    if price is None:
        return None
    if base_qty is not None and base_qty not in (Decimal(0), Decimal(1)):
        return price / base_qty
    return price


# ---------------------------------------------------------------------------
# UBL
# ---------------------------------------------------------------------------
def _map_ubl(m: _Mapper, identity: XmlIdentity) -> None:
    doc = m.doc
    inv = doc.invoice
    credit = identity.root_name == "CreditNote"
    m.set(inv.invoice_number, *m.first("cbc:ID"))
    m.set(inv.invoice_date, *m.first("cbc:IssueDate"))
    m.set(inv.due_date, *m.first("cbc:DueDate", "cac:PaymentMeans/cbc:PaymentDueDate"))
    m.set(inv.invoice_type_code, *m.first("cbc:CreditNoteTypeCode" if credit else "cbc:InvoiceTypeCode"))
    currency, cpath = m.first("cbc:DocumentCurrencyCode")
    m.set(inv.currency, currency, cpath)
    m.set(inv.purchase_order_reference, *m.first("cac:OrderReference/cbc:ID"))

    for role, info, is_supplier in (("cac:AccountingSupplierParty/cac:Party", doc.supplier, True),
                                    ("cac:AccountingCustomerParty/cac:Party", doc.customer, False)):
        m.set(info.name, *m.first(f"{role}/cac:PartyName/cbc:Name", f"{role}/cac:PartyLegalEntity/cbc:RegistrationName"))
        vat_path = f"{role}/cac:PartyTaxScheme"
        for scheme in m.root.findall(vat_path, m.ns):
            if (_text(scheme.find("cac:TaxScheme/cbc:ID", m.ns)) or "VAT").upper() == "VAT":
                value = _text(scheme.find("cbc:CompanyID", m.ns))
                if value:
                    m.set(info.vat_id, value, f"{vat_path}/cbc:CompanyID")
                    break
        addr = m.root.find(f"{role}/cac:PostalAddress", m.ns)
        if addr is not None:
            parts = [_text(addr.find(p, m.ns)) for p in ("cbc:StreetName", "cbc:AdditionalStreetName",
                                                         "cac:AddressLine/cbc:Line")]
            postal = " ".join(p for p in (_text(addr.find("cbc:PostalZone", m.ns)),
                                          _text(addr.find("cbc:CityName", m.ns))) if p)
            country = _text(addr.find("cac:Country/cbc:IdentificationCode", m.ns))
            m.set(info.address, _address([*parts, postal or None, country]), f"{role}/cac:PostalAddress")
            if is_supplier:
                m.set(doc.supplier.country, country, f"{role}/cac:PostalAddress/cac:Country/cbc:IdentificationCode")
    ibans = [(_text(el), "cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID")
             for el in m.root.findall("cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID", m.ns) if _text(el)]
    if ibans:
        m.set(doc.supplier.iban, ibans[0][0].replace(" ", ""), ibans[0][1],
              note=f"{len(ibans)} payee accounts in the document; the first is reported" if len(ibans) > 1 else None)

    tot = "cac:LegalMonetaryTotal"
    m.set(inv.line_total_amount, *m.amount(f"{tot}/cbc:LineExtensionAmount", currency))
    m.set(inv.net_amount, *m.amount(f"{tot}/cbc:TaxExclusiveAmount", currency))
    m.set(inv.gross_amount, *m.amount(f"{tot}/cbc:TaxInclusiveAmount", currency))
    m.set(inv.payable_amount, *m.amount(f"{tot}/cbc:PayableAmount", currency))
    m.set(inv.vat_amount, *m.amount("cac:TaxTotal/cbc:TaxAmount", currency))

    for tax_total in m.root.findall("cac:TaxTotal", m.ns):
        amount_el = tax_total.find("cbc:TaxAmount", m.ns)
        if currency and amount_el is not None and amount_el.get("currencyID") not in (None, currency):
            continue  # the second TaxTotal in the VAT accounting currency (BT-111)
        for sub in tax_total.findall("cac:TaxSubtotal", m.ns):
            path = "cac:TaxTotal/cac:TaxSubtotal"
            doc.tax_breakdown.append(TaxBreakdown(
                category_code=_text(sub.find("cac:TaxCategory/cbc:ID", m.ns)),
                rate=parse_xml_decimal(_text(sub.find("cac:TaxCategory/cbc:Percent", m.ns))),
                taxable_amount=parse_xml_decimal(_text(sub.find("cbc:TaxableAmount", m.ns))),
                tax_amount=parse_xml_decimal(_text(sub.find("cbc:TaxAmount", m.ns))),
                exemption_reason=_text(sub.find("cac:TaxCategory/cbc:TaxExemptionReason", m.ns)),
                method=m.method, confidence=XML_BASE_CONFIDENCE, evidence=[m.evidence(path, None)],
            ))

    line_tag = "cac:CreditNoteLine" if credit else "cac:InvoiceLine"
    qty_tag = "cbc:CreditedQuantity" if credit else "cbc:InvoicedQuantity"
    for idx, el in enumerate(m.root.findall(line_tag, m.ns), start=1):
        qty_el = el.find(qty_tag, m.ns)
        line = LineItem(
            position=_text(el.find("cbc:ID", m.ns)),
            description=_text(el.find("cac:Item/cbc:Name", m.ns)) or _text(el.find("cac:Item/cbc:Description", m.ns)),
            quantity=parse_xml_decimal(_text(qty_el)),
            unit=qty_el.get("unitCode") if qty_el is not None else None,
            unit_price=_unit_price(parse_xml_decimal(_text(el.find("cac:Price/cbc:PriceAmount", m.ns))),
                                   parse_xml_decimal(_text(el.find("cac:Price/cbc:BaseQuantity", m.ns)))),
            net_amount=parse_xml_decimal(_text(el.find("cbc:LineExtensionAmount", m.ns))),
            vat_rate=parse_xml_decimal(_text(el.find("cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", m.ns))),
            vat_category=_text(el.find("cac:Item/cac:ClassifiedTaxCategory/cbc:ID", m.ns)),
            method=m.method, confidence=XML_BASE_CONFIDENCE,
            evidence=[m.evidence(f"{line_tag}[{idx}]", None)],
        )
        _derive_line_tax(line)
        doc.line_items.append(line)


# ---------------------------------------------------------------------------
# CII
# ---------------------------------------------------------------------------
def _map_cii(m: _Mapper) -> None:
    doc = m.doc
    inv = doc.invoice
    t = "rsm:SupplyChainTradeTransaction"
    agr, dlv, stl = f"{t}/ram:ApplicableHeaderTradeAgreement", f"{t}/ram:ApplicableHeaderTradeDelivery", \
        f"{t}/ram:ApplicableHeaderTradeSettlement"
    del dlv
    m.set(inv.invoice_number, *m.first("rsm:ExchangedDocument/ram:ID"))
    m.set(inv.invoice_type_code, *m.first("rsm:ExchangedDocument/ram:TypeCode"))
    issue_path = "rsm:ExchangedDocument/ram:IssueDateTime/udt:DateTimeString"
    issue_el = m.root.find(issue_path, m.ns)
    issue = _cii_date(_text(issue_el), issue_el.get("format") if issue_el is not None else None)
    if issue_el is not None and issue is None:
        m.findings.append(ValidationFinding(code="xml_date_format", severity=Severity.ERROR, field="invoice.invoice_date",
                                            message="IssueDateTime is not in format 102 (YYYYMMDD)",
                                            stated_value=_text(issue_el)))
    m.set(inv.invoice_date, issue, issue_path)
    due_path = f"{stl}/ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString"
    due_el = m.root.find(due_path, m.ns)
    m.set(inv.due_date, _cii_date(_text(due_el), due_el.get("format") if due_el is not None else None), due_path)
    currency, cpath = m.first(f"{stl}/ram:InvoiceCurrencyCode")
    m.set(inv.currency, currency, cpath)
    m.set(inv.purchase_order_reference, *m.first(f"{agr}/ram:BuyerOrderReferencedDocument/ram:IssuerAssignedID"))

    for role, info, is_supplier in ((f"{agr}/ram:SellerTradeParty", doc.supplier, True),
                                    (f"{agr}/ram:BuyerTradeParty", doc.customer, False)):
        m.set(info.name, *m.first(f"{role}/ram:Name"))
        for reg in m.root.findall(f"{role}/ram:SpecifiedTaxRegistration/ram:ID", m.ns):
            if reg.get("schemeID", "VA") == "VA" and _text(reg):
                m.set(info.vat_id, _text(reg), f"{role}/ram:SpecifiedTaxRegistration/ram:ID[@schemeID='VA']")
                break
        addr = m.root.find(f"{role}/ram:PostalTradeAddress", m.ns)
        if addr is not None:
            parts = [_text(addr.find(p, m.ns)) for p in ("ram:LineOne", "ram:LineTwo", "ram:LineThree")]
            postal = " ".join(p for p in (_text(addr.find("ram:PostcodeCode", m.ns)),
                                          _text(addr.find("ram:CityName", m.ns))) if p)
            country = _text(addr.find("ram:CountryID", m.ns))
            m.set(info.address, _address([*parts, postal or None, country]), f"{role}/ram:PostalTradeAddress")
            if is_supplier:
                m.set(doc.supplier.country, country, f"{role}/ram:PostalTradeAddress/ram:CountryID")
    iban_path = f"{stl}/ram:SpecifiedTradeSettlementPaymentMeans/ram:PayeePartyCreditorFinancialAccount/ram:IBANID"
    ibans = [_text(el) for el in m.root.findall(iban_path, m.ns) if _text(el)]
    if ibans:
        m.set(doc.supplier.iban, ibans[0].replace(" ", ""), iban_path,
              note=f"{len(ibans)} payee accounts in the document; the first is reported" if len(ibans) > 1 else None)

    summ = f"{stl}/ram:SpecifiedTradeSettlementHeaderMonetarySummation"
    m.set(inv.line_total_amount, *m.amount(f"{summ}/ram:LineTotalAmount", currency))
    m.set(inv.net_amount, *m.amount(f"{summ}/ram:TaxBasisTotalAmount", currency))
    m.set(inv.vat_amount, *m.amount(f"{summ}/ram:TaxTotalAmount", currency))
    m.set(inv.gross_amount, *m.amount(f"{summ}/ram:GrandTotalAmount", currency))
    m.set(inv.payable_amount, *m.amount(f"{summ}/ram:DuePayableAmount", currency))

    for tax in m.root.findall(f"{stl}/ram:ApplicableTradeTax", m.ns):
        doc.tax_breakdown.append(TaxBreakdown(
            category_code=_text(tax.find("ram:CategoryCode", m.ns)),
            rate=parse_xml_decimal(_text(tax.find("ram:RateApplicablePercent", m.ns))),
            taxable_amount=parse_xml_decimal(_text(tax.find("ram:BasisAmount", m.ns))),
            tax_amount=parse_xml_decimal(_text(tax.find("ram:CalculatedAmount", m.ns))),
            exemption_reason=_text(tax.find("ram:ExemptionReason", m.ns)),
            method=m.method, confidence=XML_BASE_CONFIDENCE, evidence=[m.evidence(f"{stl}/ram:ApplicableTradeTax", None)],
        ))

    for idx, el in enumerate(m.root.findall(f"{t}/ram:IncludedSupplyChainTradeLineItem", m.ns), start=1):
        qty_el = el.find("ram:SpecifiedLineTradeDelivery/ram:BilledQuantity", m.ns)
        price_base = "ram:SpecifiedLineTradeAgreement/ram:NetPriceProductTradePrice"
        line = LineItem(
            position=_text(el.find("ram:AssociatedDocumentLineDocument/ram:LineID", m.ns)),
            description=_text(el.find("ram:SpecifiedTradeProduct/ram:Name", m.ns)),
            quantity=parse_xml_decimal(_text(qty_el)),
            unit=qty_el.get("unitCode") if qty_el is not None else None,
            unit_price=_unit_price(parse_xml_decimal(_text(el.find(f"{price_base}/ram:ChargeAmount", m.ns))),
                                   parse_xml_decimal(_text(el.find(f"{price_base}/ram:BasisQuantity", m.ns)))),
            net_amount=parse_xml_decimal(_text(el.find(
                "ram:SpecifiedLineTradeSettlement/ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount",
                m.ns))),
            vat_rate=parse_xml_decimal(_text(el.find(
                "ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:RateApplicablePercent", m.ns))),
            vat_category=_text(el.find("ram:SpecifiedLineTradeSettlement/ram:ApplicableTradeTax/ram:CategoryCode", m.ns)),
            method=m.method, confidence=XML_BASE_CONFIDENCE,
            evidence=[m.evidence(f"{t}/ram:IncludedSupplyChainTradeLineItem[{idx}]", None)],
        )
        _derive_line_tax(line)
        doc.line_items.append(line)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def extract_from_xml(doc: ExtractedInvoiceDocument, root: Any, identity: XmlIdentity, *,
                     method: ExtractionMethod = ExtractionMethod.XML, source_label: str = "",
                     max_line_items: int = 2_000) -> list[ValidationFinding]:
    """Populate ``doc`` from a parsed invoice tree. Returns structural findings."""
    if identity.syntax is XmlSyntax.UBL:
        mapper = _Mapper(doc, root, UBL_NS, method, identity.root_name, source_label)
        _map_ubl(mapper, identity)
    elif identity.syntax is XmlSyntax.CII:
        mapper = _Mapper(doc, root, CII_NSMAP, method, "rsm:CrossIndustryInvoice", source_label)
        _map_cii(mapper)
    else:
        raise XmlStructureError(f"unsupported XML syntax: {identity.syntax.value}")
    findings = list(mapper.findings)
    if len(doc.line_items) > max_line_items:
        findings.append(ValidationFinding(code="line_item_limit", severity=Severity.WARNING, field="line_items",
                                          message=f"{len(doc.line_items)} lines; only the first {max_line_items} kept"))
        del doc.line_items[max_line_items:]
    if identity.profile in INSUFFICIENT_PROFILES:
        findings.append(ValidationFinding(
            code="profile_not_an_invoice", severity=Severity.WARNING, field="metadata.profile",
            message=f"{identity.profile} carries too little structured data to serve as an e-invoice on its own "
                    "(German BMF guidance, 2024); the PDF content is the invoice"))
    if identity.profile and identity.profile.startswith("unknown"):
        findings.append(ValidationFinding(code="unknown_specification", severity=Severity.INFO,
                                          field="metadata.specification_id",
                                          message=f"specification identifier not recognised: {identity.specification_id}"))
    if identity.syntax is XmlSyntax.UBL and identity.root_name == "CreditNote":
        findings.append(ValidationFinding(code="credit_note", severity=Severity.INFO, field="invoice.invoice_type_code",
                                          message="document is a UBL CreditNote; amounts are credit amounts"))
    return findings
