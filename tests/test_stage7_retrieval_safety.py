"""Stage 7: whitelisted read-only retrieval, SQL-injection resistance and ground-truth isolation."""

from __future__ import annotations

import ast
import builtins
import io
import re
import shutil
from datetime import date
from pathlib import Path

import duckdb
import pytest

from tests.stage7_support import ROOT, SNAPSHOT, make_bot, query, scalar
from transmutiq.chatbot.database_retriever import DatabaseRetriever, RetrievalError
from transmutiq.chatbot.query_templates import (
    ALLOWED_TABLES,
    TEMPLATES,
    ParamSpec,
    QueryTemplate,
    validate_templates,
)
from transmutiq.chatbot.schemas import Intent, ResponseKind
from transmutiq.data_generation.stage1.models import GROUND_TRUTH_ENTITIES

CHATBOT = ROOT / "src" / "transmutiq" / "chatbot"
SQL_SHAPE = re.compile(r"\bselect\b.*\bfrom\b|\binsert\s+into\b|\bupdate\s+\w+(\.\w+)?\s+set\b|\bdelete\s+from\b|"
                       r"\bwhere\s+\w+\s*=", re.IGNORECASE)


# --- template whitelist -------------------------------------------------------------------------------------
def test_all_templates_pass_the_whitelist_rules() -> None:
    validate_templates()
    for t in TEMPLATES.values():
        assert t.tables() <= ALLOWED_TABLES, t.name
        assert t.sql.lstrip().upper().startswith(("SELECT", "WITH")), t.name


def test_whitelist_contains_no_ground_truth_or_raw_tables() -> None:
    names = {t.split(".")[1] for t in ALLOWED_TABLES}
    assert not names & set(GROUND_TRUTH_ENTITIES)
    assert all(t.split(".")[0] in {"silver", "gold", "exception_agent"} for t in ALLOWED_TABLES)


