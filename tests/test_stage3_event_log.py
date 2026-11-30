"""Stage 3 normalisation, validation, duplicates and pm4py event-log construction (small deterministic logs)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest

from tests.stage3_support import EXTRACTED_AT, candidate, record, reference
from transmutiq.discovery.extraction import resolve_candidates
from transmutiq.discovery.mining import (
    VARIANT_SEPARATOR,
    diagnose,
    discover,
    main_paths,
    to_pm4py_dataframe,
    write_process_maps,
)
from transmutiq.discovery.models import ExtractionMethod, SourceType, ValidationStatus
from transmutiq.discovery.normalization import EVENT_LOG_COLUMNS, ValidationConfig, build_event_log

T0 = datetime(2024, 3, 1, 8, 0)


def ops(rows: list[tuple[str, str, int]]) -> pd.DataFrame:
    """Operational events: (case number, activity, hours after T0)."""
    data = []
    for i, (case, activity, hours) in enumerate(rows):
        data.append({
            "event_id": f"EV-{i:05d}", "case_id": f"CASE-00000{case}", "invoice_id": f"INV-00000{case}",
            "supplier_id": "SUP-001", "activity": activity, "event_timestamp": T0 + timedelta(hours=hours),
            "department_id": "DEP-AP", "employee_id": "EMP-001", "role": "AP Clerk", "outcome": "completed",
            "exception_category": None, "source_system": "ERP", "description": f"{activity} (Freigabe Stufe 1)"
            if activity.startswith("Approval") else activity,
        })
    return pd.DataFrame(data)


HAPPY = [("Invoice received", 0), ("Invoice registered", 2), ("Invoice validated", 5), ("Invoice posted", 30),
         ("Payment completed", 200)]


def happy_log(cases: int = 3) -> pd.DataFrame:
    rows = [(c, a, h + c) for c in range(1, cases + 1) for a, h in HAPPY]
    return ops(rows)


def extracted(rec_kwargs: dict, **cand) -> list:  # type: ignore[no-untyped-def]
    return resolve_candidates(record(**rec_kwargs), [candidate(**cand)], method=ExtractionMethod.DETERMINISTIC_RULES,
                              model=None, prompt_version="rules-v1", ref=reference(), extracted_at=EXTRACTED_AT)


def test_operational_events_are_accepted_and_mined() -> None:
    log = build_event_log(happy_log(), [], reference(), EXTRACTED_AT)
    assert list(log.columns) == list(EVENT_LOG_COLUMNS)
    assert len(log) == 15 and log["include_in_mining"].all()
    assert set(log["validation_status"]) == {ValidationStatus.ACCEPTED.value}
    assert set(log["extraction_method"]) == {"operational_record"} and (log["confidence"] == 1.0).all()


def test_nothing_is_dropped_and_rejections_are_explained() -> None:
    no_case = extracted({"invoice_id": None, "supplier_id": None, "record_id": "EM-9"})
    low = extracted({"record_id": "EM-8", "ts": T0 + timedelta(hours=40)}, confidence=0.2)
    weak = extracted({"record_id": "EM-7", "ts": T0 + timedelta(hours=41)}, confidence=0.5)
    log = build_event_log(happy_log(1), no_case + low + weak, reference(), EXTRACTED_AT)
    assert len(log) == 5 + 3
    by_record = log.set_index("source_record_id")
    assert by_record.loc["EM-9", "validation_status"] == "rejected"
    assert "missing_case_id" in by_record.loc["EM-9", "validation_messages"]
    assert by_record.loc["EM-8", "validation_status"] == "rejected"
    assert by_record.loc["EM-7", "validation_status"] == "accepted_with_warnings"
    assert not by_record.loc["EM-7", "include_in_mining"]  # below min confidence: kept, not mined
    assert not log.loc[log["validation_status"] == "rejected", "include_in_mining"].any()


def test_imprecise_timestamps_are_kept_but_not_mined() -> None:
    upper = extracted({"record_id": "EM-6"}, timestamp_basis="not_stated")
    log = build_event_log(happy_log(1), upper, reference(), EXTRACTED_AT)
    row = log[log["source_record_id"] == "EM-6"].iloc[0]
    assert row["timestamp_quality"] == "upper_bound" and pd.isna(row["event_timestamp"])
    assert not row["include_in_mining"] and "timestamp_not_precise:upper_bound" in row["validation_messages"]


def test_cross_source_duplicate_prefers_the_operational_record() -> None:
    # the e-mail "Invoice received" 30 minutes after the recorded receipt of case 1 describes the same event
    dup = extracted({"record_id": "EM-5", "ts": T0 + timedelta(hours=1, minutes=30)}, activity="Invoice received",
                    outcome="informational", evidence="Bitte um")
    log = build_event_log(happy_log(1), dup, reference(), EXTRACTED_AT)
    row = log[log["source_record_id"] == "EM-5"].iloc[0]
    assert row["validation_status"] == ValidationStatus.DUPLICATE_CANDIDATE.value
    assert row["duplicate_of_event_id"] == "EV-00000" and not row["include_in_mining"]
    # outside the window it is a separate event
    far = extracted({"record_id": "EM-4", "ts": T0 + timedelta(hours=10)}, activity="Invoice received",
                    outcome="informational", evidence="Bitte um")
    log = build_event_log(happy_log(1), far, reference(), EXTRACTED_AT,
                          ValidationConfig(duplicate_window_minutes=60))
    assert log[log["source_record_id"] == "EM-4"].iloc[0]["validation_status"] != "duplicate_candidate"


def test_approval_level_is_parsed_so_levels_are_not_rework() -> None:
    log = build_event_log(ops([(1, "Approval requested", 1), (1, "Approval completed", 2)]), [], reference(),
                          EXTRACTED_AT)
    assert log["approval_level"].tolist() == [1, 1]


def test_pm4py_frame_ordering_is_stable_on_ties() -> None:
    rows = [(1, "Invoice received", 0), (1, "Invoice registered", 0), (1, "Invoice validated", 0),
            (2, "Invoice received", 0), (2, "Invoice registered", 1)]
    log = build_event_log(ops(rows), [], reference(), EXTRACTED_AT)
    first = to_pm4py_dataframe(log)
    second = to_pm4py_dataframe(log.sample(frac=1.0, random_state=3))
    assert first["event_id"].tolist() == second["event_id"].tolist()
    assert {"case:concept:name", "concept:name", "time:timestamp"} <= set(first.columns)
    diag = diagnose(first)
    assert diag.cases == 2 and diag.timestamp_ties == 2 and diag.suitable


def test_unsuitable_log_is_reported_not_modelled() -> None:
    log = build_event_log(ops([(1, "Invoice received", 0)]), [], reference(), EXTRACTED_AT)
    result = discover(to_pm4py_dataframe(log))
    assert not result.model_discovered and result.errors and not result.diagnostics.suitable


def test_discovery_on_a_known_log() -> None:
    rows = [(c, a, h + c) for c in range(1, 5) for a, h in HAPPY]
    rows += [(5, "Invoice received", 0), (5, "Invoice registered", 1), (5, "Exception detected", 2),
             (5, "Invoice validated", 3), (5, "Invoice validated", 4), (5, "Invoice posted", 5),
             (5, "Payment completed", 6)]
    log = build_event_log(ops(rows), [], reference(), EXTRACTED_AT)
    result = discover(to_pm4py_dataframe(log), noise_threshold=0.0)
    assert result.model_discovered and not result.errors
    assert result.dfg[("Invoice received", "Invoice registered")] == 5
    assert result.dfg[("Invoice validated", "Invoice validated")] == 1  # the rework self-loop
    assert result.start_activities == {"Invoice received": 5}
    happy = tuple(a for a, _ in HAPPY)
    assert result.variants[happy] == 4 and sum(result.variants.values()) == 5
    assert result.metrics["tbr_log_fitness"] == pytest.approx(1.0)
    perf = result.performance_dfg[("Invoice validated", "Invoice posted")]
    assert perf["median"] == pytest.approx(25 * 3600)  # 5h -> 30h in the happy path
    assert main_paths(result.dfg, 0.5, 5) == {k: v for k, v in result.dfg.items() if v >= 2}
    assert VARIANT_SEPARATOR.join(happy).count("->") == 4


def test_process_maps_fall_back_to_dot_without_graphviz(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import transmutiq.discovery.mining as mining

    rows = [(c, a, h + c) for c in range(1, 4) for a, h in HAPPY]
    df = to_pm4py_dataframe(build_event_log(ops(rows), [], reference(), EXTRACTED_AT))
    result = discover(df)
    monkeypatch.setattr(mining, "graphviz_available", lambda: False)
    monkeypatch.setattr(mining.shutil, "which", lambda name: None)
    info = write_process_maps(result, df, tmp_path)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert len(files) == 5 and all(name.endswith(".dot") for name in files)
    assert info["renderer"] is None
    assert any("Graphviz" in note and "winget install graphviz" in note for note in info["notes"])


def test_source_type_values() -> None:
    assert {s.value for s in SourceType} >= {"email", "support_ticket", "process_event"}
