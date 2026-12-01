"""Input hygiene and action refusal for the read-only chatbot.

* :func:`sanitize_message` removes control characters, normalises Unicode and enforces a length limit.
* :func:`requested_action` recognises requests to *change* something (pay, approve, reject, delete, update master
  data, send an e-mail, run SQL). The chatbot can only read, so such requests are refused politely and nothing is
  executed. SQL-looking input is not dangerous by itself — user text is only ever a bound parameter — but asking
  the assistant to run SQL is refused explicitly so users understand the boundary.
"""

from __future__ import annotations

import re
import unicodedata

from transmutiq.chatbot.language import normalize
from transmutiq.chatbot.schemas import MAX_MESSAGE_CHARS

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

#: (action key, pattern). Patterns describe imperative change requests in German and English.
_ACTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("run_sql", re.compile(r"(\b(select|insert|update|delete|drop|alter|create|truncate)\b.*\b(from|into|table|set|"
                           r"where)\b)|(;\s*--)|\bsql\b.*\b(ausführen|execute|run)\b|\b(execute|run|führe)\b.*\bsql\b",
                           re.IGNORECASE)),
    ("pay", re.compile(r"\b(bezahle|bezahlen sie|zahle|überweise|überweisen sie|zahlung (?:auslösen|freigeben|"
                       r"anstoßen)|pay (?:this|it|the|invoice|now)|make (?:the |a )?payment|release (?:the )?payment|"
                       r"trigger (?:the |a )?payment)\b", re.IGNORECASE)),
    ("approve", re.compile(r"\b(genehmige|genehmigen sie|gib (?:sie|die rechnung) frei|freigeben|approve (?:this|it|the|"
                           r"invoice)|mark (?:it|this|the invoice) (?:as )?(?:approved|paid))\b", re.IGNORECASE)),
    ("reject", re.compile(r"\b(lehne (?:sie|die rechnung) ab|ablehnen|storniere|reject (?:this|it|the|invoice)|"
                          r"cancel (?:this|the) invoice)\b", re.IGNORECASE)),
    ("modify", re.compile(r"\b(lösche|löschen|ändere|ändern sie|aktualisiere|setze .* auf|trage .* ein|delete|remove|"
                          r"update|change|modify|edit|overwrite|set (?:the )?(?:status|iban|amount))\b.*"
                          r"\b(rechnung\w*|invoice\w*|iban|bankverbindung|bank details|stammdaten|master data|status|"
                          r"betrag|amount|lieferant\w*|supplier\w*|datenbank|database|record\w*|eintrag\w*)\b",
                          re.IGNORECASE)),
    ("send_email", re.compile(r"\b(sende|schicke|versende|send|e-?mail (?:the|to)|mail (?:the|to))\b.*"
                              r"\b(e-?mail|mail|nachricht|message|lieferant\w*|supplier\w*)\b", re.IGNORECASE)),
]


def sanitize_message(text: str) -> tuple[str, bool]:
    """(clean text, truncated?)."""
    clean = _CONTROL.sub(" ", unicodedata.normalize("NFC", text or ""))
    clean = re.sub(r"\s+", " ", clean).strip()
    truncated = len(clean) > MAX_MESSAGE_CHARS
    return clean[:MAX_MESSAGE_CHARS], truncated


def requested_action(text: str) -> str | None:
    """The kind of write/action request in ``text`` (``None`` for ordinary questions)."""
    t = normalize(text)
    # questions about past actions ("Wurde sie bezahlt?", "Was it approved?") are not action requests
    if re.match(r"^(wurde|wurden|ist|sind|hat|haben|was|were|has|have|is|are|did|does|warum|why|wann|when|wo|"
                r"where|welche|which|wie|how)\b", t) and not re.search(r"\b(select|insert|update|delete|drop)\b", t):
        return None
    for key, pattern in _ACTION_PATTERNS:
        if pattern.search(t):
            return key
    return None
