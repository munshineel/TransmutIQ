"""The Stage 7 bilingual invoice-status chatbot.

Flow for one message (all deterministic unless the optional LLM is enabled):

1. sanitise the text (length limit, control characters);
2. language: explicit switch requests change and lock the language; otherwise the session keeps the language it
   was given (UI selection) or first detected;
3. built-in commands (help, reset) and refusal of change requests (pay, approve, delete, send, run SQL);
4. entity extraction (invoice IDs/numbers, supplier IDs/names, month or year) and rule-based intent
   classification; the LLM is consulted only for ``unknown_intent`` and its answer is validated;
5. routing to whitelisted read-only query templates and the documented business rules;
6. a deterministic German or English answer, optionally reworded by the LLM if the rewording passes the fact check;
7. limited context: only the last unambiguous invoice and supplier IDs are remembered (for follow-ups such as
   "Warum wurde sie blockiert?"); ``reset()`` clears them.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

from transmutiq.chatbot import response_generator as R
from transmutiq.chatbot.database_retriever import DatabaseRetriever, RetrievalError
from transmutiq.chatbot.entity_extractor import SupplierMatcher, SupplierName, extract_entities
from transmutiq.chatbot.intent_classifier import classify
from transmutiq.chatbot.language import (
    detect_language,
    is_language_command_only,
    normalize,
    requested_language_switch,
)
from transmutiq.chatbot.llm_assist import ChatbotLlm
from transmutiq.chatbot.query_router import ConversationContext, QueryRouter, RoutedResult
from transmutiq.chatbot.safety import requested_action, sanitize_message
from transmutiq.chatbot.schemas import (
    ChatResponse,
    ClassificationMethod,
    Intent,
    Language,
    ResponseKind,
)
from transmutiq.config.settings import LLMMode, Settings, get_settings
from transmutiq.integrations.llm_provider import LLMProvider, MockLLMProvider, get_llm_provider

logger = logging.getLogger(__name__)

_RESET = re.compile(r"^(/reset|reset|neustart|neu starten|von vorne|kontext (löschen|zurücksetzen)|clear( context)?|"
                    r"start over|new conversation|neues gespräch)[.!]?$", re.IGNORECASE)
_HELP = re.compile(r"^(/help|help|hilfe|\?|was kannst du( alles)?( tun)?|what can you do|wie funktioniert das|"
                   r"how does this work)[?.!]?$", re.IGNORECASE)

#: Remembered references expire after this many turns without being used again.
CONTEXT_MAX_TURNS = 8


def resolve_llm_mode(requested: str | None, settings: Settings) -> str:
    """'off', 'mock' or 'groq'. Without an explicit request, Groq is used only when a key is configured."""
    if requested:
        if requested not in ("off", "mock", "groq"):
            raise ValueError("llm mode must be off, mock or groq")
        return requested
    if settings.has_groq_credentials and settings.effective_llm_mode is LLMMode.GROQ:
        return "groq"
    return "off"


class InvoiceChatbot:
    """Bilingual, read-only AP assistant over the TransmutIQ DuckDB warehouse."""

    def __init__(self, db_path: Path | None = None, settings: Settings | None = None, *,
                 language: Language | str | None = None, default_language: Language = Language.EN,
                 llm_mode: str | None = None, llm_provider: LLMProvider | None = None, llm_rephrase: bool = True,
                 date_provider: Callable[[], date] | None = None, timeout_seconds: float = 10.0) -> None:
        self.settings = settings or get_settings()
        path = Path(db_path) if db_path else self.settings.database_path
        self.retriever = DatabaseRetriever(path, protected_dirs=self.settings.protected_dirs,
                                           timeout_seconds=timeout_seconds)
        self.default_language = default_language
        self.context = ConversationContext()
        if language is not None:
            self.set_language(Language(language))
        self._date_provider = date_provider
        self._reference: date | None = None
        self._matcher: SupplierMatcher | None = None
        self._supplier_names: dict[str, str] = {}
        self._catalogue_loaded = False
        mode = resolve_llm_mode(llm_mode, self.settings)
        provider: LLMProvider | None = None
        if mode == "mock":
            provider = llm_provider or MockLLMProvider()
        elif mode == "groq":
            provider = llm_provider or get_llm_provider(self.settings)
        self.llm = ChatbotLlm(provider, mode, rephrase=llm_rephrase)

    # -- session controls ----------------------------------------------------
    def set_language(self, lang: Language) -> None:
        self.context.language, self.context.language_locked = lang.value, True

    @property
    def language(self) -> Language:
        return Language(self.context.language) if self.context.language else self.default_language

    def reset(self) -> None:
        """Forget remembered invoice/supplier references (the selected language is kept)."""
        self.context.reset(keep_language=True)

    def reference_date(self) -> date:
        """The date used for overdue/waiting calculations: injected, else the warehouse snapshot, else today."""
        if self._date_provider is not None:
            return self._date_provider()
        if self._reference is None:
            try:
                rows = self.retriever.run("company_snapshot").rows
                snap = rows[0]["snapshot_date"] if rows else None
                self._reference = snap if isinstance(snap, date) else date.today()
            except RetrievalError:
                return date.today()
        return self._reference

    def _load_catalogue(self) -> None:
        if self._catalogue_loaded:
            return
        try:
            rows = self.retriever.run("supplier_catalogue").rows
        except RetrievalError:
            return  # retried on the next question; supplier names are then simply not matched
        names = [SupplierName(r["supplier_id"], r["legal_name"], r.get("trading_name")) for r in rows]
        self._matcher = SupplierMatcher(names)
        self._supplier_names = {n.supplier_id: n.legal_name for n in names}
        self._catalogue_loaded = True

    # -- main entry point ------------------------------------------------------
    def ask(self, message: str) -> ChatResponse:
        text, truncated = sanitize_message(message)
        self.context.turns += 1
        if self.context.turns > CONTEXT_MAX_TURNS:
            self.context.invoice_id = self.context.supplier_id = None

        switch = requested_language_switch(text) if text else None
        if switch is not None:
            self.set_language(switch)
            if is_language_command_only(text):
                return self._system(R._t(self.language, "Alles klar, ich antworte ab jetzt auf Deutsch.",
                                         "Okay, I will answer in English from now on."))
        elif not self.context.language and text:
            detected = detect_language(text)
            if detected is not None:
                self.context.language = detected.value  # sticky for the session, but not locked
        lang = self.language

        if not text:
            return self._system(R.HELP[lang])
        if _RESET.match(normalize(text)):
            self.reset()
            return self._system(R._t(lang, "Der Gesprächskontext wurde zurückgesetzt.",
                                     "The conversation context has been reset."))
        if _HELP.match(normalize(text)):
            return self._system(R.HELP[lang])
        action = requested_action(text)
        if action:
            de, en = R.REFUSALS[action]
            return ChatResponse(text=R._t(lang, de, en), language=lang, kind=ResponseKind.REFUSED,
                                classification_method=ClassificationMethod.COMMAND, llm_mode=self.llm.mode)

        self._load_catalogue()
        entities = extract_entities(text, self._matcher)
        ci = classify(text, entities)
        llm_used: list[str] = []
        llm_rejected: list[str] = []
        if ci.intent is Intent.UNKNOWN_INTENT and self.llm.active:
            alt, reason = self.llm.classify(text, self._matcher)
            if alt is not None:
                ci = alt
                llm_used.append("intent")
            elif reason:
                llm_rejected.append(f"intent: {reason}")

        if ci.intent is Intent.UNKNOWN_INTENT:
            return ChatResponse(text=R._t(lang, "Diese Frage kann ich leider nicht zuordnen. ",
                                          "Sorry, I could not understand that question. ") + R.HELP[lang],
                                language=lang, kind=ResponseKind.UNSUPPORTED, intent=Intent.UNKNOWN_INTENT,
                                classification_method=ci.method, llm_mode=self.llm.mode, llm_used_for=llm_used,
                                llm_rejected=llm_rejected)

        reference = self.reference_date()
        try:
            result = QueryRouter(self.retriever, self._supplier_names).route(ci, self.context, reference)
        except RetrievalError as exc:
            de, en = R.ERRORS.get(exc.kind, R.ERRORS["database_error"])
            return ChatResponse(text=R._t(lang, de, en), language=lang, kind=ResponseKind.ERROR, intent=ci.intent,
                                classification_method=ci.method, templates_used=list(self.retriever.executed[-5:]),
                                llm_mode=self.llm.mode, facts={"error": exc.kind})

        answer = R.render(result, lang)
        if truncated:
            answer = R._t(lang, "(Ihre Nachricht wurde gekürzt.) ", "(Your message was shortened.) ") + answer
        if result.kind is ResponseKind.ANSWER and self.llm.active:
            reworded, reason = self.llm.rephrase(answer, lang)
            if reworded:
                answer = reworded
                llm_used.append("response")
            elif reason:
                llm_rejected.append(f"response: {reason}")

        self._remember(result)
        return ChatResponse(
            text=answer, language=lang, kind=result.kind, intent=result.intent,
            classification_method=ClassificationMethod.CONTEXT if ci.used_context else ci.method,
            templates_used=result.templates, facts=_public_facts(result), table=result.table,
            missing=result.missing, contains_simulated_decision=result.simulated,
            contains_estimate=result.estimate, reference_date=result.facts.get("reference_date"),
            llm_mode=self.llm.mode, llm_used_for=llm_used, llm_rejected=llm_rejected,
            context_invoice_id=self.context.invoice_id, context_supplier_id=self.context.supplier_id)

    def _remember(self, result: RoutedResult) -> None:
        if result.kind is not ResponseKind.ANSWER:
            return
        if result.invoice_id:
            self.context.invoice_id = result.invoice_id
            self.context.supplier_id = result.supplier_id
            self.context.turns = 0
        elif result.supplier_id:
            self.context.supplier_id = result.supplier_id
            self.context.turns = 0

    def _system(self, text: str) -> ChatResponse:
        return ChatResponse(text=text, language=self.language, kind=ResponseKind.SYSTEM,
                            classification_method=ClassificationMethod.COMMAND, llm_mode=self.llm.mode,
                            context_invoice_id=self.context.invoice_id, context_supplier_id=self.context.supplier_id)


def _public_facts(result: RoutedResult) -> dict:
    """A compact, display-friendly subset of the facts (for the UI and tests)."""
    f = result.facts
    out: dict = {}
    inv = f.get("invoice")
    if inv:
        out["invoice"] = {k: inv.get(k) for k in ("invoice_id", "invoice_number", "supplier_name", "invoice_date",
                                                  "due_date", "gross_amount", "currency", "processing_status",
                                                  "approval_status", "payment_status", "payment_date")}
    ps = f.get("payment_state")
    if ps is not None:
        out["payment_state"] = {"category": ps.category, "payment_date": ps.payment_date, "due_date": ps.due_date,
                                "scheduled_date": ps.scheduled_date, "overdue": ps.overdue,
                                "days_overdue": ps.days_overdue}
    a = f.get("assessment")
    if a:
        out["agent_decision"] = {"decision": a["decision"], "risk_score": a["risk_score"],
                                 "finding_count": a["finding_count"], "simulated": True}
    for key in ("summary", "not_found", "clarify", "supplier", "open", "performance", "decisions", "status_counts"):
        if key in f:
            out[key] = f[key]
    return out
