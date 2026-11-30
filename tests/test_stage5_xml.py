"""Stage 5: secure, namespace-aware XRechnung / EN 16931 XML parsing (UBL 2.1 and CII)."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from lxml import etree

from tests.stage5_support import SAMPLES, STAGE1_SAMPLES, doc_dict, processor
from transmutiq.data_generation.stage1.documents import render_ubl
from transmutiq.document_intelligence.models import (
    DocumentFormat,
    ExtractionMethod,
    FieldStatus,
    ProcessingStatus,
    XmlSyntax,
)
from transmutiq.document_intelligence.samples import render_cii
from transmutiq.document_intelligence.xml_parser import (
    XmlSecurityError,
    identify_xml,
    profile_from_specification,
    safe_parse_xml,
)


def _process(data: bytes, name: str = "invoice.xml"):
    return processor().process_bytes(data, name)


def test_xrechnung_ubl_fields_lines_and_breakdown() -> None:
    doc = _process(render_ubl(doc_dict()).encode())
    m = doc.metadata
    assert (m.detected_format, m.xml_syntax, m.profile) == (DocumentFormat.XRECHNUNG_UBL, XmlSyntax.UBL, "XRechnung 3.0")
    assert m.extraction_method is ExtractionMethod.XML and m.processing_status is ProcessingStatus.COMPLETED
    assert m.schema_validation == "valid: OASIS UBL 2.1 Invoice XSD"
    inv = doc.invoice
    assert (inv.invoice_number.value, inv.invoice_date.value, inv.due_date.value) == ("RE-TEST-0001", "2026-03-02",
                                                                                      "2026-04-01")
    assert inv.purchase_order_reference.value == "4500099001" and inv.currency.value == "EUR"
    assert (inv.net_amount.value, inv.vat_amount.value, inv.gross_amount.value) == ("149.30", "28.37", "177.67")
    assert inv.vat_rate.value == "19" and inv.vat_rate.method is ExtractionMethod.DERIVED
    assert doc.supplier.name.value == "Musterteile Nord GmbH" and doc.supplier.vat_id.value == "DE192837463"
    assert doc.supplier.iban.value == "DE84990011220012345678" and doc.supplier.country.value == "DE"
    assert doc.customer.name.value == "NordWerk GmbH" and doc.customer.vat_id.value == "DE293847560"
    assert doc.supplier.address.value == "Teststraße 1, 28195 Bremen, DE"
    assert len(doc.line_items) == 2
    first = doc.line_items[0]
    assert (first.quantity, first.unit, first.unit_price, first.net_amount, first.vat_rate) == (
        Decimal("10"), "H87", Decimal("12.50"), Decimal("125.00"), Decimal("19"))
    assert first.vat_amount == Decimal("23.75") and set(first.derived_fields) == {"vat_amount", "gross_amount"}
    assert [(t.rate, t.taxable_amount, t.tax_amount, t.category_code) for t in doc.tax_breakdown] == [
        (Decimal("19"), Decimal("149.30"), Decimal("28.37"), "S")]
    assert inv.invoice_number.evidence[0].location == "/Invoice/cbc:ID"
    assert inv.gross_amount.status is FieldStatus.EXTRACTED and inv.gross_amount.confidence >= 0.95


def test_cii_xrechnung_and_factur_x_profiles() -> None:
    for profile, fmt, label in (("xrechnung", DocumentFormat.XRECHNUNG_CII, "XRechnung 3.0"),
                                ("en16931", DocumentFormat.EN16931_CII, "EN 16931 (Factur-X/ZUGFeRD EN 16931 / COMFORT)"),
                                ("basic", DocumentFormat.EN16931_CII, "Factur-X/ZUGFeRD BASIC")):
        doc = _process(render_cii(doc_dict(), profile))
        assert doc.metadata.detected_format is fmt and doc.metadata.profile == label, profile
        assert doc.metadata.xml_syntax is XmlSyntax.CII
        assert doc.metadata.schema_validation.startswith("valid: Factur-X 1.0"), doc.metadata.schema_validation
        assert doc.invoice.invoice_date.value == "2026-03-02" and doc.invoice.due_date.value == "2026-04-01"
        assert doc.invoice.gross_amount.value == "177.67" and doc.supplier.iban.value == "DE84990011220012345678"
        assert len(doc.line_items) == 2 and doc.tax_breakdown[0].tax_amount == Decimal("28.37")
        assert doc.metadata.processing_status is ProcessingStatus.COMPLETED


def test_ubl_and_cii_give_the_same_values() -> None:
    ubl, cii = _process(render_ubl(doc_dict()).encode()), _process(render_cii(doc_dict(), "xrechnung"))
    keys = ["invoice.invoice_number", "invoice.invoice_date", "invoice.due_date", "invoice.currency",
            "invoice.net_amount", "invoice.vat_amount", "invoice.gross_amount", "supplier.vat_id", "supplier.iban",
            "customer.vat_id", "invoice.purchase_order_reference"]
    assert {k: ubl.field(k).value for k in keys} == {k: cii.field(k).value for k in keys}


def test_parsing_is_namespace_aware_not_prefix_based() -> None:
    xml = render_ubl(doc_dict()).replace("cbc:", "b:").replace("xmlns:cbc=", "xmlns:b=") \
        .replace("cac:", "a:").replace("xmlns:cac=", "xmlns:a=")
    doc = _process(xml.encode())
    assert doc.invoice.gross_amount.value == "177.67" and len(doc.line_items) == 2
    wrong_ns = render_ubl(doc_dict()).replace("CommonBasicComponents-2", "CommonBasicComponents-9")
    other = _process(wrong_ns.encode())
    assert other.invoice.invoice_number.value is None  # same prefixes, unknown namespace: nothing is read


@pytest.mark.parametrize("spec,expected", [
    ("urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0", "XRechnung 3.0"),
    ("urn:cen.eu:en16931:2017#compliant#urn:xoev-de:kosit:standard:xrechnung_2.3", "XRechnung 2.3"),
    ("urn:factur-x.eu:1p0:minimum", "Factur-X/ZUGFeRD MINIMUM"),
    ("urn:factur-x.eu:1p0:basicwl", "Factur-X/ZUGFeRD BASIC WL"),
    ("urn:cen.eu:en16931:2017#conformant#urn:factur-x.eu:1p0:extended", "Factur-X/ZUGFeRD EXTENDED"),
    ("urn:fdc:peppol.eu:2017:poacc:billing:3.0", "Peppol BIS Billing 3.0"),
    ("urn:example:other", "unknown (urn:example:other)"),
])
def test_profile_identification(spec: str, expected: str) -> None:
    assert profile_from_specification(spec) == expected


def test_minimum_profile_is_flagged_as_not_an_invoice_on_its_own() -> None:
    xml = render_cii(doc_dict(), "basic").replace(b"urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic",
                                                  b"urn:factur-x.eu:1p0:basicwl")
    doc = _process(xml)
    assert doc.metadata.profile == "Factur-X/ZUGFeRD BASIC WL"
    assert "profile_not_an_invoice" in {f.code for f in doc.validation_findings}


def test_xsd_violation_is_reported_not_hidden() -> None:
    xml = render_ubl(doc_dict()).replace("<cbc:IssueDate>2026-03-02</cbc:IssueDate>",
                                         "<cbc:IssueDate>2026-03-02</cbc:IssueDate><cbc:Bogus>1</cbc:Bogus>")
    doc = _process(xml.encode())
    assert doc.metadata.schema_validation.startswith("invalid: OASIS UBL 2.1 Invoice XSD")
    assert "xsd_invalid" in {f.code for f in doc.validation_findings}
    assert doc.invoice.invoice_number.confidence < 0.95  # XSD failure lowers XML-sourced confidence


def test_credit_note_is_parsed() -> None:
    xml = render_ubl(doc_dict()).replace("Invoice-2", "CreditNote-2").replace("<Invoice", "<CreditNote") \
        .replace("</Invoice>", "</CreditNote>").replace("cac:InvoiceLine", "cac:CreditNoteLine") \
        .replace("cbc:InvoicedQuantity", "cbc:CreditedQuantity").replace("cbc:InvoiceTypeCode>380", "cbc:CreditNoteTypeCode>381") \
        .replace("</cbc:InvoiceTypeCode>", "</cbc:CreditNoteTypeCode>")
    doc = _process(xml.encode())
    assert doc.metadata.detected_format is DocumentFormat.XRECHNUNG_UBL
    assert doc.invoice.invoice_type_code.value == "381" and len(doc.line_items) == 2
    assert "credit_note" in {f.code for f in doc.validation_findings}


@pytest.mark.parametrize("payload,reason", [
    (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>', "DOCTYPE"),
    (b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]><lolz>&lol2;</lolz>',
     "DOCTYPE"),
    (b"", "empty"),
])
def test_unsafe_xml_is_refused(payload: bytes, reason: str) -> None:
    with pytest.raises(XmlSecurityError, match=reason):
        safe_parse_xml(payload)


def test_xml_limits() -> None:
    with pytest.raises(XmlSecurityError, match="larger"):
        safe_parse_xml(b"<a>" + b"x" * 2000 + b"</a>", max_bytes=1000)
    with pytest.raises(XmlSecurityError, match="elements"):
        safe_parse_xml(b"<a>" + b"<b/>" * 50 + b"</a>", max_elements=10)


def test_invalid_and_unsupported_xml_documents() -> None:
    broken = _process(render_ubl(doc_dict()).encode()[:500])
    assert broken.metadata.processing_status is ProcessingStatus.REJECTED
    assert "not well-formed" in " ".join(broken.metadata.messages)
    other = _process(b"<?xml version='1.0'?><order><id>1</id></order>")
    assert other.metadata.processing_status is ProcessingStatus.UNSUPPORTED
    zf1 = _process(b"<?xml version='1.0'?><rsm:CrossIndustryDocument xmlns:rsm='urn:ferd:CrossIndustryDocument:invoice:1p0'/>")
    assert zf1.metadata.processing_status is ProcessingStatus.UNSUPPORTED and zf1.metadata.profile == "ZUGFeRD 1.0"
    assert any("ZUGFeRD 1.0 is recognised" in m for m in zf1.metadata.messages)


def test_identify_xml_root() -> None:
    root = etree.fromstring(render_cii(doc_dict(), "en16931"))
    ident = identify_xml(root)
    assert ident.syntax is XmlSyntax.CII and ident.specification_id == "urn:cen.eu:en16931:2017"


def test_missing_required_xml_fields_are_reported_missing_not_invented() -> None:
    xml = render_ubl(doc_dict()).replace("<cbc:IssueDate>2026-03-02</cbc:IssueDate>", "")
    doc = _process(xml.encode())
    assert doc.invoice.invoice_date.value is None and doc.invoice.invoice_date.status is FieldStatus.MISSING
    assert doc.metadata.processing_status is ProcessingStatus.PARTIAL
    assert ("required_field_missing", "invoice.invoice_date") in {(f.code, f.field) for f in doc.validation_findings}


def test_stage1_sample_xml_files_parse_and_match_their_json() -> None:
    files = sorted(STAGE1_SAMPLES.glob("*.xml"))
    assert len(files) == 3
    for path in files:
        content = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        doc = processor().process_file(path)
        assert doc.metadata.detected_format is DocumentFormat.XRECHNUNG_UBL
        assert doc.invoice.invoice_number.value == content["invoice_number"]
        assert doc.invoice.gross_amount.as_decimal() == Decimal(content["totals"]["gross_amount"])
        assert doc.supplier.iban.value == content["seller"]["iban"]
        assert len(doc.line_items) == len(content["lines"])


def test_committed_xml_samples_validate_against_official_xsd() -> None:
    for name in ("xrechnung_ubl_de.xml", "xrechnung_ubl_foreign_supplier.xml", "xrechnung_cii_de.xml"):
        doc = processor().process_file(SAMPLES / name)
        assert doc.metadata.schema_validation.startswith("valid:"), (name, doc.metadata.schema_validation)
