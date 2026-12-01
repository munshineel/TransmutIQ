"""Page 5 — AI Exception Agent (Stage 6): decisions, risk, matching, findings, e-mail drafts, human review.

All decisions are simulated recommendations. Re-running a check appends a new assessment; reviews are recorded
through the existing review workflow; the original agent decision and the audit trail are never modified.
"""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components import charts
from transmutiq.app.components.layout import (
    badge,
    empty_state,
    fmt_money,
    fmt_number,
    footer,
    kpi_row,
    page_header,
    section,
    table,
)
from transmutiq.app.services import agent_service
from transmutiq.app.state import AppContext, clear_caches, q

DECISION_TONE = {"APPROVE_SIMULATED": "good", "FLAG_FOR_REVIEW": "warn", "ESCALATE_TO_HUMAN": "bad",
                 "REJECT_SIMULATED": "bad"}
GROUPS = {"Supplier verification": "supplier_verification", "Financial validation": "invoice_validation",
          "Duplicate detection": "duplicate_detection", "PO matching": "purchase_order_matching",
          "Goods-receipt matching": "goods_receipt_matching", "Payment controls": "payment_controls",
          "Anomaly indicators": "anomaly_detection"}


def render(ctx: AppContext) -> None:
    page_header("AI Exception Agent", "Deterministic controls, explainable risk scores and simulated decisions with "
                "human review (Stage 6).", eyebrow="Automate",
                meta="Simulated decisions · drafts are never sent · nothing is paid")
    a = q(ctx, "ag_assessments")
    if a is None or a.empty:
        empty_state("No agent assessments found.", "Run `python scripts/run_exception_agent.py run --full-refresh`.")
        return
    rules = q(ctx, "ag_rule_summary")
    open_rev = q(ctx, "ag_open_reviews")
    n = len(a)
    reviewed = int((a.decision != "APPROVE_SIMULATED").sum())
    iban_df = q(ctx, "ag_iban_invoices")
    iban = int(iban_df.invoices.iloc[0]) if iban_df is not None else 0
    kpi_row([
        {"label": "Invoices evaluated", "value": fmt_number(n), "basis": "measured"},
        {"label": "Exceptions detected", "value": fmt_number(reviewed), "basis": "simulated", "tone": "warn",
         "note": f"{reviewed / n * 100:.1f}% routed to human review"},
        {"label": "Escalated", "value": fmt_number(int((a.decision == "ESCALATE_TO_HUMAN").sum())), "basis": "simulated",
         "tone": "bad", "note": "critical controls or high risk"},
        {"label": "IBAN / bank-detail anomalies", "value": fmt_number(iban), "basis": "measured", "tone": "bad",
         "note": "invoices with IBAN or bank-details findings"},
        {"label": "Open human reviews", "value": fmt_number(len(open_rev) if open_rev is not None else None),
         "basis": "measured"},
    ])
    tabs = st.tabs(["Overview", "Controls & matching", "Human-review queue", "Invoice investigation", "Agent runs"])
    with tabs[0]:
        c1, c2 = st.columns(2)
        dec = a.groupby("decision", as_index=False).size().rename(columns={"size": "invoices"})
        c1.plotly_chart(charts.donut(dec, "decision", "invoices", title="Simulated decisions",
                                     color_map=theme.DECISION_COLORS), config={"displaylogo": False})
        with c2:
            charts.show(charts.histogram(a, "risk_score", color="decision", nbins=20, title="Risk score distribution",
                                         color_map=theme.DECISION_COLORS, labels={"risk_score": "Risk score (0–100)"}))
        if rules is not None and not rules.empty:
            r = rules[rules.severity != "info"].head(15)
            charts.show(charts.bar(r, "invoices", "rule", orientation="h", color="severity",
                                   color_map={"critical": theme.RED, "high": "#EA580C", "medium": theme.AMBER,
                                              "low": theme.BLUE_LIGHT},
                                   title="Most frequent findings (excluding informational)",
                                   labels={"invoices": "Invoices", "rule": ""}, height=440))
    with tabs[1]:
        _controls_tab(ctx, rules)
    with tabs[2]:
        section("Pending human reviews", "Ordered by priority and risk. Select an invoice in the next tab to review it.")
        table(open_rev, height=420)
    with tabs[3]:
        _investigate_tab(ctx, a)
    with tabs[4]:
        table(q(ctx, "ag_runs"))
    footer()


