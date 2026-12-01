"""Separate evaluation of the Stage 6 agent against the isolated Stage 1 error labels.

This module runs *after* the agent, reads the agent's stored findings from DuckDB (read-only) and only then
loads the labels through :func:`transmutiq.config.data_access.load_evaluation_labels`. The agent package never
imports this module, and nothing computed here is written back to the operational database.

Units
-----
* A label is *detected* when the agent raised a mapped rule on the label's subject (recall, per label).
* An agent finding is counted once per (subject, category); it is a true positive when a label of that category
  exists for the subject, otherwise a false positive (precision).
* Subject: the invoice for invoice-level labels (invoice, invoice line, goods receipt and payment labels resolve
  to their invoice); the supplier for vendor-master labels.
* Categories outside the agent's scope (approval delays, rework loops, overdue payments) are reported, not scored.
* Vendor-master labels of suppliers without any invoice cannot be observed by an invoice agent: reported
  separately and excluded from recall.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import re

import duckdb

from transmutiq.config.data_access import load_evaluation_labels

#: Agent rule -> label category. Evaluation knowledge only (the agent knows rules, not label categories).
RULE_CATEGORY: dict[str, str] = {
    "DUP_EXACT_DUPLICATE": "duplicate_invoice",
    "DUP_POTENTIAL_DUPLICATE": "duplicate_invoice",
    "FIN_VAT_RATE_UNEXPECTED": "incorrect_vat_rate",
    "FIN_VAT_AMOUNT_MISMATCH": "incorrect_vat_amount",
    "PO_REFERENCE_MISSING": "missing_purchase_order",
    "PO_NOT_FOUND": "incorrect_invoice_reference",
    "PO_SUPPLIER_MISMATCH": "incorrect_invoice_reference",
    "GR_QUANTITY_EXCEEDS_ACCEPTED": "goods_receipt_discrepancy",
    "PO_PRICE_VARIANCE": "invoice_po_amount_mismatch",
    "PO_LINE_NOT_ORDERED": "invoice_po_amount_mismatch",
    "INVOICE_IBAN_INVALID": "invalid_iban",
    "SUPPLIER_MASTER_IBAN_INVALID": "invalid_iban",
    "SUPPLIER_MASTER_DATA_INCOMPLETE": "missing_supplier_master_data",
    "SUPPLIER_MASTER_RECORD_MISSING": "missing_supplier_master_data",
    "SUPPLIER_NAME_MISMATCH": "inconsistent_supplier_information",
    "SUPPLIER_VAT_ID_MISMATCH": "inconsistent_supplier_information",
    "INVOICE_IBAN_MISMATCH": "inconsistent_supplier_information",
    "SUPPLIER_BANK_DETAILS_CHANGED": "inconsistent_supplier_information",
    "GR_MISSING": "missing_goods_receipt",
    "FIN_LINE_ARITHMETIC_ERROR": "incorrect_line_item_totals",
    "FIN_LINE_TOTAL_MISMATCH": "incorrect_line_item_totals",
    "PAY_REFERENCE_REUSED": "duplicate_payment_reference",
}
INVOICE_ID = re.compile(r"^INV-\d{6}")
#: Rules that describe the supplier (vendor master), not the individual invoice.
SUPPLIER_LEVEL_RULES = {"SUPPLIER_MASTER_IBAN_INVALID", "SUPPLIER_BANK_DETAILS_CHANGED",
                        "SUPPLIER_MASTER_DATA_INCOMPLETE", "SUPPLIER_MASTER_RECORD_MISSING"}
OUT_OF_SCOPE = {"delayed_approval": "approval delays are process-mining findings (Stage 3)",
                "rework_loop": "rework loops are process-mining findings (Stage 3)",
                "overdue_invoice": "payment timeliness is a status question (Stage 7 chatbot / KPIs)"}


@dataclass
class CategoryMetrics:
    category: str
    labels: int = 0
    observable: int = 0
    detected: int = 0
    finding_tp: int = 0
    finding_fp: int = 0

    @property
    def fn(self) -> int:
        return self.observable - self.detected

    @property
    def precision(self) -> float | None:
        n = self.finding_tp + self.finding_fp
        return None if n == 0 else self.finding_tp / n

    @property
    def recall(self) -> float | None:
        return None if self.observable == 0 else self.detected / self.observable

    @property
    def f1(self) -> float | None:
        return f1(self.precision, self.recall)

    def as_dict(self) -> dict[str, Any]:
        return {"category": self.category, "labels": self.labels, "observable_labels": self.observable,
                "detected_labels (TP)": self.detected, "missed_labels (FN)": self.fn,
                "finding_true_positives": self.finding_tp, "finding_false_positives (FP)": self.finding_fp,
                "precision": _r(self.precision), "recall": _r(self.recall), "f1": _r(self.f1)}


def f1(p: float | None, r: float | None) -> float | None:
    if p is None or r is None or p + r == 0:
        return None if p is None or r is None else 0.0
    return 2 * p * r / (p + r)


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


@dataclass
class EvaluationResult:
    run_ids: list[str]
    assessed_invoices: int
    overall: dict[str, Any]
    by_category: list[dict[str, Any]]
    by_origin: dict[str, dict[str, Any]]
    by_detectability: dict[str, dict[str, Any]]
    out_of_scope: dict[str, Any]
    unobservable: dict[str, int]
    unmapped_findings: dict[str, int]
    invoice_level: dict[str, Any]
    missed: list[dict[str, Any]] = field(default_factory=list)
    false_positives: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def load_agent_results(db_path: Path) -> tuple[list[str], dict[str, dict[str, Any]], list[tuple[str, str]]]:
    """Latest operational assessment per invoice and its findings (read-only)."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        rows = con.execute(
            "SELECT audit_id, run_id, invoice_key, supplier_id, decision FROM exception_agent.agent_assessments "
            "WHERE source = 'operational_record' QUALIFY row_number() OVER (PARTITION BY invoice_key "
            "ORDER BY processed_at DESC, audit_id DESC) = 1").fetchall()
        assessments = {r[2]: {"audit_id": r[0], "run_id": r[1], "supplier_id": r[3], "decision": r[4]} for r in rows}
        audit_ids = [a["audit_id"] for a in assessments.values()]
        findings = con.execute("SELECT invoice_key, rule FROM exception_agent.agent_findings "
                               "WHERE list_contains(?, audit_id)", [audit_ids]).fetchall() if audit_ids else []
        invoices = con.execute("SELECT invoice_id, supplier_id FROM silver.invoices").fetchall()
    finally:
        con.close()
    run_ids = sorted({a["run_id"] for a in assessments.values()})
    return run_ids, assessments, [(k, r) for k, r in findings] + [("__invoice__" + i, s) for i, s in invoices]


