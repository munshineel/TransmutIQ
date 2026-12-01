"""Invoice-to-goods-receipt matching and the three-way match (invoice, purchase order, goods receipt).

Goods receipts are found by PO and, when the invoice names one, by delivery note. With a delivery note the
invoice is compared with that delivery's accepted quantities; without one, with the accepted quantities of all
receipts of the PO minus quantities already invoiced (multiple and partial deliveries). Service POs need no
goods receipt. A three-way match is only reported as matched when PO *and* (for goods) receipt evidence exist.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from transmutiq.agents.context import AssessmentContext
from transmutiq.agents.invoice_validation import q2
from transmutiq.agents.repository import Row
from transmutiq.agents.schemas import CheckStatus, Evidence, LineMatch, MatchResult, MatchStatus


def match_goods_receipt(ctx: AssessmentContext) -> MatchResult:
    inv, cfg, ref, po = ctx.inv, ctx.cfg, ctx.ref, ctx.po
    start = len(ctx.findings)
    if po is None:
        result = MatchResult(match_type="goods_receipt", status=MatchStatus.NOT_EVALUABLE,
                             missing_records=["matching purchase order"],
                             explanation="No valid PO of this supplier: goods receipt cannot be matched.")
        ctx.check("goods_receipt_matching", CheckStatus.NOT_EVALUABLE, result.explanation)
        ctx.matches.append(result)
        return result
    base = dict(match_type="goods_receipt", po_id=po["po_id"], po_number=po["po_number"])
    if po["po_type"] != "goods":
        result = MatchResult(**base, status=MatchStatus.NOT_REQUIRED,
                             explanation=f"PO {po['po_number']} is a {po['po_type']} PO: no goods receipt required.")
        ctx.check("goods_receipt_matching", CheckStatus.NOT_APPLICABLE, result.explanation)
        ctx.matches.append(result)
        return result
    receipts = [g for g in ref.goods_receipts.get(po["po_id"], []) if g["receipt_date"] <= ctx.processing_date]
    note = inv.delivery_note_reference.text()
    delivery_specific = bool(note)
    selected = [g for g in receipts if g["delivery_note_number"] == note] if note else receipts
    if not selected:
        what = f"delivery note {note}" if note else f"PO {po['po_number']}"
        ctx.add("GR_MISSING", f"No goods receipt is posted for {what}"
                + (f" ({len(receipts)} other receipt(s) exist for the PO)." if note and receipts else "."),
                expected="posted goods receipt", observed=None, field_name="delivery_note_reference",
                evidence=[Evidence(source="silver.goods_receipts",
                                   detail={"po_id": po["po_id"], "delivery_note": note,
                                           "other_receipts": [g["gr_id"] for g in receipts]})],
                related=[po["po_id"]])
        result = MatchResult(**base, status=MatchStatus.INCOMPLETE_EVIDENCE,
                             missing_records=[f"goods receipt for {what}"],
                             explanation=f"Goods PO without a goods receipt for {what}.")
        return _finish(ctx, result, start)
    for g in selected:
        if ctx.supplier_id and g["supplier_id"] != ctx.supplier_id:
            ctx.add("GR_SUPPLIER_MISMATCH", f"Goods receipt {g['gr_id']} is posted for supplier {g['supplier_id']}.",
                    expected=ctx.supplier_id, observed=g["supplier_id"], related=[g["gr_id"]],
                    discriminator=g["gr_id"])
    inv_date = inv.invoice_date.as_date()
    first_receipt = min(g["receipt_date"] for g in selected)
    if inv_date is not None and inv_date < first_receipt:
        ctx.add("GR_INVOICE_BEFORE_DELIVERY", f"Invoice dated {inv_date}, goods received {first_receipt}.",
                expected=f">= {first_receipt}", observed=inv_date, field_name="invoice_date")
    qty: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for g in selected:
        for gl in ref.gr_lines.get(g["gr_id"], []):
            for k in ("received_quantity", "accepted_quantity", "rejected_quantity"):
                qty[gl["po_line_id"]][k] += gl[k] or Decimal(0)
    lines: list[LineMatch] = []
    for line in inv.line_items:
        pol: Row | None = ctx.po_line_for.get(line.line_number)
        if pol is None:
            continue  # unordered lines are a PO finding; nothing to receive
        q = qty.get(pol["po_line_id"])
        accepted = q["accepted_quantity"] if q else Decimal(0)
        available = accepted if delivery_specific else accepted - ctx.po_earlier_quantity.get(pol["po_line_id"], Decimal(0))
        status = MatchStatus.MATCHED
        if line.quantity is not None and line.quantity > available + cfg.quantity_tolerance:
            rejected = q["rejected_quantity"] if q else Decimal(0)
            ctx.add("GR_QUANTITY_EXCEEDS_ACCEPTED",
                    f"Line {line.line_number}: invoiced {line.quantity} but only {available} accepted"
                    + (f" ({rejected} rejected at inspection)" if rejected else "")
                    + ("" if q else " (no receipt line for this PO line)") + ".",
                    expected=available, observed=line.quantity, line_number=line.line_number,
                    field_name="line.quantity", related=[g["gr_id"] for g in selected])
            status = MatchStatus.MISMATCH
        matched = None if line.quantity is None else max(Decimal(0), min(line.quantity, available))
        lines.append(LineMatch(
            line_number=line.line_number, po_line_id=pol["po_line_id"], invoice_quantity=line.quantity,
            received_quantity=q["received_quantity"] if q else Decimal(0), accepted_quantity=accepted,
            rejected_quantity=q["rejected_quantity"] if q else Decimal(0), available_quantity=available,
            matched_quantity=matched, unmatched_quantity=None if matched is None else line.quantity - matched,
            status=status, note="delivery note" if delivery_specific else "cumulative receipts minus earlier invoices"))
    new = ctx.findings_since(start)
    blocking = [f for f in new if f.blocks_approval]
    status = MatchStatus.MISMATCH if blocking else MatchStatus.MATCHED
    result = MatchResult(**base, status=status, gr_ids=[g["gr_id"] for g in selected], lines=lines,
                         matched_quantity=sum((ln.matched_quantity or Decimal(0) for ln in lines), Decimal(0)),
                         unmatched_quantity=sum((ln.unmatched_quantity or Decimal(0) for ln in lines), Decimal(0)),
                         explanation=f"{len(selected)} goods receipt(s) "
                                     f"({'delivery note ' + note if note else 'all receipts of the PO'}); "
                                     f"{sum(1 for ln in lines if ln.status is MatchStatus.MATCHED)}/{len(lines)} "
                                     "ordered lines covered by accepted quantities.")
    return _finish(ctx, result, start)


def _finish(ctx: AssessmentContext, result: MatchResult, start: int) -> MatchResult:
    result.finding_ids = [f.finding_id for f in ctx.findings_since(start)]
    ctx.matches.append(result)
    ctx.conclude("goods_receipt_matching", start, result.explanation)
    return result


def three_way_match(ctx: AssessmentContext, po_result: MatchResult, gr_result: MatchResult) -> MatchResult:
    """Combine the PO and goods-receipt results line by line; never 'matched' without the evidence."""
    tol = ctx.cfg.amount_tolerance
    finding_ids = po_result.finding_ids + gr_result.finding_ids
    base = dict(match_type="three_way", po_id=po_result.po_id, po_number=po_result.po_number,
                gr_ids=gr_result.gr_ids, finding_ids=finding_ids, invoice_amount=po_result.invoice_amount)
    missing = po_result.missing_records + gr_result.missing_records
    if ctx.po is None:
        result = MatchResult(**base, status=MatchStatus.INCOMPLETE_EVIDENCE, missing_records=missing or
                             ["matching purchase order"],
                             explanation="Three-way match impossible: no valid purchase order of this supplier.")
    elif gr_result.status is MatchStatus.NOT_REQUIRED:
        result = MatchResult(**base, status=po_result.status, lines=po_result.lines,
                             matched_quantity=po_result.matched_quantity,
                             unmatched_quantity=po_result.unmatched_quantity,
                             matched_amount=po_result.matched_amount, amount_discrepancy=po_result.amount_discrepancy,
                             explanation="Service PO: two-way match (invoice vs PO) only; no goods receipt required. "
                                         + po_result.explanation)
    elif gr_result.status in (MatchStatus.INCOMPLETE_EVIDENCE, MatchStatus.NOT_EVALUABLE) or not po_result.lines:
        result = MatchResult(**base, status=MatchStatus.INCOMPLETE_EVIDENCE,
                             missing_records=missing or ["line items"],
                             explanation="Three-way match incomplete: " + "; ".join(missing or ["no line items"]) + ".")
    else:
        gr_by_line = {ln.line_number: ln for ln in gr_result.lines}
        lines: list[LineMatch] = []
        for pl in po_result.lines:
            gl = gr_by_line.get(pl.line_number)
            candidates = [x for x in (pl.invoice_quantity, pl.po_open_quantity,
                                      gl.available_quantity if gl else Decimal(0)) if x is not None]
            matched = max(Decimal(0), min(candidates)) if pl.po_line_id and pl.invoice_quantity is not None else Decimal(0)
            amount = q2(matched * pl.po_unit_price) if pl.po_unit_price is not None else Decimal("0.00")
            discrepancy = None if pl.invoice_net_amount is None else pl.invoice_net_amount - amount
            unmatched = None if pl.invoice_quantity is None else pl.invoice_quantity - matched
            ok = bool(pl.po_line_id) and unmatched == 0 and discrepancy is not None and abs(discrepancy) <= tol
            lines.append(pl.model_copy(update={
                "received_quantity": gl.received_quantity if gl else None,
                "accepted_quantity": gl.accepted_quantity if gl else None,
                "rejected_quantity": gl.rejected_quantity if gl else None,
                "available_quantity": gl.available_quantity if gl else None, "matched_quantity": matched,
                "unmatched_quantity": unmatched, "matched_amount": amount, "amount_discrepancy": discrepancy,
                "status": MatchStatus.MATCHED if ok else MatchStatus.MISMATCH}))
        matched_amount = sum((ln.matched_amount or Decimal(0) for ln in lines), Decimal(0))
        net = po_result.invoice_amount
        all_ok = all(ln.status is MatchStatus.MATCHED for ln in lines)
        result = MatchResult(
            **base, status=MatchStatus.MATCHED if all_ok else MatchStatus.MISMATCH, lines=lines,
            matched_quantity=sum((ln.matched_quantity or Decimal(0) for ln in lines), Decimal(0)),
            unmatched_quantity=sum((ln.unmatched_quantity or Decimal(0) for ln in lines), Decimal(0)),
            matched_amount=matched_amount, amount_discrepancy=None if net is None else net - matched_amount,
            explanation=(f"{sum(1 for ln in lines if ln.status is MatchStatus.MATCHED)}/{len(lines)} lines match on "
                         f"quantity (min of invoiced, open PO and accepted) and amount (PO price); matched "
                         f"{matched_amount} of invoiced net {net}."))
    ctx.matches.append(result)
    status_map = {MatchStatus.MATCHED: CheckStatus.PASSED, MatchStatus.PARTIALLY_MATCHED: CheckStatus.PASSED,
                  MatchStatus.MISMATCH: CheckStatus.FAILED, MatchStatus.INCOMPLETE_EVIDENCE: CheckStatus.NOT_EVALUABLE,
                  MatchStatus.NOT_EVALUABLE: CheckStatus.NOT_EVALUABLE, MatchStatus.NOT_REQUIRED: CheckStatus.NOT_APPLICABLE}
    ctx.check("three_way_matching", status_map[result.status], f"{result.status.value}: {result.explanation}")
    return result
