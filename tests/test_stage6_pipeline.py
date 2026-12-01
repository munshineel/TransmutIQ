"""Stage 6 end-to-end: warehouse run, persistence, audit chain, human review, CLI, offline operation, documents."""

from __future__ import annotations

import contextlib
import csv
import io
import json
import re
import socket
from pathlib import Path

import duckdb
import pytest

from tests.stage6_support import PROCESSED_AT, ROOT, copy_db, run_operational, settings_for
from transmutiq.agents import audit as audit_mod
from transmutiq.agents.audit import AuditIntegrityError, verify_audit_chain
from transmutiq.agents.human_review import ReviewError, apply_review, pending_reviews
from transmutiq.agents.pipeline import AgentRunOptions, run_agent
from transmutiq.agents.repository import QUERIES
from transmutiq.agents.schemas import Decision

S = "exception_agent"


def con_of(path: Path, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(path), read_only=read_only)


# --- the full operational run -----------------------------------------------------------------------------------
def test_every_invoice_is_assessed_with_a_valid_decision(agent_run) -> None:  # type: ignore[no-untyped-def]
    r = agent_run.result
    with con_of(agent_run.db_path) as con:
        n_invoices = con.execute("SELECT count(*) FROM silver.invoices").fetchone()[0]
        n_assess = con.execute(f"SELECT count(*) FROM {S}.agent_assessments").fetchone()[0]
        decisions = {d for (d,) in con.execute(f"SELECT DISTINCT decision FROM {S}.agent_assessments").fetchall()}
    assert len(r.assessments) == n_invoices == n_assess > 0
    assert decisions <= {d.value for d in Decision} and len(decisions) == 4
    assert sum(r.decisions.values()) == n_invoices
    assert r.audit["valid"] and r.audit["events"] == n_invoices


def test_review_queue_holds_every_non_approved_assessment(agent_run) -> None:  # type: ignore[no-untyped-def]
    with con_of(agent_run.db_path) as con:
        queued = con.execute(f"SELECT count(*) FROM {S}.agent_review_queue").fetchone()[0]
        non_approved = con.execute(f"SELECT count(*) FROM {S}.agent_assessments "
                                   "WHERE decision <> 'APPROVE_SIMULATED'").fetchone()[0]
    assert queued == non_approved > 0


def test_findings_are_explainable_in_the_database(agent_run) -> None:  # type: ignore[no-untyped-def]
    with con_of(agent_run.db_path) as con:
        bad = con.execute(f"SELECT count(*) FROM {S}.agent_findings WHERE explanation IS NULL OR explanation = '' "
                          "OR recommended_action IS NULL OR severity IS NULL OR rule IS NULL").fetchone()[0]
        n = con.execute(f"SELECT count(*) FROM {S}.agent_findings").fetchone()[0]
        approved_blocking = con.execute(
            f"SELECT count(*) FROM {S}.agent_findings f JOIN {S}.agent_assessments a USING (audit_id) "
            "WHERE a.decision = 'APPROVE_SIMULATED' AND (f.blocks_approval OR f.critical_control)").fetchone()[0]
    assert n > 0 and bad == 0
    assert approved_blocking == 0  # no approval while a blocking or critical finding exists


def test_reporting_views_exist(agent_run) -> None:  # type: ignore[no-untyped-def]
    with con_of(agent_run.db_path) as con:
        for view in ("v_latest_assessments", "v_decision_summary", "v_rule_summary", "v_match_summary",
                     "v_open_reviews"):
            con.execute(f"SELECT * FROM {S}.{view} LIMIT 1").fetchall()
        total = con.execute(f"SELECT sum(invoices) FROM {S}.v_decision_summary").fetchone()[0]
    assert total == len(agent_run.result.assessments)


