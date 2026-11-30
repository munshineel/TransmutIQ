"""PDF inspection (pypdf) and text-layer extraction (pdfplumber).

Nothing in a PDF is ever executed: JavaScript, launch actions and forms are not run by
pypdf or pdfplumber. Their presence is only *reported* as a security flag. Encrypted PDFs
are opened only when they use an empty user password (owner-password restrictions only);
no password guessing is attempted.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from transmutiq.document_intelligence.extraction import TextLine

# pdfminer logs every malformed object at WARNING; the pipeline reports problems itself.
for _name in ("pdfminer", "pypdf"):
    logging.getLogger(_name).setLevel(logging.ERROR)

PDF_MAGIC = b"%PDF-"
_SECURITY_MARKERS = {
    "javascript": re.compile(rb"/(JavaScript|JS)\b"),
    "launch_action": re.compile(rb"/Launch\b"),
    "open_action": re.compile(rb"/OpenAction\b"),
    "submit_form": re.compile(rb"/SubmitForm\b"),
    "rich_media": re.compile(rb"/RichMedia\b"),
}


class PdfOpenError(ValueError):
    """The PDF cannot be opened (corrupt, truncated or not a PDF)."""


class PdfEncryptedError(ValueError):
    """The PDF is encrypted with a user password (content not accessible)."""


@dataclass
class RawAttachment:
    filename: str
    content: bytes | None
    size_bytes: int
    mime_type: str | None = None
    relationship: str | None = None
    note: str | None = None


@dataclass
class PdfInspection:
    page_count: int
    encrypted: bool = False
    opened_with_empty_password: bool = False
    attachments: list[RawAttachment] = field(default_factory=list)
    security_flags: list[str] = field(default_factory=list)
    xmp_conformance_level: str | None = None
    xmp_document_type: str | None = None
    messages: list[str] = field(default_factory=list)


def is_pdf(data: bytes) -> bool:
    # The header may be preceded by up to 1024 bytes of junk (PDF 1.7, Annex H).
    return PDF_MAGIC in data[:1024]


def security_flags(data: bytes) -> list[str]:
    """Markers of active content in the raw bytes (objects in compressed streams are not seen)."""
    return [name for name, pattern in _SECURITY_MARKERS.items() if pattern.search(data)]


def _pdf_name(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text[1:] if text.startswith("/") else text


def inspect_pdf(data: bytes, *, max_attachments: int = 20, max_attachment_bytes: int = 10 * 1024 * 1024) -> PdfInspection:
    """Open with pypdf, check encryption, list and read embedded files, read the Factur-X XMP hints."""
    from pypdf import PdfReader  # noqa: PLC0415
    from pypdf.errors import PdfReadError  # noqa: PLC0415

    if not is_pdf(data):
        raise PdfOpenError("missing %PDF- signature")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except (PdfReadError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise PdfOpenError(f"cannot open PDF: {type(exc).__name__}: {str(exc)[:200]}") from exc
    except Exception as exc:  # pypdf raises assorted errors on badly broken files
        raise PdfOpenError(f"cannot open PDF: {type(exc).__name__}: {str(exc)[:200]}") from exc

    result = PdfInspection(page_count=0, security_flags=security_flags(data))
    if reader.is_encrypted:
        result.encrypted = True
        try:
            opened = reader.decrypt("")
        except Exception as exc:  # e.g. AES without the optional crypto dependency
            raise PdfEncryptedError(f"encrypted PDF cannot be opened: {type(exc).__name__}: {str(exc)[:150]}") from exc
        if not opened:
            raise PdfEncryptedError("encrypted PDF requires a password; it is not processed (no password guessing)")
        result.opened_with_empty_password = True
        result.messages.append("PDF is encrypted with an empty user password (permissions only); opened read-only")
    try:
        result.page_count = len(reader.pages)
    except Exception as exc:
        raise PdfOpenError(f"cannot read the page tree: {type(exc).__name__}: {str(exc)[:200]}") from exc
    if result.page_count == 0:
        raise PdfOpenError("PDF has no pages")

    try:
        listed = list(reader.attachment_list)
    except Exception as exc:
        listed = []
        result.messages.append(f"embedded file list unreadable: {type(exc).__name__}")
    if len(listed) > max_attachments:
        result.messages.append(f"{len(listed)} embedded files; only the first {max_attachments} inspected")
        listed = listed[:max_attachments]
    for item in listed:
        name = str(getattr(item, "name", "") or "unnamed")
        relationship = _pdf_name(getattr(item, "associated_file_relationship", None))
        mime = _pdf_name(getattr(item, "subtype", None))
        if mime:
            mime = mime.replace("#2F", "/")
        declared = getattr(item, "size", None)
        if isinstance(declared, int) and declared > max_attachment_bytes:
            result.attachments.append(RawAttachment(name, None, declared, mime, relationship,
                                                    note=f"declared size above the {max_attachment_bytes}-byte limit"))
            continue
        try:
            content = item.content
        except Exception as exc:
            result.attachments.append(RawAttachment(name, None, 0, mime, relationship,
                                                    note=f"content unreadable: {type(exc).__name__}"))
            continue
        if content is not None and len(content) > max_attachment_bytes:
            result.attachments.append(RawAttachment(name, None, len(content), mime, relationship,
                                                    note=f"content above the {max_attachment_bytes}-byte limit"))
            continue
        result.attachments.append(RawAttachment(name, content, len(content or b""), mime, relationship))

    try:
        xmp = reader.xmp_metadata
        if xmp is not None:
            raw = xmp.rdf_root.toxml() if hasattr(xmp, "rdf_root") else ""
            level = re.search(r"ConformanceLevel>\s*([^<\s]+)\s*<", raw) or re.search(r'ConformanceLevel="([^"]+)"', raw)
            dtype = re.search(r"DocumentType>\s*([^<\s]+)\s*<", raw) or re.search(r'DocumentType="([^"]+)"', raw)
            result.xmp_conformance_level = level.group(1) if level else None
            result.xmp_document_type = dtype.group(1) if dtype else None
    except Exception:  # XMP is a hint only
        pass
    return result


@dataclass
class PdfText:
    lines: list[TextLine]
    page_count: int
    pages_read: int
    characters: int
    has_images: bool
    messages: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


def extract_text_lines(data: bytes, *, max_pages: int = 50) -> PdfText:
    """Text lines with bounding boxes from the PDF text layer (pdfplumber)."""
    import pdfplumber  # noqa: PLC0415

    lines: list[TextLine] = []
    messages: list[str] = []
    has_images = False
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:
        raise PdfOpenError(f"pdfplumber cannot open the PDF: {type(exc).__name__}: {str(exc)[:200]}") from exc
    with pdf:
        page_count = len(pdf.pages)
        pages = pdf.pages[:max_pages]
        if page_count > max_pages:
            messages.append(f"{page_count} pages; text read from the first {max_pages}")
        for page_no, page in enumerate(pages, start=1):
            try:
                if page.images:
                    has_images = True
                for idx, item in enumerate(page.extract_text_lines(layout=False, strip=True, return_chars=False)):
                    text = " ".join(str(item.get("text", "")).split())
                    if text:
                        lines.append(TextLine(text=text, page=page_no, line_no=idx,
                                              bbox=(round(float(item["x0"]), 1), round(float(item["top"]), 1),
                                                    round(float(item["x1"]), 1), round(float(item["bottom"]), 1))))
            except Exception as exc:
                messages.append(f"page {page_no}: text extraction failed ({type(exc).__name__})")
    characters = sum(len(line.text) for line in lines)
    return PdfText(lines, page_count, len(pages), characters, has_images, messages)
