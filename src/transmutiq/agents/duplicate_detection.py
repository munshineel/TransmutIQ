"""Duplicate detection over recorded invoices and previously processed documents (multi-signal, deterministic).

Signals: supplier, normalised invoice number, invoice date, gross amount, currency and the document fingerprint
(SHA-256 of the file). An *exact* duplicate matches the same supplier on all five business signals, or has the
same fingerprint; it is the only duplicate outcome that leads to a (simulated) rejection. A *potential* duplicate
(same number with other differences, same amount and date under another number, or a near-identical number
with the same amount) always goes to a human: a similarity score alone never rejects an invoice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from transmutiq.agents.context import AssessmentContext, mask_iban
from transmutiq.agents.repository import iban_key, invoice_number_key
from transmutiq.agents.schemas import CheckStatus, Evidence, InputSource
from transmutiq.agents.supplier_verification import iban_problem

SIGNAL_WEIGHTS = {"supplier": 0.20, "invoice_number": 0.35, "invoice_date": 0.15, "gross_amount": 0.20,
                  "currency": 0.10}


@dataclass(frozen=True)
class ProcessedDocument:
    """A document the agent has already assessed (this run or an earlier run)."""

    invoice_key: str
    fingerprint: str | None
    supplier_id: str | None
    number_key: str
    invoice_date: date | None
    gross_amount: Decimal | None
    currency: str | None
    audit_id: str | None = None


#: Characters OCR and manual keying commonly confuse.
CONFUSABLE = [set("0OQD"), set("1IL7"), set("5S"), set("8B"), set("2Z"), set("6G")]


def number_variant(a: str, b: str) -> str | None:
    """How two different normalised invoice numbers look like the same number, or None.

    'extension' (one is the other plus a suffix/prefix, e.g. '-A' or '-COPY'), 'transposition' (two adjacent
    characters swapped) or 'confusable' (one OCR-confusable character). A plain digit change is *not* similar:
    consecutive invoice numbers of the same supplier differ in exactly that way.
    """
    if a == b or min(len(a), len(b)) < 6:
        return None
    if a.startswith(b) or b.startswith(a) or a.endswith(b) or b.endswith(a):
        return "extension"
    if len(a) != len(b):
        return None
    diffs = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
    if len(diffs) == 2 and diffs[1] == diffs[0] + 1 and a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]]:
        return "transposition"
    if len(diffs) == 1 and any({a[diffs[0]], b[diffs[0]]} <= group for group in CONFUSABLE):
        return "confusable"
    return None


def _within_one_edit(a: str, b: str) -> bool:
    """One substitution, adjacent transposition, insertion or deletion apart (used for PO-number hints)."""
    if a == b or abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 5:
        return False
    if len(a) == len(b):
        diffs = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        return len(diffs) == 1 or (len(diffs) == 2 and diffs[1] == diffs[0] + 1
                                   and a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]])
    short, long_ = sorted((a, b), key=len)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def compare(ctx: AssessmentContext, other: dict[str, Any]) -> dict[str, Any]:
    inv = ctx.inv
    number = invoice_number_key(inv.invoice_number.text())
    signals = {
        "supplier": ctx.supplier_id is not None and other.get("supplier_id") == ctx.supplier_id,
        "invoice_number": bool(number) and other.get("number_key") == number,
        "invoice_date": inv.invoice_date.as_date() is not None and other.get("invoice_date") == inv.invoice_date.as_date(),
        "gross_amount": inv.gross_amount.decimal() is not None and other.get("gross_amount") == inv.gross_amount.decimal(),
        "currency": bool(inv.currency.text()) and str(other.get("currency") or "").upper() == inv.currency.text().upper(),
    }
    variant = number_variant(number, other.get("number_key") or "") if number and not signals["invoice_number"] else None
    score = sum(w for k, w in SIGNAL_WEIGHTS.items() if signals[k])
    if variant:
        score += SIGNAL_WEIGHTS["invoice_number"] * 0.5
    exact = all(signals.values())
    potential = signals["supplier"] and not exact and (
        signals["invoice_number"] or (signals["gross_amount"] and signals["invoice_date"])
        or (variant is not None and signals["gross_amount"])
        or (variant == "extension" and signals["invoice_date"]))
    return {"signals": signals, "similar_number": variant, "score": round(score, 3), "exact": exact,
            "potential": potential}


def _record_view(row: dict[str, Any]) -> dict[str, Any]:
    return {"key": row["invoice_id"], "supplier_id": row["supplier_id"],
            "number_key": invoice_number_key(row["invoice_number"]), "invoice_date": row["invoice_date"],
            "gross_amount": row["gross_amount"], "currency": row["currency"], "kind": "recorded_invoice"}


def link_recorded_invoice(ctx: AssessmentContext) -> None:
    """Stage 5 documents: treat a document that equals exactly one recorded invoice as that record's source."""
    if ctx.inv.recorded_invoice_id or ctx.cfg.document_link_policy != "link_exact_match" or ctx.supplier_id is None:
        return
    exact = [r for r in ctx.ref.invoices_by_supplier.get(ctx.supplier_id, [])
             if compare(ctx, _record_view(r))["exact"]]
    if len(exact) == 1:
        ctx.inv.recorded_invoice_id = exact[0]["invoice_id"]
        # compare against the history as it stood when the linked record was received
        ctx.history_key = (exact[0]["received_date"], exact[0]["invoice_id"])
        ctx.check("document_link", CheckStatus.PASSED,
                  f"document is the source of recorded invoice {exact[0]['invoice_id']} (all five signals equal)")
    elif len(exact) > 1:
        ctx.check("document_link", CheckStatus.WARNING,
                  f"{len(exact)} recorded invoices match exactly; not linked: "
                  + ", ".join(r["invoice_id"] for r in exact))
    else:
        ctx.check("document_link", CheckStatus.NOT_APPLICABLE, "no recorded invoice matches on all signals")