def test_exports_are_written_and_mask_bank_details(agent_run) -> None:  # type: ignore[no-untyped-def]
    out = agent_run.output_dir
    for name in ("assessments.json", "csv/decisions.csv", "csv/findings.csv", "csv/match_results.csv",
                 "email_drafts.json", "email_drafts.md", "run_summary.json", "exception_agent_report.md"):
        assert (out / name).exists(), name
    with (out / "csv" / "decisions.csv").open(encoding="utf-8") as fh:
        assert len(list(csv.DictReader(fh))) == len(agent_run.result.assessments)
    with con_of(agent_run.db_path) as con:
        ibans: set[str] = set()
        for table, col in (("supplier_master_records", "iban"), ("suppliers", "iban"),
                           ("invoices", "supplier_iban_on_invoice"), ("payments", "iban_used")):
            ibans |= {i for (i,) in con.execute(f"SELECT {col} FROM silver.{table} WHERE {col} IS NOT NULL").fetchall()}
        payloads = " ".join(p for (p,) in con.execute(f"SELECT payload_json FROM {S}.agent_audit_log").fetchall())
    text = "".join(p.read_text(encoding="utf-8") for p in (out / "email_drafts.json", out / "email_drafts.md",
                                                           out / "assessments.json"))
    leaked = [i for i in ibans if len(i) > 8 and (i in text or i in payloads)]
    assert leaked == []
    assert "draft_not_sent" in (out / "email_drafts.json").read_text(encoding="utf-8")
    assert "synthetic" in (out / "exception_agent_report.md").read_text(encoding="utf-8").lower()


def test_operational_data_is_never_modified(warehouse, agent_run) -> None:  # type: ignore[no-untyped-def]
    with con_of(warehouse.db_path) as a, con_of(agent_run.db_path) as b:
        for table in ("supplier_master_records", "suppliers", "invoices", "purchase_orders", "goods_receipts",
                      "payments"):
            q = f"SELECT * FROM silver.{table} ORDER BY ALL"
            assert a.execute(q).fetchall() == b.execute(q).fetchall(), table


# --- repeat runs, determinism, isolation from Stage 2 -----------------------------------------------------------
@pytest.fixture()
def small_db(agent_run, tmp_path):  # type: ignore[no-untyped-def]
    db = copy_db(agent_run.db_path, tmp_path)
    return db


