"""Content-based document identification and file-safety checks.

The format is decided from the bytes, never from the file extension alone:

1. file safety: regular file (no symlink), not empty, within the size limit
2. signature sniffing: ``%PDF-`` (within the first 1024 bytes), PNG/JPEG/TIFF magic numbers,
   ZIP and OLE containers, XML prolog/root, plain text
3. XML: secure parse, root element + namespace -> UBL / CII / ZUGFeRD 1.0 / other,
   specification identifier -> XRechnung / Factur-X profile
4. PDF: pypdf inspection (encryption, page count, embedded files, active-content flags),
   embedded invoice XML selection, text-layer size -> ZUGFeRD/Factur-X, digital or scanned

The extension is compared with the sniffed type and a mismatch is reported (not trusted).
"""

from __future__ import annotations

import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lxml import etree

from transmutiq.document_intelligence.config import DocumentIntelligenceConfig
from transmutiq.document_intelligence.embedded_xml import EmbeddedSelection, select_invoice_xml
from transmutiq.document_intelligence.models import DocumentFormat, ProcessingStatus, XmlSyntax
from transmutiq.document_intelligence.pdf_parser import (
    PdfEncryptedError,
    PdfInspection,
    PdfOpenError,
    PdfText,
    extract_text_lines,
    inspect_pdf,
    is_pdf,
)
from transmutiq.document_intelligence.xml_parser import (
    XmlIdentity,
    XmlSecurityError,
    identify_xml,
    looks_like_xml,
    safe_parse_xml,
)

