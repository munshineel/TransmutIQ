"""Stage 8: Streamlit application — imports, navigation, every page on real data, user journeys, empty/missing
data, security (ground truth, uploads, read-only access, credentials) and Power BI exports."""

from __future__ import annotations

import ast
import importlib
import json
import re
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from tests.stage8_support import ROOT, SAMPLES, copy_full, run_page
from transmutiq.app.navigation import PAGES
from transmutiq.app.services import agent_service, document_service, export_service
from transmutiq.app.services.data_service import QUERIES, DataUnavailable, Warehouse, is_approved
from transmutiq.data_generation.stage1.models import GROUND_TRUTH_ENTITIES

APP = ROOT / "src" / "transmutiq" / "app"
SIM = ROOT / "src" / "transmutiq" / "simulation"


# --- imports and navigation ---------------------------------------------------------------------------------
def test_application_modules_import() -> None:
    for mod in ("transmutiq.app.main", "transmutiq.app.navigation", "transmutiq.app.theme", "transmutiq.app.state",
                "transmutiq.app.components.layout", "transmutiq.app.components.charts", "transmutiq.app.components.chat",
                "transmutiq.app.services.data_service", "transmutiq.app.services.simulation_service",
                "transmutiq.app.services.document_service", "transmutiq.app.services.agent_service",
                "transmutiq.app.services.export_service", "transmutiq.app.services.discovery_service"):
        importlib.import_module(mod)


def test_navigation_has_eight_pages_with_render_functions() -> None:
    assert len(PAGES) == 8
    titles = [p[1] for p in PAGES]
    assert titles == ["Executive Overview", "Process Discovery", "Automation Opportunities", "Invoice Intelligence",
                      "AI Exception Agent", "Invoice Chatbot", "Business Impact", "Data Platform"]
    assert len({p[3] for p in PAGES}) == 8  # unique URL paths
    for *_, module in PAGES:
        assert callable(importlib.import_module(f"transmutiq.app.views.{module}").render)


def test_full_application_starts(full_warehouse, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from streamlit.testing.v1 import AppTest

    from transmutiq.config.settings import get_settings

    monkeypatch.setenv("DUCKDB_PATH", str(full_warehouse.db_path))
    get_settings.cache_clear()
    for entry in (APP / "main.py", ROOT / "app" / "streamlit_app.py"):
        at = AppTest.from_file(str(entry), default_timeout=180).run()
        assert not at.exception, [e.message for e in at.exception]
        assert any("Executive Overview" in m.value for m in at.markdown)  # default page


def test_application_without_database_shows_instructions(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from streamlit.testing.v1 import AppTest

    from transmutiq.config.settings import get_settings

    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "missing.duckdb"))
    get_settings.cache_clear()
    at = AppTest.from_file(str(APP / "main.py"), default_timeout=120).run()
    assert not at.exception and at.error and "run_data_pipeline" in at.error[0].value


# --- every page on the full warehouse -----------------------------------------------------------------------
@pytest.mark.parametrize("module", [p[4] for p in PAGES])
def test_every_page_renders_with_real_data(full_warehouse, monkeypatch, module: str) -> None:  # type: ignore[no-untyped-def]
    at = run_page(module, full_warehouse.db_path, monkeypatch)
    assert not at.exception, [e.message for e in at.exception]
    assert not at.error, [e.value for e in at.error]
    assert any("tq-header" in m.value for m in at.markdown)
    if module not in ("invoice_chatbot",):
        assert len(at.get("plotly_chart")) + len(at.dataframe) > 0


@pytest.mark.parametrize("module", ["executive_overview", "process_discovery", "automation_opportunities",
                                    "exception_agent", "business_impact", "invoice_intelligence", "data_platform"])
def test_pages_handle_missing_stage_tables(warehouse, monkeypatch, module: str) -> None:  # type: ignore[no-untyped-def]
    """The Stage 2-only warehouse lacks Stage 3-6 tables: pages show empty states instead of crashing."""
    at = run_page(module, warehouse.db_path, monkeypatch)
    assert not at.exception, [e.message for e in at.exception]
    if module in ("process_discovery", "automation_opportunities", "exception_agent", "business_impact"):
        assert at.info or at.warning