def test_second_run_skips_and_reprocess_appends(small_db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    again = run_operational(small_db, tmp_path / "o1", skip_exports=True, invoice_ids=["INV-000001", "INV-000002"])
    assert again.ok and again.assessments == [] and again.skipped == ["INV-000001", "INV-000002"]
    with con_of(small_db) as con:
        before = con.execute(f"SELECT count(*) FROM {S}.agent_audit_log").fetchone()[0]
    opts = AgentRunOptions(db_path=small_db, output_dir=tmp_path / "o2", mode="operational", reprocess=True,
                           invoice_ids=["INV-000001"], processed_at=PROCESSED_AT.replace(hour=9), skip_exports=True)
    re_run = run_agent(opts, settings_for())
    assert re_run.ok and len(re_run.assessments) == 1
    with con_of(small_db) as con:
        after = con.execute(f"SELECT count(*) FROM {S}.agent_audit_log").fetchone()[0]
        n = con.execute(f"SELECT count(*) FROM {S}.agent_assessments WHERE invoice_key = 'INV-000001'").fetchone()[0]
        latest = con.execute(f"SELECT run_id FROM {S}.v_latest_assessments WHERE invoice_key = 'INV-000001'").fetchone()
        assert verify_audit_chain(con)["valid"]
    assert after == before + 1 and n == 2 and latest[0] == re_run.run_id


def test_runs_are_deterministic(agent_run, warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = copy_db(warehouse.db_path, tmp_path)
    ids = [a.invoice_key for a in agent_run.result.assessments[:60]]
    again = run_operational(db, tmp_path / "out", skip_exports=True, invoice_ids=ids)
    first = {a.invoice_key: (a.decision.decision, a.risk.score, sorted(f.finding_id for f in a.findings))
             for a in agent_run.result.assessments[:60]}
    second = {a.invoice_key: (a.decision.decision, a.risk.score, sorted(f.finding_id for f in a.findings))
              for a in again.assessments}
    assert first == second


def test_incremental_stage2_run_keeps_the_agent_schema(small_db) -> None:  # type: ignore[no-untyped-def]
    # Stage 2 --full-refresh deletes the whole warehouse file (documented: rerun Stages 3-6 afterwards);
    # an incremental Stage 2 run leaves the agent's results and audit chain untouched.
    import shutil

    from tests.stage2_support import build_warehouse
    root = small_db.parent / "wh"
    root.mkdir()
    shutil.copy2(small_db, root / "wh.duckdb")
    wh = build_warehouse(root, full_refresh=False, skip_exports=True)
    assert wh.result.ok, wh.result.error
    with con_of(wh.db_path) as con:
        n = con.execute(f"SELECT count(*) FROM {S}.agent_assessments").fetchone()[0]
        assert n > 0 and verify_audit_chain(con)["valid"]


def test_missing_warehouse_fails_cleanly(tmp_path) -> None:  # type: ignore[no-untyped-def]
    r = run_operational(tmp_path / "nope.duckdb", tmp_path / "out")
    assert not r.ok and "not found" in (r.error or "")


def test_unknown_invoice_id_is_an_error(small_db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    r = run_operational(small_db, tmp_path / "out", invoice_ids=["INV-999999"], reprocess=True)
    assert not r.ok and "unknown invoice ids" in (r.error or "")


def test_agent_runs_without_network(warehouse, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def blocked(*_a, **_k):  # type: ignore[no-untyped-def]
        raise OSError("network disabled in test")
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    db = copy_db(warehouse.db_path, tmp_path)
    opts = AgentRunOptions(db_path=db, output_dir=tmp_path / "out", mode="operational", llm_mode="mock",
                           invoice_ids=["INV-000001", "INV-000002", "INV-000003"], processed_at=PROCESSED_AT)
    r = run_agent(opts, settings_for())
    assert r.ok, r.error
    assert all(a.narrative.mode == "mock" and a.narrative.summary_en for a in r.assessments)


def test_queries_are_constant_and_parameterised() -> None:
    for name, sql in QUERIES.items():
        assert "{" not in sql and "%s" not in sql, name
    src = (ROOT / "src" / "transmutiq" / "agents" / "repository.py").read_text(encoding="utf-8")
    assert "invoice_id = ?" in src


# --- audit trail ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tamper", [
    "UPDATE {s}.agent_audit_log SET payload_json = replace(payload_json, 'FLAG_FOR_REVIEW', 'APPROVE_SIMULATED') "
    "WHERE sequence_no = (SELECT min(sequence_no) FROM {s}.agent_audit_log WHERE payload_json LIKE '%FLAG_FOR_REVIEW%')",
    "DELETE FROM {s}.agent_audit_log WHERE sequence_no = 3",
    "UPDATE {s}.agent_audit_log SET event_type = 'other' WHERE sequence_no = 5",
])
def test_tampering_breaks_the_audit_chain(small_db, tamper: str) -> None:
    with con_of(small_db, read_only=False) as con:
        assert verify_audit_chain(con)["valid"]
        con.execute(tamper.format(s=S))
        with pytest.raises(AuditIntegrityError):
            verify_audit_chain(con)


def test_payload_hash_tamper_with_recomputed_payload_hash_is_detected(small_db) -> None:  # type: ignore[no-untyped-def]
    with con_of(small_db, read_only=False) as con:
        payload = con.execute(f"SELECT payload_json FROM {S}.agent_audit_log WHERE sequence_no = 2").fetchone()[0]
        forged = payload.replace('"risk_score"', '"risk_score_x"', 1) if '"risk_score"' in payload else payload + " "
        con.execute(f"UPDATE {S}.agent_audit_log SET payload_json = ?, payload_hash = ? WHERE sequence_no = 2",
                    [forged, audit_mod._sha(forged)])
        with pytest.raises(AuditIntegrityError, match="record hash"):
            verify_audit_chain(con)


def test_audit_store_offers_no_update_or_delete() -> None:
    src = (ROOT / "src" / "transmutiq" / "agents" / "audit.py").read_text(encoding="utf-8")
    body = src.split('"""', 2)[2]
    assert not re.search(r"UPDATE\s+\{SCHEMA\}\.agent_audit_log|DELETE\s+FROM\s+\{SCHEMA\}\.agent_audit_log", body)


# --- human review ------------------------------------------------------------------------------------------
def _pending(db: Path, decision: str, critical: bool | None = None) -> str:
    with con_of(db) as con:
        sql = (f"SELECT q.audit_id FROM {S}.agent_review_queue q JOIN {S}.agent_assessments a USING (audit_id) "
               "WHERE q.status = 'pending' AND q.agent_decision = ?")
        if critical is not None:
            sql += (" AND " + ("" if critical else "NOT ") + f"EXISTS (SELECT 1 FROM {S}.agent_findings f "
                    "WHERE f.audit_id = q.audit_id AND f.critical_control)")
        return con.execute(sql + " ORDER BY q.audit_id LIMIT 1", [decision]).fetchone()[0]


def test_review_confirm_and_override_rules(small_db) -> None:  # type: ignore[no-untyped-def]
    flag = _pending(small_db, "FLAG_FOR_REVIEW")
    with con_of(small_db, read_only=False) as con:
        assert any(r["audit_id"] == flag for r in pending_reviews(con, 1000))
        with pytest.raises(ReviewError, match="reviewer"):
            apply_review(con, flag, "agent", Decision.FLAG_FOR_REVIEW)
        with pytest.raises(ReviewError, match="override reason"):
            apply_review(con, flag, "EMP-0003", Decision.APPROVE_SIMULATED)
        rec = apply_review(con, flag, "EMP-0003", Decision.APPROVE_SIMULATED, override_reason="price agreed by phone",
                           reviewed_at=PROCESSED_AT)
        assert rec.is_override and rec.original_decision is Decision.FLAG_FOR_REVIEW
        with pytest.raises(ReviewError, match="already reviewed"):
            apply_review(con, flag, "EMP-0003", Decision.APPROVE_SIMULATED, override_reason="again")
        stored = con.execute(f"SELECT original_decision, human_decision, is_override, override_reason "
                             f"FROM {S}.agent_reviews WHERE audit_id = ?", [flag]).fetchone()
        assert stored == ("FLAG_FOR_REVIEW", "APPROVE_SIMULATED", True, "price agreed by phone")
        agent_decision = con.execute(f"SELECT decision FROM {S}.agent_assessments WHERE audit_id = ?",
                                     [flag]).fetchone()[0]
        assert agent_decision == "FLAG_FOR_REVIEW"  # the agent's original decision stays as it was
        events = con.execute(f"SELECT event_type FROM {S}.agent_audit_log WHERE audit_id = ? ORDER BY sequence_no",
                             [flag]).fetchall()
        assert [e for (e,) in events][-1] == "human_review" and verify_audit_chain(con)["valid"]


def test_approving_over_critical_findings_keeps_them_visible(small_db) -> None:  # type: ignore[no-untyped-def]
    esc = _pending(small_db, "ESCALATE_TO_HUMAN", critical=True)
    with con_of(small_db, read_only=False) as con:
        rec = apply_review(con, esc, "EMP-0007", Decision.APPROVE_SIMULATED, override_reason="call-back verified",
                           reviewed_at=PROCESSED_AT)
        assert rec.final_status == "approved_simulated_with_open_critical_findings" and rec.open_critical_findings
        still = con.execute(f"SELECT count(*) FROM {S}.agent_findings WHERE audit_id = ? AND critical_control",
                            [esc]).fetchone()[0]
        assert still == len(rec.open_critical_findings)


def test_approved_invoices_are_not_reviewable(small_db) -> None:  # type: ignore[no-untyped-def]
    with con_of(small_db, read_only=False) as con:
        aid = con.execute(f"SELECT audit_id FROM {S}.agent_assessments WHERE decision = 'APPROVE_SIMULATED' "
                          "LIMIT 1").fetchone()[0]
        with pytest.raises(ReviewError, match="not in the review queue"):
            apply_review(con, aid, "EMP-0003", Decision.APPROVE_SIMULATED)


# --- CLI ------------------------------------------------------------------------------------------------------
def cli(*args: str) -> tuple[int, str, str]:
    from transmutiq.agents.cli import main
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


def test_cli_commands_and_exit_codes(small_db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    code, out, _ = cli("--db-path", str(small_db), "verify-audit")
    assert code == 0 and "valid" in out.lower()
    code, out, _ = cli("--db-path", str(small_db), "queue", "--limit", "3")
    assert code == 0 and "pending review" in out
    code, out, _ = cli("--db-path", str(small_db), "show", "INV-000001")
    assert code == 0 and "INV-000001" in out
    code, _, err = cli("--db-path", str(tmp_path / "missing.duckdb"), "queue")
    assert code == 3 and "not found" in err
    aid = _pending(small_db, "FLAG_FOR_REVIEW")
    code, _, err = cli("--db-path", str(small_db), "review", aid, "--reviewer", "EMP-1",
                       "--decision", "APPROVE_SIMULATED")
    assert code == 2 and "override reason" in err
    code, out, _ = cli("--db-path", str(small_db), "run", "--invoice-id", "INV-000001", "--skip-exports")
    assert code == 0 and "1 skipped" in out
    cfg = tmp_path / "cfg.json"
    assert cli("--write-default-config", str(cfg))[0] == 0
    assert json.loads(cfg.read_text(encoding="utf-8"))["thresholds"]["approve_below"] == 20
    cfg.write_text('{"thresholds": {"approve_below": 90, "escalate_at": 10, "reject_at": 5}}', encoding="utf-8")
    code, _, err = cli("--db-path", str(small_db), "run", "--config", str(cfg))
    assert code == 2 and "invalid configuration" in err


# --- Stage 5 documents ----------------------------------------------------------------------------------------
def test_documents_mode_on_stage5_results(stage5_cli_run, warehouse, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from datetime import date
    assert stage5_cli_run.exit_code == 0
    docs = stage5_cli_run.output_dir / "documents"
    db = copy_db(warehouse.db_path, tmp_path)
    opts = AgentRunOptions(db_path=db, output_dir=tmp_path / "out", mode="documents", documents=[docs],
                           processed_at=PROCESSED_AT, reference_date=date(2026, 6, 30))
    r = run_agent(opts, settings_for())
    assert r.ok, r.error
    n_docs = len(list(docs.glob("*.json")))
    assert len(r.assessments) == n_docs > 0
    by_rules = {a.invoice_key: {f.rule for f in a.findings} for a in r.assessments}
    assert any("INPUT_DOCUMENT_UNREADABLE" in v for v in by_rules.values())
    assert any("DUP_SAME_DOCUMENT" in v for v in by_rules.values())
    for a in r.assessments:
        if "INPUT_DOCUMENT_UNREADABLE" in {f.rule for f in a.findings}:
            assert a.decision.decision is Decision.REJECT_SIMULATED
            assert all(c.status.value == "not_evaluable" for c in a.checks)
    # an explicit --reprocess of the same document keys re-assesses them; a document is not its own duplicate
    first = {a.invoice_key: a.decision.decision for a in r.assessments}
    again = run_agent(AgentRunOptions(db_path=db, output_dir=tmp_path / "out2", mode="documents", documents=[docs],
                                      processed_at=PROCESSED_AT.replace(hour=10), reference_date=date(2026, 6, 30),
                                      reprocess=True, skip_exports=True), settings_for())
    assert again.ok and {a.invoice_key: a.decision.decision for a in again.assessments} == first
    skipped = run_agent(AgentRunOptions(db_path=db, output_dir=tmp_path / "out3", mode="documents", documents=[docs],
                                        processed_at=PROCESSED_AT.replace(hour=11), skip_exports=True), settings_for())
    assert skipped.ok and skipped.assessments == [] and len(skipped.skipped) == n_docs