def detect_duplicates(ctx: AssessmentContext, processed: list[ProcessedDocument]) -> None:
    start = len(ctx.findings)
    fp = ctx.inv.document_fingerprint
    if fp:
        same = [p for p in processed if p.fingerprint == fp and p.invoice_key != ctx.inv.invoice_key]
        if same:
            ctx.add("DUP_SAME_DOCUMENT", f"The same file (SHA-256 {fp[:12]}...) was already processed as "
                    f"{same[0].invoice_key}.", expected="unprocessed document", observed=same[0].invoice_key,
                    evidence=[Evidence(source="exception_agent.processed_documents", reference=same[0].audit_id,
                                       detail={"fingerprint": fp})], related=[p.invoice_key for p in same])
    candidates = [_record_view(r) for r in ctx.visible_invoices()]
    candidates += [{"key": p.invoice_key, "supplier_id": p.supplier_id, "number_key": p.number_key,
                    "invoice_date": p.invoice_date, "gross_amount": p.gross_amount, "currency": p.currency,
                    "kind": "processed_document", "audit_id": p.audit_id}
                   for p in processed if p.invoice_key != ctx.inv.invoice_key and p.fingerprint != fp]
    exact, potential = [], []
    for cand in candidates:
        result = compare(ctx, cand)
        if result["exact"]:
            exact.append((cand, result))
        elif result["potential"]:
            potential.append((cand, result))

    def evidence(items: list[tuple[dict[str, Any], dict[str, Any]]]) -> list[Evidence]:
        out = []
        for cand, result in items[:5]:
            paid = [p["payment_id"] for p in ctx.ref.payments_by_invoice.get(cand["key"], [])
                    if p["status"] == "executed"]
            out.append(Evidence(source="silver.invoices" if cand["kind"] == "recorded_invoice"
                                else "exception_agent.processed_documents", reference=cand["key"],
                                detail={"matched_signals": [k for k, v in result["signals"].items() if v],
                                        "similar_number": result["similar_number"], "similarity": result["score"],
                                        "executed_payments_of_original": paid}))
        return out

    if exact:
        keys = [c["key"] for c, _ in exact]
        ctx.add("DUP_EXACT_DUPLICATE", f"Same supplier, invoice number, date, gross amount and currency as {keys[0]}"
                + (f" (and {len(keys) - 1} more)" if len(keys) > 1 else "") + ".", expected="unique invoice",
                observed=keys[0], evidence=evidence(exact), related=keys)
    elif potential:
        best = max(potential, key=lambda x: x[1]["score"])
        matched = [k for k, v in best[1]["signals"].items() if v]
        ctx.add("DUP_POTENTIAL_DUPLICATE",
                f"Potential duplicate of {best[0]['key']}: matching {', '.join(matched)}"
                + (f" and a near-identical invoice number ({best[1]['similar_number']})" if best[1]["similar_number"]
                   else "")
                + f" (similarity {best[1]['score']:.2f}). Not rejected automatically.",
                expected="unique invoice", observed=best[0]["key"], evidence=evidence(sorted(
                    potential, key=lambda x: -x[1]["score"])), related=[c["key"] for c, _ in potential])
    detail = f"compared with {len(candidates)} recorded invoices / processed documents"
    ctx.conclude("duplicate_detection", start, detail)


