"""Regenerate the charts and metric tables of docs/BUSINESS_IMPACT_REPORT.md from the real warehouse.

Usage (after `python scripts/run_demo.py`):
    python scripts/generate_business_impact_report.py [--db-path data/transmutiq.duckdb] [--out docs/business_impact]

Runs the Stage 8 simulation in memory with the default (Stage 4-based) configuration. Nothing is saved to the
database. Writes:
  * metrics.json          - every metric with scenario, basis (measured / estimated / derived), unit and formula;
  * components.csv        - manual hours per work component, baseline vs assisted;
  * volume_sensitivity.csv- net annual benefit and first-year ROI at hypothetical volume multipliers;
  * 01_manual_hours_by_component.png, 02_detection_counts.png, 03_annual_financials.png,
    04_volume_sensitivity.png.
Synthetic data (fictional NordWerk GmbH); financial values are estimates under documented assumptions.
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from transmutiq.config.settings import get_settings  # noqa: E402
from transmutiq.simulation.config import SimulationConfig  # noqa: E402
from transmutiq.simulation.engine import run_simulation  # noqa: E402
from transmutiq.simulation.inputs import load_inputs  # noqa: E402

GREY, BLUE, GREEN, RED, AMBER = "#6B7280", "#2563EB", "#16A34A", "#DC2626", "#D97706"
MULTIPLIERS = (1, 2, 5, 10, 15, 17.7, 20, 25)
FOOTER = "Fictional NordWerk GmbH · synthetic data · estimates under documented assumptions"


def _style(ax: plt.Axes, title: str, ylabel: str) -> None:
    ax.set_title(title, loc="left", fontsize=12, fontweight="bold")
    ax.set_ylabel(ylabel)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.25)


def _save(fig: plt.Figure, path: Path) -> None:
    fig.text(0.01, 0.01, FOOTER, fontsize=7.5, color=GREY)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "business_impact")
    args = parser.parse_args(argv)
    settings = get_settings()
    db = args.db_path or settings.database_path
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    inputs = load_inputs(db, settings.protected_dirs)
    cfg = SimulationConfig.load(None)
    result = run_simulation(inputs, cfg)
    v = result.value

    metrics = [m.as_dict() for m in result.metrics]
    (out / "metrics.json").write_text(json.dumps({
        "notice": FOOTER, "config_hash": cfg.config_hash(), "dataset_fingerprint": result.dataset_fingerprint,
        "metrics_signature": result.metrics_signature(), "invoice_population": result.invoice_population,
        "months_observed": result.months_observed, "metrics": metrics}, indent=2, default=str) + "\n",
        encoding="utf-8")

    comp = pd.DataFrame(result.components)
    comp.to_csv(out / "components.csv", index=False, lineterminator="\n")
    base_col = next(c for c in comp.columns if "baseline" in c and "hour" in c)
    asst_col = next(c for c in comp.columns if "assisted" in c and "hour" in c)
    label_col = "label" if "label" in comp.columns else comp.columns[0]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    x = range(len(comp))
    ax.bar([i - 0.2 for i in x], comp[base_col], width=0.4, color=GREY, label="Baseline (manual)")
    ax.bar([i + 0.2 for i in x], comp[asst_col], width=0.4, color=BLUE, label="TransmutIQ-assisted")
    ax.set_xticks(list(x), [textwrap.fill(str(s), 20) for s in comp[label_col]], fontsize=8)
    ax.legend(frameon=False)
    _style(ax, "Manual hours by work component, 18-month observed period (estimate)", "hours")
    _save(fig, out / "01_manual_hours_by_component.png")

    det = [("Duplicates", v("duplicates_detected")), ("VAT errors", v("vat_errors_detected")),
           ("Matching discrepancies", v("matching_discrepancies_detected")), ("IBAN anomalies", v("iban_anomalies_detected")),
           ("Escalated", v("exceptions_escalated")), ("Routed to review", v("invoices_reviewed_assisted"))]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    bars = ax.bar([d[0] for d in det], [d[1] for d in det], color=[RED, AMBER, AMBER, RED, RED, BLUE])
    ax.bar_label(bars, fmt="%.0f")
    _style(ax, "Invoices flagged by the exception agent (measured, simulated decisions)", "invoices")
    _save(fig, out / "02_detection_counts.png")

    fin = [("Capacity value", v("capacity_value_annual"), GREY), ("Realizable savings", v("realizable_savings_annual"), GREEN),
           ("Recurring cost", -v("annual_recurring_cost"), RED), ("Net annual benefit", v("net_annual_benefit"), AMBER)]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    bars = ax.bar([f[0] for f in fin], [f[1] for f in fin], color=[f[2] for f in fin])
    ax.bar_label(bars, labels=[f"EUR {f[1]:,.0f}" for f in fin])
    ax.axhline(0, color="#111827", linewidth=0.8)
    _style(ax, f"Annual financials (estimate); implementation cost EUR {v('implementation_cost'):,.0f} not shown",
           "EUR per year")
    _save(fig, out / "03_annual_financials.png")

    rows = []
    for mult in MULTIPLIERS:
        cfg_m = SimulationConfig.model_validate({**cfg.model_dump(), "volume_multiplier": mult})
        r = run_simulation(inputs, cfg_m)
        rows.append({"volume_multiplier": mult, "invoices_per_month": round(40 * mult, 1),
                     "realizable_savings_annual": r.value("realizable_savings_annual"),
                     "net_annual_benefit": r.value("net_annual_benefit"), "roi_year1_pct": r.value("roi_year1"),
                     "payback_months": r.value("payback_months")})
    sens = pd.DataFrame(rows)
    sens.to_csv(out / "volume_sensitivity.csv", index=False, lineterminator="\n")
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.plot(sens.invoices_per_month, sens.net_annual_benefit, marker="o", color=BLUE)
    ax.axhline(0, color="#111827", linewidth=0.8)
    ax.axvline(v("break_even_invoices_per_month"), color=AMBER, linestyle="--",
               label=f"payback-within-horizon volume ≈ {v('break_even_invoices_per_month'):,.0f}/month")
    ax.axvline(40, color=GREY, linestyle=":", label="measured volume 40/month")
    ax.set_xlabel("invoices per month (hypothetical scaling of the measured workload)")
    ax.legend(frameon=False)
    _style(ax, "Net annual benefit vs invoice volume (estimate)", "EUR per year")
    _save(fig, out / "04_volume_sensitivity.png")
    print(f"written to {out} (metrics signature {result.metrics_signature()})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
