"""Stage 7: chatbot answers against the real warehouse, business rules, LLM safeguards, context, CLI and UI."""

from __future__ import annotations

import json
import socket
from datetime import date
from decimal import Decimal

import pytest

from tests.stage7_support import ROOT, SNAPSHOT, make_bot, query, scalar
from transmutiq.chatbot.cli import main as cli_main
from transmutiq.chatbot.llm_assist import LlmIntent, LlmRephrase, verify_rephrase
from transmutiq.chatbot.query_router import payment_state
from transmutiq.chatbot.response_generator import payment_sentence
from transmutiq.chatbot.schemas import ClassificationMethod, Intent, Language, ResponseKind
from transmutiq.config.settings import get_settings
from transmutiq.integrations.llm_provider import LLMRateLimitError, MockLLMProvider

D = Decimal


# --- pure payment rules -------------------------------------------------------------------------------------
def inv(**kw):  # type: ignore[no-untyped-def]
    base = {"invoice_id": "INV-000001", "payment_status": "unpaid", "processing_status": "posted",
            "due_date": date(2026, 6, 20), "payment_date": None, "is_rejected": False}
    return {**base, **kw}


def test_paid_invoice_is_never_overdue() -> None:
    ps = payment_state(inv(payment_status="paid", payment_date=date(2026, 6, 25)), [], SNAPSHOT)
    assert ps.category == "paid" and not ps.overdue and ps.days_paid_after_due == 5


def test_unpaid_past_due_is_overdue_and_future_due_is_not() -> None:
    assert payment_state(inv(), [], SNAPSHOT).category == "overdue"
    assert payment_state(inv(), [], SNAPSHOT).days_overdue == 10
    assert payment_state(inv(due_date=date(2026, 7, 20)), [], SNAPSHOT).category == "not_yet_paid"
    assert payment_state(inv(due_date=date(2026, 6, 30)), [], SNAPSHOT).category == "not_yet_paid"  # due today


def test_rejected_invoices_are_not_payable_not_overdue() -> None:
    for kw in ({"payment_status": "not_payable"}, {"processing_status": "rejected"}, {"is_rejected": True}):
        ps = payment_state(inv(**kw), [], SNAPSHOT)
        assert ps.category == "not_payable" and not ps.overdue


def test_scheduled_with_and_without_a_planned_date() -> None:
    planned = [{"status": "scheduled", "scheduled_date": date(2026, 7, 2), "payment_run_id": "PR-2026-070"}]
    ps = payment_state(inv(payment_status="scheduled", due_date=date(2026, 7, 5)), planned, SNAPSHOT)
    assert ps.category == "scheduled" and ps.scheduled_date == date(2026, 7, 2) and not ps.overdue
    no_date = payment_state(inv(payment_status="scheduled"), [{"status": "returned", "scheduled_date": None}], SNAPSHOT)
    assert no_date.category == "scheduled" and no_date.scheduled_date is None and no_date.overdue
    text = payment_sentence(no_date, Language.EN)
    assert "no planned execution date" in text and "not a payment date" in text and "returned" in text


def test_failed_payment_and_missing_information() -> None:
    assert payment_state(inv(payment_status="payment_failed"), [], SNAPSHOT).category == "payment_failed"
    assert payment_state(None, [], SNAPSHOT).category == "unavailable"
    assert payment_state(inv(due_date=None), [], SNAPSHOT).category == "unavailable"
    assert "nicht verfügbar" in payment_sentence(payment_state(None, [], SNAPSHOT), Language.DE)


def test_due_date_is_never_presented_as_payment_date() -> None:
    text = payment_sentence(payment_state(inv(due_date=date(2026, 7, 20)), [], SNAPSHOT), Language.DE)
    assert "20.07.2026" in text and "kein zugesagtes Zahlungsdatum" in text and "bezahlt am" not in text


