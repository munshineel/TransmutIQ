"""Exports of an agent run: JSON, CSV, editable e-mail drafts and a Markdown report (``exports/exception_agent``)."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from transmutiq.agents.config import AgentConfig
from transmutiq.agents.schemas import SYNTHETIC_NOTICE

if TYPE_CHECKING:  # pragma: no cover
    from transmutiq.agents.pipeline import AgentRunResult


def _csv(path: Path, header: list[str], rows: list[list[object]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return path


def write_outputs(result: AgentRunResult, cfg: AgentConfig, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    a_list = result.assessments
    written: dict[str, Path] = {}
    written["assessments"] = out_dir / "assessments.json"
    written["assessments"].write_text(json.dumps({"synthetic_notice": SYNTHETIC_NOTICE, "run_id": result.run_id,
                                                  "assessments": [json.loads(a.model_dump_json()) for a in a_list]},
                                                 indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    written["decisions_csv"] = _csv(out_dir / "csv" / "decisions.csv", [
        "audit_id", "invoice_key", "source", "recorded_invoice_id", "supplier_id", "invoice_number", "currency",
        "gross_amount", "risk_score", "risk_band", "decision", "decision_rule", "review_priority", "findings",
        "critical_findings"], [[
            a.audit_id, a.invoice_key, a.source.value, a.recorded_invoice_id, a.supplier_id, a.invoice_number,
            a.currency, a.gross_amount, a.risk.score, a.risk.band, a.decision.decision.value, a.decision.decision_rule,
            a.decision.review_priority, len(a.findings), sum(1 for f in a.findings if f.critical_control)]
            for a in a_list])
    written["findings_csv"] = _csv(out_dir / "csv" / "findings.csv", [
        "finding_id", "audit_id", "invoice_key", "rule", "check", "severity", "risk_points", "blocks_approval",
        "critical_control", "expected_value", "observed_value", "explanation", "recommended_action"], [[
            f.finding_id, a.audit_id, a.invoice_key, f.rule, f.check, f.severity.value, f.risk_points,
            f.blocks_approval, f.critical_control, f.expected_value, f.observed_value, f.explanation,
            f.recommended_action] for a in a_list for f in a.findings])
    written["matches_csv"] = _csv(out_dir / "csv" / "match_results.csv", [
        "audit_id", "invoice_key", "match_type", "status", "po_number", "gr_ids", "matched_quantity",
        "unmatched_quantity", "matched_amount", "invoice_amount", "amount_discrepancy", "missing_records",
        "explanation"], [[
            a.audit_id, a.invoice_key, m.match_type, m.status.value, m.po_number, ";".join(m.gr_ids),
            m.matched_quantity, m.unmatched_quantity, m.matched_amount, m.invoice_amount, m.amount_discrepancy,
            ";".join(m.missing_records), m.explanation] for a in a_list for m in a.matches])
    drafts = [d for a in a_list for d in a.email_drafts]
    written["email_drafts_json"] = out_dir / "email_drafts.json"
    written["email_drafts_json"].write_text(json.dumps([d.model_dump(mode="json") for d in drafts], indent=1,
                                                       ensure_ascii=False) + "\n", encoding="utf-8")
    md = ["# Supplier e-mail drafts (NOT SENT)", "", SYNTHETIC_NOTICE, "",
          "Every draft below is editable and has status `draft_not_sent`. TransmutIQ never sends e-mail.", ""]
    for d in drafts:
        md += [f"## {d.invoice_key} – {d.template}", "", f"*To:* {d.recipient_name or '–'} <{d.recipient_email or '–'}>",
               "", f"*Betreff:* {d.subject}", "", "```text", d.body, "```", "", f"*English:* {d.english_explanation}", ""]
    written["email_drafts_md"] = out_dir / "email_drafts.md"
    written["email_drafts_md"].write_text("\n".join(md) + "\n", encoding="utf-8")
    rules = Counter(f.rule for a in a_list for f in a.findings)
    rule_invoices = Counter(r for a in a_list for r in {f.rule for f in a.findings})
    summary = {
        "synthetic_notice": SYNTHETIC_NOTICE, "run_id": result.run_id, "agent_version": cfg.agent_version,
        "config_hash": cfg.config_hash(), "assessed": len(a_list), "skipped": len(result.skipped),
        "decisions": result.decisions, "decision_rules": dict(Counter(a.decision.decision_rule for a in a_list)),
        "findings_by_rule": dict(sorted(rules.items())), "invoices_by_rule": dict(sorted(rule_invoices.items())),
        "match_status": {t: dict(Counter(m.status.value for a in a_list for m in a.matches if m.match_type == t))
                         for t in ("purchase_order", "goods_receipt", "three_way")},
        "email_drafts": len(drafts), "audit_chain": result.audit,
        "thresholds": cfg.thresholds.model_dump(),
    }
    written["summary"] = out_dir / "run_summary.json"
    written["summary"].write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=str) + "\n",
                                  encoding="utf-8")
    written["report"] = out_dir / "exception_agent_report.md"
    written["report"].write_text(_report(summary, a_list), encoding="utf-8")
    return written


def _report(summary: dict, a_list: list) -> str:  # type: ignore[type-arg]
    lines = ["# Stage 6 exception agent – run report", "", f"> {SYNTHETIC_NOTICE}", "",
             f"Run `{summary['run_id']}` · agent {summary['agent_version']} · config `{summary['config_hash']}` · "
             f"{summary['assessed']} assessed, {summary['skipped']} skipped (already assessed).", "",
             "## Simulated decisions", "", "| Decision | Invoices |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in summary["decisions"].items()]
    lines += ["", "## Decision rules", "", "| Rule | Invoices |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(summary["decision_rules"].items(), key=lambda x: -x[1])]
    lines += ["", "## Match status", "", "| Match | Status | Invoices |", "|---|---|---:|"]
    for t, statuses in summary["match_status"].items():
        lines += [f"| {t} | {s} | {n} |" for s, n in sorted(statuses.items())]
    lines += ["", "## Findings by rule", "", "| Rule | Findings | Invoices |", "|---|---:|---:|"]
    lines += [f"| {k} | {v} | {summary['invoices_by_rule'][k]} |" for k, v in summary["findings_by_rule"].items()]
    top = sorted(a_list, key=lambda a: -a.risk.score)[:10]
    lines += ["", "## Highest-risk invoices", "", "| Invoice | Supplier | Score | Decision | Top contributions |",
              "|---|---|---:|---|---|"]
    lines += [f"| {a.invoice_key} | {a.supplier_id or '–'} | {a.risk.score} | {a.decision.decision.value} | "
              + ", ".join(f"{c.rule} +{c.points}" for c in a.risk.contributions[:3]) + " |" for a in top]
    lines += ["", f"E-mail drafts generated (not sent): {summary['email_drafts']}.",
              f"Audit chain: {summary['audit_chain'].get('events', 0)} events, valid = "
              f"{summary['audit_chain'].get('valid', False)}.", ""]
    return "\n".join(lines)