def _controls_tab(ctx: AppContext, rules: pd.DataFrame | None) -> None:
    if rules is None or rules.empty:
        empty_state("No findings.")
        return
    group = st.selectbox("Control group", list(GROUPS), key="ag_group")
    sub = rules[rules.check_name == GROUPS[group]]
    c1, c2 = st.columns([1.2, 1])
    with c1:
        charts.show(charts.bar(sub, "invoices", "rule", orientation="h", title=f"{group}: findings by rule",
                               labels={"invoices": "Invoices", "rule": ""}), f"No {group.lower()} findings.")
    with c2:
        table(sub[["rule", "severity", "risk_points", "blocks_approval", "invoices"]])
    m = q(ctx, "ag_match_summary")
    if m is not None and not m.empty:
        section("PO, goods-receipt and three-way matching", "Status of each match type over all assessments.")
        charts.show(charts.bar(m, "match_type", "invoices", color="status", barmode="group",
                               title="Matching results by type",
                               color_map={"matched": theme.GREEN, "partially_matched": theme.BLUE_LIGHT,
                                          "mismatch": theme.RED, "incomplete_evidence": theme.AMBER,
                                          "not_required": theme.GREY_LIGHT, "not_evaluable": theme.GREY},
                               labels={"match_type": "", "invoices": "Invoices"}))


def _investigate_tab(ctx: AppContext, a: pd.DataFrame) -> None:
    c1, c2 = st.columns([1, 1.3])
    with c1:
        only = st.radio("Invoices", ["Needing review", "All"], horizontal=True, key="ag_only")
        pool = a[a.decision != "APPROVE_SIMULATED"] if only == "Needing review" else a
        labels = {r.invoice_id: f"{r.invoice_id} · {r.invoice_number} · {r.supplier_name} · risk {r.risk_score}"
                  for r in pool.itertuples()}
        inv = st.selectbox("Select an invoice", list(labels), format_func=labels.get, key="ag_invoice")
    if inv is None:
        return
    row = a[a.invoice_id == inv].iloc[0]
    with c2:
        st.markdown(f"**{inv}** · {row.supplier_name} · {fmt_money(row.gross_amount, row.currency, 2)} &nbsp; "
                    f"{badge('simulated', row.decision)}", unsafe_allow_html=True)
        st.caption(f"Assessment {row.audit_id} · run {row.run_id} · processed {row.processed_at}")
        llm = st.selectbox("Explanation narrative", ["off", "mock"] + (["groq"] if ctx.settings.has_groq_credentials
                                                                        else []), key="ag_llm",
                           help="Optional LLM narrative after the decision; it can never change the decision.")
        if st.button("Run exception validation again", key="ag_rerun"):
            with st.spinner("Running the Stage 6 agent for this invoice…"):
                out = agent_service.run_exception_check(ctx.db_path, inv, ctx.settings, llm_mode=llm)
            if out.ok:
                clear_caches()
                st.success(f"New assessment {out.audit_id} recorded ({out.decision}, simulated). Earlier assessments "
                           "are kept in the audit trail.")
                st.rerun()
            else:
                st.error(f"Agent run failed: {out.error}")
    aid = row.audit_id
    full = q(ctx, "ag_assessment", audit_id=aid)
    if full is not None and not full.empty:
        f0 = full.iloc[0]
        kpi_row([
            {"label": "Decision", "value": str(f0.decision).replace("_", " ").title(), "basis": "simulated",
             "tone": DECISION_TONE.get(f0.decision, "")},
            {"label": "Risk score", "value": f"{f0.risk_score}/100", "note": str(f0.risk_band)},
            {"label": "Findings", "value": str(f0.finding_count), "note": f"{f0.critical_finding_count} critical"},
            {"label": "Decision rule", "value": str(f0.decision_rule)},
        ])
        lang = st.radio("Explanation language", ["English", "Deutsch"], horizontal=True, key="ag_lang")
        st.info(f0.explanation_en if lang == "English" else f0.explanation_de)
        if "llm_summary_en" in full.columns and isinstance(f0.get("llm_summary_en"), str) and f0.llm_summary_en:
            st.caption(f"LLM narrative ({f0.get('llm_mode')}, advisory only): {f0.llm_summary_en}")
    findings = q(ctx, "ag_findings", audit_id=aid)
    contrib = q(ctx, "ag_contributions", audit_id=aid)
    c3, c4 = st.columns([1.3, 1])
    with c3:
        section("Findings")
        if findings is None or findings.empty:
            st.success("No findings — all controls passed.")
        else:
            for fr in findings.itertuples():
                icon = "🔴" if fr.critical_control else "🟠" if fr.blocks_approval else "🔵"
                with st.expander(f"{icon} {fr.rule} — {fr.title} ({fr.severity}, {fr.risk_points} pts)"):
                    st.write(fr.explanation)
                    st.caption(f"Expected: {fr.expected_value or '—'} · observed: {fr.observed_value or '—'}")
                    st.caption(f"Recommended action: {fr.recommended_action}")
                    try:
                        st.json(json.loads(fr.evidence_json or "{}"), expanded=False)
                    except json.JSONDecodeError:
                        st.code(fr.evidence_json or "")
    with c4:
        section("Risk-score contributions")
        if contrib is not None and not contrib.empty:
            charts.show(charts.bar(contrib, "points", "rule", orientation="h", title="Points per rule (score capped at "
                                   "100)", labels={"points": "Points", "rule": ""}, height=300))
        else:
            st.caption("No points (score 0).")
        checks = q(ctx, "ag_checks", audit_id=aid)
        with st.expander("All checks performed"):
            table(checks)
    matches = q(ctx, "ag_matches", audit_id=aid)
    section("Matching (PO / goods receipt / three-way)")
    table(matches)
    drafts = q(ctx, "ag_drafts", audit_id=aid)
    section("Supplier e-mail drafts (German, with English explanation) — never sent")
    if drafts is None or drafts.empty:
        st.caption("No draft for this assessment (no supplier-facing finding). Re-running the validation regenerates "
                   "drafts from the current findings.")
    else:
        for d in drafts.itertuples():
            with st.expander(f"✉️ {d.template} → {d.recipient_name} · status {d.status}"):
                st.text_input("Subject", d.subject, key=f"subj_{d.draft_id}")
                st.text_area("Body (editable draft, German)", d.body, height=220, key=f"body_{d.draft_id}")
                st.caption(f"English explanation: {d.english_explanation}")
                st.download_button("Download draft (.txt)", f"Subject: {d.subject}\n\n{d.body}".encode("utf-8"),
                                   file_name=f"{d.draft_id}.txt", key=f"dl_{d.draft_id}")
    _review_form(ctx, aid, row.decision)
    hist = q(ctx, "ag_history", invoice_key=inv)
    if hist is not None and len(hist) > 1:
        with st.expander(f"Assessment history ({len(hist)} assessments, newest first)"):
            table(hist)


