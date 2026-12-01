"""Behavioural indicators (deterministic statistics, no machine learning).

The dataset has 720 invoices from 120 suppliers (median a handful of invoices per supplier), too few to train or
validate an unsupervised model credibly, so scikit-learn is deliberately not used (see DECISIONS.md ADR-055).
Indicators use only the supplier's *earlier* invoices, are low-weighted and never block or reject an invoice on
their own; they cannot lower a score or cancel a deterministic finding.
"""

from __future__ import annotations

import math
import statistics
from datetime import timedelta
from decimal import Decimal

from transmutiq.agents.context import AssessmentContext
from transmutiq.agents.schemas import CheckStatus, Evidence


def detect_anomalies(ctx: AssessmentContext) -> None:
    cfg, inv = ctx.cfg.anomaly, ctx.inv
    start = len(ctx.findings)
    if ctx.supplier_id is None:
        ctx.check("anomaly_indicators", CheckStatus.NOT_EVALUABLE, "supplier not identified")
        return
    history = [r for r in ctx.visible_invoices() if r["supplier_id"] == ctx.supplier_id]
    gross = inv.gross_amount.decimal()
    inv_date = inv.invoice_date.as_date()
    if not history:
        ctx.add("ANOM_FIRST_INVOICE", "No earlier invoice from this supplier is recorded.", observed=ctx.supplier_id)
    amounts = [float(r["gross_amount"]) for r in history if r["gross_amount"] and r["gross_amount"] > 0]
    if gross is not None and gross > 0 and len(amounts) >= cfg.min_history:
        logs = [math.log(a) for a in amounts]
        med = statistics.median(logs)
        mad = statistics.median([abs(x - med) for x in logs])
        if mad > 0:
            z = 0.6745 * (math.log(float(gross)) - med) / mad
            if abs(z) > cfg.robust_z_threshold:
                ctx.add("ANOM_AMOUNT_UNUSUAL", f"Gross {gross} is unusual for this supplier (modified z-score "
                        f"{z:+.1f} on log amounts of {len(amounts)} earlier invoices, median "
                        f"{math.exp(med):.2f}).", expected=f"|z| <= {cfg.robust_z_threshold}", observed=f"{z:+.2f}",
                        evidence=[Evidence(source="silver.invoices", detail={"history": len(amounts)})])
    received = inv.received_date.as_date() or ctx.processing_date
    window = [r for r in history if received - timedelta(days=cfg.frequency_window_days) < r["received_date"] <= received]
    if len(window) + 1 >= cfg.frequency_min_count:
        ctx.add("ANOM_FREQUENCY_SPIKE", f"{len(window) + 1} invoices from this supplier within "
                f"{cfg.frequency_window_days} days.", expected=f"< {cfg.frequency_min_count}", observed=len(window) + 1,
                evidence=[Evidence(source="silver.invoices", detail={"invoices": [r["invoice_id"] for r in window]})])
    if gross is not None and gross >= cfg.round_amount_minimum and gross % cfg.round_amount_unit == Decimal(0):
        ctx.add("ANOM_ROUND_AMOUNT", f"Gross amount {gross} is a multiple of {cfg.round_amount_unit}.", observed=gross)
    if inv_date is not None and inv_date.weekday() >= 5:
        ctx.add("ANOM_WEEKEND_INVOICE_DATE", f"Invoice dated on a {inv_date.strftime('%A')}.", observed=inv_date)
    ctx.conclude("anomaly_indicators", start, f"no indicator raised ({len(history)} earlier invoices)",
                 warning_only=True)