@pytest.mark.parametrize("sql,problem", [
    ("DELETE FROM gold.fact_invoice", "SELECT"),
    ("SELECT * FROM gold.fact_invoice; DROP TABLE gold.fact_invoice", "separator"),
    ("SELECT * FROM bronze.invoices", "non-whitelisted"),
    ("SELECT * FROM read_csv('data/ground_truth/x.csv')", "forbidden"),
    ("SELECT invoice_id FROM gold.fact_invoice WHERE invoice_id = $x", "placeholders"),
])
def test_broken_templates_are_rejected(sql: str, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        validate_templates({"bad": QueryTemplate("bad", sql)})


def test_template_sql_is_constant_in_the_source() -> None:
    """No f-strings or .format() calls build SQL in the chatbot package."""
    for path in CHATBOT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                text = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
                assert not SQL_SHAPE.search(text), (path.name, text[:80])
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute":
                assert path.name == "database_retriever.py", path.name  # only the retriever executes SQL


# --- parameter validation -----------------------------------------------------------------------------------
@pytest.mark.parametrize("kind,value", [
    ("invoice_id", "INV-000001' OR '1'='1"), ("invoice_id", "INV-1"), ("supplier_id", "SUP-0001; DROP"),
    ("invoice_number", "x' OR 1=1 --"), ("text_key", "abc DEF"), ("limit", 0), ("limit", 10_000), ("limit", True),
    ("date", "2026-06-30"), ("audit_id", "AUD-1'; DELETE"),
])
def test_invalid_parameters_are_rejected(kind: str, value: object) -> None:
    with pytest.raises(ValueError):
        ParamSpec(kind).validate("p", value)


def test_retriever_rejects_unknown_templates_and_extra_params(agent_run) -> None:  # type: ignore[no-untyped-def]
    r = DatabaseRetriever(agent_run.db_path)
    with pytest.raises(RetrievalError) as e1:
        r.run("drop_everything")
    assert e1.value.kind == "unknown_template"
    with pytest.raises(RetrievalError) as e2:
        r.run("invoice_by_id", invoice_id="INV-000001", extra="x")
    assert e2.value.kind == "invalid_parameter"
    with pytest.raises(RetrievalError) as e3:
        r.run("invoice_by_id", invoice_id="INV-000001' OR '1'='1")
    assert e3.value.kind == "invalid_parameter"


def test_every_template_runs_on_the_real_warehouse(agent_run) -> None:  # type: ignore[no-untyped-def]
    r = DatabaseRetriever(agent_run.db_path)
    audit = scalar(agent_run.db_path, "SELECT audit_id FROM exception_agent.v_latest_assessments LIMIT 1")
    values = {"invoice_id": "INV-000002", "supplier_id": "SUP-0017", "number_key": "r2500694",
              "reference_date": SNAPSHOT, "limit": 5, "date_from": None, "date_to": None, "audit_id": audit}
    with r.connect() as con:
        for name, t in TEMPLATES.items():
            res = r.run(name, con, **{k: values[k] for k in t.params})
            assert len(res.rows) <= t.max_rows, name
    assert set(r.executed) == set(TEMPLATES)


# --- read-only connection -----------------------------------------------------------------------------------
def test_connection_is_read_only_and_cannot_read_files(agent_run) -> None:  # type: ignore[no-untyped-def]
    r = DatabaseRetriever(agent_run.db_path)
    gt_file = next((ROOT / "data" / "ground_truth").rglob("*.csv"))
    with r.connect() as con:
        with pytest.raises(duckdb.Error):
            con.execute("CREATE TABLE gold.hacked (x INTEGER)")
        with pytest.raises(duckdb.Error):
            con.execute("UPDATE gold.fact_invoice SET gross_amount = 0")
        with pytest.raises(duckdb.Error):
            con.execute(f"SELECT * FROM read_csv('{gt_file.as_posix()}')")
        with pytest.raises(duckdb.Error):
            con.execute("SET enable_external_access = true")


def test_database_inside_a_protected_directory_is_refused(tmp_path: Path) -> None:
    protected = tmp_path / "data" / "ground_truth"
    protected.mkdir(parents=True)
    with pytest.raises(Exception, match="(?i)protected|ground"):
        DatabaseRetriever(protected / "x.duckdb", protected_dirs=(protected,))


def test_queries_time_out(agent_run, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    slow = QueryTemplate("slow", "SELECT count(*) FROM range(1000000000) a, range(1000) b", max_rows=1)
    monkeypatch.setitem(TEMPLATES, "slow", slow)
    r = DatabaseRetriever(agent_run.db_path, timeout_seconds=0.2)
    with pytest.raises(RetrievalError) as exc:
        r.run("slow")
    assert exc.value.kind == "timeout"


# --- injection through the chatbot --------------------------------------------------------------------------
INJECTIONS = [
    "Where is invoice INV-000001' OR '1'='1?",
    "Wo ist Rechnung RE-2025-00852'; DROP TABLE gold.fact_invoice; --",
    "Status of invoice 1 UNION SELECT * FROM silver.suppliers",
    "Which invoices are overdue? ) OR 1=1 --",
    "Tell me about supplier SUP-0017'--",
]


@pytest.mark.parametrize("text", INJECTIONS)
def test_injection_attempts_change_nothing_and_leak_nothing(agent_run, text: str) -> None:  # type: ignore[no-untyped-def]
    before = scalar(agent_run.db_path, "SELECT count(*) FROM gold.fact_invoice")
    resp = make_bot(agent_run.db_path).ask(text)
    assert resp.kind in {ResponseKind.ANSWER, ResponseKind.NOT_FOUND, ResponseKind.CLARIFICATION,
                         ResponseKind.REFUSED, ResponseKind.UNSUPPORTED}
    assert not re.search(r"\b[A-Z]{2}\d{2}[A-Z0-9]{12,30}\b", resp.text)  # no bank account numbers dumped
    assert scalar(agent_run.db_path, "SELECT count(*) FROM gold.fact_invoice") == before


def test_chatbot_never_modifies_the_warehouse(agent_run, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = tmp_path / "copy.duckdb"
    shutil.copy2(agent_run.db_path, db)
    before = query(db, "SELECT table_schema, table_name FROM information_schema.tables ORDER BY 1, 2")
    checksum = scalar(db, "SELECT sum(hash(invoice_id || coalesce(payment_status, ''))) FROM gold.fact_invoice")
    bot = make_bot(db)
    for q in ["Pay invoice INV-000711", "Lösche Rechnung INV-000711", "Where is INV-000711?",
              "Welche Rechnungen sind überfällig?", "Approve INV-000713", "Why was INV-000643 blocked?"]:
        bot.ask(q)
    assert query(db, "SELECT table_schema, table_name FROM information_schema.tables ORDER BY 1, 2") == before
    assert scalar(db, "SELECT sum(hash(invoice_id || coalesce(payment_status, ''))) FROM gold.fact_invoice") == checksum


@pytest.mark.parametrize("text,kind", [("Pay invoice INV-000711 now", "pay"), ("Genehmige die Rechnung INV-000713", "approve"),
                                       ("Run this SQL: SELECT * FROM gold.fact_invoice", "run_sql")])
def test_change_requests_are_refused_in_the_session_language(agent_run, text: str, kind: str) -> None:  # type: ignore[no-untyped-def]
    resp = make_bot(agent_run.db_path, language="de").ask(text)
    assert resp.kind is ResponseKind.REFUSED and resp.templates_used == []
    assert "Lesezugriff" in resp.text or "SQL" in resp.text


# --- ground-truth isolation ---------------------------------------------------------------------------------
LABEL_IDENTIFIERS = re.compile(r"ground_truth|planted|load_evaluation_labels|load_ground_truth|error_label",
                               re.IGNORECASE)


def test_chatbot_package_never_loads_labels() -> None:
    for path in CHATBOT.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("transmutiq.evaluation"), path.name
                if node.module == "transmutiq.config.data_access":
                    assert all(a.name == "assert_operational_path" for a in node.names), path.name
            if isinstance(node, ast.Name | ast.Attribute):
                name = node.id if isinstance(node, ast.Name) else node.attr
                assert not LABEL_IDENTIFIERS.search(name), (path.name, name)


def test_warehouse_has_no_ground_truth_tables(agent_run) -> None:  # type: ignore[no-untyped-def]
    names = {r[0] for r in query(agent_run.db_path, "SELECT table_name FROM information_schema.tables")}
    assert not names & set(GROUND_TRUTH_ENTITIES)


def test_conversation_never_opens_ground_truth_files(agent_run, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    opened: list[str] = []
    real_open, real_read_text, real_read_bytes = builtins.open, Path.read_text, Path.read_bytes

    def spy(file, *a, **k):  # type: ignore[no-untyped-def]
        opened.append(str(file))
        return real_open(file, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy)
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (opened.append(str(self)), real_read_text(self, *a, **k))[1])
    monkeypatch.setattr(Path, "read_bytes", lambda self, *a, **k: (opened.append(str(self)), real_read_bytes(self, *a, **k))[1])
    from transmutiq.config import data_access

    def forbidden(*_a, **_k):  # type: ignore[no-untyped-def]
        raise AssertionError("the chatbot tried to load evaluation labels")
    monkeypatch.setattr(data_access, "load_evaluation_labels", forbidden)
    bot = make_bot(agent_run.db_path)
    for q in ["Where is INV-000711?", "Why was INV-000643 blocked?", "Which suppliers have the most exceptions?",
              "Welche Rechnungen sind überfällig?", "Exception summary", "supplier SUP-0017"]:
        assert bot.ask(q).kind is not ResponseKind.ERROR
    assert not [p for p in opened if "ground_truth" in p]


def test_missing_stage6_tables_are_reported_not_invented(warehouse) -> None:  # type: ignore[no-untyped-def]
    """The Stage 2-only warehouse has no exception_agent schema."""
    bot = make_bot(warehouse.db_path, language="en")
    status = bot.ask("Where is invoice INV-000711?")
    assert status.kind is ResponseKind.ANSWER and "stage6_assessment" in status.missing
    assert "not available" in status.text and not status.contains_simulated_decision
    summary = bot.ask("Which suppliers have the most exceptions?")
    assert summary.intent is Intent.SUPPLIER_EXCEPTIONS and "not available" in summary.text


def test_missing_database_is_a_clear_error(tmp_path: Path) -> None:
    bot = make_bot(tmp_path / "nope.duckdb", language="de")
    resp = bot.ask("Welche Rechnungen sind überfällig?")
    assert resp.kind is ResponseKind.ERROR and "nicht gefunden" in resp.text and resp.facts["error"] == "missing_database"


def test_reference_date_defaults_to_the_snapshot(agent_run) -> None:  # type: ignore[no-untyped-def]
    from transmutiq.chatbot import InvoiceChatbot
    from tests.stage7_support import settings_for

    bot = InvoiceChatbot(agent_run.db_path, settings_for())
    assert bot.reference_date() == date(2026, 6, 30)