# --- invoice answers against the warehouse ------------------------------------------------------------------
def test_invoice_status_uses_actual_database_values(agent_run) -> None:  # type: ignore[no-untyped-def]
    db = agent_run.db_path
    number, supplier, gross = query(db, "SELECT invoice_number, supplier_name, gross_amount FROM gold.fact_invoice "
                                        "WHERE invoice_id = 'INV-000711'")[0]
    resp = make_bot(db, language="de").ask("Wo ist meine Rechnung INV-000711?")
    assert resp.kind is ResponseKind.ANSWER and resp.intent is Intent.INVOICE_STATUS
    assert number in resp.text and supplier in resp.text
    assert f"{gross:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") in resp.text
    assert "wartet auf Genehmigung" in resp.text and "Stichtag: 30.06.2026" in resp.text
    assert {"invoice_by_id", "invoice_payments", "invoice_approvals", "invoice_latest_event"} <= set(resp.templates_used)
    assert resp.facts["invoice"]["invoice_id"] == "INV-000711"


def test_invoice_number_lookup_and_ambiguity(agent_run) -> None:  # type: ignore[no-untyped-def]
    bot = make_bot(agent_run.db_path, language="en")
    one = bot.ask("Where is invoice R2500694?")
    assert one.kind is ResponseKind.ANSWER and "INV-000002" in one.text
    dup_number = scalar(agent_run.db_path, "SELECT invoice_number FROM gold.fact_invoice GROUP BY 1 "
                                           "HAVING count(*) > 1 ORDER BY 1 LIMIT 1")
    many = bot.ask(f"Where is invoice {dup_number}?")
    assert many.kind is ResponseKind.CLARIFICATION and len(many.table) >= 2 and "Which one" in many.text


def test_unknown_invoice_is_not_invented(agent_run) -> None:  # type: ignore[no-untyped-def]
    bot = make_bot(agent_run.db_path, language="de")
    for q in ["Wo ist Rechnung INV-999999?", "Wo ist Rechnung XYZ-424242?"]:
        resp = bot.ask(q)
        assert resp.kind is ResponseKind.NOT_FOUND and "keine Rechnung" in resp.text
        assert resp.context_invoice_id is None


def test_missing_invoice_reference_asks_a_question(agent_run) -> None:  # type: ignore[no-untyped-def]
    resp = make_bot(agent_run.db_path, language="en").ask("Where is my invoice?")
    assert resp.kind is ResponseKind.CLARIFICATION and "Which invoice" in resp.text and resp.templates_used == []


def test_paid_invoice_payment_date_is_the_recorded_one(agent_run) -> None:  # type: ignore[no-untyped-def]
    paid = scalar(agent_run.db_path, "SELECT payment_date FROM gold.fact_invoice WHERE invoice_id = 'INV-000002'")
    resp = make_bot(agent_run.db_path, language="en").ask("Has invoice INV-000002 been paid?")
    assert resp.intent is Intent.PAYMENT_STATUS and resp.facts["payment_state"]["category"] == "paid"
    assert resp.facts["payment_state"]["payment_date"] == paid and "4 February 2025" in resp.text


def test_scheduled_payment_quotes_the_payment_run_record(agent_run) -> None:  # type: ignore[no-untyped-def]
    planned = scalar(agent_run.db_path, "SELECT scheduled_date FROM silver.payments WHERE invoice_id = 'INV-000716' "
                                        "AND status = 'scheduled'")
    resp = make_bot(agent_run.db_path, language="de").ask("Wann wird Rechnung INV-000716 bezahlt?")
    assert resp.intent is Intent.INVOICE_PAYMENT_DATE and resp.facts["payment_state"]["scheduled_date"] == planned
    assert "eingeplant, aber noch nicht ausgeführt" in resp.text and "keine Zahlungsbestätigung" in resp.text


def test_scheduled_invoice_without_a_planned_date_explains_it(agent_run) -> None:  # type: ignore[no-untyped-def]
    iid = query(agent_run.db_path, "SELECT f.invoice_id FROM gold.fact_invoice f WHERE f.payment_status = 'scheduled' "
                                   "AND NOT EXISTS (SELECT 1 FROM silver.payments p WHERE p.invoice_id = f.invoice_id "
                                   "AND p.status = 'scheduled')")
    assert iid, "the synthetic data contains one such invoice"
    resp = make_bot(agent_run.db_path, language="en").ask(f"When will invoice {iid[0][0]} be paid?")
    assert "no planned execution date" in resp.text and resp.facts["payment_state"]["scheduled_date"] is None


