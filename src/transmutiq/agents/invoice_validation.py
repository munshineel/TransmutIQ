"""Input-quality and financial validation of the invoice (Decimal arithmetic, configurable tolerances).

Values are compared, never corrected: each failed rule produces a finding with the expected value (computed
or from the master data), the observed value (as extracted) and the tolerance used.
"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from transmutiq.agents.context import CENT, AssessmentContext
from transmutiq.agents.schemas import CheckStatus, Evidence, ValueState
from transmutiq.document_intelligence.validation import ISO_4217

REQUIRED = ("invoice_number", "invoice_date", "currency", "net_amount", "vat_amount", "gross_amount")
MONEY_FIELDS = ("net_amount", "vat_amount", "gross_amount")
DECIMAL_FIELDS = ("net_amount", "vat_amount", "gross_amount", "vat_rate")
SENSITIVE_FIELDS = ("invoice_number", "supplier_iban", "supplier_vat_id", *DECIMAL_FIELDS)
#: Fields the agent validates itself (an 'invalid' mark from Stage 5 is not counted twice).
REVALIDATED = ("supplier_iban", "supplier_vat_id", *DECIMAL_FIELDS)
TERMS = re.compile(r"^(?:(\d+(?:\.\d+)?)/(\d+))?NET(\d+)$")


def q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def net_days(terms_code: str | None) -> int | None:
    if not terms_code:
        return None
    match = TERMS.match(terms_code.strip().upper().replace(" ", ""))
    return int(match.group(3)) if match else None


def expected_vat_rate(ctx: AssessmentContext) -> Decimal | None:
    s = ctx.supplier
    if s is None:
        return None
    country = (ctx.master or {}).get("country") or s.get("country")
    if country == ctx.cfg.domestic_country:
        return ctx.cfg.domestic_vat_rate_by_category.get(str(s.get("category")), ctx.cfg.domestic_vat_rate)
    return ctx.cfg.foreign_vat_rate


def validate_input(ctx: AssessmentContext) -> None:
    inv, start = ctx.inv, len(ctx.findings)
    for name in REQUIRED:
        f = getattr(inv, name)
        if not f.present:
            ctx.add("INPUT_REQUIRED_FIELD_MISSING", f"Mandatory field '{name}' is missing.", expected="value present",
                    observed=None, field_name=name)
    for name in DECIMAL_FIELDS:
        f = getattr(inv, name)
        if f.present and f.decimal() is None:
            ctx.add("INPUT_FIELD_INVALID", f"'{name}' is not a valid number: {f.value!r}.", observed=f.value,
                    field_name=name)
    for name in ("invoice_date", "due_date"):
        f = getattr(inv, name)
        if f.present and f.as_date() is None:
            ctx.add("INPUT_FIELD_INVALID", f"'{name}' is not a valid date: {f.value!r}.", observed=f.value,
                    field_name=name)
    for f in inv.fields():
        if f.state is ValueState.INVALID and f.name in SENSITIVE_FIELDS and f.name not in REVALIDATED:
            ctx.add("INPUT_FIELD_INVALID", f"Document extraction marked '{f.name}' as invalid.", observed=f.value,
                    field_name=f.name, discriminator="stage5")
        elif f.state is ValueState.CONFLICTING:
            ctx.add("INPUT_EXTRACTION_CONFLICT", f"Extraction methods disagree on '{f.name}'; both values are "
                    "kept for review.", observed=f.value, field_name=f.name,
                    evidence=[Evidence(source="stage5_discrepancies", detail={"conflicts": inv.extraction_conflicts})])
        elif f.name in SENSITIVE_FIELDS and (f.state is ValueState.UNCERTAIN
                                             or (f.state is ValueState.INFERRED and f.name in MONEY_FIELDS)):
            ctx.add("INPUT_EXTRACTION_UNCERTAIN", f"'{f.name}' was {f.state.value} ({f.method}), not read from a "
                    "labelled field.", observed=f.value, field_name=f.name)
    if inv.extraction_conflicts and not any(f.rule == "INPUT_EXTRACTION_CONFLICT" for f in ctx.findings):
        ctx.add("INPUT_EXTRACTION_CONFLICT", "Document extraction reported conflicting values.",
                observed="; ".join(inv.extraction_conflicts)[:300],
                evidence=[Evidence(source="stage5_discrepancies", detail={"conflicts": inv.extraction_conflicts})])
    if inv.extraction_confidence is not None and inv.extraction_confidence < ctx.cfg.min_extraction_confidence:
        ctx.add("INPUT_LOW_EXTRACTION_CONFIDENCE", "Document extraction confidence is below the configured minimum.",
                expected=f">= {ctx.cfg.min_extraction_confidence}", observed=f"{inv.extraction_confidence:.2f}")
    if inv.extraction_warnings:
        ctx.add("INPUT_EXTRACTION_WARNING", f"{len(inv.extraction_warnings)} warning(s) from document extraction.",
                observed="; ".join(inv.extraction_warnings)[:300],
                evidence=[Evidence(source="stage5_validation_findings", detail={"warnings": inv.extraction_warnings})])
    ctx.conclude("input_completeness", start, "all mandatory fields present and extracted with confidence")


def validate_financials(ctx: AssessmentContext) -> None:
    inv, cfg = ctx.inv, ctx.cfg
    start = len(ctx.findings)
    net, vat, gross = inv.net_amount.decimal(), inv.vat_amount.decimal(), inv.gross_amount.decimal()
    rate = inv.vat_rate.decimal()
    currency = inv.currency.text()
    if currency is not None and currency.upper() not in ISO_4217:
        ctx.add("FIN_CURRENCY_INVALID", f"'{currency}' is not an accepted ISO 4217 currency code.",
                expected="ISO 4217 code", observed=currency, field_name="currency")
    for name, value in (("net_amount", net), ("gross_amount", gross)):
        if value is not None and value <= 0:
            ctx.add("FIN_NON_POSITIVE_AMOUNT", f"{name} is not positive (credit note or zero invoice?).",
                    expected="> 0", observed=value, field_name=name)
    lines = inv.line_items
    tol = cfg.amount_tolerance
    vat_tol = tol + cfg.line_rounding_allowance * max(len(lines), 1)
    # --- VAT amount: header rate, or per-rate groups of the lines for multi-rate invoices
    line_rates = {ln.vat_rate for ln in lines if ln.vat_rate is not None}
    if net is not None and vat is not None:
        expected_vat: Decimal | None = None
        basis = ""
        if len(line_rates) > 1 and all(ln.net_amount is not None and ln.vat_rate is not None for ln in lines):
            groups: dict[Decimal, Decimal] = defaultdict(Decimal)
            for ln in lines:
                groups[ln.vat_rate] += ln.net_amount  # type: ignore[index,operator]
            expected_vat = sum((q2(n * r / 100) for r, n in groups.items()), Decimal(0))
            basis = "sum over VAT-rate groups of round(group net x rate, 2)"
        elif rate is not None:
            expected_vat, basis = q2(net * rate / 100), f"round({net} x {rate} %, 2)"
        if expected_vat is not None and abs(vat - expected_vat) > vat_tol:
            ctx.add("FIN_VAT_AMOUNT_MISMATCH", f"VAT amount {vat} differs from {basis} = {expected_vat} by more than "
                    f"the tolerance {vat_tol}.", expected=expected_vat, observed=vat, field_name="vat_amount",
                    evidence=[Evidence(source="computation", detail={"basis": basis, "tolerance": str(vat_tol)})])
    if net is not None and vat is not None and gross is not None and abs(gross - (net + vat)) > tol:
        ctx.add("FIN_GROSS_AMOUNT_MISMATCH", f"Gross {gross} differs from net + VAT = {net + vat}.",
                expected=net + vat, observed=gross, field_name="gross_amount",
                evidence=[Evidence(source="computation", detail={"tolerance": str(tol)})])
    # --- VAT rate against the supplier's expected rate (country / category), never assumed German
    exp_rate = expected_vat_rate(ctx)
    if exp_rate is None:
        ctx.check("vat_rate_expected", CheckStatus.NOT_EVALUABLE, "supplier not identified: no expected VAT rate")
    else:
        observed = sorted({r for r in ([rate] if rate is not None else []) + list(line_rates)})
        wrong = [r for r in observed if r != exp_rate]
        if wrong:
            country = (ctx.master or {}).get("country") or (ctx.supplier or {}).get("country")
            ctx.add("FIN_VAT_RATE_UNEXPECTED",
                    f"VAT rate(s) {', '.join(f'{r} %' for r in wrong)} differ from the expected {exp_rate} % for a "
                    f"{country} supplier in category '{(ctx.supplier or {}).get('category')}'.",
                    expected=exp_rate, observed=", ".join(str(r) for r in wrong), field_name="vat_rate",
                    evidence=[Evidence(source="config.expected_vat_rates", detail={"country": country})])
    # --- line arithmetic and header total
    if not lines:
        ctx.check("line_items", CheckStatus.NOT_EVALUABLE, "no line items available")
    else:
        for ln in lines:
            if ln.quantity is not None and ln.unit_price is not None and ln.net_amount is not None:
                expected = q2(ln.quantity * ln.unit_price)
                if abs(ln.net_amount - expected) > tol:
                    ctx.add("FIN_LINE_ARITHMETIC_ERROR", f"Line {ln.line_number}: net {ln.net_amount} differs from "
                            f"{ln.quantity} x {ln.unit_price} = {expected}.", expected=expected,
                            observed=ln.net_amount, line_number=ln.line_number, field_name="line.net_amount")
        if net is not None and all(ln.net_amount is not None for ln in lines):
            total = sum((ln.net_amount for ln in lines), Decimal(0))  # type: ignore[misc]
            if abs(net - total) > tol:
                ctx.add("FIN_LINE_TOTAL_MISMATCH", f"Invoice net {net} differs from the sum of the line net amounts "
                        f"{total}.", expected=total, observed=net, field_name="net_amount",
                        evidence=[Evidence(source="computation", detail={"lines": len(lines)})])
    _dates_and_terms(ctx)
    ctx.conclude("financial_validation", start, "amounts, VAT, lines and dates consistent within tolerance")


def _dates_and_terms(ctx: AssessmentContext) -> None:
    inv, cfg = ctx.inv, ctx.cfg
    inv_date, due, received = inv.invoice_date.as_date(), inv.due_date.as_date(), inv.received_date.as_date()
    reference = received or ctx.processing_date
    if inv_date is not None:
        if inv_date > reference:
            ctx.add("FIN_INVOICE_DATE_IN_FUTURE", f"Invoice date {inv_date} lies after {reference} "
                    f"({'receipt' if received else 'processing'} date).", expected=f"<= {reference}",
                    observed=inv_date, field_name="invoice_date")
        elif (reference - inv_date).days > cfg.max_invoice_age_days:
            ctx.add("FIN_INVOICE_DATE_OLD", f"Invoice date is {(reference - inv_date).days} days before {reference}.",
                    expected=f"<= {cfg.max_invoice_age_days} days", observed=inv_date, field_name="invoice_date")
        if received is not None and received < inv_date:
            ctx.add("FIN_RECEIVED_BEFORE_INVOICE_DATE", f"Received {received}, before the invoice date {inv_date}.",
                    expected=f">= {inv_date}", observed=received, field_name="received_date")
        if due is not None and due < inv_date:
            ctx.add("FIN_DUE_BEFORE_INVOICE_DATE", f"Due date {due} is before the invoice date {inv_date}.",
                    expected=f">= {inv_date}", observed=due, field_name="due_date")
        terms = inv.payment_terms_code.text() or (ctx.master or {}).get("payment_terms_code") \
            or (ctx.supplier or {}).get("payment_terms_code")
        days = net_days(terms)
        if due is not None and days is not None and due >= inv_date and (due - inv_date).days != days:
            ctx.add("FIN_DUE_DATE_TERMS_MISMATCH", f"Due date {due} is {(due - inv_date).days} days after the invoice "
                    f"date; terms {terms} give {days} days.", expected=days, observed=(due - inv_date).days,
                    field_name="due_date")
    invoice_terms, master_terms = inv.payment_terms_code.text(), (ctx.master or {}).get("payment_terms_code")
    if invoice_terms and master_terms and invoice_terms.upper() != str(master_terms).upper():
        ctx.add("FIN_PAYMENT_TERMS_DIFFER", "Payment terms on the invoice differ from the vendor master.",
                expected=master_terms, observed=invoice_terms, field_name="payment_terms_code", discriminator="master")
