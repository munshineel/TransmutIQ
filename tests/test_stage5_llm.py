"""Stage 5: optional LLM assistance - mock mode, grounding, redaction, no override of deterministic values."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests.stage5_support import SAMPLES, config, doc_dict, processor
from transmutiq.data_generation.stage1.documents import render_ubl
from transmutiq.document_intelligence.extraction import TextLine, extract_from_text
from transmutiq.document_intelligence.llm_assist import LlmAssistant, redact
from transmutiq.document_intelligence.models import (
    DocumentFormat,
    DocumentMetadata,
    ExtractedInvoiceDocument,
    ExtractionMethod,
    FieldStatus,
)
from transmutiq.document_intelligence.processing_pipeline import DocumentProcessor
from transmutiq.document_intelligence.reconciliation import apply_text_extraction
from transmutiq.integrations.llm_provider import LLMRateLimitError, MockLLMProvider

TEXT = """Musterteile Nord GmbH
USt-IdNr.: DE192837463
RECHNUNG Nr. RE-2026-0042
Rechnungsdatum: 02.03.2026
Zahlung bitte bis spätestens 01.04.2026 auf das Konto unten
Nettobetrag 149,30 EUR
USt. 19 % 28,37 EUR
Rechnungsbetrag 177,67 EUR
Kontakt: buchhaltung@musterteile.example, Tel. +49 421 555 0101
IBAN DE84 9900 1122 0012 3456 78
"""


def text_doc() -> tuple[ExtractedInvoiceDocument, list[TextLine]]:
    lines = [TextLine(text=t, page=1, line_no=i) for i, t in enumerate(TEXT.splitlines()) if t.strip()]
    doc = ExtractedInvoiceDocument(metadata=DocumentMetadata(
        document_id="DOC-LLM", filename="x.pdf", relative_path="x.pdf", file_extension=".pdf", size_bytes=1,
        sha256="0", detected_format=DocumentFormat.DIGITAL_PDF, extraction_method=ExtractionMethod.PDF_TEXT,
        processing_timestamp=datetime.now(timezone.utc)))
    apply_text_extraction(doc, extract_from_text(lines, ExtractionMethod.PDF_TEXT))
    return doc, lines


def canned(*suggestions: dict[str, str]) -> MockLLMProvider:
    return MockLLMProvider(canned={"Fields to find": {"suggestions": list(suggestions)}})


def test_grounded_suggestion_fills_a_missing_field_as_uncertain() -> None:
    doc, lines = text_doc()
    assert doc.invoice.due_date.value is None  # no due-date label the rules know
    provider = canned({"field": "invoice.due_date", "value": "01.04.2026",
                       "evidence": "Zahlung bitte bis spätestens 01.04.2026"})
    info = LlmAssistant(provider, config(llm_mode="mock")).assist(doc, lines)
    fv = doc.invoice.due_date
    assert fv.value == "2026-04-01" and fv.method is ExtractionMethod.LLM and fv.status is FieldStatus.UNCERTAIN
    assert fv.confidence == 0.40 and fv.evidence[0].snippet == "Zahlung bitte bis spätestens 01.04.2026"
    assert info.called and info.suggestions_accepted == ["invoice.due_date='01.04.2026'"]
    assert "invoice.due_date" in info.fields_requested and info.provider == "mock"


def test_ungrounded_or_unrequested_suggestions_are_rejected() -> None:
    doc, lines = text_doc()
    provider = canned(
        {"field": "invoice.due_date", "value": "15.04.2026", "evidence": "Zahlung bitte bis spätestens 01.04.2026"},
        {"field": "customer.name", "value": "Erfundene AG", "evidence": "Rechnungsempfänger Erfundene AG"},
        {"field": "invoice.gross_amount", "value": "999,99", "evidence": "Rechnungsbetrag 177,67 EUR"})
    info = LlmAssistant(provider, config(llm_mode="mock")).assist(doc, lines)
    assert doc.invoice.due_date.value is None and doc.invoice.gross_amount.value == "177.67"
    assert doc.customer.name.value is None
    reasons = " ".join(info.suggestions_rejected)
    assert "date not found in the evidence quote" in reasons and "not a verbatim quote" in reasons
    assert "field was not requested" in reasons
    assert info.suggestions_accepted == []


def test_default_mock_placeholders_never_become_values() -> None:
    doc, lines = text_doc()
    before = {k: f.value for k, f in doc.header_fields()}
    info = LlmAssistant(MockLLMProvider(), config(llm_mode="mock")).assist(doc, lines)
    assert info.called and info.suggestions_accepted == []
    assert {k: f.value for k, f in doc.header_fields()} == before


def test_disagreement_keeps_the_deterministic_value() -> None:
    doc, lines = text_doc()
    doc.invoice.due_date.status = FieldStatus.UNCERTAIN  # pretend the rules found an uncertain value
    doc.invoice.due_date.value = "2026-03-30"
    doc.invoice.due_date.method = ExtractionMethod.PDF_TEXT
    provider = canned({"field": "invoice.due_date", "value": "01.04.2026",
                       "evidence": "Zahlung bitte bis spätestens 01.04.2026"})
    LlmAssistant(provider, config(llm_mode="mock")).assist(doc, lines)
    fv = doc.invoice.due_date
    assert fv.value == "2026-03-30" and fv.method is ExtractionMethod.PDF_TEXT
    assert [(a.method, a.value) for a in fv.alternatives] == [(ExtractionMethod.LLM, "2026-04-01")]
    assert doc.discrepancies[-1].other_method is ExtractionMethod.LLM and doc.discrepancies[-1].severity.value == "info"


def test_sensitive_identifiers_are_redacted_before_sending() -> None:
    doc, lines = text_doc()
    provider = canned()
    info = LlmAssistant(provider, config(llm_mode="mock")).assist(doc, lines)
    sent = provider.calls[-1][-1].content
    assert "DE84" not in sent and "DE192837463" not in sent and "@musterteile" not in sent and "555 0101" not in sent
    assert "[IBAN]" in sent and "[VAT-ID]" in sent and "[EMAIL]" in sent and "[PHONE]" in sent
    assert info.redactions == 4 and info.characters_sent == len(sent.split("<<<\n", 1)[1].rsplit("\n>>>", 1)[0])
    assert "x.pdf" not in sent  # file names are never sent
    text, n = redact("IBAN DE84 9900 1122 0012 3456 78")
    assert text == "IBAN [IBAN]" and n == 1


def test_text_is_truncated_to_the_configured_budget() -> None:
    doc, lines = text_doc()
    provider = canned()
    info = LlmAssistant(provider, config(llm_mode="mock", llm_max_chars=80)).assist(doc, lines)
    assert info.characters_sent == 80


def test_xml_documents_never_go_to_the_llm() -> None:
    provider = MockLLMProvider()
    p = DocumentProcessor(config(llm_mode="mock"), llm_provider=provider, ocr_availability=None)
    doc = p.process_bytes(render_ubl(doc_dict()).encode(), "a.xml")
    assert provider.calls == [] and doc.llm.called is False and "structured XML" in doc.llm.skipped_reason


def test_llm_is_off_by_default_and_complete_documents_are_skipped() -> None:
    doc = processor().process_file(SAMPLES / "digital_de_classic.pdf")
    assert doc.llm.mode == "off" and not doc.llm.called and "disabled" in doc.llm.skipped_reason
    provider = MockLLMProvider()
    p = DocumentProcessor(config(llm_mode="mock"), llm_provider=provider, ocr_availability=None)
    complete = p.process_file(SAMPLES / "digital_de_classic.pdf")
    assert provider.calls == [] and "every eligible field" in complete.llm.skipped_reason


class FailingProvider(MockLLMProvider):
    def complete_structured(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        raise LLMRateLimitError("rate limit still exceeded after retries")


def test_errors_are_contained_and_trip_the_circuit_breaker() -> None:
    assistant = LlmAssistant(FailingProvider(), config(llm_mode="mock", llm_max_consecutive_errors=2))
    infos = [assistant.assist(*text_doc()) for _ in range(3)]
    assert [i.called for i in infos] == [True, True, False]
    assert "rate limit" in infos[0].error and "circuit breaker" in infos[2].skipped_reason


def test_call_limit() -> None:
    assistant = LlmAssistant(canned(), config(llm_mode="mock", llm_max_documents=1))
    first, second = assistant.assist(*text_doc()), assistant.assist(*text_doc())
    assert first.called and not second.called and "limit" in second.skipped_reason


@pytest.mark.parametrize("mode", ["groq"])
def test_groq_mode_uses_strict_structured_output(mode: str) -> None:
    class Spy(MockLLMProvider):
        seen: dict = {}

        def complete_structured(self, messages, schema, **kwargs):  # type: ignore[no-untyped-def]
            Spy.seen = kwargs
            return super().complete_structured(messages, schema, **kwargs)

    LlmAssistant(Spy(canned={"Fields": {"suggestions": []}}.copy()), config(llm_mode=mode)).assist(*text_doc())
    assert Spy.seen["strict"] is True and Spy.seen["temperature"] == 0.0