def test_block_reason_uses_stage6_findings_and_marks_them_simulated(agent_run) -> None:  # type: ignore[no-untyped-def]
    db = agent_run.db_path
    decision, rule = query(db, "SELECT a.decision, f.rule FROM exception_agent.v_latest_assessments a JOIN "
                               "exception_agent.agent_findings f USING (audit_id) WHERE a.recorded_invoice_id = "
                               "'INV-000643' ORDER BY f.critical_control DESC, f.risk_points DESC LIMIT 1")[0]
    for lang, note in (("en", "simulated recommendation"), ("de", "simulierte Empfehlung")):
        resp = make_bot(db, language=lang).ask("Why was invoice INV-000643 blocked?")
        assert resp.intent is Intent.INVOICE_BLOCK_REASON and resp.contains_simulated_decision
        assert rule in resp.text and note in resp.text
        assert resp.facts["agent_decision"]["decision"] == decision
        assert "invoice_findings" in resp.templates_used and "invoice_review" in resp.templates_used
    assert "bank details issue" in make_bot(db, language="en").ask("Why was INV-000643 blocked?").text


def test_simulated_rejection_is_not_called_a_real_rejection(agent_run) -> None:  # type: ignore[no-untyped-def]
    iid = scalar(agent_run.db_path, "SELECT recorded_invoice_id FROM exception_agent.v_latest_assessments WHERE "
                                    "decision = 'REJECT_SIMULATED' ORDER BY 1 LIMIT 1")
    proc = scalar(agent_run.db_path, "SELECT processing_status FROM gold.fact_invoice WHERE invoice_id = ?", [iid])
    resp = make_bot(agent_run.db_path, language="en").ask(f"Why was invoice {iid} rejected?")
    assert "simulated rejection recommendation" in resp.text and "not a real" in resp.text
    if proc != "rejected":
        assert "not recorded as rejected" in resp.text


# --- lists and summaries ------------------------------------------------------------------------------------
def test_overdue_list_matches_an_independent_calculation(agent_run) -> None:  # type: ignore[no-untyped-def]
    db = agent_run.db_path
    expected = {r[0] for r in query(db, "SELECT invoice_id FROM gold.fact_invoice WHERE payment_status NOT IN "
                                        "('paid','not_payable') AND processing_status <> 'rejected' AND payment_date "
                                        "IS NULL AND due_date < DATE '2026-06-30'")}
    resp = make_bot(db, language="en").ask("Which invoices are overdue?")
    assert resp.intent is Intent.OVERDUE_INVOICES and {r["invoice_id"] for r in resp.table} == expected
    assert sum(s["invoices"] for s in resp.facts["summary"]) == len(expected)
    paid = {r[0] for r in query(db, "SELECT invoice_id FROM gold.fact_invoice WHERE payment_status = 'paid'")}
    assert not paid & {r["invoice_id"] for r in resp.table}


def test_overdue_depends_on_the_injected_reference_date(agent_run) -> None:  # type: ignore[no-untyped-def]
    early = make_bot(agent_run.db_path, reference=date(2026, 6, 1), language="en").ask("Which invoices are overdue?")
    late = make_bot(agent_run.db_path, reference=date(2026, 7, 31), language="en").ask("Which invoices are overdue?")
    n_late = scalar(agent_run.db_path, "SELECT count(*) FROM gold.fact_invoice WHERE payment_status NOT IN "
                                       "('paid','not_payable') AND processing_status <> 'rejected' AND payment_date "
                                       "IS NULL AND due_date < DATE '2026-07-31'")
    assert "no overdue invoices" in early.text and early.facts["summary"] == []
    assert sum(s["invoices"] for s in late.facts["summary"]) == n_late and "31 July 2026" in late.text