_MAGIC: tuple[tuple[bytes, str, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image", "image/png"),
    (b"\xff\xd8\xff", "image", "image/jpeg"),
    (b"II*\x00", "image", "image/tiff"),
    (b"MM\x00*", "image", "image/tiff"),
    (b"PK\x03\x04", "zip", "application/zip"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ole", "application/x-ole-storage"),
    (b"GIF8", "other_image", "image/gif"),
    (b"BM", "other_image", "image/bmp"),
)
_EXTENSION_KIND = {".pdf": "pdf", ".xml": "xml", ".png": "image", ".jpg": "image", ".jpeg": "image",
                   ".tif": "image", ".tiff": "image"}


@dataclass
class Sniff:
    kind: str  # pdf | xml | image | zip | ole | other_image | text | empty | unknown
    mime: str | None


def sniff_bytes(data: bytes) -> Sniff:
    if not data:
        return Sniff("empty", None)
    if is_pdf(data):
        return Sniff("pdf", "application/pdf")
    for magic, kind, mime in _MAGIC:
        if data.startswith(magic):
            return Sniff(kind, mime)
    if looks_like_xml(data):
        return Sniff("xml", "application/xml")
    try:
        data[:4096].decode("utf-8")
        return Sniff("text", "text/plain")
    except UnicodeDecodeError:
        return Sniff("unknown", "application/octet-stream")


@dataclass
class Identification:
    """Everything the pipeline needs to know about a file before field extraction."""

    sniff: Sniff
    extension_mime: str | None
    document_format: DocumentFormat
    status: ProcessingStatus | None = None  # set when the file cannot be processed further
    messages: list[str] = field(default_factory=list)
    xml_root: Any = None
    xml_identity: XmlIdentity | None = None
    pdf: PdfInspection | None = None
    pdf_text: PdfText | None = None
    embedded: EmbeddedSelection | None = None

    def reject(self, status: ProcessingStatus, message: str, fmt: DocumentFormat = DocumentFormat.UNREADABLE) -> None:
        self.status, self.document_format = status, fmt
        self.messages.append(message)


def check_file_safety(path: Path, config: DocumentIntelligenceConfig) -> str | None:
    """Return a reason to refuse the file, or None. Does not read the content."""
    if path.is_symlink():
        return "symbolic links are not followed"
    if not path.is_file():
        return "not a regular file"
    size = path.stat().st_size
    if size == 0:
        return "empty file"
    if size > config.max_file_bytes:
        return f"file larger than the limit ({size} > {config.max_file_bytes} bytes)"
    return None


def identify(data: bytes, filename: str, config: DocumentIntelligenceConfig) -> Identification:
    sniff = sniff_bytes(data)
    ext = Path(filename).suffix.lower()
    ident = Identification(sniff=sniff, extension_mime=mimetypes.guess_type(filename)[0],
                           document_format=DocumentFormat.UNREADABLE)
    expected = _EXTENSION_KIND.get(ext)
    if expected and sniff.kind not in (expected, "empty"):
        ident.messages.append(f"extension {ext!r} does not match the content ({sniff.kind}); content wins")
    if sniff.kind == "empty":
        ident.reject(ProcessingStatus.REJECTED, "empty file")
    elif len(data) > config.max_file_bytes:
        ident.reject(ProcessingStatus.REJECTED, f"file larger than the limit ({len(data)} bytes)")
    elif sniff.kind == "xml":
        _identify_xml(ident, data, config)
    elif sniff.kind == "pdf":
        _identify_pdf(ident, data, config)
    elif sniff.kind == "image":
        ident.document_format = DocumentFormat.SCANNED_IMAGE
    elif sniff.kind == "zip":
        ident.reject(ProcessingStatus.UNSUPPORTED, "ZIP container (e.g. DOCX/XLSX or an archive) is not an invoice "
                     "format handled here; archives are not unpacked", DocumentFormat.UNSUPPORTED)
    elif sniff.kind == "ole":
        ident.reject(ProcessingStatus.UNSUPPORTED, "legacy Office (OLE) document is not supported",
                     DocumentFormat.UNSUPPORTED)
    elif sniff.kind == "other_image":
        ident.reject(ProcessingStatus.UNSUPPORTED, f"{sniff.mime} images are not supported (use PNG, JPEG or TIFF)",
                     DocumentFormat.UNSUPPORTED)
    elif sniff.kind == "text":
        ident.reject(ProcessingStatus.UNSUPPORTED, "plain-text files are not an invoice format handled here",
                     DocumentFormat.UNSUPPORTED)
    else:
        ident.reject(ProcessingStatus.UNSUPPORTED, "unknown binary format", DocumentFormat.UNSUPPORTED)
    return ident


def _identify_xml(ident: Identification, data: bytes, config: DocumentIntelligenceConfig) -> None:
    try:
        root = safe_parse_xml(data, max_bytes=config.max_xml_bytes, max_elements=config.max_xml_elements)
    except XmlSecurityError as exc:
        ident.reject(ProcessingStatus.REJECTED, f"XML refused: {exc}")
        return
    except etree.XMLSyntaxError as exc:
        ident.reject(ProcessingStatus.REJECTED, f"invalid XML (not well-formed): {str(exc)[:200]}")
        return
    identity = identify_xml(root)
    ident.xml_root, ident.xml_identity = root, identity
    ident.messages.extend(identity.notes)
    if identity.syntax in (XmlSyntax.UBL, XmlSyntax.CII):
        ident.document_format = identity.document_format
    else:
        ident.reject(ProcessingStatus.UNSUPPORTED, "XML is not a supported invoice syntax (UBL 2.1 or CII D16B)",
                     DocumentFormat.UNSUPPORTED)


def _identify_pdf(ident: Identification, data: bytes, config: DocumentIntelligenceConfig) -> None:
    try:
        inspection = inspect_pdf(data, max_attachments=config.max_attachments, max_attachment_bytes=config.max_xml_bytes)
    except PdfEncryptedError as exc:
        ident.reject(ProcessingStatus.REJECTED, str(exc))
        return
    except PdfOpenError as exc:
        ident.reject(ProcessingStatus.REJECTED, f"corrupt or unreadable PDF: {exc}")
        return
    ident.pdf = inspection
    ident.messages.extend(inspection.messages)
    if inspection.security_flags:
        ident.messages.append("active PDF content present (" + ", ".join(inspection.security_flags)
                              + "); it is never executed")
    if inspection.attachments:
        ident.embedded = select_invoice_xml(inspection.attachments, max_xml_bytes=config.max_xml_bytes,
                                            max_elements=config.max_xml_elements)
        ident.messages.extend(ident.embedded.warnings)
        if ident.embedded.zugferd1_found and ident.embedded.selected is None:
            ident.messages.append("ZUGFeRD 1.0 attachment found; it is not parsed, the visible PDF content is used")
    try:
        ident.pdf_text = extract_text_lines(data, max_pages=config.max_pdf_pages)
    except PdfOpenError as exc:
        if ident.embedded and ident.embedded.selected:
            ident.messages.append(f"PDF text layer unreadable ({exc}); embedded XML still used")
        else:
            ident.reject(ProcessingStatus.REJECTED, f"corrupt or unreadable PDF: {exc}")
            return
    if ident.pdf_text:
        ident.messages.extend(ident.pdf_text.messages)
    if ident.embedded and ident.embedded.selected:
        ident.document_format = DocumentFormat.ZUGFERD_FACTURX_PDF
        return
    text = ident.pdf_text
    pages = max(1, text.pages_read if text else inspection.page_count)
    if text and text.characters / pages >= config.min_text_chars_per_page:
        ident.document_format = DocumentFormat.DIGITAL_PDF
    else:
        ident.document_format = DocumentFormat.SCANNED_PDF
