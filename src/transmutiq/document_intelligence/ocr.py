"""Optional OCR with the Tesseract command-line program.

* Tesseract is a *system* program (Apache-2.0), not a Python dependency. It is located at
  runtime from ``tesseract_cmd`` (config), the ``TESSERACT_CMD`` environment variable, or
  ``PATH``; on Windows the default UB Mannheim install folder is also checked.
* PDF pages are rendered with pypdfium2 (installed with pdfplumber), so no Poppler or
  Ghostscript is needed.
* Tesseract runs as a subprocess with a timeout and a fixed argument list (no shell). Its
  TSV output gives per-word confidences, which are recorded and used to scale field
  confidence. If Tesseract or a language pack is missing, OCR reports itself unavailable
  with installation instructions, and no text (and therefore no field) is produced.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from transmutiq.document_intelligence.extraction import TextLine

WINDOWS_DEFAULT_PATHS = (
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
)

INSTALL_INSTRUCTIONS = (
    "Install Tesseract OCR 5 with German and English language data, then rerun. "
    "Windows: install the UB Mannheim build (https://github.com/UB-Mannheim/tesseract/wiki, or "
    "'winget install --id UB-Mannheim.TesseractOCR') and tick 'German' under additional language data; "
    "if it is not on PATH set TESSERACT_CMD=C:\\Program Files\\Tesseract-OCR\\tesseract.exe. "
    "Debian/Ubuntu: 'sudo apt-get install tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng'. "
    "macOS: 'brew install tesseract tesseract-lang'. Check with: python scripts/process_invoice_documents.py --check-ocr"
)


@dataclass
class OcrAvailability:
    available: bool
    command: str | None = None
    version: str | None = None
    languages: list[str] = field(default_factory=list)
    missing_languages: list[str] = field(default_factory=list)
    renderer_available: bool = False
    message: str = ""


@dataclass
class OcrResult:
    lines: list[TextLine]
    pages_processed: int
    words: int
    mean_confidence: float | None
    low_confidence_words: int
    duration_ms: float
    dpi: int
    messages: list[str] = field(default_factory=list)


class OcrUnavailableError(RuntimeError):
    pass


def find_tesseract(explicit: str | None = None) -> str | None:
    for candidate in (explicit, os.environ.get("TESSERACT_CMD")):
        if candidate:
            path = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
            if path:
                return path
    found = shutil.which("tesseract")
    if found:
        return found
    if os.name == "nt":
        for path in WINDOWS_DEFAULT_PATHS:
            if path.is_file():
                return str(path)
    return None


def _renderer_available() -> bool:
    try:
        import pypdfium2  # noqa: F401, PLC0415
    except ImportError:
        return False
    return True


def check_availability(languages: str = "deu+eng", tesseract_cmd: str | None = None,
                       timeout: float = 20.0) -> OcrAvailability:
    """Probe Tesseract (version, language packs) and the PDF renderer. Never raises."""
    renderer = _renderer_available()
    cmd = find_tesseract(tesseract_cmd)
    if cmd is None:
        return OcrAvailability(False, renderer_available=renderer,
                               message=f"Tesseract executable not found. {INSTALL_INSTRUCTIONS}")
    try:
        version_out = subprocess.run([cmd, "--version"], capture_output=True, text=True, timeout=timeout, check=False)
        langs_out = subprocess.run([cmd, "--list-langs"], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return OcrAvailability(False, cmd, renderer_available=renderer,
                               message=f"Tesseract at {cmd} could not be run ({type(exc).__name__}). {INSTALL_INSTRUCTIONS}")
    first = (version_out.stdout or version_out.stderr).strip().splitlines()
    version = first[0].strip() if first else None
    installed = [ln.strip() for ln in (langs_out.stdout or "").splitlines()[1:] if ln.strip()]
    wanted = [lang for lang in languages.split("+") if lang]
    missing = [lang for lang in wanted if lang not in installed]
    if missing:
        return OcrAvailability(False, cmd, version, installed, missing, renderer,
                               message=f"Tesseract language data missing: {', '.join(missing)}. {INSTALL_INSTRUCTIONS}")
    if not renderer:
        return OcrAvailability(False, cmd, version, installed, [], False,
                               message="pypdfium2 (installed with pdfplumber) is required to render PDF pages for OCR")
    return OcrAvailability(True, cmd, version, installed, [], True, message="Tesseract available")


def render_pdf_pages(data: bytes, *, dpi: int, max_pages: int):  # type: ignore[no-untyped-def]
    """Render PDF pages to grayscale PIL images with pypdfium2 (no external programs)."""
    import pypdfium2 as pdfium  # noqa: PLC0415

    pdf = pdfium.PdfDocument(data)
    try:
        images = []
        for index in range(min(len(pdf), max_pages)):
            page = pdf[index]
            bitmap = page.render(scale=dpi / 72.0, grayscale=True)
            images.append(bitmap.to_pil())
            page.close()
        return images, len(pdf)
    finally:
        pdf.close()


def _parse_tsv(tsv: str, page_no: int, low_threshold: float) -> tuple[list[TextLine], list[float], int]:
    rows = tsv.splitlines()
    if not rows:
        return [], [], 0
    header = rows[0].split("\t")
    idx = {name: i for i, name in enumerate(header)}
    grouped: dict[tuple[int, int, int], list[tuple[str, float, tuple[int, int, int, int]]]] = {}
    confidences: list[float] = []
    low = 0
    for row in rows[1:]:
        cols = row.split("\t")
        if len(cols) != len(header) or cols[idx["level"]] != "5":
            continue
        text = cols[idx["text"]].strip()
        try:
            conf = float(cols[idx["conf"]])
        except ValueError:
            continue
        if not text or conf < 0:
            continue
        left, top = int(cols[idx["left"]]), int(cols[idx["top"]])
        width, height = int(cols[idx["width"]]), int(cols[idx["height"]])
        key = (int(cols[idx["block_num"]]), int(cols[idx["par_num"]]), int(cols[idx["line_num"]]))
        grouped.setdefault(key, []).append((text, conf, (left, top, left + width, top + height)))
        confidences.append(conf)
        if conf < low_threshold:
            low += 1
    lines = []
    for line_no, key in enumerate(sorted(grouped, key=lambda k: (min(w[2][1] for w in grouped[k]), k))):
        words = grouped[key]
        boxes = [w[2] for w in words]
        bbox = (float(min(b[0] for b in boxes)), float(min(b[1] for b in boxes)),
                float(max(b[2] for b in boxes)), float(max(b[3] for b in boxes)))
        mean = round(sum(w[1] for w in words) / len(words), 2)
        lines.append(TextLine(text=" ".join(w[0] for w in words), page=page_no, line_no=line_no, bbox=bbox,
                              confidence=mean))
    return lines, confidences, low


def run_ocr(images, availability: OcrAvailability, *, languages: str, timeout: float,  # type: ignore[no-untyped-def]
            dpi: int, low_threshold: float = 60.0) -> OcrResult:
    """OCR PIL images page by page; returns text lines with per-line mean word confidence."""
    if not availability.available or not availability.command:
        raise OcrUnavailableError(availability.message or "OCR unavailable")
    started = time.perf_counter()
    lines: list[TextLine] = []
    confidences: list[float] = []
    low_total = 0
    messages: list[str] = []
    with tempfile.TemporaryDirectory(prefix="transmutiq-ocr-") as tmp:
        for page_no, image in enumerate(images, start=1):
            img_path = Path(tmp) / f"page_{page_no}.png"
            buffer = io.BytesIO()
            image.save(buffer, format="PNG", dpi=(dpi, dpi))
            img_path.write_bytes(buffer.getvalue())
            cmd = [availability.command, str(img_path), "stdout", "-l", languages, "--psm", "6",
                   "--dpi", str(dpi), "tsv"]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False,
                                      encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                messages.append(f"page {page_no}: OCR timed out after {timeout:.0f} s")
                continue
            if proc.returncode != 0:
                messages.append(f"page {page_no}: tesseract exit code {proc.returncode}: {proc.stderr.strip()[:200]}")
                continue
            page_lines, confs, low = _parse_tsv(proc.stdout, page_no, low_threshold)
            lines.extend(page_lines)
            confidences.extend(confs)
            low_total += low
    mean = round(sum(confidences) / len(confidences), 2) if confidences else None
    return OcrResult(lines, len(images), len(confidences), mean, low_total,
                     round((time.perf_counter() - started) * 1000, 1), dpi, messages)