def payment_history(ctx: AssessmentContext) -> None:
    """Payments recorded for this invoice (the linked record of a document, or the operational record)."""
    record = ctx.inv.recorded_invoice_id
    start = len(ctx.findings)
    if not record:
        ctx.check("payment_history", CheckStatus.NOT_APPLICABLE, "invoice not recorded yet: no payment history")
        return
    payments = ctx.ref.payments_by_invoice.get(record, [])
    if not payments:
        ctx.check("payment_history", CheckStatus.PASSED, "no payments recorded")
        return
    executed = [p for p in payments if p["status"] == "executed"]
    if ctx.inv.source is InputSource.STAGE5_DOCUMENT and executed:
        ctx.add("PAY_ALREADY_EXECUTED", f"Recorded invoice {record} was already paid "
                f"({', '.join(p['payment_id'] for p in executed)}).", expected="no executed payment",
                observed=executed[0]["payment_id"], related=[p["payment_id"] for p in executed],
                evidence=[Evidence(source="silver.payments", reference=executed[0]["payment_id"])])
    order = {p["payment_id"]: i for i, p in enumerate(ctx.ref.payments)}
    for p in payments:
        earlier = [o for o in ctx.ref.payments if o["payment_reference"] == p["payment_reference"]
                   and order[o["payment_id"]] < order[p["payment_id"]]]
        if earlier:
            ctx.add("PAY_REFERENCE_REUSED", f"Payment {p['payment_id']} re-uses the reference of earlier payment "
                    f"{earlier[0]['payment_id']}.", expected="unique payment reference",
                    observed=earlier[0]["payment_id"], related=[p["payment_id"], earlier[0]["payment_id"]],
                    evidence=[Evidence(source="silver.payments", reference=p["payment_id"])],
                    discriminator=p["payment_id"])
    master_iban = (ctx.master or {}).get("iban")
    gross = ctx.inv.gross_amount.decimal()
    for p in executed:
        if master_iban and not iban_problem(master_iban) and p["iban_used"] \
                and iban_key(p["iban_used"]) != iban_key(master_iban):
            ctx.add("PAY_IBAN_DIFFERS_FROM_MASTER", f"Payment {p['payment_id']} went to an IBAN other than the "
                    "vendor master IBAN.", expected=mask_iban(master_iban), observed=mask_iban(p["iban_used"]),
                    related=[p["payment_id"]], discriminator=p["payment_id"])
        paid = (p["amount"] or Decimal(0)) + (p["discount_amount"] or Decimal(0))
        if gross is not None and abs(paid - gross) > ctx.cfg.amount_tolerance:
            ctx.add("PAY_AMOUNT_MISMATCH", f"Payment {p['payment_id']} (amount + discount {paid}) differs from the "
                    f"gross amount {gross}.", expected=gross, observed=paid, related=[p["payment_id"]],
                    discriminator=p["payment_id"])
    ctx.conclude("payment_history", start, f"{len(payments)} payment record(s) consistent")
