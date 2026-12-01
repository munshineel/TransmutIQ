"""Rule-based bilingual intent classification (deterministic, no LLM needed).

Each intent owns weighted German and English patterns. The scores of all matching patterns are summed; the
highest score wins and ties are broken by :data:`PRIORITY` (more specific intents first). Confidence is the score
scaled to 0..1. A message that only contains an invoice reference becomes an ``invoice_lookup``. When nothing
matches, the result is ``unknown_intent`` — the chatbot may then ask the optional LLM (see :mod:`llm_assist`),
whose answer is validated against the same schema and against the message text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from transmutiq.chatbot.language import normalize
from transmutiq.chatbot.schemas import ClassificationMethod, ClassifiedIntent, Entities, Intent


@dataclass(frozen=True)
class Pattern:
    regex: re.Pattern[str]
    weight: float


def _p(expr: str, weight: float = 1.0) -> Pattern:
    return Pattern(re.compile(expr, re.IGNORECASE), weight)


_INV = r"(?:rechnung\w*|invoice\w*|beleg\w*|\bsie\b|\bit\b|\bits\b|\bihr\w*\b)"

PATTERNS: dict[Intent, list[Pattern]] = {
    Intent.INVOICE_BLOCK_REASON: [
        _p(r"\b(blockiert|gesperrt|angehalten|zurückgehalten|zurückgewiesen|abgelehnt|beanstandet)\b", 1.5),
        _p(r"\b(blocked|held|on hold|rejected|flagged|stuck|escalated|declined)\b", 1.5),
        _p(r"\b(warum|wieso|weshalb|why)\b", 0.75),
        _p(r"\b(sperrgrund|block(?:ing)? reason|hold reason|reason for)\b", 1.5),
        _p(r"\b(was stimmt nicht|what(?:'s| is) wrong|problem mit|problem with|issue with)\b", 1.25),
    ],
    Intent.INVOICE_PAYMENT_DATE: [
        _p(r"\b(wann|when)\b.*\b(bezahlt|gezahlt|überwiesen|beglichen|zahlung|paid|pay|payment|settled)\b", 2.0),
        _p(r"\b(zahlungsdatum|zahltermin|payment date|pay date|date of payment)\b", 2.0),
    ],
    Intent.PAYMENT_STATUS: [
        _p(r"\b(wurde|ist|sind|wurden)\b.*\b(bereits |schon )?(bezahlt|gezahlt|beglichen|überwiesen)\b", 1.75),
        _p(r"\b(has|have|was|were|is|are)\b.*\b(been )?(paid|settled)\b", 1.75),
        _p(r"\b(zahlungsstatus|payment status|status of (?:the |my )?payment)\b", 2.0),
        _p(r"\b(bezahlt|paid)\s*\?", 0.75),
        _p(r"\b(zahlung|payment)\b", 0.5),
    ],
    Intent.INVOICE_STATUS: [
        _p(rf"\b(wo|where)\b.*{_INV}", 2.0),
        _p(rf"\b(stand|status|bearbeitungsstand)\b.*{_INV}", 1.5),
        _p(rf"{_INV}.*\b(stand|status)\b", 1.25),
        _p(r"\b(was ist mit|what about|how is|wie steht es um)\b", 0.75),
        _p(r"\b(where is|wo ist|wo steht|wo liegt)\b", 1.0),
    ],
    Intent.INVOICE_LOOKUP: [
        _p(r"\b(zeige|zeig|details|detail|informationen|info|show|display|look up|lookup|find|suche|finde)\b", 1.0),
        _p(r"\b(rechnungsdetails|invoice details)\b", 1.5),
    ],
    Intent.OVERDUE_INVOICES: [
        _p(r"\b(überfällig\w*|ueberfaellig\w*|überzogen|overdue|past due|late payments?)\b", 2.5),
        _p(r"\b(fälligkeit überschritten|nicht fristgerecht)\b", 2.0),
    ],
    Intent.PENDING_APPROVALS: [
        _p(r"\b(warten|wartet|ausstehend\w*|offen\w*)\b.*\b(genehmigung|freigabe)\w*", 2.5),
        _p(r"\b(genehmigung|freigabe)\w*\b.*\b(ausstehend|offen|wartend)\w*", 2.0),
        _p(r"\b(awaiting|pending|waiting for|outstanding)\b.*\bapprovals?\b", 2.5),
        _p(r"\bapprovals?\b.*\b(pending|outstanding|queue)\b", 2.0),
        _p(r"\b(genehmigung|freigabe|approval)\w*\b", 0.75),
    ],
    Intent.INVOICE_STATISTICS: [
        _p(r"\b(wie viele|wieviele|anzahl|how many|number of|count of)\b.*\b(rechnung\w*|invoices?)\b", 1.5),
        _p(r"\b(aktuell offen|derzeit offen|currently open|open invoices|offene rechnungen|outstanding invoices)\b",
           1.25),
        _p(r"\b(statistik\w*|statistics|übersicht|overview|summary of invoices|rechnungsübersicht)\b", 1.0),
    ],
    Intent.SUPPLIER_EXCEPTIONS: [
        _p(r"\b(lieferant\w*|suppliers?|vendors?)\b.*\b(meisten|häufigsten|most|top|highest)\b.*"
           r"\b(ausnahme\w*|exceptions?|fehler\w*|probleme?|problems?|issues?|findings?)\b", 3.0),
        _p(r"\b(meisten|most)\b.*\b(ausnahme\w*|exceptions?)\b", 1.5),
        _p(r"\b(problemlieferant\w*|problem suppliers?|riskante lieferanten|risky suppliers?)\b", 2.5),
    ],
    Intent.SUPPLIER_LOOKUP: [
        _p(r"\b(lieferant(?!en\b.*\b(?:meisten|häufigsten))\w*|supplier|vendor)\b", 1.0),
        _p(r"\b(über den lieferanten|about (?:the )?supplier|supplier details|lieferantendetails)\b", 1.5),
    ],
    Intent.EXCEPTION_SUMMARY: [
        _p(r"\b(ausnahme\w*|exceptions?)\b.*\b(übersicht|zusammenfassung|summary|overview|insgesamt|total|"
           r"gibt es|are there|wie viele|how many)\b", 2.0),
        _p(r"\b(übersicht|zusammenfassung|summary|overview)\b.*\b(ausnahme\w*|exceptions?|agent\w*)\b", 2.0),
        _p(r"\b(agent(?:en)?entscheidungen|agent decisions|exception agent|ausnahmeagent)\b", 2.0),
        _p(r"\b(ausnahme\w*|exceptions?)\b", 0.75),
    ],
    Intent.PROCESSING_STATISTICS: [
        _p(r"\b(durchlaufzeit\w*|bearbeitungszeit\w*|bearbeitungsdauer|processing times?|cycle times?|"
           r"lead times?|throughput)\b", 2.5),
        _p(r"\b(wie lange|how long)\b.*\b(dauert|dauern|take|takes|bearbeitung|processing)\b", 2.5),
        _p(r"\b(prozessstatistik\w*|process statistics|verarbeitungsstatistik)\b", 2.0),
    ],
}

#: Tie-break order: more specific intents first.
PRIORITY: list[Intent] = [
    Intent.SUPPLIER_EXCEPTIONS, Intent.OVERDUE_INVOICES, Intent.PENDING_APPROVALS, Intent.PROCESSING_STATISTICS,
    Intent.INVOICE_BLOCK_REASON, Intent.INVOICE_PAYMENT_DATE, Intent.PAYMENT_STATUS, Intent.EXCEPTION_SUMMARY,
    Intent.INVOICE_STATUS, Intent.INVOICE_STATISTICS, Intent.SUPPLIER_LOOKUP, Intent.INVOICE_LOOKUP,
]
_RANK = {intent: i for i, intent in enumerate(PRIORITY)}

#: Minimum summed weight for a rule-based classification to count.
MIN_SCORE = 1.0


def score_intents(text: str) -> dict[Intent, tuple[float, list[str]]]:
    t = normalize(text)
    out: dict[Intent, tuple[float, list[str]]] = {}
    for intent, patterns in PATTERNS.items():
        total, terms = 0.0, []
        for p in patterns:
            m = p.regex.search(t)
            if m:
                total += p.weight
                terms.append(m.group(0)[:40])
        if total:
            out[intent] = (total, terms)
    return out


def classify(text: str, entities: Entities) -> ClassifiedIntent:
    """Classify ``text`` with the deterministic rules; ``entities`` refine a few ambiguous cases."""
    scores = score_intents(text)
    # A list question about blocked/overdue invoices without any specific invoice is not a block-reason question.
    has_invoice = entities.has_invoice_reference
    has_supplier = entities.has_supplier_reference
    # the bare word "supplier" alone (no supplier named) is not a supplier lookup
    if not has_supplier and scores.get(Intent.SUPPLIER_LOOKUP, (0.0, []))[0] < 1.5:
        scores.pop(Intent.SUPPLIER_LOOKUP, None)
    if has_supplier and not has_invoice and Intent.SUPPLIER_LOOKUP in scores:
        s, terms = scores[Intent.SUPPLIER_LOOKUP]
        scores[Intent.SUPPLIER_LOOKUP] = (s + 1.0, terms)
    if has_invoice and Intent.INVOICE_STATISTICS in scores and not re.search(
            r"\b(wie viele|how many|anzahl|number of)\b", normalize(text)):
        scores.pop(Intent.INVOICE_STATISTICS)
    candidates = [(s, -_RANK.get(i, 99), i, terms) for i, (s, terms) in scores.items() if s >= MIN_SCORE]
    if not candidates:
        if has_invoice:
            return ClassifiedIntent(intent=Intent.INVOICE_LOOKUP, confidence=0.6, entities=entities,
                                    matched_terms=["<invoice reference>"])
        if has_supplier:
            return ClassifiedIntent(intent=Intent.SUPPLIER_LOOKUP, confidence=0.6, entities=entities,
                                    matched_terms=["<supplier reference>"])
        return ClassifiedIntent(intent=Intent.UNKNOWN_INTENT, confidence=0.0, entities=entities)
    candidates.sort(reverse=True)
    score, _, intent, terms = candidates[0]
    return ClassifiedIntent(intent=intent, confidence=round(min(1.0, score / 3.0), 3), entities=entities,
                            matched_terms=terms, method=ClassificationMethod.RULES)
