"""Deterministic extraction of invoice, supplier and date references from a message.

Only references that literally occur in the message are returned. Candidate invoice numbers are later checked
against the database by the router; a token that matches nothing is reported back as "not found" and never
replaced by a guess. Supplier names are matched against the supplier catalogue read from the warehouse, using only
the name words that are distinctive (words shared by several suppliers, such as "Elektrotechnik", are ignored).
"""

from __future__ import annotations

import calendar
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from transmutiq.chatbot.language import MONTHS_DE, MONTHS_EN, normalize
from transmutiq.chatbot.schemas import INVOICE_NUMBER_RE, Entities

INVOICE_ID_PATTERN = re.compile(r"\bINV-?(\d{6})\b", re.IGNORECASE)
SUPPLIER_ID_PATTERN = re.compile(r"\bSUP-?(\d{4})\b", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9/._-]*[A-Za-z0-9]|\d")
_DATE_LIKE = re.compile(r"^(\d{1,2}\.\d{1,2}\.\d{2,4}|\d{4}-\d{2}(-\d{2})?|\d{1,2}/\d{1,2}/\d{2,4})$")
_YEAR = re.compile(r"^(19|20)\d{2}$")
_PO_PREFIX = re.compile(r"(?:\bpo\b|\bpurchase order\b|\bbestellung\b|\bbestellnummer\b|\bbestell-nr\.?)\s*[:#]?\s*$",
                        re.IGNORECASE)
_MONTH_NAMES = {**{m.casefold(): i + 1 for i, m in enumerate(MONTHS_DE)},
                **{m.casefold(): i + 1 for i, m in enumerate(MONTHS_EN)},
                "maerz": 3, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
                "sept": 9, "okt": 10, "oct": 10, "nov": 11, "dez": 12, "dec": 12}
_MONTH_YEAR = re.compile(r"\b([a-zäöü]{3,9})\.?\s+((?:19|20)\d{2})\b", re.IGNORECASE)
_ISO_MONTH = re.compile(r"\b((?:19|20)\d{2})-(\d{2})\b(?!-\d)")
_YEAR_PHRASE = re.compile(r"\b(?:im jahr|in|im|year|jahr|during)\s+((?:19|20)\d{2})\b", re.IGNORECASE)

_LEGAL_FORMS = frozenset({"gmbh", "kg", "ag", "co", "ohg", "ug", "mbh", "gbr", "se", "e.k.", "ek", "ltd", "plc",
                          "s.a.", "sa", "srl", "s.r.l.", "spa", "s.p.a.", "bv", "b.v.", "nv", "sarl", "sas",
                          "kft", "sp", "z", "o.o.", "a.s.", "oy", "ab", "as", "aps", "inc", "llc", "&", "und"})


@dataclass(frozen=True)
class SupplierName:
    supplier_id: str
    legal_name: str
    trading_name: str | None = None


@dataclass
class SupplierMatcher:
    """Matches supplier names in free text using distinctive name words only."""

    suppliers: Sequence[SupplierName]

    def __post_init__(self) -> None:
        counts: Counter[str] = Counter()
        self._words: dict[str, set[str]] = {}
        self._full: dict[str, list[str]] = {}
        for s in self.suppliers:
            names = [s.legal_name] + ([s.trading_name] if s.trading_name else [])
            ws: set[str] = set()
            fulls: list[str] = []
            for n in names:
                tokens = [t for t in re.findall(r"[a-zäöüß0-9.&]+", normalize(n)) if t not in _LEGAL_FORMS]
                ws.update(t for t in tokens if len(t) >= 4)
                if tokens:
                    fulls.append(" ".join(tokens))
            self._words[s.supplier_id] = ws
            self._full[s.supplier_id] = fulls
            counts.update(ws)
        self._distinctive = {sid: {w for w in ws if counts[w] == 1} for sid, ws in self._words.items()}

    def match(self, text: str) -> list[str]:
        """Supplier IDs whose full name or a distinctive name word occurs in ``text`` (best matches first)."""
        t = normalize(text)
        tokens = set(re.findall(r"[a-zäöüß0-9.&]+", t))
        best: dict[str, int] = {}
        for sid, fulls in self._full.items():
            for f in fulls:
                if len(f) >= 4 and re.search(rf"(?<![a-zäöüß0-9]){re.escape(f)}(?![a-zäöüß0-9])", t):
                    best[sid] = max(best.get(sid, 0), len(f))
        if best:
            longest = max(best.values())  # "Grünfeld Metallhandel" beats the shared trading name "Grünfeld"
            return sorted(sid for sid, n in best.items() if n == longest)
        word_hits = [sid for sid, ws in self._distinctive.items() if ws & tokens]
        return sorted(word_hits)


def _invoice_number_candidates(text: str, exclude: Iterable[str]) -> list[str]:
    excluded = {e.casefold() for e in exclude}
    out: list[str] = []
    for m in _TOKEN_RE.finditer(text):
        tok = m.group(0).rstrip(".")
        low = tok.casefold()
        if low in excluded or not any(ch.isdigit() for ch in tok):
            continue
        if INVOICE_ID_PATTERN.fullmatch(tok) or SUPPLIER_ID_PATTERN.fullmatch(tok):
            continue
        if _DATE_LIKE.match(tok) or _YEAR.match(tok) or len(tok) < 4:
            continue
        if not INVOICE_NUMBER_RE.match(tok):
            continue
        if _PO_PREFIX.search(text[: m.start()]):
            continue
        if tok not in out:
            out.append(tok)
    return out[:5]


def _date_range(text: str) -> tuple[date | None, date | None]:
    for m in _MONTH_YEAR.finditer(text):
        month = _MONTH_NAMES.get(m.group(1).casefold())
        if month:
            year = int(m.group(2))
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    m = _ISO_MONTH.search(text)
    if m and 1 <= int(m.group(2)) <= 12:
        year, month = int(m.group(1)), int(m.group(2))
        return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    m = _YEAR_PHRASE.search(text)
    if m:
        year = int(m.group(1))
        return date(year, 1, 1), date(year, 12, 31)
    return None, None


def extract_entities(text: str, supplier_matcher: SupplierMatcher | None = None) -> Entities:
    """All references found in ``text``; validated by :class:`Entities`."""
    invoice_ids = list(dict.fromkeys(f"INV-{m.group(1)}" for m in INVOICE_ID_PATTERN.finditer(text)))
    supplier_ids = list(dict.fromkeys(f"SUP-{m.group(1)}" for m in SUPPLIER_ID_PATTERN.finditer(text)))
    raw_ids = [m.group(0) for m in INVOICE_ID_PATTERN.finditer(text)] + \
              [m.group(0) for m in SUPPLIER_ID_PATTERN.finditer(text)]
    numbers = _invoice_number_candidates(text, raw_ids)
    supplier_name: str | None = None
    if supplier_matcher is not None and not supplier_ids:
        hits = supplier_matcher.match(text)
        if len(hits) == 1:
            supplier_ids = hits
        elif hits:
            supplier_name = "|".join(hits[:10])  # ambiguous: resolved (or asked about) by the router
    date_from, date_to = _date_range(text)
    return Entities(invoice_ids=invoice_ids, invoice_numbers=numbers, supplier_ids=supplier_ids,
                    supplier_name=supplier_name, date_from=date_from, date_to=date_to)
