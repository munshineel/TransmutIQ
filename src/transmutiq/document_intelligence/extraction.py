"""Deterministic invoice field extraction from text lines (PDF text layer or OCR).

The rules are label-driven, not position-driven, so different supplier layouts work as long
as fields carry a common German or English label (``Rechnungsnummer`` / ``Invoice number``,
``Fällig am`` / ``Due date``, ``Nettobetrag`` / ``Net amount`` ...). Identifiers with a fixed
structure (IBAN, VAT ID) are found by pattern anywhere in the text. Supplier and customer
names and addresses are found by heuristics (legal form, position, recipient labels) and are
therefore reported as *inferred* with a lower confidence.

No value is ever invented: a field that no rule finds stays ``missing``. Ambiguous values
(e.g. ``03/04/2025``) are kept but marked ``uncertain``.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from transmutiq.document_intelligence.models import (
    Evidence,
    ExtractionMethod,
    FieldStatus,
    FieldValue,
    LineItem,
    TaxBreakdown,
    ValueType,
)


@dataclass(frozen=True)
class TextLine:
    """One line of document text with its location (and OCR confidence when from OCR)."""

    text: str
    page: int
    line_no: int
    bbox: tuple[float, float, float, float] | None = None
    confidence: float | None = None  # mean OCR word confidence 0-100; None for a PDF text layer


#: Prior confidence of a labelled value by method (before validation; see confidence.py).
LABELLED_CONFIDENCE = {ExtractionMethod.PDF_TEXT: 0.85, ExtractionMethod.OCR: 0.80}
HEURISTIC_CONFIDENCE = {ExtractionMethod.PDF_TEXT: 0.65, ExtractionMethod.OCR: 0.55}
TABLE_CONFIDENCE = {ExtractionMethod.PDF_TEXT: 0.80, ExtractionMethod.OCR: 0.70}
AMBIGUITY_FACTOR = 0.6

CURRENCY_CODES = ("EUR", "GBP", "CHF", "USD", "PLN", "CZK", "DKK", "SEK", "NOK", "HUF", "RON", "BGN")
CURRENCY_SYMBOLS = {"€": "EUR", "£": "GBP"}  # "$" is ambiguous and never mapped

# ---------------------------------------------------------------------------
# Value parsers
# ---------------------------------------------------------------------------
_MONTHS = {
    "januar": 1, "jänner": 1, "january": 1, "jan": 1, "februar": 2, "february": 2, "feb": 2, "märz": 3, "maerz": 3,
    "march": 3, "mär": 3, "mar": 3, "april": 4, "apr": 4, "mai": 5, "may": 5, "juni": 6, "june": 6, "jun": 6,
    "juli": 7, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "oktober": 10,
    "october": 10, "okt": 10, "oct": 10, "november": 11, "nov": 11, "dezember": 12, "december": 12, "dez": 12,
    "dec": 12,
}
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
DATE_PATTERN = (rf"(?:\d{{1,2}}\.\s?\d{{1,2}}\.\s?\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}/\d{{1,2}}/\d{{4}}"
                rf"|\d{{1,2}}\.?\s+(?:{_MONTH_RE})\.?\s+\d{{4}}|(?:{_MONTH_RE})\.?\s+\d{{1,2}},?\s+\d{{4}})")
#: Money amount with exactly two decimals, optional thousands separators (1.234,56 / 1,234.56 / 1 234,56).
AMOUNT_PATTERN = r"[-−]?\d{1,3}(?:[.,\u00a0\u202f ']\d{3})*[.,]\d{2}(?!\d)|[-−]?\d+[.,]\d{2}(?!\d)"
PRICE_PATTERN = r"[-−]?\d{1,3}(?:[.,\u00a0\u202f ']\d{3})*[.,]\d{2,4}(?!\d)|[-−]?\d+[.,]\d{2,4}(?!\d)"
_CUR = r"(?:EUR|GBP|CHF|USD|PLN|CZK|DKK|SEK|€|£)"


def parse_amount(raw: str) -> Decimal | None:
    """Parse a printed money amount into Decimal. The last ``.`` or ``,`` is the decimal separator."""
    text = raw.strip().replace("−", "-")
    for token in (*CURRENCY_CODES, *CURRENCY_SYMBOLS):
        text = text.replace(token, "")
    text = re.sub(r"[\s\u00a0\u202f']", "", text)
    if not text:
        return None
    last = max(text.rfind("."), text.rfind(","))
    if last == -1:
        normalized = text
    else:
        normalized = re.sub(r"[.,]", "", text[:last]) + "." + text[last + 1:]
    try:
        value = Decimal(normalized)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def parse_date(raw: str) -> tuple[str | None, bool]:
    """Return (ISO date, ambiguous). Slash dates are read day-first (European), flagged if ambiguous."""
    text = raw.strip().rstrip(".")
    try:
        if m := re.fullmatch(r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})", text):
            return date(int(m[3]), int(m[2]), int(m[1])).isoformat(), False
        if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text):
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat(), False
        if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text):
            day, month = int(m[1]), int(m[2])
            ambiguous = day <= 12 and month <= 12 and day != month
            return date(int(m[3]), month, day).isoformat(), ambiguous
        if m := re.fullmatch(rf"(\d{{1,2}})\.?\s+({_MONTH_RE})\.?\s+(\d{{4}})", text, re.IGNORECASE):
            return date(int(m[3]), _MONTHS[m[2].lower()], int(m[1])).isoformat(), False
        if m := re.fullmatch(rf"({_MONTH_RE})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})", text, re.IGNORECASE):
            return date(int(m[3]), _MONTHS[m[1].lower()], int(m[2])).isoformat(), False
    except ValueError:
        return None, False
    return None, False


def detect_language(text: str) -> str | None:
    lower = text.lower()
    de = sum(lower.count(w) for w in ("rechnung", "datum", "betrag", "netto", "ust", "mwst", "fällig", "fallig",
                                      "bestellung",
                                      "menge", "summe"))
    en = sum(lower.count(w) for w in ("invoice", "date", "amount", "net", "vat", "due", "order", "quantity", "total"))
    if de == en == 0:
        return None
    return "de" if de >= en else "en"


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------
_I = re.IGNORECASE
INVOICE_NUMBER_RE = re.compile(
    r"\b(?:Rechnungs-?\s?(?:nummer|nr\.?)|Rechnung\s+(?:Nr\.?|Nummer|No\.?)|Beleg-?(?:nummer|nr\.?)"
    r"|Invoice\s+(?:No\.?|Number|Nr\.?|#)|Invoice\s*#)\s*[:.#]?\s*(?P<v>[A-Z0-9][A-Z0-9\-/._]{1,34})", _I)
PO_RE = re.compile(
    r"(?:\bIhre\s+Bestellung(?:\s+(?:Nr\.?|vom))?|\bIhre\s+Bestell-?Nr\.?|\bBestell(?:nummer|-?Nr\.?)"
    r"|\bBestellung\s+Nr\.?|\bYour\s+order(?:\s+(?:no\.?|number|ref(?:erence)?))?"
    r"|\bPurchase\s+order(?:\s+(?:no\.?|number|ref(?:erence)?))?|(?-i:\bPO)(?:\s*(?:No\.?|Number|#|Ref(?:erence)?))?"
    r"|\bOrder\s+(?:No\.?|Number|Ref(?:erence)?))\s*[:.#]?\s*(?P<v>[A-Z0-9][A-Z0-9\-/]{3,30})", _I)
DUE_DATE_RE = re.compile(
    r"\b(?:F(?:ä|ae|a|á|à|é|è)llig(?:keitsdatum|\s+am|\s+bis)?|Zahlbar\s+bis(?:\s+zum)?|Zahlungsziel|Due\s+date|Payment\s+due(?:\s+date)?"
    rf"|Due(?:\s+on)?|Pay\s+by)\s*[:.]?\s*(?P<v>{DATE_PATTERN})", _I)
INVOICE_DATE_RE = re.compile(
    rf"\b(?:Rechnungsdatum|Belegdatum|Datum\s+der\s+Rechnung|Invoice\s+date|Date\s+of\s+invoice)\s*[:.]?\s*(?P<v>{DATE_PATTERN})",
    _I)
GENERIC_DATE_RE = re.compile(rf"^(?:Datum|Date)\s*[:.]?\s*(?P<v>{DATE_PATTERN})", _I)
IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?)\b")
VAT_ID_RE = re.compile(
    r"\b(DE ?\d{9}|ATU\d{8}|NL\d{9}B\d{2}|FR[0-9A-Z]{2}\d{9}|IT\d{11}|PL\d{10}|CZ\d{8,10}|DK\d{8}|BE[01]\d{9}"
    r"|ES[A-Z0-9]\d{7}[A-Z0-9]|LU\d{8}|SE\d{12}|GB\d{9}(?:\d{3})?|IE\d{7}[A-Z]{1,2}|PT\d{9}|FI\d{8}|HU\d{8}"
    r"|SK\d{10}|SI\d{8}|RO\d{2,10}|BG\d{9,10}|HR\d{11}|LT\d{9,12}|LV\d{11}|EE\d{9}|EL\d{9}|CY\d{8}[A-Z]|MT\d{8}"
    r"|CHE[- ]?\d{3}\.\d{3}\.\d{3}(?: ?(?:MWST|TVA|IVA))?)\b")
CUSTOMER_CONTEXT_RE = re.compile(r"\b(Ihre|your|Kunde|Kunden|customer|Leistungsempf(?:ä|ae|a|á|à|é|è)nger|Rechnungsempf(?:ä|ae|a|á|à|é|è)nger|buyer|"
                                 r"bill\s+to|invoice\s+to)\b", _I)
NET_RE = re.compile(r"\b(?:Netto-?(?:betrag|summe|wert)?|Summe\s+netto|Gesamt\s+netto|Zwischensumme|Warenwert"
                    r"|Net\s+(?:amount|total|value)|Total\s+net|Sub-?total)\b", _I)
VAT_LINE_RE = re.compile(r"\b(?:USt\.?|MwSt\.?|Umsatzsteuer|Mehrwertsteuer|VAT|Tax)\b(?!-?\s?Id)(?![-\s]?(?:ID|Reg|No))"
                         r"[^%\d\n]{0,25}?(?P<rate>\d{1,2}(?:[.,]\d{1,2})?)\s*%", _I)
VAT_TOTAL_RE = re.compile(r"\b(?:Summe\s+(?:USt|MwSt|Umsatzsteuer)|(?:USt|MwSt|Umsatzsteuer)\.?\s+gesamt"
                          r"|Total\s+(?:VAT|tax)|(?:VAT|Tax)\s+total)\b", _I)
GROSS_RE = re.compile(r"\b(?:Rechnungsbetrag|Gesamtbetrag|Brutto-?(?:betrag|summe)?|Endbetrag|Zahlbetrag"
                      r"|Zu\s+zahlen(?:der\s+Betrag)?|Gesamtsumme|Invoice\s+total|Total\s+(?:amount|due|gross|payable)"
                      r"|Amount\s+(?:due|payable)|Gross\s+(?:amount|total)|Grand\s+total|Total)\b", _I)
BASE_RE = re.compile(rf"\b(?:auf|on|of|von|from)\s+(?P<base>{AMOUNT_PATTERN})", _I)
LEGAL_FORM_RE = re.compile(
    r"(?:GmbH(?:\s*&\s*Co\.?\s*KG)?|\bAG|\bSE|\bKG|\bOHG|\be\.\s?K\.|\bUG(?:\s*\(haftungsbeschränkt\))?|\bGbR"
    r"|\bLtd\.?|\bLimited|\bPLC|\bLLP|\bB\.V\.|\bN\.V\.|\bBV|\bNV|\bS\.A\.S?\.?|\bSAS|\bSARL|\bSRL|\bS\.?p\.?A\.?|\bS\.à\s?r\.l\.|\bS\.p\.A\.|\bS\.r\.l\."
    r"|\bSp\.\s?z\s?[o0]\.\s?[o0]\.|\bs\.r\.o\.|\ba\.s\.|\bA/S|\bApS|\bAB|\bOy|\bKGaA)(?=$|[\s,.·|])")
RECIPIENT_LABEL_RE = re.compile(r"^(?:Rechnungsempf(?:ä|ae|a|á|à|é|è)nger|Rechnungsadresse|Kunde|An|Bill\s+to|Invoice\s+to|Sold\s+to"
                                r"|Customer)\s*:?\s*(?P<rest>.*)$", _I)
POSTAL_RE = re.compile(r"\b(?:[A-Z]{1,2}-)?\d{4,5}\s+[A-ZÄÖÜ][\wäöüß\-]+|\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b")
NON_NAME_RE = re.compile(r"\b(Rechnung|Invoice|USt|VAT|IBAN|BIC|Bank|Tel|Fax|E-Mail|www\.|Seite|Page|Lieferschein)\b", _I)

LINE_ROW_RE = re.compile(
    rf"^(?:(?P<pos>\d{{1,3}})\s+)?(?P<desc>[^\d\s].*?)\s+(?P<qty>\d{{1,7}}(?:[.,]\d{{1,3}})?)\s*"
    rf"(?P<unit>[A-Za-zÄÖÜäöü]{{1,12}}\.?)?\s+(?:x\s+)?(?P<price>{PRICE_PATTERN})(?:\s*{_CUR})?"
    rf"(?:\s+(?P<rate>\d{{1,2}}(?:[.,]\d{{1,2}})?)\s*%)?\s+(?P<net>{AMOUNT_PATTERN})(?:\s*{_CUR})?$")


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------
@dataclass
class TextExtraction:
    """Field values found in text by one method (PDF text or OCR), before validation."""

    method: ExtractionMethod
    fields: dict[str, FieldValue] = field(default_factory=dict)
    line_items: list[LineItem] = field(default_factory=list)
    tax_breakdown: list[TaxBreakdown] = field(default_factory=list)
    language: str | None = None
    notes: list[str] = field(default_factory=list)


_FIELD_TYPES: dict[str, ValueType] = {
    "supplier.name": "text", "supplier.vat_id": "code", "supplier.iban": "code", "supplier.address": "text",
    "supplier.country": "code", "customer.name": "text", "customer.vat_id": "code", "customer.address": "text",
    "invoice.invoice_number": "code", "invoice.invoice_date": "date", "invoice.due_date": "date",
    "invoice.purchase_order_reference": "code", "invoice.currency": "code", "invoice.net_amount": "decimal",
    "invoice.vat_rate": "decimal", "invoice.vat_amount": "decimal", "invoice.gross_amount": "decimal",
}


class _Builder:
    def __init__(self, method: ExtractionMethod) -> None:
        self.method = method
        self.result = TextExtraction(method=method)

    def evidence(self, line: TextLine, snippet: str | None = None) -> Evidence:
        return Evidence(source=self.method, location=f"page {line.page}, line {line.line_no + 1}", page=line.page,
                        bbox=line.bbox, snippet=(snippet or line.text)[:300], ocr_confidence=line.confidence)

    def confidence(self, base: float, line: TextLine, ambiguous: bool = False) -> float:
        value = base
        if line.confidence is not None:  # OCR: scale by the line's mean word confidence
            value *= max(0.0, min(line.confidence, 100.0)) / 100.0
        if ambiguous:
            value *= AMBIGUITY_FACTOR
        return round(min(value, 0.99), 4)

    def put(self, name: str, value: str | None, line: TextLine, *, base: float, status: FieldStatus,
            ambiguous: bool = False, note: str | None = None) -> None:
        if value is None or name in self.result.fields:
            return
        fv = FieldValue(name=name.split(".", 1)[1] if name.startswith("invoice.") else name.replace(".", "_"),
                        value_type=_FIELD_TYPES[name])
        fv.value = value
        fv.method = self.method
        fv.status = FieldStatus.UNCERTAIN if ambiguous else status
        fv.confidence = self.confidence(base, line, ambiguous)
        fv.evidence = [self.evidence(line)]
        if note:
            fv.notes.append(note)
        self.result.fields[name] = fv


def _has_digit(value: str) -> bool:
    return any(ch.isdigit() for ch in value)


def _iban_candidates(text: str) -> list[str]:
    from transmutiq.data_generation.models import iban_is_valid  # noqa: PLC0415
    from transmutiq.data_generation.stage1.reference import IBAN_LENGTHS  # noqa: PLC0415

    out = []
    for m in IBAN_RE.finditer(text):
        compact = m.group(1).replace(" ", "")
        expected = IBAN_LENGTHS.get(compact[:2])
        if expected and len(compact) > expected and iban_is_valid(compact[:expected]):
            compact = compact[:expected]
        out.append(compact)
    return out


def extract_from_text(lines: list[TextLine], method: ExtractionMethod) -> TextExtraction:
    """Apply the deterministic rules to text lines (any layout, German or English labels)."""
    b = _Builder(method)
    res = b.result
    labelled, heuristic, table = LABELLED_CONFIDENCE[method], HEURISTIC_CONFIDENCE[method], TABLE_CONFIDENCE[method]
    full_text = "\n".join(line.text for line in lines)
    res.language = detect_language(full_text)

    due_lines: set[int] = set()
    vat_ids: list[tuple[str, TextLine, bool]] = []
    for idx, line in enumerate(lines):
        text = line.text
        if m := INVOICE_NUMBER_RE.search(text):
            if _has_digit(m["v"]):
                b.put("invoice.invoice_number", m["v"].rstrip(".,"), line, base=labelled, status=FieldStatus.EXTRACTED)
        if m := DUE_DATE_RE.search(text):
            iso, amb = parse_date(m["v"])
            if iso:
                due_lines.add(idx)
                b.put("invoice.due_date", iso, line, base=labelled, status=FieldStatus.EXTRACTED, ambiguous=amb,
                      note="day-first reading of a slash date" if amb else None)
        if m := INVOICE_DATE_RE.search(text):
            iso, amb = parse_date(m["v"])
            if iso:
                b.put("invoice.invoice_date", iso, line, base=labelled, status=FieldStatus.EXTRACTED, ambiguous=amb,
                      note="day-first reading of a slash date" if amb else None)
        if m := PO_RE.search(text):
            if _has_digit(m["v"]):
                b.put("invoice.purchase_order_reference", m["v"].rstrip(".,"), line, base=labelled,
                      status=FieldStatus.EXTRACTED)
        for vm in VAT_ID_RE.finditer(text):
            vat_ids.append((vm.group(1).replace(" ", "") if vm.group(1).startswith("DE") else vm.group(1), line,
                            bool(CUSTOMER_CONTEXT_RE.search(text))))
    if "invoice.invoice_date" not in res.fields:
        for idx, line in enumerate(lines):
            if idx in due_lines:
                continue
            if m := GENERIC_DATE_RE.search(line.text):
                iso, amb = parse_date(m["v"])
                if iso:
                    b.put("invoice.invoice_date", iso, line, base=heuristic, status=FieldStatus.INFERRED, ambiguous=amb,
                          note="generic 'Datum/Date' label")
                    break

    # --- IBAN: prefer a line labelled IBAN ---
    iban_line = next((ln for ln in lines if "IBAN" in ln.text.upper() and _iban_candidates(ln.text)), None)
    if iban_line is None:
        iban_line = next((ln for ln in lines if _iban_candidates(ln.text)
                          and not VAT_ID_RE.fullmatch(_iban_candidates(ln.text)[0])), None)
    if iban_line is not None:
        candidates = _iban_candidates(iban_line.text.split("IBAN", 1)[-1] if "IBAN" in iban_line.text.upper()
                                      else iban_line.text) or _iban_candidates(iban_line.text)
        if candidates:
            labelled_iban = "IBAN" in iban_line.text.upper()
            b.put("supplier.iban", candidates[0], iban_line, base=labelled if labelled_iban else heuristic,
                  status=FieldStatus.EXTRACTED if labelled_iban else FieldStatus.INFERRED)

    # --- VAT IDs: customer context wins, otherwise first = supplier, second = customer (inferred) ---
    supplier_vat = next(((v, ln) for v, ln, cust in vat_ids if not cust), None)
    customer_vat = next(((v, ln) for v, ln, cust in vat_ids if cust), None)
    if supplier_vat:
        b.put("supplier.vat_id", supplier_vat[0], supplier_vat[1], base=labelled, status=FieldStatus.EXTRACTED)
    if customer_vat:
        b.put("customer.vat_id", customer_vat[0], customer_vat[1], base=labelled, status=FieldStatus.EXTRACTED)
    elif supplier_vat:
        other = next(((v, ln) for v, ln, _ in vat_ids if v != supplier_vat[0]), None)
        if other:
            b.put("customer.vat_id", other[0], other[1], base=heuristic, status=FieldStatus.INFERRED,
                  note="second VAT ID in the document, no customer label")

    _extract_amounts(b, lines, labelled)
    _extract_currency(b, lines, labelled, heuristic)
    _extract_parties(b, lines, heuristic)
    _extract_line_items(b, lines, table)
    return res


def _amounts_in(text: str) -> list[str]:
    return [m.group(0) for m in re.finditer(AMOUNT_PATTERN, text)]


def _extract_amounts(b: _Builder, lines: list[TextLine], base: float) -> None:
    res = b.result
    vat_total: tuple[Decimal, TextLine] | None = None
    for line in lines:
        text = line.text
        amounts = _amounts_in(text)
        if not amounts:
            continue
        if VAT_TOTAL_RE.search(text) and not VAT_LINE_RE.search(text):
            value = parse_amount(amounts[-1])
            if value is not None and vat_total is None:
                vat_total = (value, line)
            continue
        if vm := VAT_LINE_RE.search(text):
            rate = parse_amount(vm["rate"].replace(",", ".") + ("" if re.search(r"[.,]", vm["rate"]) else ".00"))
            tax = parse_amount(amounts[-1])
            base_m = BASE_RE.search(text)
            taxable = parse_amount(base_m["base"]) if base_m else None
            if rate is not None and tax is not None and not LINE_ROW_RE.match(text):
                res.tax_breakdown.append(TaxBreakdown(
                    rate=rate.normalize() if rate == rate.to_integral() else rate, taxable_amount=taxable,
                    tax_amount=tax, method=b.method, confidence=b.confidence(base, line), evidence=[b.evidence(line)]))
            continue
        if NET_RE.search(text):
            value = parse_amount(amounts[-1])
            if value is not None:
                b.put("invoice.net_amount", str(value), line, base=base, status=FieldStatus.EXTRACTED)
            continue
        if GROSS_RE.search(text) and not LINE_ROW_RE.match(text):
            value = parse_amount(amounts[-1])
            if value is not None:
                b.put("invoice.gross_amount", str(value), line, base=base, status=FieldStatus.EXTRACTED)
    if vat_total is not None:
        b.put("invoice.vat_amount", str(vat_total[0]), vat_total[1], base=base, status=FieldStatus.EXTRACTED)
    elif res.tax_breakdown:
        first_line = TextLine(text="", page=res.tax_breakdown[0].evidence[0].page or 1, line_no=0)
        total = sum((t.tax_amount for t in res.tax_breakdown if t.tax_amount is not None), Decimal("0"))
        if len(res.tax_breakdown) == 1:
            ev = res.tax_breakdown[0].evidence[0]
            line = next((ln for ln in lines if ln.text == ev.snippet), first_line)
            b.put("invoice.vat_amount", str(total), line, base=base, status=FieldStatus.EXTRACTED)
        else:
            fv = FieldValue(name="vat_amount", value_type="decimal")
            fv.value = str(total)
            fv.method = ExtractionMethod.DERIVED
            fv.status = FieldStatus.INFERRED
            fv.confidence = round(min(t.confidence for t in res.tax_breakdown) * 0.9, 4)
            fv.evidence = [e for t in res.tax_breakdown for e in t.evidence]
            fv.notes.append(f"sum of {len(res.tax_breakdown)} VAT lines (no printed VAT total)")
            res.fields["invoice.vat_amount"] = fv


def _extract_currency(b: _Builder, lines: list[TextLine], labelled: float, heuristic: float) -> None:
    codes: Counter[str] = Counter()
    first_line: dict[str, TextLine] = {}
    symbols: Counter[str] = Counter()
    for line in lines:
        for code in re.findall(r"\b(" + "|".join(CURRENCY_CODES) + r")\b", line.text):
            codes[code] += 1
            first_line.setdefault(code, line)
        for sym, code in CURRENCY_SYMBOLS.items():
            if sym in line.text:
                symbols[code] += line.text.count(sym)
                first_line.setdefault("sym:" + code, line)
    if codes:
        code, _ = codes.most_common(1)[0]
        ambiguous = len(codes) > 1
        b.put("invoice.currency", code, first_line[code], base=labelled, status=FieldStatus.EXTRACTED,
              ambiguous=ambiguous, note=f"several currency codes in the text: {dict(codes)}" if ambiguous else None)
    elif symbols:
        code, _ = symbols.most_common(1)[0]
        b.put("invoice.currency", code, first_line["sym:" + code], base=heuristic, status=FieldStatus.INFERRED,
              ambiguous=len(symbols) > 1, note="currency inferred from the currency symbol")


_TRAILING_LABEL_RE = re.compile(
    r"\s(?:Invoice\s+(?:No|date|number)|Due\s+date|Purchase\s+order|Customer\s+VAT|Rechnungsdatum|F(?:ä|ae|a|á|à|é|è)llig"
    r"|Ihre\s+Bestellung|Lieferschein|INVOICE|RECHNUNG)\b.*$")


def _strip_labels(text: str) -> str:
    """Cut text that a two-column layout put on the same line (e.g. 'NordWerk GmbH Invoice date: ...')."""
    return _TRAILING_LABEL_RE.sub("", text).strip()


def _name_candidate(text: str) -> str | None:
    """Company name = text up to the end of its legal form, if the part before it is not a label line."""
    m = LEGAL_FORM_RE.search(text)
    if not m:
        return None
    name = re.split(r"\s[·|•]\s|\t", text[: m.end()])[-1].strip(" ,;:")
    if NON_NAME_RE.search(name) or RECIPIENT_LABEL_RE.match(name) or len(name) < 3:
        return None
    return name


def _clean_name(text: str) -> str:
    candidate = _name_candidate(text)
    if candidate:
        return candidate
    text = re.split(r"\s[·|•]\s|\s{2,}|\t", _strip_labels(text))[0]
    return text.strip(" ,;:")


def _extract_parties(b: _Builder, lines: list[TextLine], heuristic: float) -> None:
    header = lines[:30]
    supplier_idx = None
    for idx, line in enumerate(header):
        name = _name_candidate(line.text)
        if name and not RECIPIENT_LABEL_RE.match(line.text):
            supplier_idx = idx
            b.put("supplier.name", name, line, base=heuristic, status=FieldStatus.INFERRED,
                  note="first line with a company legal form in the document header")
            break
    if supplier_idx is not None:
        addr_line = _address_after(header, supplier_idx)
        if addr_line is not None:
            b.put("supplier.address", addr_line[0], addr_line[1], base=heuristic * 0.9, status=FieldStatus.INFERRED)
    # customer: explicit recipient label first, then the next legal-form line after the supplier
    customer_idx = None
    for idx, line in enumerate(header):
        if m := RECIPIENT_LABEL_RE.match(line.text):
            rest = m["rest"].strip()
            if rest and LEGAL_FORM_RE.search(rest):
                customer_idx = idx
                b.put("customer.name", _clean_name(rest), line, base=heuristic, status=FieldStatus.INFERRED,
                      note="name after a recipient label")
            elif idx + 1 < len(header):
                customer_idx = idx + 1
                b.put("customer.name", _clean_name(header[idx + 1].text), header[idx + 1], base=heuristic,
                      status=FieldStatus.INFERRED, note="line after a recipient label")
            break
    if customer_idx is None and supplier_idx is not None:
        supplier_name = b.result.fields["supplier.name"].value
        for idx in range(supplier_idx + 1, len(header)):
            line = header[idx]
            name = _name_candidate(line.text)
            if name and name != supplier_name:
                customer_idx = idx
                b.put("customer.name", name, line, base=heuristic * 0.9, status=FieldStatus.INFERRED,
                      note="second company name in the document header")
                break
    if customer_idx is not None:
        addr_line = _address_after(header, customer_idx)
        if addr_line is not None:
            b.put("customer.address", addr_line[0], addr_line[1], base=heuristic * 0.9, status=FieldStatus.INFERRED)
    # supplier country from the supplier VAT ID prefix (inferred)
    vat = b.result.fields.get("supplier.vat_id")
    if vat and vat.value and vat.value[:2].isalpha():
        prefix = vat.value[:2].upper()
        country = {"EL": "GR", "CH": "CH"}.get(prefix, prefix)
        line = TextLine(text=vat.evidence[0].snippet or "", page=vat.evidence[0].page or 1,
                        line_no=0, bbox=vat.evidence[0].bbox, confidence=vat.evidence[0].ocr_confidence)
        b.put("supplier.country", country, line, base=heuristic, status=FieldStatus.INFERRED,
              note="country prefix of the supplier VAT ID")


def _address_after(lines: list[TextLine], idx: int) -> tuple[str, TextLine] | None:
    """Address on the name line (after a separator) or in up to three following lines ending with a postal code."""
    same = re.split(r"\s[·|•]\s", _strip_labels(lines[idx].text), maxsplit=1)
    if len(same) == 2 and POSTAL_RE.search(same[1]):
        return same[1].replace(" · ", ", ").replace(" | ", ", ").strip(), lines[idx]
    parts: list[str] = []
    for line in lines[idx + 1: idx + 4]:
        text = _strip_labels(line.text)
        if not text or NON_NAME_RE.search(text) or LEGAL_FORM_RE.search(text):
            break
        parts.append(text.replace(" · ", ", ").replace(" | ", ", "))
        if POSTAL_RE.search(text):
            return ", ".join(parts), lines[idx + 1]
    return None


def _extract_line_items(b: _Builder, lines: list[TextLine], base: float) -> None:
    for line in lines:
        m = LINE_ROW_RE.match(line.text)
        if not m:
            continue
        desc = m["desc"].strip()
        if NET_RE.search(desc) or GROSS_RE.search(desc) or VAT_LINE_RE.search(line.text.split(m["net"])[0] + " ") \
                and not m["rate"]:
            continue
        qty = parse_amount(m["qty"]) if re.search(r"[.,]", m["qty"]) else Decimal(m["qty"])
        price, net = parse_amount(m["price"]), parse_amount(m["net"])
        if qty is None or price is None or net is None:
            continue
        arithmetic_ok = abs(qty * price - net) <= Decimal("0.05") + abs(net) * Decimal("0.0005")
        if not m["pos"] and not arithmetic_ok:
            continue  # without a position number only rows that add up are accepted as line items
        rate = parse_amount(m["rate"].replace(",", ".") + ("" if re.search(r"[.,]", m["rate"]) else ".00")) \
            if m["rate"] else None
        b.result.line_items.append(LineItem(
            position=m["pos"], description=desc, quantity=qty, unit=m["unit"], unit_price=price, net_amount=net,
            vat_rate=rate.normalize() if rate is not None and rate == rate.to_integral() else rate,
            method=b.method, confidence=b.confidence(base, line), evidence=[b.evidence(line)]))