def _review_form(ctx: AppContext, audit_id: str, agent_decision: str) -> None:
    review = q(ctx, "ag_review", audit_id=audit_id)
    section("Human review (simulated)")
    if review is None or review.empty:
        st.caption("This assessment is not in the review queue (simulated approval recommendations need no review).")
        return
    r0 = review.iloc[0]
    if r0.status != "pending":
        st.success(f"Reviewed by {r0.reviewer_id} on {r0.reviewed_at}: {r0.human_decision} → {r0.final_status}"
                   + (f" (override: {r0.override_reason})" if r0.is_override else ""))
        if r0.comments:
            st.caption(f"Comment: {r0.comments}")
        return
    with st.form(f"review_{audit_id}"):
        c1, c2 = st.columns(2)
        reviewer = c1.text_input("Reviewer ID", placeholder="e.g. EMP-0003", key=f"rev_{audit_id}")
        decision = c2.selectbox("Human decision", agent_service.DECISIONS,
                                index=agent_service.DECISIONS.index(agent_decision), key=f"dec_{audit_id}")
        reason = st.text_input("Override reason (required if the decision differs)", key=f"why_{audit_id}")
        comments = st.text_area("Review comments", key=f"com_{audit_id}")
        submitted = st.form_submit_button("Submit simulated review")
    if submitted:
        ok, msg = agent_service.submit_review(ctx.db_path, audit_id, reviewer, decision,
                                              override_reason=reason or None, comments=comments or None)
        if ok:
            clear_caches()
            st.success(msg + " The original agent decision and findings remain unchanged.")
        else:
            st.error(msg)
