"""The Stage 6 AP exception agent: runs every deterministic control in a fixed order and decides.

Order: input quality -> supplier verification -> (document link) -> financial validation -> duplicates ->
payment history -> PO matching -> goods receipt matching -> three-way match -> behavioural indicators ->
risk score -> decision -> e-mail drafts -> optional LLM narrative (advisory, after the decision).

The agent never reads evaluation labels: its only inputs are the invoice, the operational Silver tables
(ReferenceData) and documents it processed before.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime

from transmutiq.agents.anomaly_detection import detect_anomalies
from transmutiq.agents.config import AgentConfig
from transmutiq.agents.context import AssessmentContext, mask_iban
from transmutiq.agents.decision_engine import decide
from transmutiq.agents.duplicate_detection import (
    ProcessedDocument,
    detect_duplicates,
    link_recorded_invoice,
    payment_history,
)
from transmutiq.agents.email_drafts import build_drafts, contains_unmasked_iban
from transmutiq.agents.goods_receipt_matching import match_goods_receipt, three_way_match
from transmutiq.agents.inputs import UNREADABLE_STATUSES
from transmutiq.agents.invoice_validation import validate_financials, validate_input
from transmutiq.agents.llm_assist import NarrativeWriter
from transmutiq.agents.purchase_order_matching import match_purchase_order
from transmutiq.agents.repository import ReferenceData, invoice_number_key
from transmutiq.agents.risk_scoring import score_findings
from transmutiq.agents.schemas import (
    AgentInvoiceInput,
    CheckStatus,
    InputSource,
    InvoiceAssessment,
    LlmNarrative,
)
from transmutiq.agents.supplier_verification import verify_supplier

CHECK_ORDER = ("input_completeness", "supplier_identity", "supplier_master_data", "supplier_vat_id",
               "supplier_bank_details", "financial_validation", "duplicate_detection", "payment_history",
               "purchase_order_matching", "goods_receipt_matching", "three_way_matching", "anomaly_indicators")


@dataclass
class ExceptionAgent:
    config: AgentConfig
    ref: ReferenceData
    narrative: NarrativeWriter = field(default_factory=lambda: NarrativeWriter(None, "off"))

    def assess(self, inv: AgentInvoiceInput, *, run_id: str, processed_at: datetime, processing_date: date | None = None,
               processed: list[ProcessedDocument] | None = None) -> InvoiceAssessment:
        inv = inv.model_copy(deep=True)  # the caller's input object is never modified
        cfg = self.config
        history_key = None
        if inv.source is InputSource.OPERATIONAL_RECORD and inv.received_date.as_date() is not None:
            history_key = (inv.received_date.as_date(), inv.invoice_key)
        ctx = AssessmentContext(cfg=cfg, ref=self.ref, inv=inv,
                                processing_date=processing_date or self.ref.snapshot_date or processed_at.date(),
                                history_key=history_key)
        if inv.extraction_status in UNREADABLE_STATUSES:
            ctx.add("INPUT_DOCUMENT_UNREADABLE", f"Document extraction ended with status '{inv.extraction_status}'; "
                    "no invoice data can be checked.", observed=inv.extraction_status,
                    discriminator=inv.extraction_status)
            for name in CHECK_ORDER:
                ctx.check(name, CheckStatus.NOT_EVALUABLE, f"document {inv.extraction_status}")
        else:
            validate_input(ctx)
            verify_supplier(ctx)
            if inv.source is InputSource.STAGE5_DOCUMENT:
                link_recorded_invoice(ctx)
            validate_financials(ctx)
            detect_duplicates(ctx, processed or [])
            if cfg.payment_history_checks:
                payment_history(ctx)
            po_result = match_purchase_order(ctx)
            gr_result = match_goods_receipt(ctx)
            three_way_match(ctx, po_result, gr_result)
            detect_anomalies(ctx)
        risk = score_findings(ctx.findings, cfg)
        decision = decide(ctx.findings, risk, ctx.checks, cfg)
        drafts = build_drafts(inv, ctx.findings, decision.decision, cfg, ctx.supplier)
        ibans = [x for x in (inv.supplier_iban.text(), (ctx.master or {}).get("iban"), (ctx.supplier or {}).get("iban"))
                 if x]
        drafts = [d for d in drafts if not contains_unmasked_iban(d.body + d.subject, ibans)]
        narrative = self.narrative.write(inv.invoice_key, ctx.findings, decision) if self.narrative else LlmNarrative()
        audit_id = "AUD-" + hashlib.sha256(f"{run_id}|{inv.invoice_key}".encode()).hexdigest()[:16].upper()
        return InvoiceAssessment(
            audit_id=audit_id, run_id=run_id, invoice_key=inv.invoice_key, source=inv.source,
            source_document_id=inv.source_document_id, source_reference=inv.source_reference,
            recorded_invoice_id=inv.recorded_invoice_id, supplier_id=ctx.supplier_id,
            supplier_name=(ctx.supplier or {}).get("legal_name") or inv.supplier_name.text(),
            invoice_number=inv.invoice_number.text(), currency=inv.currency.text(),
            gross_amount=inv.gross_amount.decimal(), processed_at=processed_at, agent_version=cfg.agent_version,
            config_hash=cfg.config_hash(), checks=ctx.checks, findings=ctx.findings, matches=ctx.matches, risk=risk,
            decision=decision, email_drafts=drafts, narrative=narrative, input_snapshot=snapshot(inv),
        )


def snapshot(inv: AgentInvoiceInput) -> dict:
    """The input as assessed, with the IBAN masked (the audit trail stores no full bank details)."""
    data = inv.model_dump(mode="json")
    iban = data.get("supplier_iban", {})
    if iban.get("value"):
        iban["value"] = mask_iban(iban["value"])
    return data


def as_processed(assessment: InvoiceAssessment, inv: AgentInvoiceInput) -> ProcessedDocument:
    return ProcessedDocument(invoice_key=inv.invoice_key, fingerprint=inv.document_fingerprint,
                             supplier_id=assessment.supplier_id,
                             number_key=invoice_number_key(inv.invoice_number.text()),
                             invoice_date=inv.invoice_date.as_date(), gross_amount=inv.gross_amount.decimal(),
                             currency=inv.currency.text(), audit_id=assessment.audit_id)