def test_currencies_are_never_added_together(agent_run) -> None:  # type: ignore[no-untyped-def]
    resp = make_bot(agent_run.db_path, reference=date(2027, 12, 31), language="en").ask("Which invoices are overdue?")
    currencies = {s["currency"] for s in resp.facts["summary"]}
    assert len(resp.facts["summary"]) == len(currencies)  # one total per currency


def test_pending_approvals_match_the_approval_table(agent_run) -> None:  # type: ignore[no-untyped-def]
    db = agent_run.db_path
    expected = {r[0] for r in query(db, "SELECT invoice_id FROM silver.approvals WHERE is_pending")}
    for q in ("Welche Rechnungen warten auf Genehmigung?", "How many invoices are awaiting approval?"):
        resp = make_bot(db).ask(q)
        assert resp.intent is Intent.PENDING_APPROVALS
        assert {r["invoice_id"] for r in resp.table} == expected
        assert str(len(expected)) in resp.text


def test_open_invoice_statistics(agent_run) -> None:  # type: ignore[no-untyped-def]
    db = agent_run.db_path
    total = scalar(db, "SELECT count(*) FROM gold.fact_invoice")
    open_n = scalar(db, "SELECT count(*) FROM gold.fact_invoice WHERE payment_status NOT IN ('paid','not_payable') "
                        "AND processing_status <> 'rejected' AND payment_date IS NULL")
    resp = make_bot(db, language="de").ask("Wie viele Rechnungen sind aktuell offen?")
    assert resp.intent is Intent.INVOICE_STATISTICS
    assert f"Insgesamt {total} Rechnungen" in resp.text and f"{open_n} Rechnung(en)" in resp.text
    may = make_bot(db, language="en").ask("How many invoices in May 2026?")
    n_may = scalar(db, "SELECT count(*) FROM gold.fact_invoice WHERE invoice_date BETWEEN '2026-05-01' AND '2026-05-31'")
    assert f"{n_may} invoices in total (invoice date in May 2026)" in may.text


def test_supplier_exception_ranking(agent_run) -> None:  # type: ignore[no-untyped-def]
    top = query(agent_run.db_path, "SELECT supplier_id, count(*) n FROM exception_agent.v_latest_assessments WHERE "
                                   "decision <> 'APPROVE_SIMULATED' GROUP BY 1 ORDER BY n DESC, 1 LIMIT 1")[0]
    resp = make_bot(agent_run.db_path, language="de").ask("Welche Lieferanten haben die meisten Ausnahmen?")
    assert resp.intent is Intent.SUPPLIER_EXCEPTIONS and resp.table[0]["supplier_id"] == top[0]
    assert resp.table[0]["invoices_with_exceptions"] == top[1] and resp.contains_simulated_decision


def test_supplier_lookup_by_id_and_name(agent_run) -> None:  # type: ignore[no-untyped-def]
    name = scalar(agent_run.db_path, "SELECT legal_name FROM silver.suppliers WHERE supplier_id = 'SUP-0017'")
    bot = make_bot(agent_run.db_path, language="en")
    by_id = bot.ask("Tell me about supplier SUP-0017")
    assert by_id.intent is Intent.SUPPLIER_LOOKUP and name in by_id.text and by_id.context_supplier_id == "SUP-0017"
    by_name = bot.ask(f"Tell me about supplier {name}")
    assert by_name.kind is ResponseKind.ANSWER and "SUP-0017" in by_name.text
    unknown = bot.ask("Tell me about supplier SUP-9999")
    assert unknown.kind is ResponseKind.NOT_FOUND and "could not find a supplier" in unknown.text


def test_exception_and_processing_summaries(agent_run) -> None:  # type: ignore[no-untyped-def]
    n = scalar(agent_run.db_path, "SELECT count(*) FROM exception_agent.v_latest_assessments")
    bot = make_bot(agent_run.db_path, language="en")
    summary = bot.ask("Give me an exception summary")
    assert summary.intent is Intent.EXCEPTION_SUMMARY and f"assessed {n} invoices" in summary.text
    proc = bot.ask("How long does invoice processing take?")
    assert proc.intent is Intent.PROCESSING_STATISTICS and "not active working time" in proc.text