def evaluate(db_path: Path, data_dir: Path) -> EvaluationResult:
    run_ids, assessments, raw = load_agent_results(db_path)
    if not assessments:
        raise ValueError("no operational agent assessments found: run the agent (--mode operational) first")
    invoice_supplier = {k[len("__invoice__"):]: v for k, v in raw if k.startswith("__invoice__")}
    findings = [(k, r) for k, r in raw if not k.startswith("__invoice__")]
    invoices_of: dict[str, set[str]] = defaultdict(set)
    for inv, sup in invoice_supplier.items():
        if inv in assessments:
            invoices_of[sup].add(inv)
    # agent (subject, category) pairs
    agent_pairs: dict[tuple[str, str], set[str]] = defaultdict(set)
    unmapped: dict[str, int] = defaultdict(int)
    for inv, rule in findings:
        cat = RULE_CATEGORY.get(rule)
        if cat is None:
            unmapped[rule] += 1
            continue
        subject = f"supplier:{assessments[inv]['supplier_id']}" if rule in SUPPLIER_LEVEL_RULES else f"invoice:{inv}"
        agent_pairs[(subject, cat)].add(rule)
    labels = load_evaluation_labels(data_dir)
    metrics = {c: CategoryMetrics(c) for c in sorted(set(RULE_CATEGORY.values()))}
    origin = {"planted": CategoryMetrics("planted"), "emergent": CategoryMetrics("emergent")}
    detect = {"independently_detectable": CategoryMetrics("independently_detectable"),
              "interacting_consequence": CategoryMetrics("interacting_consequence")}
    out_scope: dict[str, int] = defaultdict(int)
    unobservable: dict[str, int] = defaultdict(int)
    label_pairs: set[tuple[str, str]] = set()
    missed, positive_invoices = [], set()
    for lab in labels:
        cat = lab.error_category.value
        if cat in OUT_OF_SCOPE:
            out_scope[cat] += 1
            continue
        ids = [lab.entity_id, *lab.related_entity_ids]
        if lab.entity_type.value == "supplier_master_record":
            supplier = next((i for i in ids if i.startswith("SUP-")), None)
            subjects = [f"supplier:{supplier}"] if supplier and invoices_of.get(supplier) else []
            positive_invoices |= invoices_of.get(supplier or "", set())
        else:
            # the labelled invoice itself; other entity types (line, goods receipt, payment) resolve to their invoice
            if lab.entity_type.value == "invoice":
                targets = [lab.entity_id]
            else:
                targets = [m.group(0) for i in ids if (m := INVOICE_ID.match(i))]
            subjects = [f"invoice:{i}" for i in targets if i in assessments]
            positive_invoices |= {s.split(":", 1)[1] for s in subjects}
        m = metrics[cat]
        m.labels += 1
        buckets = [origin["planted" if lab.planted else "emergent"],
                   detect["independently_detectable" if lab.independently_detectable else "interacting_consequence"]]
        if not subjects:
            unobservable[cat] += 1
            continue
        label_pairs |= {(s, cat) for s in subjects}
        hit = any((s, cat) in agent_pairs for s in subjects)
        for bucket in (m, *buckets):
            bucket.observable += 1
            bucket.detected += int(hit)
        if not hit:
            missed.append({"category": cat, "entity_type": lab.entity_type.value, "entity_id": lab.entity_id,
                           "subjects": subjects, "planted": lab.planted,
                           "independently_detectable": lab.independently_detectable,
                           "description": lab.description})
    fps = []
    for (subject, cat), rules in sorted(agent_pairs.items()):
        tp = (subject, cat) in label_pairs
        metrics[cat].finding_tp += int(tp)
        metrics[cat].finding_fp += int(not tp)
        if not tp:
            fps.append({"subject": subject, "category": cat, "rules": sorted(rules)})
    total = CategoryMetrics("overall")
    for m in metrics.values():
        total.labels += m.labels
        total.observable += m.observable
        total.detected += m.detected
        total.finding_tp += m.finding_tp
        total.finding_fp += m.finding_fp
    # invoice level: does the simulated decision stop invoices that carry an in-scope label?
    tp = sum(1 for k, a in assessments.items() if k in positive_invoices and a["decision"] != "APPROVE_SIMULATED")
    fn = sum(1 for k, a in assessments.items() if k in positive_invoices and a["decision"] == "APPROVE_SIMULATED")
    fp = sum(1 for k, a in assessments.items() if k not in positive_invoices and a["decision"] != "APPROVE_SIMULATED")
    tn = len(assessments) - tp - fn - fp
    p_inv = None if tp + fp == 0 else tp / (tp + fp)
    r_inv = None if tp + fn == 0 else tp / (tp + fn)
    invoice_level = {"definition": "positive = invoice with at least one observable in-scope label (vendor-master "
                                   "labels apply to all of the supplier's invoices); predicted positive = decision "
                                   "other than APPROVE_SIMULATED",
                     "true_positives": tp, "false_positives": fp, "false_negatives": fn, "true_negatives": tn,
                     "precision": _r(p_inv), "recall": _r(r_inv), "f1": _r(f1(p_inv, r_inv))}
    return EvaluationResult(
        run_ids=run_ids, assessed_invoices=len(assessments), overall=total.as_dict(),
        by_category=[m.as_dict() for m in metrics.values()],
        by_origin={k: {"observable_labels": v.observable, "detected": v.detected, "recall": _r(v.recall)}
                   for k, v in origin.items()},
        by_detectability={k: {"observable_labels": v.observable, "detected": v.detected, "recall": _r(v.recall)}
                          for k, v in detect.items()},
        out_of_scope={k: {"labels": v, "reason": OUT_OF_SCOPE[k]} for k, v in sorted(out_scope.items())},
        unobservable=dict(sorted(unobservable.items())), unmapped_findings=dict(sorted(unmapped.items())),
        invoice_level=invoice_level, missed=missed, false_positives=fps)


