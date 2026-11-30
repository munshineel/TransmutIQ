"""Selection of the invoice XML embedded in a ZUGFeRD / Factur-X (or XRechnung-in-PDF) file.

The embedded XML is read directly from the PDF's EmbeddedFiles name tree (pypdf); PDF text
is never used to reconstruct it. Every attachment is parsed with the same secure XML parser
as stand-alone files and identified by its root element, not by its file name.

Selection rule when several attachments are invoice XML: prefer the conventional file names
(``factur-x.xml``, ``zugferd-invoice.xml``, ``xrechnung.xml``, ``ZUGFeRD-invoice.xml``), then an
``/AFRelationship`` of ``Data``/``Alternative``/``Source``, then the first one. Every other
candidate is reported and a warning is raised, because the choice could matter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from transmutiq.document_intelligence.models import EmbeddedAttachment, XmlSyntax
from transmutiq.document_intelligence.pdf_parser import RawAttachment
from transmutiq.document_intelligence.xml_parser import (
    XmlIdentity,
    XmlSecurityError,
    identify_xml,
    looks_like_xml,
    safe_parse_xml,
)

#: Compared case-insensitively (ZUGFeRD 2.0 used "zugferd-invoice.xml", 2.1+ "factur-x.xml").
CONVENTIONAL_NAMES = ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml")
_RELATIONSHIP_RANK = {"Data": 0, "Alternative": 1, "Source": 2}


@dataclass
class EmbeddedInvoice:
    attachment: RawAttachment
    root: Any
    identity: XmlIdentity


@dataclass
class EmbeddedSelection:
    selected: EmbeddedInvoice | None
    attachments: list[EmbeddedAttachment]
    warnings: list[str] = field(default_factory=list)
    zugferd1_found: bool = False


def _rank(candidate: EmbeddedInvoice) -> tuple[int, int, str]:
    name = candidate.attachment.filename
    lower = [n.lower() for n in CONVENTIONAL_NAMES]
    name_rank = lower.index(name.lower()) if name.lower() in lower else len(lower)
    rel_rank = _RELATIONSHIP_RANK.get(candidate.attachment.relationship or "", 9)
    return name_rank, rel_rank, name


def select_invoice_xml(attachments: list[RawAttachment], *, max_xml_bytes: int, max_elements: int) -> EmbeddedSelection:
    reports: list[EmbeddedAttachment] = []
    candidates: list[EmbeddedInvoice] = []
    warnings: list[str] = []
    zugferd1 = False
    for att in attachments:
        report = EmbeddedAttachment(filename=att.filename, size_bytes=att.size_bytes, mime_type=att.mime_type,
                                    relationship=att.relationship, note=att.note)
        reports.append(report)
        if att.content is None:
            continue
        if not (att.filename.lower().endswith(".xml") or looks_like_xml(att.content)):
            report.note = report.note or "not XML"
            continue
        try:
            root = safe_parse_xml(att.content, max_bytes=max_xml_bytes, max_elements=max_elements)
        except (XmlSecurityError, etree.XMLSyntaxError) as exc:
            report.note = f"XML refused or invalid: {str(exc)[:150]}"
            warnings.append(f"embedded file {att.filename!r} is not usable XML: {str(exc)[:150]}")
            continue
        identity = identify_xml(root)
        if identity.syntax is XmlSyntax.ZUGFERD_1:
            zugferd1 = True
            report.note = "ZUGFeRD 1.0 XML (recognised, not parsed)"
            continue
        if identity.syntax in (XmlSyntax.UBL, XmlSyntax.CII):
            report.is_invoice_xml = True
            candidates.append(EmbeddedInvoice(att, root, identity))
        else:
            report.note = f"XML, but not an invoice ({identity.root_name})"
    selected = None
    if candidates:
        candidates.sort(key=_rank)
        selected = candidates[0]
        for report in reports:
            if report.filename == selected.attachment.filename and report.is_invoice_xml:
                report.selected = True
                break
        if len(candidates) > 1:
            others = ", ".join(repr(c.attachment.filename) for c in candidates[1:])
            warnings.append(f"{len(candidates)} embedded invoice XML files; {selected.attachment.filename!r} was "
                            f"selected by the documented rule, also present: {others}")
    elif attachments:
        warnings.append("PDF has embedded files but no embedded invoice XML; the visible PDF content is used")
    return EmbeddedSelection(selected, reports, warnings, zugferd1)