# --- conversation context and language ---------------------------------------------------------------------
def test_follow_up_questions_use_the_remembered_invoice(agent_run) -> None:  # type: ignore[no-untyped-def]
    bot = make_bot(agent_run.db_path, language="en")
    first = bot.ask("Where is invoice INV-000643?")
    assert first.context_invoice_id == "INV-000643"
    follow = bot.ask("And what about its payment date?")
    assert follow.intent is Intent.INVOICE_PAYMENT_DATE and follow.classification_method is ClassificationMethod.CONTEXT
    assert "INV-000643" in follow.text
    bot.set_language(Language.DE)
    why = bot.ask("Warum wurde sie blockiert?")
    assert why.intent is Intent.INVOICE_BLOCK_REASON and "INV-000643" in why.text and why.language is Language.DE
    other = bot.ask("What about overdue invoices?")
    assert other.intent is Intent.OVERDUE_INVOICES


def test_context_reset(agent_run) -> None:  # type: ignore[no-untyped-def]
    bot = make_bot(agent_run.db_path, language="en")
    bot.ask("Where is invoice INV-000643?")
    reset = bot.ask("reset")
    assert reset.kind is ResponseKind.SYSTEM and reset.context_invoice_id is None
    assert bot.ask("When will it be paid?").kind is ResponseKind.CLARIFICATION
    bot.ask("Where is invoice INV-000643?")
    bot.reset()
    assert bot.context.invoice_id is None and bot.language is Language.EN  # language is kept


def test_context_expires_after_unrelated_turns(agent_run) -> None:  # type: ignore[no-untyped-def]
    from transmutiq.chatbot.chatbot import CONTEXT_MAX_TURNS

    bot = make_bot(agent_run.db_path, language="en")
    bot.ask("Where is invoice INV-000643?")
    for _ in range(CONTEXT_MAX_TURNS):
        bot.ask("hello")
    assert bot.ask("When will it be paid?").kind is ResponseKind.CLARIFICATION


def test_selected_language_is_kept_until_a_switch_is_requested(agent_run) -> None:  # type: ignore[no-untyped-def]
    bot = make_bot(agent_run.db_path)
    assert bot.ask("Welche Rechnungen sind überfällig?").language is Language.DE
    assert bot.ask("Which invoices are overdue?").language is Language.DE  # sticky
    switched = bot.ask("/en")
    assert switched.kind is ResponseKind.SYSTEM and switched.language is Language.EN
    assert bot.ask("Welche Rechnungen sind überfällig?").language is Language.EN
    locked = make_bot(agent_run.db_path, language="en")
    assert locked.ask("Wo ist meine Rechnung INV-000711?").language is Language.EN


def test_errors_are_explained_in_the_selected_language(tmp_path) -> None:  # type: ignore[no-untyped-def]
    en = make_bot(tmp_path / "missing.duckdb", language="en").ask("Which invoices are overdue?")
    assert en.kind is ResponseKind.ERROR and "not found" in en.text


def test_help_and_unknown_questions(agent_run) -> None:  # type: ignore[no-untyped-def]
    bot = make_bot(agent_run.db_path, language="de")
    assert bot.ask("Hilfe").kind is ResponseKind.SYSTEM
    unknown = bot.ask("Wie wird das Wetter morgen?")
    assert unknown.kind is ResponseKind.UNSUPPORTED and "nicht zuordnen" in unknown.text


# --- LLM safeguards -----------------------------------------------------------------------------------------
def test_default_mode_is_off_without_a_key(agent_run) -> None:  # type: ignore[no-untyped-def]
    resp = make_bot(agent_run.db_path).ask("Which invoices are overdue?")
    assert resp.llm_mode == "off" and resp.llm_used_for == []


