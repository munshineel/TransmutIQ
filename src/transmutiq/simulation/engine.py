"""Before/after simulation of the same synthetic invoice workload.

Scenario A — **baseline manual processing**: every recorded manual touch of every invoice (Stage 2 process events,
e-mails, tickets) multiplied by the Stage 4 handling minutes; elapsed times as observed.

Scenario B — **TransmutIQ-assisted processing**: the same invoices, but manual work is only what remains given the
actual Stage 5 capture route (by invoice format) and the actual Stage 6 decision per invoice:

* e-invoices (XRechnung, ZUGFeRD) are captured without a human; digital and scanned PDFs get a field check
  (configurable);
* invoices the agent recommends for approval need no manual validation or matching; flagged, escalated and
  rejected invoices get a human review (minutes per decision type);
* recorded exception handling remains, reduced by the documented effect of agent findings;
* supplier e-mails are faster where the agent produced a draft; status inquiries are partly answered by the
  chatbot; approval administration and approvers' decisions are unchanged.

Every metric carries a ``basis``: ``measured`` (counted from records), ``estimated`` (depends on an assumption)
or ``derived`` (arithmetic of the two). Released capacity, realizable savings and potential cost avoidance are
kept separate; duplicate values are never counted as savings. The same inputs and configuration always give the
same metrics.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from transmutiq.simulation.config import SimulationConfig
from transmutiq.simulation.inputs import SimulationInputs

STRUCTURED_FORMATS = frozenset({"xrechnung_xml", "zugferd_pdf"})
APPROVE = "APPROVE_SIMULATED"

#: Manual work components (key, label, baseline basis).
COMPONENTS: list[tuple[str, str]] = [
    ("capture", "Invoice capture & supplier identification"),
    ("validation_matching", "Validation, PO & goods-receipt matching / agent review"),
    ("exceptions", "Exception handling"),
    ("supplier_correspondence", "Supplier correspondence"),
    ("status_inquiries", "Status inquiries"),
    ("approval_admin", "Approval administration (unchanged)"),
]


@dataclass
class Metric:
    key: str
    label: str
    scenario: str  # baseline | assisted | change | result
    value: float | None
    unit: str
    basis: str  # measured | estimated | derived
    formula: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"metric_key": self.key, "label": self.label, "scenario": self.scenario, "value": self.value,
                "unit": self.unit, "basis": self.basis, "formula": self.formula}


@dataclass
class SimulationResult:
    simulation_id: str
    executed_at: datetime
    config: SimulationConfig
    dataset_fingerprint: str
    source: str
    invoice_population: int
    months_observed: int
    agent_run_id: str | None
    metrics: list[Metric]
    components: list[dict[str, Any]]
    invoice_results: list[dict[str, Any]]
    monthly: list[dict[str, Any]]
    notes: list[str] = field(default_factory=list)

    def metric(self, key: str) -> Metric:
        for m in self.metrics:
            if m.key == key:
                return m
        raise KeyError(key)

    def value(self, key: str) -> float | None:
        return self.metric(key).value

    def metrics_signature(self) -> str:
        """Hash of all metric values (identical for identical inputs and configuration)."""
        payload = repr([(m.key, m.scenario, m.value) for m in self.metrics])
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(float(x), n)


def _pct(num: float, den: float) -> float | None:
    return None if den == 0 else num / den * 100.0


def _sum_hours(*parts: float | None) -> float | None:
    if any(p is None for p in parts):
        return None
    return float(sum(parts))  # type: ignore[arg-type]


def simulate_invoice(inv: dict[str, Any], cfg: SimulationConfig) -> dict[str, Any]:
    """Baseline and assisted manual minutes, touchless flags and elapsed hours for one invoice."""
    m, a = cfg.minutes, cfg.assisted
    fmt = inv.get("invoice_format") or "unknown"
    decision = inv.get("decision")
    base = {
        "capture": inv["registrations"] * m.registration + inv["supplier_lookups"] * m.supplier_identification,
        "validation_matching": inv["validations"] * m.validation + inv["po_matches"] * m.po_matching
        + inv["gr_matches"] * m.gr_matching,
        "exceptions": inv["exception_events"] * m.exception_handling,
        "supplier_correspondence": inv["correspondence_emails"] * m.supplier_correspondence,
        "status_inquiries": inv["status_inquiries"] * m.status_inquiry,
    }
    if fmt in STRUCTURED_FORMATS or not a.pdf_capture_requires_verification:
        capture = 0.0
    elif fmt == "scanned_pdf":
        capture = a.scan_verification_minutes
    else:
        capture = a.pdf_verification_minutes
    review = {APPROVE: 0.0, "FLAG_FOR_REVIEW": a.review_minutes_flag, "ESCALATE_TO_HUMAN": a.review_minutes_escalate,
              "REJECT_SIMULATED": a.review_minutes_reject}.get(decision or "", a.review_minutes_flag)
    assisted = {
        "capture": capture,
        "validation_matching": review,
        "exceptions": base["exceptions"] * (1 - a.exception_effort_reduction),
        "supplier_correspondence": base["supplier_correspondence"] * (
            1 - a.draft_time_reduction if inv["drafts"] > 0 else 1.0),
        "status_inquiries": base["status_inquiries"] * (1 - a.chatbot_deflection_share),
    }
    processing = ("capture", "validation_matching", "exceptions", "supplier_correspondence")
    touchless_base = all(base[k] == 0 for k in processing)
    touchless_assisted = all(assisted[k] == 0 for k in processing)
    # elapsed receipt -> posting: capture/validation waiting is replaced, approvals and posting stay as observed
    b_cycle = _sum_hours(inv.get("receipt_to_registration_hours"), inv.get("registration_to_validation_hours"),
                         inv.get("validation_to_posting_hours"))
    a_cycle = None
    if b_cycle is not None:
        queue = 0.0 if decision == APPROVE else a.review_queue_hours
        a_cycle = a.automated_processing_hours + queue + float(inv["validation_to_posting_hours"])
        a_cycle = min(a_cycle, b_cycle) if decision == APPROVE else a_cycle
    problem = bool(inv["payment_returned"] or inv["payment_amount_differs"] or inv["payment_reference_reused"]
                   or (inv["duplicate_of_invoice_id"] and inv["is_paid"]))
    stopped = decision is not None and decision != APPROVE and bool(inv["prepayment_block"])
    month = inv["invoice_date"].strftime("%Y-%m") if inv.get("invoice_date") else None
    return {
        "invoice_id": inv["invoice_id"], "month": month, "invoice_format": fmt, "decision": decision or "NOT_ASSESSED",
        **{f"baseline_{k}_minutes": round(v, 4) for k, v in base.items()},
        **{f"assisted_{k}_minutes": round(v, 4) for k, v in assisted.items()},
        "baseline_minutes": round(sum(base.values()), 4), "assisted_minutes": round(sum(assisted.values()), 4),
        "touchless_baseline": touchless_base, "touchless_assisted": touchless_assisted,
        "baseline_cycle_hours": _r(b_cycle, 4), "assisted_cycle_hours": _r(a_cycle, 4),
        "downstream_problem": problem, "problem_stopped_before_payment": problem and stopped,
    }


def run_simulation(inputs: SimulationInputs, cfg: SimulationConfig, *, executed_at: datetime | None = None,
                   ) -> SimulationResult:
    executed_at = executed_at or datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    fp = inputs.fingerprint
    sim_id = "SIM-" + executed_at.strftime("%Y%m%dT%H%M%S") + "-" + hashlib.sha256(
        f"{cfg.config_hash()}|{fp}".encode()).hexdigest()[:6].upper()
    rows = [simulate_invoice(inv, cfg) for inv in inputs.invoices]
    n = len(rows)
    m, a, fin = cfg.minutes, cfg.assisted, cfg.financial
    months = inputs.months_observed

    # global (not invoice-linked) work
    g_base = {"status_inquiries": inputs.unlinked_inquiries * m.status_inquiry,
              "supplier_correspondence": inputs.unlinked_correspondence * m.supplier_correspondence,
              "approval_admin": inputs.approval_admin_items * m.approval_admin}
    g_ass = {"status_inquiries": g_base["status_inquiries"] * (1 - a.chatbot_deflection_share),
             "supplier_correspondence": g_base["supplier_correspondence"],
             "approval_admin": g_base["approval_admin"]}
    components = []
    for key, label in COMPONENTS:
        b = sum(r.get(f"baseline_{key}_minutes", 0.0) for r in rows) + g_base.get(key, 0.0)
        s = sum(r.get(f"assisted_{key}_minutes", 0.0) for r in rows) + g_ass.get(key, 0.0)
        components.append({"component": key, "label": label, "baseline_hours": round(b / 60, 2),
                           "assisted_hours": round(s / 60, 2), "hours_saved": round((b - s) / 60, 2)})
    base_h = sum(c["baseline_hours"] for c in components)
    ass_h = sum(c["assisted_hours"] for c in components)

    annual = (12.0 / months) * cfg.volume_multiplier if months else 0.0
    base_annual, ass_annual = base_h * annual, ass_h * annual
    saved_annual = base_annual - ass_annual
    capacity_value = saved_annual * fin.hourly_labour_cost
    realizable = capacity_value * fin.realizable_savings_factor
    net = realizable - fin.annual_recurring_cost
    impl = fin.implementation_cost
    roi1 = None if impl == 0 else (realizable - fin.annual_recurring_cost - impl) / impl * 100
    roi3 = None if impl == 0 else (3 * net - impl) / impl * 100
    payback = (0.0 if impl == 0 else impl / (net / 12)) if net > 0 else None
    invoices_per_month = (n / months * cfg.volume_multiplier) if months else 0.0
    required_net = impl * 12 / fin.payback_horizon_months
    break_even = None
    if realizable > 0:
        break_even = invoices_per_month * (fin.annual_recurring_cost + required_net) / realizable

    touch_b = sum(r["touchless_baseline"] for r in rows)
    touch_a = sum(r["touchless_assisted"] for r in rows)
    reviewed = sum(1 for r in rows if r["decision"] != APPROVE)
    agent_approved = n - reviewed
    escalated = sum(1 for r in rows if r["decision"] == "ESCALATE_TO_HUMAN")
    problems = sum(r["downstream_problem"] for r in rows)
    stopped = sum(r["problem_stopped_before_payment"] for r in rows)
    cyc_b = [r["baseline_cycle_hours"] for r in rows if r["baseline_cycle_hours"] is not None]
    cyc_a = [r["assisted_cycle_hours"] for r in rows if r["assisted_cycle_hours"] is not None]
    avg_cb = sum(cyc_b) / len(cyc_b) if cyc_b else None
    avg_ca = sum(cyc_a) / len(cyc_a) if cyc_a else None
    avg_mb = (sum(r["baseline_minutes"] for r in rows) / n) if n else None
    avg_ma = (sum(r["assisted_minutes"] for r in rows) / n) if n else None
    dup_paid = [inv for inv in inputs.invoices if inv["duplicate_of_invoice_id"] and inv["is_paid"]]
    dup_flagged = [inv for inv in dup_paid if inv["dup_finding"]]
    avoid_by_cur: dict[str, float] = defaultdict(float)
    for inv in dup_flagged:
        avoid_by_cur[inv["currency"]] += float(inv["gross_amount"] or 0)
    dup_value_eur = avoid_by_cur.get(fin.currency, 0.0)
    count = lambda key: sum(1 for inv in inputs.invoices if inv[key])  # noqa: E731

    M = Metric
    metrics = [
        M("total_invoices", "Total invoices processed", "result", n, "invoices", "measured",
          "count of gold.fact_invoice"),
        M("months_observed", "Months observed", "result", months, "months", "measured",
          "distinct months with process events"),
        M("invoices_per_month", "Invoices per month", "result", _r(invoices_per_month), "invoices/month",
          "measured" if cfg.volume_multiplier == 1 else "estimated", "total invoices / months × volume multiplier"),
        M("automation_rate_baseline", "Automation rate", "baseline", _r(_pct(touch_b, n)), "%", "measured",
          "invoices without any recorded manual processing touch / total × 100"),
        M("automation_rate_assisted", "Automation rate", "assisted", _r(_pct(touch_a, n)), "%", "derived",
          "invoices completed without manual intervention (agent approval and no capture check, exception or "
          "correspondence minutes) / total × 100"),
        M("agent_straight_through_rate", "Agent straight-through rate", "assisted", _r(_pct(agent_approved, n)), "%",
          "measured", "APPROVE_SIMULATED decisions (Stage 6) / total × 100"),
        M("human_intervention_rate_baseline", "Human intervention rate", "baseline", _r(_pct(n - touch_b, n)), "%",
          "measured", "invoices with a manual processing touch / total × 100"),
        M("human_intervention_rate_assisted", "Human intervention rate", "assisted", _r(_pct(n - touch_a, n)), "%",
          "derived", "invoices requiring human intervention / total × 100"),
        M("manual_hours_baseline", "Manual hours (observed period)", "baseline", _r(base_h), "hours", "estimated",
          "Σ recorded manual units × Stage 4 minutes / 60"),
        M("manual_hours_assisted", "Manual hours (observed period)", "assisted", _r(ass_h), "hours", "estimated",
          "Σ remaining manual minutes / 60"),
        M("hours_saved", "Hours saved (observed period)", "change", _r(base_h - ass_h), "hours", "estimated",
          "baseline manual hours − assisted manual hours"),
        M("hours_saved_annual", "Hours saved per year", "change", _r(saved_annual), "hours/year", "estimated",
          "hours saved × 12 / months observed × volume multiplier"),
        M("capacity_released_fte", "Capacity released", "change", _r(saved_annual / fin.productive_hours_per_fte, 3),
          "FTE", "estimated", "hours saved per year / productive hours per FTE"),
        M("avg_handling_minutes_baseline", "Average manual handling time per invoice", "baseline", _r(avg_mb),
          "minutes", "estimated", "baseline manual minutes / invoices (invoice-linked work)"),
        M("avg_handling_minutes_assisted", "Average manual handling time per invoice", "assisted", _r(avg_ma),
          "minutes", "estimated", "assisted manual minutes / invoices (invoice-linked work)"),
        M("handling_time_reduction", "Handling time reduction", "change",
          _r(_pct((avg_mb or 0) - (avg_ma or 0), avg_mb or 0)), "%", "estimated",
          "(baseline − assisted average handling minutes) / baseline × 100"),
        M("avg_cycle_hours_baseline", "Average cycle time receipt → posting", "baseline", _r(avg_cb), "hours",
          "measured", f"mean observed hours over {len(cyc_b)} invoices with all timestamps"),
        M("avg_cycle_hours_assisted", "Average cycle time receipt → posting", "assisted", _r(avg_ca), "hours",
          "estimated", "automated processing hours (+ review queue hours if reviewed) + observed validation→posting"),
        M("processing_time_reduction", "Processing time reduction", "change",
          _r(_pct((avg_cb or 0) - (avg_ca or 0), avg_cb or 0)), "%", "estimated",
          "(baseline − assisted average cycle time) / baseline × 100"),
        M("exceptions_recorded_baseline", "Invoices with exceptions recorded by AP", "baseline",
          count("exceptions_recorded"), "invoices", "measured", "invoices with an 'Exception detected' event"),
        M("invoices_reviewed_assisted", "Invoices routed to human review", "assisted", reviewed, "invoices",
          "measured", "Stage 6 decisions other than APPROVE_SIMULATED"),
        M("exceptions_escalated", "Exceptions escalated", "assisted", escalated, "invoices", "measured",
          "ESCALATE_TO_HUMAN decisions"),
        M("duplicates_detected", "Duplicate invoices detected", "assisted", count("dup_finding"), "invoices",
          "measured", "invoices with a Stage 6 duplicate finding"),
        M("vat_errors_detected", "VAT errors detected", "assisted", count("vat_finding"), "invoices", "measured",
          "invoices with a VAT amount/rate or VAT-ID finding"),
        M("matching_discrepancies_detected", "Matching discrepancies detected", "assisted",
          count("matching_finding"), "invoices", "measured", "invoices with a PO or goods-receipt finding"),
        M("iban_anomalies_detected", "IBAN anomalies detected", "assisted", count("iban_finding"), "invoices",
          "measured", "invoices with an IBAN or bank-details finding"),
        M("duplicates_paid_baseline", "Duplicate invoices paid", "baseline", len(dup_paid), "invoices", "measured",
          "invoices linked to an earlier invoice that were paid"),
        M("processing_accuracy_baseline", "Processing accuracy", "baseline", _r(_pct(n - problems, n)), "%",
          "measured", "invoices without a downstream payment problem (returned, amount differs, reused reference, "
          "duplicate paid) / total × 100"),
        M("processing_accuracy_assisted", "Processing accuracy", "assisted", _r(_pct(n - problems + stopped, n)), "%",
          "derived", "as baseline, counting problems the agent stopped before payment with a pre-payment blocking "
          "finding as prevented"),
        M("hourly_labour_cost", "Hourly labour cost", "result", fin.hourly_labour_cost, f"{fin.currency}/hour",
          "estimated", "Stage 4 assumption"),
        M("capacity_value_annual", "Value of released capacity per year", "result", _r(capacity_value),
          fin.currency, "estimated", "hours saved per year × hourly labour cost (capacity, not cash)"),
        M("realizable_savings_annual", "Estimated realizable savings per year", "result", _r(realizable),
          fin.currency, "estimated", "capacity value × realizable savings factor"),
        M("potential_cost_avoidance", "Potential cost avoidance (duplicates flagged before payment)", "result",
          _r(dup_value_eur * annual), fin.currency, "estimated",
          "annualised gross value of baseline-paid duplicates the agent flags; potential only, not in ROI"),
        M("annual_recurring_cost", "Recurring cost per year", "result", fin.annual_recurring_cost, fin.currency,
          "estimated", "Σ in-scope Stage 4 recurring costs"),
        M("implementation_cost", "Implementation cost", "result", impl, fin.currency, "estimated",
          "Σ in-scope Stage 4 implementation costs"),
        M("net_annual_benefit", "Net annual benefit", "result", _r(net), fin.currency, "estimated",
          "realizable savings − recurring cost"),
        M("roi_year1", "Estimated ROI (first year)", "result", _r(roi1), "%", "estimated",
          "(realizable − recurring − implementation) / implementation × 100 (Stage 4 formula)"),
        M("roi_3_years", "Estimated ROI (3 years)", "result", _r(roi3), "%", "estimated",
          "(3 × net annual benefit − implementation) / implementation × 100"),
        M("payback_months", "Estimated payback period", "result", _r(payback, 1), "months", "estimated",
          "implementation / (net annual benefit / 12); none if net benefit ≤ 0"),
        M("break_even_invoices_per_month", "Volume needed for payback within horizon", "result",
          _r(break_even, 0), "invoices/month", "estimated",
          f"invoices/month at which net benefit repays implementation within {fin.payback_horizon_months:g} months"),
    ]

    monthly_acc: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])
    for r in rows:
        if r["month"]:
            acc = monthly_acc[r["month"]]
            acc[0] += 1
            acc[1] += r["baseline_minutes"] / 60
            acc[2] += r["assisted_minutes"] / 60
    monthly = [{"month": k, "invoices": int(v[0]), "baseline_hours": round(v[1], 2), "assisted_hours": round(v[2], 2)}
               for k, v in sorted(monthly_acc.items())]
    notes = list(inputs.notes)
    if roi1 is not None and roi1 < 0:
        notes.append("At the measured volume the estimated savings do not repay the implementation cost; see the "
                     "break-even volume.")
    return SimulationResult(
        simulation_id=sim_id, executed_at=executed_at, config=cfg, dataset_fingerprint=fp, source=inputs.source,
        invoice_population=n, months_observed=months, agent_run_id=inputs.agent_run_id, metrics=metrics,
        components=components, invoice_results=rows, monthly=monthly, notes=notes)