def write_report(result: EvaluationResult, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = result.as_dict()
    data["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    data["notice"] = ("Synthetic data. Metrics compare the agent's stored findings with the separate Stage 1 labels "
                      "after the run; the labels were never available to the agent.")
    paths = {"json": out_dir / "evaluation_results.json", "md": out_dir / "evaluation_report.md"}
    paths["json"].write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    o = result.overall
    lines = ["# Stage 6 exception agent – evaluation against the Stage 1 labels", "", f"> {data['notice']}", "",
             f"Agent run(s): {', '.join(result.run_ids)} · {result.assessed_invoices} recorded invoices assessed.", "",
             "## Overall (in-scope categories)", "",
             f"- Observable labels: {o['observable_labels']} · detected (TP): {o['detected_labels (TP)']} · missed "
             f"(FN): {o['missed_labels (FN)']}",
             f"- Finding pairs: TP {o['finding_true_positives']} · FP {o['finding_false_positives (FP)']}",
             f"- **Precision {o['precision']} · Recall {o['recall']} · F1 {o['f1']}**", "",
             "## By category", "", "| Category | Labels | Observable | TP | FN | FP | Precision | Recall | F1 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for c in result.by_category:
        lines.append(f"| {c['category']} | {c['labels']} | {c['observable_labels']} | {c['detected_labels (TP)']} | "
                     f"{c['missed_labels (FN)']} | {c['finding_false_positives (FP)']} | {c['precision']} | "
                     f"{c['recall']} | {c['f1']} |")
    lines += ["", "## Planted vs emergent; independent vs interacting", "", "| Group | Observable | Detected | Recall |",
              "|---|---:|---:|---:|"]
    for k, v in {**result.by_origin, **result.by_detectability}.items():
        lines.append(f"| {k} | {v['observable_labels']} | {v['detected']} | {v['recall']} |")
    il = result.invoice_level
    lines += ["", "## Invoice level (simulated decision)", "", il["definition"] + ".", "",
              f"TP {il['true_positives']} · FP {il['false_positives']} · FN {il['false_negatives']} · TN "
              f"{il['true_negatives']} · precision {il['precision']} · recall {il['recall']} · F1 {il['f1']}", "",
              "## Not scored", ""]
    lines += [f"- {k}: {v['labels']} labels ({v['reason']})" for k, v in result.out_of_scope.items()]
    lines += [f"- {k}: {v} label(s) not observable through any assessed invoice (e.g. vendor master of a supplier "
              "without invoices)"
              for k, v in result.unobservable.items()]
    lines += ["", "Findings of rules without a label category (consequences or extra controls, not scored): "
              + (", ".join(f"{k} {v}" for k, v in result.unmapped_findings.items()) or "none"), "",
              f"## Missed labels ({len(result.missed)})", ""]
    lines += [f"- {m['category']} · {m['entity_type']} {m['entity_id']} · {m['description']}" for m in result.missed]
    lines += ["", f"## False-positive finding pairs ({len(result.false_positives)})", ""]
    lines += [f"- {f['category']} · {f['subject']} · {', '.join(f['rules'])}" for f in result.false_positives]
    paths["md"].write_text("\n".join(lines) + "\n", encoding="utf-8")
    return paths