def test_mock_llm_rewording_with_invented_facts_is_rejected(agent_run) -> None:  # type: ignore[no-untyped-def]
    bad = MockLLMProvider(canned={"Answer:": LlmRephrase(text="Invoice INV-000711 was paid on 1 July 2026: EUR 999.99.")})
    bot = make_bot(agent_run.db_path, language="en", llm_mode="mock", llm_provider=bad)
    resp = bot.ask("Where is invoice INV-000711?")
    assert "999.99" not in resp.text and resp.llm_used_for == []
    assert any("introduced facts" in r for r in resp.llm_rejected)


def test_faithful_llm_rewording_is_accepted(agent_run) -> None:  # type: ignore[no-untyped-def]
    base = make_bot(agent_run.db_path, language="en").ask("How many invoices are awaiting approval?").text
    reworded = base.replace("invoice(s) are awaiting approval:", "invoice(s) currently await approval:")
    provider = MockLLMProvider(canned={"Answer:": LlmRephrase(text=reworded)})
    resp = make_bot(agent_run.db_path, language="en", llm_mode="mock", llm_provider=provider).ask(
        "How many invoices are awaiting approval?")
    assert resp.text == reworded and resp.llm_used_for == ["response"]


def test_llm_intent_fallback_is_validated_against_the_message(agent_run) -> None:  # type: ignore[no-untyped-def]
    q = "Anything I should chase regarding money?"
    assert make_bot(agent_run.db_path, language="en").ask(q).kind is ResponseKind.UNSUPPORTED  # rules: unknown
    ok = MockLLMProvider(canned={"Question:": LlmIntent(intent=Intent.OVERDUE_INVOICES, evidence="chase regarding money")})
    resp = make_bot(agent_run.db_path, language="en", llm_mode="mock", llm_provider=ok, llm_rephrase=False).ask(q)
    assert resp.intent is Intent.OVERDUE_INVOICES and resp.llm_used_for == ["intent"]
    assert resp.classification_method is ClassificationMethod.LLM and resp.kind is ResponseKind.ANSWER
    invented_ref = MockLLMProvider(canned={"Question:": LlmIntent(intent=Intent.INVOICE_STATUS, evidence="regarding money",
                                                                  invoice_reference="INV-000711")})
    resp2 = make_bot(agent_run.db_path, language="en", llm_mode="mock", llm_provider=invented_ref).ask(q)
    assert resp2.kind is ResponseKind.UNSUPPORTED and any("reference" in r for r in resp2.llm_rejected)
    invented_evidence = MockLLMProvider(canned={"Question:": LlmIntent(intent=Intent.INVOICE_STATUS,
                                                                       evidence="made up words")})
    resp3 = make_bot(agent_run.db_path, language="en", llm_mode="mock", llm_provider=invented_evidence).ask(q)
    assert resp3.kind is ResponseKind.UNSUPPORTED and any("evidence" in r for r in resp3.llm_rejected)


def test_default_mock_provider_output_never_reaches_the_user(agent_run) -> None:  # type: ignore[no-untyped-def]
    """The schema-synthesised mock output is not a faithful rewording, so the deterministic answer is kept."""
    plain = make_bot(agent_run.db_path, language="en").ask("Which invoices are overdue?").text
    resp = make_bot(agent_run.db_path, language="en", llm_mode="mock").ask("Which invoices are overdue?")
    assert resp.text == plain and resp.llm_mode == "mock" and resp.llm_rejected


def test_groq_unavailable_falls_back_to_deterministic_answers(agent_run) -> None:  # type: ignore[no-untyped-def]
    class Failing(MockLLMProvider):
        def _complete(self, *a, **k):  # type: ignore[no-untyped-def]
            raise LLMRateLimitError("rate limited")
    plain = make_bot(agent_run.db_path, language="de").ask("Welche Rechnungen sind überfällig?").text
    resp = make_bot(agent_run.db_path, language="de", llm_mode="groq", llm_provider=Failing()).ask(
        "Welche Rechnungen sind überfällig?")
    assert resp.text == plain and resp.kind is ResponseKind.ANSWER
    assert any("LLMRateLimitError" in r for r in resp.llm_rejected)


