"""Normalise, validate and de-duplicate operational and extracted events into one event log.

Output: one DataFrame (``EVENT_LOG_COLUMNS``) with every event from every source,
its provenance and a validation status. Nothing is deleted:

* ``accepted``                - usable as is
* ``accepted_with_warnings``  - usable; warnings in ``validation_messages``
* ``rejected``                - fails a required check (no case, no activity, no time for a recorded event, ...)
* ``duplicate_candidate``     - very likely the same business event as ``duplicate_of_event_id``

``include_in_mining`` marks the events that enter the pm4py event log: accepted
(with or without warnings), linked to a case, with a precise timestamp
(recorded, source record or explicit date-time) and confidence at or above the
threshold. Date-only, upper-bound and unknown times are kept but never mined,
because their position in a case sequence cannot be established.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from transmutiq.discovery.models import (
    MINEABLE_TIMESTAMP_QUALITIES,
    CaseLinkMethod,
    ExtractedEvent,
    ExtractionMethod,
    SourceType,
    TimestampQuality,
    ValidationStatus,
)
from transmutiq.discovery.sources import ReferenceData
from transmutiq.discovery.vocabulary import (
    EXCEPTION_CATEGORIES,
    OUTCOMES,
    SUPPLIER_ROLE,
    SYSTEM_ROLE,
    normalize_activity,
    same_business_event,
)

EVENT_LOG_COLUMNS: tuple[str, ...] = (
    "event_id", "case_id", "invoice_id", "supplier_id", "activity", "activity_raw", "event_timestamp", "event_date",
    "timestamp_quality", "timestamp_upper_bound", "department_id", "employee_id", "employee_role", "performer_type",
    "outcome", "exception_category", "confidence", "source_type", "source_record_id", "source_system",
    "extraction_method", "extraction_model", "prompt_version", "extraction_timestamp", "evidence",
    "case_link_method", "validation_status", "validation_messages", "duplicate_of_event_id", "include_in_mining",
    "source_priority", "approval_level",
)

#: Approval level stated in the operational event text ("Freigabe Stufe 2 ...", "approval level 2").
_APPROVAL_LEVEL_RE = r"(?:Stufe|level)\s*(\d+)"
_APPROVAL_ACTIVITIES = ("Approval requested", "Approval completed")

_TEXT_COLUMNS = ("event_id", "case_id", "invoice_id", "supplier_id", "activity_raw", "department_id", "employee_id",
                 "employee_role", "outcome", "exception_category", "source_system", "extraction_model",
                 "prompt_version", "evidence")

#: Lower value wins when two events are duplicates (operational records are the system of record).
_SOURCE_PRIORITY = {
    ExtractionMethod.OPERATIONAL_RECORD.value: 0,
    ExtractionMethod.GROQ_LLM.value: 1,
    ExtractionMethod.DETERMINISTIC_RULES.value: 1,
}


@dataclass(frozen=True)
class ValidationConfig:
    min_confidence: float = 0.6          # below: accepted with warning, not mined
    reject_confidence: float = 0.3       # below: rejected
    duplicate_window_minutes: int = 120  # same case + same business event within this window = duplicate candidate
    earliest_valid: datetime = datetime(2000, 1, 1)


def _performer_type(role: str | None) -> str:
    if role == SYSTEM_ROLE:
        return "system"
    if role == SUPPLIER_ROLE:
        return "supplier"
    return "employee" if role else "unknown"


def operational_frame(events: pd.DataFrame, ref: ReferenceData, extracted_at: datetime) -> pd.DataFrame:
    """Recorded process events in the unified schema (provenance: operational_record)."""
    df = pd.DataFrame({
        "event_id": events["event_id"],
        "case_id": events["case_id"],
        "invoice_id": events["invoice_id"],
        "supplier_id": events["supplier_id"],
        "activity_raw": events["activity"],
        "event_timestamp": pd.to_datetime(events["event_timestamp"]),
        "event_date": pd.NaT,
        "timestamp_quality": TimestampQuality.RECORDED.value,
        "timestamp_upper_bound": pd.NaT,
        "department_id": events["department_id"],
        "employee_id": events["employee_id"],
        "employee_role": events["role"],
        "outcome": events["outcome"],
        "exception_category": events["exception_category"],
        "confidence": 1.0,
        "source_type": SourceType.PROCESS_EVENT.value,
        "source_record_id": events["event_id"],
        "source_system": events["source_system"],
        "extraction_method": ExtractionMethod.OPERATIONAL_RECORD.value,
        "extraction_model": None,
        "prompt_version": None,
        "extraction_timestamp": extracted_at,
        "evidence": events["description"],
        "case_link_method": CaseLinkMethod.OPERATIONAL.value,
        "pre_messages": [[] for _ in range(len(events))],
    })
    return df


def extracted_frame(events: list[ExtractedEvent]) -> pd.DataFrame:
    rows = []
    for e in events:
        rows.append({
            "event_id": e.event_id, "case_id": e.case_id, "invoice_id": e.invoice_id, "supplier_id": e.supplier_id,
            "activity_raw": e.activity, "event_timestamp": e.event_timestamp, "event_date": e.event_date,
            "timestamp_quality": e.timestamp_quality.value, "timestamp_upper_bound": e.timestamp_upper_bound,
            "department_id": e.department_id, "employee_id": e.employee_id, "employee_role": e.employee_role,
            "outcome": e.outcome, "exception_category": e.exception_category, "confidence": e.confidence,
            "source_type": e.source_type.value, "source_record_id": e.source_record_id,
            "source_system": "AP Email Inbox" if e.source_type is SourceType.EMAIL else "Service Desk",
            "extraction_method": e.extraction_method.value, "extraction_model": e.extraction_model,
            "prompt_version": e.prompt_version, "extraction_timestamp": e.extraction_timestamp,
            "evidence": e.evidence, "case_link_method": e.case_link_method.value,
            "pre_messages": list(e.validation_messages),
        })
    df = pd.DataFrame(rows, columns=[
        "event_id", "case_id", "invoice_id", "supplier_id", "activity_raw", "event_timestamp", "event_date",
        "timestamp_quality", "timestamp_upper_bound", "department_id", "employee_id", "employee_role", "outcome",
        "exception_category", "confidence", "source_type", "source_record_id", "source_system", "extraction_method",
        "extraction_model", "prompt_version", "extraction_timestamp", "evidence", "case_link_method", "pre_messages"])
    for col in ("event_timestamp", "timestamp_upper_bound", "extraction_timestamp"):
        df[col] = pd.to_datetime(df[col])
    return df


def build_event_log(operational: pd.DataFrame, extracted: list[ExtractedEvent], ref: ReferenceData,
                    extracted_at: datetime, config: ValidationConfig | None = None) -> pd.DataFrame:
    """Combine, normalise, validate and de-duplicate. Returns the full event log (nothing dropped)."""
    cfg = config or ValidationConfig()
    frames = [f for f in (operational_frame(operational, ref, extracted_at), extracted_frame(extracted)) if len(f)]
    df = pd.concat(frames, ignore_index=True) if frames else extracted_frame([])
    if df.empty:
        return _finalise(df.assign(activity=None, messages=[], status=None, duplicate_of_event_id=None))

    # --- normalisation -----------------------------------------------------------------------
    for col in _TEXT_COLUMNS:  # one missing-value representation (None) for all identifier/text columns
        df[col] = df[col].astype(object).where(df[col].notna(), None)
    df["activity"] = df["activity_raw"].map(normalize_activity)
    df["outcome"] = df["outcome"].map(lambda v: "informational" if v is None else v)
    # Sequential approval levels are policy, not rework: keep the level so analytics can tell them apart.
    level = df["evidence"].astype(str).str.extract(_APPROVAL_LEVEL_RE, flags=re.IGNORECASE)[0]
    df["approval_level"] = pd.to_numeric(level.where(df["activity"].isin(_APPROVAL_ACTIVITIES)),
                                         errors="coerce").astype("Int64")
    df["source_priority"] = df["extraction_method"].map(_SOURCE_PRIORITY).fillna(9).astype(int)

    messages: list[list[str]] = [list(m) for m in df["pre_messages"]]
    status: list[str] = [ValidationStatus.ACCEPTED.value] * len(df)
    reject = [False] * len(df)
    upper_snapshot = ref.snapshot_end

    known_invoices = set(ref.invoice_case)
    for i, row in enumerate(df.itertuples(index=False)):
        msgs = messages[i]
        if row.activity is None:
            msgs.append("unknown_activity")
            reject[i] = True
        if row.case_id is None:
            msgs.append("missing_case_id")
            reject[i] = True
        elif row.invoice_id is not None and row.invoice_id not in known_invoices:
            msgs.append("unknown_invoice_reference")
        quality = TimestampQuality(row.timestamp_quality)
        ts = row.event_timestamp
        if quality in MINEABLE_TIMESTAMP_QUALITIES:
            if pd.isna(ts):
                msgs.append("missing_timestamp")
                reject[i] = True
            else:
                if ts < pd.Timestamp(cfg.earliest_valid):
                    msgs.append("timestamp_before_valid_range")
                    reject[i] = True
                if upper_snapshot is not None and ts > pd.Timestamp(upper_snapshot):
                    msgs.append("timestamp_after_snapshot")
        else:
            msgs.append(f"timestamp_not_precise:{quality.value}")
        if row.outcome not in OUTCOMES:
            msgs.append("unknown_outcome")
        if row.exception_category is not None and row.exception_category not in EXCEPTION_CATEGORIES:
            msgs.append("unknown_exception_category")
        if row.confidence < cfg.reject_confidence:
            msgs.append("confidence_below_rejection_threshold")
            reject[i] = True
        elif row.confidence < cfg.min_confidence:
            msgs.append("low_confidence")

    df["messages"] = messages
    df["status"] = status
    df["reject"] = reject
    df["duplicate_of_event_id"] = None
    _mark_duplicates(df, cfg)
    _mark_order_warnings(df)

    for i in range(len(df)):
        if df.at[i, "reject"]:
            df.at[i, "status"] = ValidationStatus.REJECTED.value
        elif df.at[i, "duplicate_of_event_id"] is not None:
            df.at[i, "status"] = ValidationStatus.DUPLICATE_CANDIDATE.value
        elif df.at[i, "messages"]:
            df.at[i, "status"] = ValidationStatus.ACCEPTED_WITH_WARNINGS.value
    return _finalise(df, cfg)


def _mark_duplicates(df: pd.DataFrame, cfg: ValidationConfig) -> None:
    """Flag duplicate candidates within each case (never across cases, never deleted).

    Precise events: same business event (``same_business_event``) within ``duplicate_window_minutes``.
    Date-only events: an equivalent precise event on the same calendar date.
    Upper-bound events: an equivalent precise event in the 30 days up to the bound.
    The event with the lower source priority (operational first), then the earlier time, then the
    smaller id, is kept as the primary.
    """
    window = pd.Timedelta(minutes=cfg.duplicate_window_minutes)
    candidates = df[(df["case_id"].notna()) & (~df["reject"])]
    for _, group in candidates.groupby("case_id", sort=True):
        g = group.assign(_ts=group["event_timestamp"]).sort_values(
            ["source_priority", "_ts", "event_id"], na_position="last")
        primaries: list[tuple[int, str, pd.Timestamp | None, str]] = []  # (index, activity, ts, quality)
        for idx, row in g.iterrows():
            quality = TimestampQuality(row["timestamp_quality"])
            match: str | None = None
            for p_idx, p_act, p_ts, _p_quality in primaries:
                if not same_business_event(row["activity"] or "", p_act or "") or p_ts is None:
                    continue
                if quality in MINEABLE_TIMESTAMP_QUALITIES and not pd.isna(row["event_timestamp"]):
                    same = abs(row["event_timestamp"] - p_ts) <= window
                    exact_same_source = (row["source_type"] == df.at[p_idx, "source_type"]
                                         and row["event_timestamp"] == p_ts)
                    if same and (row["source_type"] != df.at[p_idx, "source_type"] or exact_same_source):
                        match = df.at[p_idx, "event_id"]
                elif quality is TimestampQuality.EXPLICIT_DATE and row["event_date"] is not None:
                    if p_ts.date() == pd.Timestamp(row["event_date"]).date():
                        match = df.at[p_idx, "event_id"]
                elif quality is TimestampQuality.UPPER_BOUND and not pd.isna(row["timestamp_upper_bound"]):
                    bound = row["timestamp_upper_bound"]
                    if bound - pd.Timedelta(days=30) <= p_ts <= bound + window:
                        match = df.at[p_idx, "event_id"]
                if match:
                    break
            if match:
                df.at[idx, "duplicate_of_event_id"] = match
                df.at[idx, "messages"] = [*df.at[idx, "messages"], "duplicate_candidate"]
            elif quality in MINEABLE_TIMESTAMP_QUALITIES and not pd.isna(row["event_timestamp"]):
                primaries.append((idx, row["activity"], row["event_timestamp"], quality.value))


def _mark_order_warnings(df: pd.DataFrame) -> None:
    """Warn on precise events dated before the first recorded 'Invoice received' of their case."""
    received = (df[(df["activity"] == "Invoice received") & (df["source_type"] == SourceType.PROCESS_EVENT.value)]
                .groupby("case_id")["event_timestamp"].min())
    for idx, row in df[df["case_id"].notna() & df["event_timestamp"].notna()].iterrows():
        first = received.get(row["case_id"])
        if first is not None and row["event_timestamp"] < first - timedelta(hours=2) and row["activity"] != "Invoice received":
            df.at[idx, "messages"] = [*df.at[idx, "messages"], "before_case_start"]


def _finalise(df: pd.DataFrame, cfg: ValidationConfig | None = None) -> pd.DataFrame:
    cfg = cfg or ValidationConfig()
    df = df.copy()
    df["validation_status"] = df.get("status")
    df["validation_messages"] = df["messages"].map(lambda m: "; ".join(dict.fromkeys(m)) if m else None)
    df["performer_type"] = df["employee_role"].map(_performer_type)
    precise = df["timestamp_quality"].isin([q.value for q in MINEABLE_TIMESTAMP_QUALITIES])
    df["include_in_mining"] = (
        df["validation_status"].isin([ValidationStatus.ACCEPTED.value, ValidationStatus.ACCEPTED_WITH_WARNINGS.value])
        & df["case_id"].notna() & precise & df["event_timestamp"].notna() & (df["confidence"] >= cfg.min_confidence)
    )
    df["event_date"] = pd.to_datetime(df["event_date"]).dt.date
    df["event_date"] = df["event_date"].where(df["event_date"].notna(), None)
    out = df[list(EVENT_LOG_COLUMNS)].sort_values(
        ["case_id", "event_timestamp", "source_priority", "event_id"], na_position="last").reset_index(drop=True)
    return out