def test_executive_overview_shows_measured_and_estimated_values(full_warehouse, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    at = run_page("executive_overview", full_warehouse.db_path, monkeypatch)
    html = " ".join(m.value for m in at.markdown)
    assert "720" in html and "Measured" in html and "Estimate" in html and "Simulated" in html
    assert "Management summary" in html and "do <b>not</b> repay" in html  # honest ROI statement from the metrics
    assert len(at.get("plotly_chart")) == 6


def test_management_summary_uses_only_given_metrics() -> None:
    from transmutiq.app.views.executive_overview import management_summary

    text = management_summary({"invoices": 10, "suppliers": 3, "months": 2, "eur_value": None,
                               "cycle_median_days": None, "straight_through": None, "reviewed": 0, "open_reviews": 0})
    assert "10 invoices" in text and "simulation" not in text and "ROI" not in text


# --- journeys -----------------------------------------------------------------------------------------------
def test_invoice_intelligence_sample_extraction(full_warehouse, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    at = run_page("invoice_intelligence", full_warehouse.db_path, monkeypatch)
    at.selectbox(key="ii_sample").set_value("xrechnung_ubl_de.xml").run()
    at.button(key="ii_run").click().run()
    assert not at.exception and not at.error
    html = " ".join(m.value for m in at.markdown)
    assert "xrechnung_ubl" in html and "completed" in html
    fields = at.dataframe[0].value
    assert {"field", "value", "confidence", "method", "evidence"} <= set(fields.columns)
    assert (fields.field == "invoice.invoice_number").any()


def test_exception_agent_rerun_appends_and_keeps_history(full_warehouse, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db = copy_full(full_warehouse, tmp_path)
    from tests.stage6_support import settings_for

    before = duckdb.connect(str(db), read_only=True)
    n0 = before.execute("SELECT count(*) FROM exception_agent.agent_assessments WHERE invoice_key = 'INV-000643'").fetchone()[0]
    audit0 = before.execute("SELECT count(*) FROM exception_agent.agent_audit_log").fetchone()[0]
    before.close()
    out = agent_service.run_exception_check(db, "INV-000643", settings_for())
    assert out.ok and out.decision == "ESCALATE_TO_HUMAN"
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("SELECT count(*) FROM exception_agent.agent_assessments WHERE invoice_key = 'INV-000643'"
                           ).fetchone()[0] == n0 + 1
        assert con.execute("SELECT count(*) FROM exception_agent.agent_audit_log").fetchone()[0] == audit0 + 1
    assert not agent_service.run_exception_check(db, "INV-1; DROP", settings_for()).ok


def test_exception_agent_review_workflow(full_warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_full(full_warehouse, tmp_path)
    w = Warehouse(db)
    aid = w.query("ag_open_reviews").iloc[0].audit_id
    agent_dec = w.query("ag_open_reviews").iloc[0].agent_decision
    ok, msg = agent_service.submit_review(db, aid, "", agent_dec, override_reason=None, comments=None)
    assert not ok and "reviewer" in msg
    other = "APPROVE_SIMULATED" if agent_dec != "APPROVE_SIMULATED" else "FLAG_FOR_REVIEW"
    ok, msg = agent_service.submit_review(db, aid, "EMP-0003", other, override_reason=None, comments=None)
    assert not ok and "override" in msg
    ok, msg = agent_service.submit_review(db, aid, "EMP-0003", other, override_reason="checked with supplier",
                                          comments="demo")
    assert ok and "simulated" in msg
    review = w.query("ag_review", audit_id=aid).iloc[0]
    assert review.status != "pending" and review.agent_decision == agent_dec and review.is_override
    ok, msg = agent_service.submit_review(db, aid, "EMP-0003", agent_dec, override_reason=None, comments=None)
    assert not ok and "already reviewed" in msg


def test_exception_agent_page_investigation_tab(full_warehouse, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    at = run_page("exception_agent", full_warehouse.db_path, monkeypatch)
    at.selectbox(key="ag_invoice").set_value("INV-000643").run()
    assert not at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "SUPPLIER_MASTER_IBAN_INVALID" in " ".join(e.label for e in at.expander) or "SUPPLIER_MASTER_IBAN_INVALID" in html
    assert any(b.label.startswith("Run exception validation") for b in at.button)


def test_chatbot_page_answers_from_the_database(full_warehouse, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    at = run_page("invoice_chatbot", full_warehouse.db_path, monkeypatch)
    at.chat_input[0].set_value("Welche Rechnungen sind überfällig?").run()
    assert not at.exception
    answers = [m for m in at.chat_message if m.name == "assistant"]
    assert answers and "überfällig" in answers[-1].markdown[0].value
    at.chat_input[0].set_value("Bezahle die Rechnung INV-000643").run()
    reply = [m for m in at.chat_message if m.name == "assistant"][-1].markdown[0].value
    assert "Lesezugriff" in reply  # the chatbot refuses to pay


def test_business_impact_recalculates_and_saves(full_warehouse, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db = copy_full(full_warehouse, tmp_path)
    at = run_page("business_impact", db, monkeypatch)
    assert not at.exception
    default_html = " ".join(m.value for m in at.markdown)
    at.number_input[0].set_value(90.0)  # hourly labour cost in the assumption form
    next(b for b in at.button if b.label == "Apply assumptions").click().run()
    assert not at.exception
    changed_html = " ".join(m.value for m in at.markdown)
    assert "custom" in " ".join(c.value for c in at.caption) and changed_html != default_html
    at.button(key="sim_save").click().run()
    assert not at.exception and any("Saved SIM-" in s.value for s in at.success)
    from transmutiq.simulation.store import list_runs
    runs = list_runs(db)
    assert len(runs) == 1 and runs.name.iloc[0] == "custom"


def test_data_platform_preview_is_limited_to_approved_datasets(full_warehouse) -> None:  # type: ignore[no-untyped-def]
    w = Warehouse(full_warehouse.db_path)
    assert len(w.preview("gold.fact_invoice", limit=5)) == 5
    for blocked in ("silver.suppliers", "bronze.invoices", "silver.payments", "metadata.ingestion_log"):
        with pytest.raises(PermissionError):
            w.preview(blocked)
    with pytest.raises(DataUnavailable):
        w.preview("gold.does_not_exist")
    inv = w.inventory()
    assert inv[inv.approved_for_download]["schema"].isin({"gold", "simulation", "prioritization",
                                                         "exception_agent"}).all()


# --- security -----------------------------------------------------------------------------------------------
LABEL_IDENTIFIERS = re.compile(r"ground_truth|planted|load_evaluation_labels|load_ground_truth|error_label",
                               re.IGNORECASE)


@pytest.mark.parametrize("package", [APP, SIM])
def test_application_and_simulation_never_load_labels(package: Path) -> None:
    for path in package.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("transmutiq.evaluation"), path.name
                if node.module == "transmutiq.config.data_access":
                    assert all(a.name == "assert_operational_path" for a in node.names), path.name
            if isinstance(node, ast.Name | ast.Attribute):
                name = node.id if isinstance(node, ast.Name) else node.attr
                assert not LABEL_IDENTIFIERS.search(name), (path.name, name)


def test_dashboard_queries_read_no_label_tables() -> None:
    for name, sql in QUERIES.items():
        for entity in GROUND_TRUTH_ENTITIES:
            assert not re.search(rf"\b{entity}\b", sql), (name, entity)
    assert not is_approved("ground_truth.labels") and not is_approved("bronze.invoices")


def test_app_connection_is_read_only_and_cannot_read_files(full_warehouse) -> None:  # type: ignore[no-untyped-def]
    gt_file = next((ROOT / "data" / "ground_truth").rglob("*.csv"))
    with Warehouse(full_warehouse.db_path).connect() as con:
        with pytest.raises(duckdb.Error):
            con.execute("CREATE TABLE gold.x (a INTEGER)")
        with pytest.raises(duckdb.Error):
            con.execute(f"SELECT * FROM read_csv('{gt_file.as_posix()}')")


def test_app_session_never_opens_label_files(full_warehouse, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import builtins
    import io

    opened: list[str] = []
    real_open = builtins.open

    def spy(file, *a, **k):  # type: ignore[no-untyped-def]
        opened.append(str(file))
        return real_open(file, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy)
    for module in ("executive_overview", "business_impact", "exception_agent", "data_platform"):
        assert not run_page(module, full_warehouse.db_path, monkeypatch).exception
    assert not [p for p in opened if "ground_truth" in p]


@pytest.mark.parametrize("name,data,reason", [
    ("invoice.exe", b"MZ...", "unsupported"), ("invoice.docx", b"PK", "unsupported"), ("empty.pdf", b"", "empty"),
    ("../../etc/passwd.xml", b"<a/>", "invalid file name"), ("noext", b"<a/>", "unsupported"),
])
def test_uploads_are_validated(name: str, data: bytes, reason: str) -> None:
    with pytest.raises(document_service.UploadRejected, match=reason):
        document_service.validate_upload(name, data)


def test_oversized_upload_is_rejected() -> None:
    cfg = document_service.default_config(max_file_bytes=1024)
    with pytest.raises(document_service.UploadRejected, match="larger"):
        document_service.validate_upload("big.pdf", b"%PDF" + b"0" * 2000, cfg)


def test_uploaded_xml_with_external_entity_is_not_resolved(tmp_path) -> None:  # type: ignore[no-untyped-def]
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-CONTENT", encoding="utf-8")
    xxe = (f'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file://{secret.as_posix()}">]>'
           '<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"><ID>&x;</ID></Invoice>')
    doc = document_service.process_upload("xxe.xml", xxe.encode())
    assert "TOP-SECRET-CONTENT" not in document_service.to_json(doc)


def test_sample_uploads_extract_supported_formats() -> None:
    doc = document_service.process_upload("zugferd_en16931_de.pdf", (SAMPLES / "zugferd_en16931_de.pdf").read_bytes(),
                                          ocr_mode="off")
    assert doc.metadata.detected_format.value == "zugferd_facturx_pdf"
    assert doc.metadata.processing_status.value.startswith("completed")
    f = document_service.fields_frame(doc)
    iban = f[f.field == "supplier.iban"].value.iloc[0]
    assert iban is None or "*" in iban  # IBANs are masked for display


# --- exports ------------------------------------------------------------------------------------------------
def test_powerbi_export(full_warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_full(full_warehouse, tmp_path)
    from transmutiq.simulation import default_config, load_inputs, run_simulation
    from transmutiq.simulation.store import save_simulation

    save_simulation(db, run_simulation(load_inputs(db), default_config()))
    m = export_service.export_powerbi(db, tmp_path / "exports")
    names = {d["dataset"] for d in m["datasets"]}
    assert {"agent_invoice_decisions", "simulation_metrics", "simulation_invoice_results", "process_variants"} <= names
    assert m["skipped"] == []
    pbi = tmp_path / "exports" / "powerbi"
    for fname in (export_service.MANIFEST, export_service.MODEL, export_service.MEASURES, export_service.SPEC,
                  export_service.README):
        assert (pbi / fname).exists(), fname
    for d in m["datasets"]:
        raw = pd.read_csv(tmp_path / "exports" / "csv" / f"{d['dataset']}.csv")
        friendly = pd.read_csv(pbi / f"{d['dataset']}.csv")
        pq = pd.read_parquet(tmp_path / "exports" / "parquet" / f"{d['dataset']}.parquet")
        assert len(raw) == len(friendly) == len(pq) == d["record_count"]
        assert len(raw.columns) == len(friendly.columns) == len(d["columns"])
    dax = (pbi / export_service.MEASURES).read_text(encoding="utf-8")
    for measure in ("Total Invoices", "Automation Rate", "Hours Saved", "ROI", "Payback Period Months"):
        assert measure in dax
    assert "[actual]" in dax and "[estimate]" in dax
    model = json.loads((pbi / export_service.MODEL).read_text(encoding="utf-8"))
    assert {"from_table": "simulation_invoice_results", "from_column": "invoice_id", "to_table": "fact_invoice",
            "to_column": "invoice_id", "cardinality": "many-to-one", "cross_filter": "single"} in model["relationships"]


def test_exports_contain_no_labels_bank_details_or_credentials(full_warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_full(full_warehouse, tmp_path)
    export_service.export_powerbi(db, tmp_path / "exports")
    iban = re.compile(r"\b(?:DE|AT|NL|FR|IT|PL|CZ|GB|CH|BE|ES|DK|SE|LU|IE|PT)\d{2}[A-Z0-9]{12,30}\b")
    key = re.compile(r"gsk_[A-Za-z0-9]{10,}|GROQ_API_KEY")
    for path in (tmp_path / "exports").rglob("*"):
        if path.suffix in (".csv", ".json", ".dax", ".md"):
            text = path.read_text(encoding="utf-8")
            assert not [m for m in iban.findall(text) if _iban_ok(m)], path.name
            assert not key.search(text), path.name
            assert "ground_truth" not in text and "planted" not in text.lower(), path.name


def _iban_ok(candidate: str) -> bool:
    """ISO 13616 mod-97 check (only real-looking IBANs count, not hashes that happen to start with letters)."""
    rearranged = candidate[4:] + candidate[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


def test_export_skips_missing_stage_tables(warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    m = export_service.export_powerbi(warehouse.db_path, tmp_path / "exports")
    assert m["datasets"] == [] or all(d["dataset"].startswith("process") for d in m["datasets"])
    assert {s["dataset"] for s in m["skipped"]} >= {"agent_invoice_decisions", "simulation_runs"}


def test_application_pages_work_without_network(full_warehouse, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import socket

    # Loopback stays allowed: asyncio on Windows (ProactorEventLoop) builds its internal
    # self-pipe with socket.socketpair(), which connects to 127.0.0.1. Any external
    # connection attempt fails the test.
    loopback = {"127.0.0.1", "::1", "localhost"}
    real_connect = socket.socket.connect
    real_create = socket.create_connection
    attempts: list[object] = []

    def _is_loopback(address: object) -> bool:
        return isinstance(address, tuple) and bool(address) and str(address[0]) in loopback

    def guarded_connect(self, address):  # type: ignore[no-untyped-def]
        if not _is_loopback(address):
            attempts.append(address)
            raise OSError("network disabled in this test")
        return real_connect(self, address)

    def guarded_create(address, *args, **kwargs):  # type: ignore[no-untyped-def]
        if not _is_loopback(address):
            attempts.append(address)
            raise OSError("network disabled in this test")
        return real_create(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", guarded_create)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    for module in ("executive_overview", "process_discovery", "business_impact", "invoice_chatbot"):
        at = run_page(module, full_warehouse.db_path, monkeypatch)
        assert not at.exception and not at.error, module
    assert attempts == [], f"unexpected external connection attempts: {attempts}"