def test_malformed_llm_response_is_ignored(agent_run) -> None:  # type: ignore[no-untyped-def]
    provider = MockLLMProvider(canned={"Answer:": "this is not json", "Question:": "{broken"})
    resp = make_bot(agent_run.db_path, language="en", llm_mode="mock", llm_provider=provider).ask(
        "Which invoices are overdue?")
    assert resp.kind is ResponseKind.ANSWER and resp.llm_used_for == [] and resp.llm_rejected


@pytest.mark.parametrize("candidate,reason", [
    ("Invoice INV-000711 is awaiting approval since 1 May 2026.", "introduced facts"),
    ("The invoice is awaiting approval.", "dropped identifiers"),
    ("Invoice INV-000711 wartet auf Genehmigung durch die Lagerleitung, Wareneingang.", "language"),
])
def test_verify_rephrase_rules(candidate: str, reason: str) -> None:
    original = "Invoice INV-000711 is awaiting approval by the warehouse lead since 22 June 2026."
    assert reason in (verify_rephrase(original, candidate, Language.EN) or "")
    note = "Decision for INV-000711: simulated recommendation."
    assert "simulated" in (verify_rephrase(note, "Decision for INV-000711: recommendation.", Language.EN) or "")


# --- offline, CLI and Streamlit -----------------------------------------------------------------------------
def test_chatbot_works_without_network(agent_run, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def blocked(*_a, **_k):  # type: ignore[no-untyped-def]
        raise OSError("network disabled in this test")
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    bot = make_bot(agent_run.db_path)
    for q in ["Wo ist meine Rechnung INV-000711?", "Why was invoice INV-000643 blocked?", "Which invoices are overdue?",
              "Welche Lieferanten haben die meisten Ausnahmen?"]:
        assert bot.ask(q).kind is ResponseKind.ANSWER


def test_cli_ask_demo_and_exit_codes(agent_run, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    db = str(agent_run.db_path)
    assert cli_main(["--db-path", db, "--reference-date", "2026-06-30", "--ask", "Welche Rechnungen sind überfällig?"]) == 0
    assert "überfällig" in capsys.readouterr().out
    assert cli_main(["--db-path", db, "--language", "en", "--demo"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n> ") == 8 and "overdue" in out
    assert cli_main(["--db-path", db, "--json", "--ask", "Where is INV-000711?"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["intent"] == "invoice_status" and payload["language"] == "en"
    assert cli_main(["--db-path", str(tmp_path / "missing.duckdb"), "--ask", "x"]) == 3
    assert cli_main(["--language", "fr"]) == 2


def test_streamlit_chat_page(agent_run, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("DUCKDB_PATH", str(agent_run.db_path))
    get_settings.cache_clear()
    at = AppTest.from_file(str(ROOT / "app" / "pages" / "1_Invoice_Assistant.py"), default_timeout=60).run()
    assert not at.exception
    assert at.info and at.button  # empty state with example questions
    at.chat_input[0].set_value("Welche Rechnungen sind überfällig?").run()
    assert not at.exception
    assistant = [m for m in at.chat_message if m.name == "assistant"]
    assert assistant and "überfällig" in assistant[-1].markdown[0].value
    at.sidebar.radio[0].set_value("English").run()
    at.chat_input[0].set_value("Why was invoice INV-000643 blocked?").run()
    assert "simulated" in [m for m in at.chat_message if m.name == "assistant"][-1].markdown[0].value
    at.button(key="chat_clear").click().run()
    assert not at.exception and not at.chat_message


def test_streamlit_page_without_database(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "missing.duckdb"))
    get_settings.cache_clear()
    at = AppTest.from_file(str(ROOT / "app" / "pages" / "1_Invoice_Assistant.py"), default_timeout=60).run()
    assert not at.exception and at.error and "missing.duckdb" in at.error[0].value
    home = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=60).run()
    assert not home.exception
