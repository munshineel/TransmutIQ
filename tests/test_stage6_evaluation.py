"""Stage 6 ground-truth isolation and the separate precision / recall evaluation."""

from __future__ import annotations

import ast
import builtins
import io
import json
import re
from pathlib import Path

import duckdb
import pytest

from tests.stage6_support import ROOT, copy_db, run_operational
from transmutiq.evaluation.exception_agent_evaluation import (
    RULE_CATEGORY,
    CategoryMetrics,
    evaluate,
    f1,
    write_report,
)

AGENTS = ROOT / "src" / "transmutiq" / "agents"
LABEL_TERMS = re.compile(r"ground_truth|planted|load_ground_truth|load_evaluation_labels|error_labels|"
                         r"independently_detectable", re.IGNORECASE)


# --- isolation -------------------------------------------------------------------------------------------------
def test_agent_package_never_names_labels_or_imports_the_evaluation() -> None:
    for path in AGENTS.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not LABEL_TERMS.search(text), path.name
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("transmutiq.evaluation"), path.name
                assert node.module != "transmutiq.config.data_access" or all(
                    a.name == "assert_operational_path" for a in node.names), path.name


def test_agent_schema_has_no_label_columns(agent_run) -> None:  # type: ignore[no-untyped-def]
    with duckdb.connect(str(agent_run.db_path), read_only=True) as con:
        cols = con.execute("SELECT table_name, column_name FROM information_schema.columns "
                           "WHERE table_schema = 'exception_agent'").fetchall()
    assert cols and not [c for c in cols if LABEL_TERMS.search(c[1]) or "label" in c[1].lower()]


def test_agent_run_never_opens_label_files(warehouse, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    opened: list[str] = []
    real_open, real_io_open = builtins.open, io.open
    real_read_text, real_read_bytes = Path.read_text, Path.read_bytes

    def spy(file, *a, **k):  # type: ignore[no-untyped-def]
        opened.append(str(file))
        return real_open(file, *a, **k)

    def spy_text(self, *a, **k):  # type: ignore[no-untyped-def]
        opened.append(str(self))
        return real_read_text(self, *a, **k)

    def spy_bytes(self, *a, **k):  # type: ignore[no-untyped-def]
        opened.append(str(self))
        return real_read_bytes(self, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy)
    monkeypatch.setattr(Path, "read_text", spy_text)
    monkeypatch.setattr(Path, "read_bytes", spy_bytes)
    from transmutiq.config import data_access

    def forbidden(*_a, **_k):  # type: ignore[no-untyped-def]
        raise AssertionError("the agent tried to load evaluation labels")
    monkeypatch.setattr(data_access, "load_evaluation_labels", forbidden)
    db = copy_db(warehouse.db_path, tmp_path)
    r = run_operational(db, tmp_path / "out", invoice_ids=["INV-000001", "INV-000002"])
    assert r.ok, r.error
    assert opened and not [p for p in opened if "ground_truth" in p]


# --- metric arithmetic -----------------------------------------------------------------------------------------
def test_category_metric_formulas() -> None:
    m = CategoryMetrics("x", labels=12, observable=10, detected=8, finding_tp=8, finding_fp=2)
    assert m.fn == 2 and m.precision == 0.8 and m.recall == 0.8 and m.f1 == pytest.approx(0.8)
    empty = CategoryMetrics("y")
    assert empty.precision is None and empty.recall is None and empty.f1 is None
    assert f1(0.0, 0.0) == 0.0 and f1(1.0, 0.5) == pytest.approx(2 / 3)


def test_rule_mapping_uses_existing_rules() -> None:
    from transmutiq.agents.config import AgentConfig
    codes = {r.code for r in AgentConfig().rules}
    assert set(RULE_CATEGORY) <= codes


# --- evaluation on the full run ----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def evaluation(agent_run):  # type: ignore[no-untyped-def]
    return evaluate(agent_run.db_path, ROOT / "data")


def test_evaluation_counts_are_consistent(evaluation, agent_run) -> None:  # type: ignore[no-untyped-def]
    o = evaluation.overall
    assert evaluation.assessed_invoices == len(agent_run.result.assessments)
    assert o["observable_labels"] == sum(c["observable_labels"] for c in evaluation.by_category) > 0
    assert o["detected_labels (TP)"] + o["missed_labels (FN)"] == o["observable_labels"]
    assert len(evaluation.missed) == o["missed_labels (FN)"]
    assert len(evaluation.false_positives) == o["finding_false_positives (FP)"]
    origin = evaluation.by_origin
    assert origin["planted"]["observable_labels"] + origin["emergent"]["observable_labels"] == o["observable_labels"]
    il = evaluation.invoice_level
    assert sum(il[k] for k in ("true_positives", "false_positives", "false_negatives", "true_negatives")) == \
        evaluation.assessed_invoices
    assert set(evaluation.out_of_scope) <= {"delayed_approval", "rework_loop", "overdue_invoice"}


def test_evaluation_quality_floor(evaluation) -> None:  # type: ignore[no-untyped-def]
    # a regression guard, not a claim of real-world performance (see the methodology document)
    o = evaluation.overall
    assert o["recall"] >= 0.95 and o["precision"] >= 0.9


def test_evaluation_report_and_read_only_database(evaluation, agent_run, tmp_path) -> None:  # type: ignore[no-untyped-def]
    with duckdb.connect(str(agent_run.db_path), read_only=True) as con:
        before = con.execute("SELECT count(*) FROM exception_agent.agent_audit_log").fetchone()[0]
    paths = write_report(evaluation, tmp_path / "eval")
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert data["overall"] == evaluation.overall and "Synthetic data" in data["notice"]
    md = paths["md"].read_text(encoding="utf-8")
    assert "Precision" in md and "By category" in md
    with duckdb.connect(str(agent_run.db_path), read_only=True) as con:
        tables = {t for (t,) in con.execute("SELECT table_name FROM information_schema.tables "
                                            "WHERE table_schema = 'exception_agent'").fetchall()}
        after = con.execute("SELECT count(*) FROM exception_agent.agent_audit_log").fetchone()[0]
    assert before == after and not [t for t in tables if "eval" in t]


def test_evaluation_without_agent_results_fails(warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_db(warehouse.db_path, tmp_path)
    with pytest.raises((ValueError, duckdb.Error)):
        evaluate(db, ROOT / "data")


def test_evaluation_cli(agent_run, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import contextlib

    from transmutiq.evaluation.cli import main
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = main(["--db-path", str(agent_run.db_path), "--output-dir", str(tmp_path / "ev")])
    assert code == 0 and "precision" in buf.getvalue()
    assert (tmp_path / "ev" / "evaluation_report.md").exists()
