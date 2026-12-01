"""Invoice-to-purchase-order matching (two-way): supplier, number, currency, lines, prices, quantities, value.

Partial invoicing is supported: earlier invoices against the same PO (as visible to the agent) consume the
PO quantities and value, and an invoice that stays within the open quantity/value is a legitimate partial
match. Lines of a Stage 5 document carry no PO line number; they are assigned to PO lines by description
similarity (>= 0.6) or an identical unit price, and the assignment method is reported.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from difflib import SequenceMatcher

from transmutiq.agents.context import CENT, AssessmentContext
from transmutiq.agents.duplicate_detection import _within_one_edit
from transmutiq.agents.invoice_validation import q2
from transmutiq.agents.repository import Row, normalize_name
from transmutiq.agents.schemas import CheckStatus, Evidence, InvoiceLine, LineMatch, MatchResult, MatchStatus

DESCRIPTION_SIMILARITY = 0.6


def _assign_po_line(line: InvoiceLine, po_lines: dict[int, Row], taken: set[int]) -> tuple[Row | None, str]:
    if line.po_line_number is not None:
        return po_lines.get(line.po_line_number), "po_line_number"
    best: tuple[float, int] | None = None
    for number, pol in po_lines.items():
        if number in taken:
            continue
        ratio = SequenceMatcher(None, normalize_name(line.description), normalize_name(pol["description"])).ratio()
        if best is None or ratio > best[0]:
            best = (ratio, number)
    if best and best[0] >= DESCRIPTION_SIMILARITY:
        return po_lines[best[1]], f"description similarity {best[0]:.2f}"
    for number, pol in po_lines.items():
        if number not in taken and line.unit_price is not None and pol["unit_price"] == line.unit_price:
            return pol, "identical unit price"
    return None, "no matching PO line"


def match_purchase_order(ctx: AssessmentContext) -> MatchResult:
    inv, cfg, ref = ctx.inv, ctx.cfg, ctx.ref
    start = len(ctx.findings)
    po_ref = inv.po_reference.text()
    if not po_ref:
        if cfg.po_required:
            ctx.add("PO_REFERENCE_MISSING", "The invoice quotes no purchase order number (NordWerk policy: every "
                    "supplier invoice needs a PO).", expected="PO number", observed=None, field_name="po_reference")
        result = MatchResult(match_type="purchase_order", status=MatchStatus.INCOMPLETE_EVIDENCE,
                             missing_records=["purchase order reference"],
                             explanation="No PO reference on the invoice: two-way match not possible.")
        return _finish(ctx, result, start)
    candidates = ref.pos_by_number.get(po_ref.strip(), [])
    if not candidates:
        near = sorted(p["po_number"] for p in ref.purchase_orders.values()
                      if p["supplier_id"] == ctx.supplier_id and _within_one_edit(str(p["po_number"]), po_ref.strip()))
        ctx.add("PO_NOT_FOUND", f"PO number {po_ref} does not exist." + (
            f" The supplier has a PO with a near-identical number ({', '.join(near)})." if near else ""),
                expected="existing PO of the supplier", observed=po_ref, field_name="po_reference",
                evidence=[Evidence(source="silver.purchase_orders", detail={"near_matches_same_supplier": near})])
        result = MatchResult(match_type="purchase_order", status=MatchStatus.MISMATCH, po_number=po_ref,
                             missing_records=[f"purchase order {po_ref}"],
                             explanation=f"PO {po_ref} not found in the purchase-order table.")
        return _finish(ctx, result, start)
    po = candidates[0]
    base = dict(match_type="purchase_order", po_id=po["po_id"], po_number=po["po_number"])
    if ctx.supplier_id is None:
        result = MatchResult(**base, status=MatchStatus.NOT_EVALUABLE,
                             explanation="Supplier not identified: PO ownership cannot be verified.")
        ctx.check("purchase_order_matching", CheckStatus.NOT_EVALUABLE, result.explanation)
        ctx.matches.append(result)
        return result
    if po["supplier_id"] != ctx.supplier_id:
        ctx.add("PO_SUPPLIER_MISMATCH", f"PO {po['po_number']} was issued to another supplier.",
                expected=ctx.supplier_id, observed=po["supplier_id"], field_name="po_reference",
                evidence=[Evidence(source="silver.purchase_orders", reference=po["po_id"])], related=[po["po_id"]])
        result = MatchResult(**base, status=MatchStatus.MISMATCH,
                             explanation=f"PO {po['po_number']} belongs to another supplier; no line matching.")
        return _finish(ctx, result, start)
    ctx.po = po
    currency = inv.currency.text()
    if currency and po["currency"] and currency.upper() != str(po["currency"]).upper():
        ctx.add("PO_CURRENCY_MISMATCH", "Invoice currency differs from the PO currency.", expected=po["currency"],
                observed=currency, field_name="currency", related=[po["po_id"]])
    terms = inv.payment_terms_code.text()
    if terms and po.get("payment_terms_code") and terms.upper() != str(po["payment_terms_code"]).upper():
        ctx.add("FIN_PAYMENT_TERMS_DIFFER", f"Payment terms on the invoice differ from PO {po['po_number']}.",
                expected=po["payment_terms_code"], observed=terms, field_name="payment_terms_code",
                discriminator="po", related=[po["po_id"]])
    # --- history: earlier invoices of this supplier against the same PO number
    # rejected invoices do not consume the PO (their status is operational data, not a label)
    earlier = [r for r in ctx.visible_invoices()
               if (r["po_reference"] or "").strip() == str(po["po_number"]) and r["supplier_id"] == ctx.supplier_id
               and r["processing_status"] != "rejected"]
    earlier_net = sum((r["net_amount"] or Decimal(0) for r in earlier), Decimal(0))
    po_lines = ref.po_lines.get(po["po_id"], {})
    earlier_qty: dict[str, Decimal] = defaultdict(Decimal)
    for r in earlier:
        for ln in ref.invoice_lines.get(r["invoice_id"], []):
            pol = po_lines.get(ln["po_line_number"]) if ln["po_line_number"] is not None else None
            if pol is not None and ln["quantity"] is not None:
                earlier_qty[pol["po_line_id"]] += ln["quantity"]
    ctx.po_earlier_quantity = dict(earlier_qty)
    # --- lines
    lines: list[LineMatch] = []
    taken: set[int] = set()
    if not inv.line_items:
        ctx.add("EVIDENCE_MISSING", "The invoice has no line items: quantities and prices cannot be matched "
                "against the PO.", expected="line items", observed=None, discriminator="po_lines")
    for line in inv.line_items:
        pol, how = _assign_po_line(line, po_lines, taken)
        if pol is None:
            ctx.add("PO_LINE_NOT_ORDERED", f"Line {line.line_number} ('{line.description}') is not covered by PO "
                    f"{po['po_number']}.", expected="ordered PO line", observed=line.net_amount,
                    line_number=line.line_number, field_name="line.po_line_number", related=[po["po_id"]])
            lines.append(LineMatch(line_number=line.line_number, invoice_quantity=line.quantity,
                                   invoice_unit_price=line.unit_price, invoice_net_amount=line.net_amount,
                                   matched_quantity=Decimal(0), unmatched_quantity=line.quantity,
                                   matched_amount=Decimal("0.00"), amount_discrepancy=line.net_amount,
                                   status=MatchStatus.MISMATCH, note=how))
            continue
        taken.add(int(pol["line_number"]))
        ctx.po_line_for[line.line_number] = pol
        status, notes = MatchStatus.MATCHED, [how]
        price = pol["unit_price"]
        if line.unit_price is not None and price is not None and abs(line.unit_price - price) > price * cfg.price_tolerance:
            ctx.add("PO_PRICE_VARIANCE", f"Line {line.line_number}: unit price {line.unit_price} vs PO price {price} "
                    f"({(line.unit_price / price - 1) * 100:+.1f} %, tolerance ±{cfg.price_tolerance * 100} %).",
                    expected=price, observed=line.unit_price, line_number=line.line_number,
                    field_name="line.unit_price", related=[pol["po_line_id"]])
            status = MatchStatus.MISMATCH
        prior = earlier_qty.get(pol["po_line_id"], Decimal(0))
        open_qty = (pol["quantity"] or Decimal(0)) - prior
        if line.quantity is not None and line.quantity > open_qty + cfg.quantity_tolerance:
            ctx.add("PO_QUANTITY_EXCEEDED", f"Line {line.line_number}: invoiced quantity {line.quantity} exceeds the "
                    f"open PO quantity {open_qty} (ordered {pol['quantity']}, invoiced before {prior}).",
                    expected=open_qty, observed=line.quantity, line_number=line.line_number,
                    field_name="line.quantity", related=[pol["po_line_id"]])
            status = MatchStatus.MISMATCH
        elif line.quantity is not None and line.quantity < open_qty and status is MatchStatus.MATCHED:
            status = MatchStatus.PARTIALLY_MATCHED
            notes.append("partial invoicing of the PO line")
        matched_qty = None if line.quantity is None else max(Decimal(0), min(line.quantity, open_qty))
        matched_amount = None if matched_qty is None or price is None else q2(matched_qty * price)
        lines.append(LineMatch(
            line_number=line.line_number, po_line_id=pol["po_line_id"], invoice_quantity=line.quantity,
            invoice_unit_price=line.unit_price, invoice_net_amount=line.net_amount, po_quantity=pol["quantity"],
            po_open_quantity=open_qty, po_unit_price=price, matched_quantity=matched_qty,
            unmatched_quantity=None if matched_qty is None else line.quantity - matched_qty,
            matched_amount=matched_amount,
            amount_discrepancy=None if matched_amount is None or line.net_amount is None
            else line.net_amount - matched_amount, status=status, note="; ".join(notes)))
    net = inv.net_amount.decimal()
    po_net = po["net_amount"] or Decimal(0)
    if net is not None and earlier_net + net > po_net * (1 + cfg.po_amount_tolerance) + CENT:
        ctx.add("PO_AMOUNT_EXHAUSTED", f"Invoiced to date {earlier_net} + this invoice {net} = {earlier_net + net} "
                f"exceeds the PO value {po_net} (tolerance {cfg.po_amount_tolerance * 100} %).",
                expected=po_net - earlier_net, observed=net, field_name="net_amount", related=[po["po_id"]],
                evidence=[Evidence(source="silver.invoices", detail={"earlier_invoices": [r["invoice_id"] for r in earlier]})])
    new = ctx.findings_since(start)
    matched_amount = sum((ln.matched_amount or Decimal(0) for ln in lines), Decimal(0))
    if new:
        status = MatchStatus.INCOMPLETE_EVIDENCE if all(f.rule == "EVIDENCE_MISSING" for f in new) \
            else MatchStatus.MISMATCH
    elif net is not None and earlier_net + net < po_net - cfg.amount_tolerance:
        status = MatchStatus.PARTIALLY_MATCHED
    else:
        status = MatchStatus.MATCHED
    explanation = (f"PO {po['po_number']} ({po['po_type']}, net {po_net} {po['currency']}): {len(earlier)} earlier "
                   f"invoice(s) for {earlier_net}; this invoice {net}. Lines matched: "
                   f"{sum(1 for ln in lines if ln.status in (MatchStatus.MATCHED, MatchStatus.PARTIALLY_MATCHED))}"
                   f"/{len(lines)}.")
    result = MatchResult(**base, status=status, lines=lines,
                         matched_quantity=sum((ln.matched_quantity or Decimal(0) for ln in lines), Decimal(0)),
                         unmatched_quantity=sum((ln.unmatched_quantity or Decimal(0) for ln in lines), Decimal(0)),
                         matched_amount=matched_amount, invoice_amount=net,
                         amount_discrepancy=None if net is None else net - matched_amount, explanation=explanation)
    return _finish(ctx, result, start)


def _finish(ctx: AssessmentContext, result: MatchResult, start: int) -> MatchResult:
    new = ctx.findings_since(start)
    result.finding_ids = [f.finding_id for f in new]
    ctx.matches.append(result)
    ctx.conclude("purchase_order_matching", start, result.explanation)
    return result
