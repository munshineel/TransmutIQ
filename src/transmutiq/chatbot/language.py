"""Deterministic German/English language handling (no LLM involved).

* :func:`detect_language` scores a message with small German and English marker lists (function words, AP
  terminology, umlauts). It returns ``None`` when the evidence is too weak, e.g. for a bare invoice number.
* :func:`requested_language_switch` recognises explicit requests such as "auf Englisch bitte", "in German",
  "/de" or "/en".
* The chatbot keeps the session language once it is set (by the user or by the first clearly detected message)
  and changes it only on an explicit request; intent recognition always uses both vocabularies, so mixed-language
  questions still work.
* Formatting helpers render dates and money the German way (``12.11.2026``, ``4.921,77 EUR``) or the English way
  (``12 November 2026``, ``EUR 4,921.77``).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from transmutiq.chatbot.schemas import Language

_WORD_RE = re.compile(r"[a-zäöüß]+", re.IGNORECASE)

GERMAN_MARKERS = frozenset({
    # function words and question words
    "wo", "wann", "warum", "wieso", "weshalb", "welche", "welcher", "welches", "wie", "viele", "ist", "sind",
    "meine", "mein", "meiner", "unsere", "wurde", "wurden", "wird", "werden", "noch", "nicht", "kein", "keine",
    "und", "oder", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "zu", "zur", "zum", "bitte",
    "zeige", "zeig", "gibt", "es", "mir", "uns", "auf", "für", "mit", "von", "bei", "aktuell", "derzeit",
    "schon", "bereits", "sie", "ihr", "ihre", "was", "steht", "status", "gerade", "lieferanten", "habe", "hat",
    # accounts-payable terminology
    "rechnung", "rechnungen", "lieferant", "zahlung", "zahlungen", "bezahlt", "überfällig", "überfällige",
    "genehmigung", "genehmigungen", "freigabe", "freigaben", "bestellung", "bestellungen", "wareneingang",
    "gutschrift", "ausnahme", "ausnahmen", "rechnungseingang", "offen", "offene", "blockiert", "gesperrt",
    "abgelehnt", "fällig", "fälligkeit", "zahlungsdatum", "zahlungsstatus", "rechnungsnummer", "lieferantennummer",
    "durchlaufzeit", "bearbeitungszeit", "prüfung", "geprüft", "eingegangen", "erfasst", "warten", "wartet",
})

ENGLISH_MARKERS = frozenset({
    "where", "when", "why", "which", "what", "how", "many", "much", "is", "are", "my", "our", "was", "were",
    "will", "be", "been", "has", "have", "the", "a", "an", "and", "or", "not", "no", "please", "show", "me",
    "list", "give", "of", "for", "with", "from", "by", "currently", "already", "yet", "it", "its", "there",
    "about", "status", "do", "does", "did", "can", "you", "tell",
    "invoice", "invoices", "supplier", "suppliers", "vendor", "vendors", "payment", "payments", "paid", "overdue",
    "approval", "approvals", "pending", "awaiting", "blocked", "rejected", "due", "purchase", "order", "receipt",
    "credit", "note", "exception", "exceptions", "open", "outstanding", "processing", "time", "held", "hold",
})

_SWITCH_TO_DE = re.compile(
    r"(^/de\b|\bauf deutsch\b|\bin german\b|\b(?:switch|change) (?:to )?german\b|\bdeutsch bitte\b|"
    r"\bbitte (?:auf )?deutsch\b|\bspeak german\b|\bantworte (?:auf )?deutsch\b)", re.IGNORECASE)
_SWITCH_TO_EN = re.compile(
    r"(^/en\b|\bauf englisch\b|\bin english\b|\b(?:switch|change) (?:to )?english\b|\benglisch bitte\b|"
    r"\bbitte (?:auf )?englisch\b|\bspeak english\b|\bantworte (?:auf )?englisch\b)", re.IGNORECASE)

MONTHS_DE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
             "November", "Dezember")
MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December")


def normalize(text: str) -> str:
    """Lower-case, NFC-normalised text with collapsed whitespace."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def words(text: str) -> list[str]:
    return _WORD_RE.findall(normalize(text))


def language_scores(text: str) -> tuple[int, int]:
    """(German score, English score). Umlauts and ß count as one extra German point."""
    tokens = words(text)
    de = sum(1 for t in tokens if t in GERMAN_MARKERS)
    en = sum(1 for t in tokens if t in ENGLISH_MARKERS)
    if re.search(r"[äöüß]", normalize(text)):
        de += 1
    return de, en


def detect_language(text: str, *, min_margin: int = 1) -> Language | None:
    """The more likely language, or ``None`` when the message carries too little evidence."""
    de, en = language_scores(text)
    if de - en >= min_margin and de >= 1:
        return Language.DE
    if en - de >= min_margin and en >= 1:
        return Language.EN
    return None


def requested_language_switch(text: str) -> Language | None:
    """An explicit request to change the conversation language, if the message contains one."""
    t = normalize(text)
    to_de, to_en = bool(_SWITCH_TO_DE.search(t)), bool(_SWITCH_TO_EN.search(t))
    if to_de and not to_en:
        return Language.DE
    if to_en and not to_de:
        return Language.EN
    return None


def is_language_command_only(text: str) -> bool:
    """True when the message does nothing but switch the language ("/en", "Bitte auf Deutsch")."""
    t = normalize(text)
    stripped = _SWITCH_TO_DE.sub(" ", _SWITCH_TO_EN.sub(" ", t))
    rest = [w for w in _WORD_RE.findall(stripped) if w not in {"bitte", "please", "now", "jetzt", "antworten",
                                                               "answer", "reply", "weiter", "continue"}]
    return not rest


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------
def as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def format_date(value: Any, lang: Language) -> str:
    d = as_date(value)
    if d is None:
        return "—"
    if lang is Language.DE:
        return f"{d.day:02d}.{d.month:02d}.{d.year}"
    return f"{d.day} {MONTHS_EN[d.month - 1]} {d.year}"


def format_month(year: int, month: int, lang: Language) -> str:
    return f"{(MONTHS_DE if lang is Language.DE else MONTHS_EN)[month - 1]} {year}"


def _to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def format_amount(value: Any, currency: str | None, lang: Language) -> str:
    """Money with two decimals; currencies are never converted or mixed."""
    d = _to_decimal(value)
    cur = currency or ""
    if d is None:
        return "—"
    q = d.quantize(Decimal("0.01"))
    sign = "-" if q < 0 else ""
    whole, frac = f"{abs(q):.2f}".split(".")
    groups = f"{int(whole):,}"
    if lang is Language.DE:
        return f"{sign}{groups.replace(',', '.')},{frac} {cur}".strip()
    return f"{cur} {sign}{groups}.{frac}".strip()


def format_number(value: Any, lang: Language, decimals: int = 0) -> str:
    d = _to_decimal(value)
    if d is None:
        return "—"
    text = f"{d:,.{decimals}f}"
    if lang is Language.DE:
        text = text.replace(",", "§").replace(".", ",").replace("§", ".")
    return text


def format_hours_as_days(hours: Any, lang: Language) -> str:
    d = _to_decimal(hours)
    if d is None:
        return "—"
    days = d / Decimal(24)
    return f"{format_number(days, lang, 1)} {'Tage' if lang is Language.DE else 'days'}"
