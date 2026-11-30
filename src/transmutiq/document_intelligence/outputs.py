"""Stage 5 outputs: per-document JSON, CSV tables, a Markdown report and DuckDB tables.

DuckDB integration uses the dedicated schema ``document_intelligence`` (never bronze, silver,
gold, discovery or prioritization), so Stage 2-4 datasets are untouched. Rows are replaced per
``document_id`` (re-processing a file is idempotent); every run is logged in
``doc_processing_runs``. Summary views are built by SQL in ``sql/document_intelligence/``.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from transmutiq.document_intelligence.models import ExtractedInvoiceDocument, Severity
from transmutiq.document_intelligence.processing_pipeline import BatchResult

SCHEMA = "document_intelligence"

DOCUMENT_COLUMNS = [
    "run_id", "document_id", "filename", "relative_path", "file_extension", "size_bytes", "sha256", "detected_format",
    "detected_mime_type", "xml_syntax", "profile", "specification_id", "schema_validation", "language", "page_count",
    "text_characters", "extraction_method", "processing_status", "processing_timestamp", "processing_ms",
    "confidence_score", "confidence_label", "required_fields_present", "validation_errors", "validation_warnings",
    "discrepancies", "invoice_number", "invoice_date", "due_date", "purchase_order_reference", "currency",
    "net_amount", "vat_rate", "vat_amount", "gross_amount", "supplier_name", "supplier_vat_id", "supplier_iban",
    "customer_name", "customer_vat_id", "line_item_count", "tax_rate_count", "ocr_attempted", "ocr_available",
    "ocr_mean_word_confidence", "llm_mode", "llm_called", "security_flags", "synthetic_notice", "messages",
]
FIELD_COLUMNS = ["run_id", "document_id", "field", "value", "value_type", "method", "status", "confidence",
                 "validation_status", "evidence_location", "evidence_page", "evidence_bbox", "evidence_snippet",
                 "ocr_confidence", "alternative_values", "notes"]
LINE_COLUMNS = ["run_id", "document_id", "line_index", "position", "description", "quantity", "unit", "unit_price",
                "net_amount", "vat_rate", "vat_amount", "gross_amount", "vat_category", "derived_fields", "method",
                "confidence", "evidence_location"]
TAX_COLUMNS = ["run_id", "document_id", "row_index", "category_code", "rate", "taxable_amount", "tax_amount",
               "exemption_reason", "method", "confidence"]
FINDING_COLUMNS = ["run_id", "document_id", "finding_index", "code", "severity", "field", "message", "stated_value",
                   "computed_value", "tolerance"]
DISCREPANCY_COLUMNS = ["run_id", "document_id", "discrepancy_index", "field", "primary_method", "primary_value",
                       "other_method", "other_value", "severity", "message", "resolution"]
ATTACHMENT_COLUMNS = ["run_id", "document_id", "filename", "size_bytes", "mime_type", "relationship",
                      "is_invoice_xml", "selected", "note"]


def _s(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "value") and not isinstance(value, str | int | float):
        return value.value
    return value


def document_row(run_id: str, doc: ExtractedInvoiceDocument) -> dict[str, Any]:
    m, conf, inv = doc.metadata, doc.confidence, doc.invoice
    return {
        "run_id": run_id, "document_id": m.document_id, "filename": m.filename, "relative_path": m.relative_path,
        "file_extension": m.file_extension, "size_bytes": m.size_bytes, "sha256": m.sha256,
        "detected_format": m.detected_format.value, "detected_mime_type": m.detected_mime_type,
        "xml_syntax": m.xml_syntax.value, "profile": m.profile, "specification_id": m.specification_id,
        "schema_validation": m.schema_validation, "language": m.language, "page_count": m.page_count,
        "text_characters": m.text_characters, "extraction_method": m.extraction_method.value,
        "processing_status": m.processing_status.value, "processing_timestamp": m.processing_timestamp.isoformat(),
        "processing_ms": m.processing_ms, "confidence_score": conf.score if conf else None,
        "confidence_label": conf.label if conf else None,
        "required_fields_present": conf.required_fields_present if conf else None,
        "validation_errors": sum(1 for f in doc.validation_findings if f.severity is Severity.ERROR),
        "validation_warnings": sum(1 for f in doc.validation_findings if f.severity is Severity.WARNING),
        "discrepancies": len(doc.discrepancies), "invoice_number": inv.invoice_number.value,
        "invoice_date": inv.invoice_date.value, "due_date": inv.due_date.value,
        "purchase_order_reference": inv.purchase_order_reference.value, "currency": inv.currency.value,
        "net_amount": inv.net_amount.value, "vat_rate": inv.vat_rate.value, "vat_amount": inv.vat_amount.value,
        "gross_amount": inv.gross_amount.value, "supplier_name": doc.supplier.name.value,
        "supplier_vat_id": doc.supplier.vat_id.value, "supplier_iban": doc.supplier.iban.value,
        "customer_name": doc.customer.name.value, "customer_vat_id": doc.customer.vat_id.value,
        "line_item_count": len(doc.line_items), "tax_rate_count": len(doc.tax_breakdown),
        "ocr_attempted": doc.ocr.attempted, "ocr_available": doc.ocr.available,
        "ocr_mean_word_confidence": doc.ocr.mean_word_confidence, "llm_mode": doc.llm.mode,
        "llm_called": doc.llm.called, "security_flags": ";".join(m.security_flags),
        "synthetic_notice": m.synthetic_notice, "messages": " | ".join(m.messages)[:2000],
    }


def field_rows(run_id: str, doc: ExtractedInvoiceDocument) -> list[dict[str, Any]]:
    rows = []
    for name, fv in doc.header_fields():
        ev = fv.evidence[0] if fv.evidence else None
        rows.append({
            "run_id": run_id, "document_id": doc.metadata.document_id, "field": name, "value": fv.value,
            "value_type": fv.value_type, "method": fv.method.value, "status": fv.status.value,
            "confidence": fv.confidence, "validation_status": fv.validation_status.value,
            "evidence_location": ev.location if ev else None, "evidence_page": ev.page if ev else None,
            "evidence_bbox": ",".join(str(v) for v in ev.bbox) if ev and ev.bbox else None,
            "evidence_snippet": ev.snippet if ev else None, "ocr_confidence": ev.ocr_confidence if ev else None,
            "alternative_values": " | ".join(f"{a.method.value}={a.value}" for a in fv.alternatives) or None,
            "notes": " | ".join(fv.notes) or None,
        })
    return rows


def _line_rows(run_id: str, doc: ExtractedInvoiceDocument) -> list[dict[str, Any]]:
    return [{"run_id": run_id, "document_id": doc.metadata.document_id, "line_index": i, "position": ln.position,
             "description": ln.description, "quantity": _s(ln.quantity), "unit": ln.unit,
             "unit_price": _s(ln.unit_price.quantize(Decimal("0.000001"), ROUND_HALF_UP)) if ln.unit_price is not None
             else None, "net_amount": _s(ln.net_amount), "vat_rate": _s(ln.vat_rate), "vat_amount": _s(ln.vat_amount),
             "gross_amount": _s(ln.gross_amount), "vat_category": ln.vat_category,
             "derived_fields": ";".join(ln.derived_fields) or None, "method": ln.method.value,
             "confidence": ln.confidence, "evidence_location": ln.evidence[0].location if ln.evidence else None}
            for i, ln in enumerate(doc.line_items, start=1)]


def _tax_rows(run_id: str, doc: ExtractedInvoiceDocument) -> list[dict[str, Any]]:
    return [{"run_id": run_id, "document_id": doc.metadata.document_id, "row_index": i, "category_code": t.category_code,
             "rate": _s(t.rate), "taxable_amount": _s(t.taxable_amount), "tax_amount": _s(t.tax_amount),
             "exemption_reason": t.exemption_reason, "method": t.method.value, "confidence": t.confidence}
            for i, t in enumerate(doc.tax_breakdown, start=1)]


def _finding_rows(run_id: str, doc: ExtractedInvoiceDocument) -> list[dict[str, Any]]:
    return [{"run_id": run_id, "document_id": doc.metadata.document_id, "finding_index": i, "code": f.code,
             "severity": f.severity.value, "field": f.field, "message": f.message, "stated_value": f.stated_value,
             "computed_value": f.computed_value, "tolerance": f.tolerance}
            for i, f in enumerate(doc.validation_findings, start=1)]


def _discrepancy_rows(run_id: str, doc: ExtractedInvoiceDocument) -> list[dict[str, Any]]:
    return [{"run_id": run_id, "document_id": doc.metadata.document_id, "discrepancy_index": i, "field": d.field,
             "primary_method": d.primary_method.value, "primary_value": d.primary_value,
             "other_method": d.other_method.value, "other_value": d.other_value, "severity": d.severity.value,
             "message": d.message, "resolution": d.resolution}
            for i, d in enumerate(doc.discrepancies, start=1)]


def _attachment_rows(run_id: str, doc: ExtractedInvoiceDocument) -> list[dict[str, Any]]:
    return [{"run_id": run_id, "document_id": doc.metadata.document_id, "filename": a.filename,
             "size_bytes": a.size_bytes, "mime_type": a.mime_type, "relationship": a.relationship,
             "is_invoice_xml": a.is_invoice_xml, "selected": a.selected, "note": a.note}
            for a in doc.metadata.embedded_attachments]


def tables(run_id: str, docs: list[ExtractedInvoiceDocument]) -> dict[str, tuple[list[str], list[dict[str, Any]]]]:
    return {
        "doc_documents": (DOCUMENT_COLUMNS, [document_row(run_id, d) for d in docs]),
        "doc_fields": (FIELD_COLUMNS, [r for d in docs for r in field_rows(run_id, d)]),
        "doc_line_items": (LINE_COLUMNS, [r for d in docs for r in _line_rows(run_id, d)]),
        "doc_tax_breakdown": (TAX_COLUMNS, [r for d in docs for r in _tax_rows(run_id, d)]),
        "doc_validation_findings": (FINDING_COLUMNS, [r for d in docs for r in _finding_rows(run_id, d)]),
        "doc_discrepancies": (DISCREPANCY_COLUMNS, [r for d in docs for r in _discrepancy_rows(run_id, d)]),
        "doc_attachments": (ATTACHMENT_COLUMNS, [r for d in docs for r in _attachment_rows(run_id, d)]),
    }


def run_info(run_id: str, batch: BatchResult) -> dict[str, Any]:
    docs = batch.documents
    return {
        "run_id": run_id, "started_at": batch.started_at.isoformat(), "finished_at": batch.finished_at.isoformat(),
        "input_dir": batch.input_dir, "documents": len(docs), "validate_only": batch.validate_only,
        "by_format": dict(Counter(d.metadata.detected_format.value for d in docs)),
        "by_status": dict(Counter(d.metadata.processing_status.value for d in docs)),
        "by_method": dict(Counter(d.metadata.extraction_method.value for d in docs)),
        "validation_errors": sum(1 for d in docs for f in d.validation_findings if f.severity is Severity.ERROR),
        "validation_warnings": sum(1 for d in docs for f in d.validation_findings if f.severity is Severity.WARNING),
        "discrepancies": sum(len(d.discrepancies) for d in docs),
        "ocr_available": batch.ocr.available, "ocr_engine_version": batch.ocr.version, "ocr_message": batch.ocr.message,
        "ocr_documents": sum(1 for d in docs if d.ocr.attempted),
        "llm_mode": batch.llm_mode, "llm_calls": batch.llm_calls,
        "synthetic_data_notice": "All sample documents describe the fictional company NordWerk GmbH (synthetic data).",
    }


def _write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in columns})


def write_files(batch: BatchResult, out_dir: Path, run_id: str) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    docs_dir = out_dir / "documents"
    docs_dir.mkdir(exist_ok=True)
    written: dict[str, Path] = {}
    for doc in batch.documents:
        path = docs_dir / f"{doc.metadata.document_id}.json"
        path.write_text(doc.model_dump_json(indent=2) + "\n", encoding="utf-8")
    info = run_info(run_id, batch)
    combined = {"run": info, "documents": [json.loads(d.model_dump_json()) for d in batch.documents]}
    written["extraction_results"] = out_dir / "extraction_results.json"
    written["extraction_results"].write_text(json.dumps(combined, indent=2, ensure_ascii=False) + "\n",
                                             encoding="utf-8")
    csv_dir = out_dir / "csv"
    csv_dir.mkdir(exist_ok=True)
    for name, (columns, rows) in tables(run_id, batch.documents).items():
        path = csv_dir / f"{name}.csv"
        _write_csv(path, columns, rows)
        written[name] = path
    written["summary"] = out_dir / "processing_summary.json"
    written["summary"].write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    written["report"] = out_dir / "processing_report.md"
    written["report"].write_text(render_report(info, batch.documents), encoding="utf-8")
    return written


def render_report(info: dict[str, Any], docs: list[ExtractedInvoiceDocument]) -> str:
    lines = [
        "# Stage 5 — invoice document processing report", "",
        "> Synthetic data: every sample describes the fictional company NordWerk GmbH. Results show what the",
        "> deterministic extractors found in these documents; they are not results from a real business.", "",
        f"- Run: `{info['run_id']}` ({info['started_at']} to {info['finished_at']})",
        f"- Input: `{info['input_dir']}` — {info['documents']} documents"
        + (" (validation-only run)" if info["validate_only"] else ""),
        f"- OCR: {'available' if info['ocr_available'] else 'not available'} ({info['ocr_engine_version'] or '-'}); "
        f"{info['ocr_documents']} document(s) OCR-processed. {'' if info['ocr_available'] else info['ocr_message']}",
        f"- LLM assistance: mode `{info['llm_mode']}`, {info['llm_calls']} call(s)",
        f"- Validation: {info['validation_errors']} error(s), {info['validation_warnings']} warning(s); "
        f"{info['discrepancies']} discrepanc(ies) between extraction methods", "",
        "## Documents by format and status", "",
        "| Format | Count |", "|---|---:|",
        *[f"| {k} | {v} |" for k, v in sorted(info["by_format"].items())], "",
        "| Status | Count |", "|---|---:|",
        *[f"| {k} | {v} |" for k, v in sorted(info["by_status"].items())], "",
        "## Per document", "",
        "| File | Format | Method | Status | Confidence | Errors | Warnings | Discrepancies |",
        "|---|---|---|---|---|---:|---:|---:|",
    ]
    for d in sorted(docs, key=lambda x: x.metadata.relative_path):
        m, c = d.metadata, d.confidence
        lines.append(f"| `{m.relative_path}` | {m.detected_format.value} | {m.extraction_method.value} | "
                     f"{m.processing_status.value} | {f'{c.label} ({c.score:.2f})' if c else '–'} | "
                     f"{sum(1 for f in d.validation_findings if f.severity is Severity.ERROR)} | "
                     f"{sum(1 for f in d.validation_findings if f.severity is Severity.WARNING)} | {len(d.discrepancies)} |")
    codes = Counter((f.severity.value, f.code) for d in docs for f in d.validation_findings)
    lines += ["", "## Validation findings by code", "", "| Severity | Code | Count |", "|---|---|---:|"]
    lines += [f"| {sev} | {code} | {n} |" for (sev, code), n in sorted(codes.items())]
    disc = [(d.metadata.relative_path, x) for d in docs for x in d.discrepancies]
    lines += ["", "## Discrepancies (both values preserved)", ""]
    lines += [f"- `{path}` [{x.severity.value}] {x.message}" for path, x in disc] or ["- none"]
    rejected = [d for d in docs if d.metadata.processing_status.value in ("rejected", "unsupported", "failed",
                                                                           "ocr_unavailable")]
    lines += ["", "## Not extracted", ""]
    lines += [f"- `{d.metadata.relative_path}` — {d.metadata.processing_status.value}: "
              f"{d.metadata.messages[-1] if d.metadata.messages else ''}" for d in rejected] or ["- none"]
    lines += ["", "No invoice was approved, rejected, matched or paid. Stage 5 extracts and validates only.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# DuckDB
# ---------------------------------------------------------------------------
_DDL = {
    "doc_processing_runs": "run_id VARCHAR PRIMARY KEY, started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ, "
                           "input_dir VARCHAR, documents INTEGER, validate_only BOOLEAN, validation_errors INTEGER, "
                           "validation_warnings INTEGER, discrepancies INTEGER, ocr_available BOOLEAN, "
                           "ocr_engine_version VARCHAR, ocr_documents INTEGER, llm_mode VARCHAR, llm_calls INTEGER, "
                           "summary_json VARCHAR",
    "doc_documents": "run_id VARCHAR, document_id VARCHAR PRIMARY KEY, filename VARCHAR, relative_path VARCHAR, "
                     "file_extension VARCHAR, size_bytes BIGINT, sha256 VARCHAR, detected_format VARCHAR, "
                     "detected_mime_type VARCHAR, xml_syntax VARCHAR, profile VARCHAR, specification_id VARCHAR, "
                     "schema_validation VARCHAR, language VARCHAR, page_count INTEGER, text_characters INTEGER, "
                     "extraction_method VARCHAR, processing_status VARCHAR, processing_timestamp TIMESTAMPTZ, "
                     "processing_ms DOUBLE, confidence_score DOUBLE, confidence_label VARCHAR, "
                     "required_fields_present INTEGER, validation_errors INTEGER, validation_warnings INTEGER, "
                     "discrepancies INTEGER, invoice_number VARCHAR, invoice_date DATE, due_date DATE, "
                     "purchase_order_reference VARCHAR, currency VARCHAR, net_amount DECIMAL(18,2), "
                     "vat_rate DECIMAL(9,4), vat_amount DECIMAL(18,2), gross_amount DECIMAL(18,2), "
                     "supplier_name VARCHAR, supplier_vat_id VARCHAR, supplier_iban VARCHAR, customer_name VARCHAR, "
                     "customer_vat_id VARCHAR, line_item_count INTEGER, tax_rate_count INTEGER, ocr_attempted BOOLEAN, "
                     "ocr_available BOOLEAN, ocr_mean_word_confidence DOUBLE, llm_mode VARCHAR, llm_called BOOLEAN, "
                     "security_flags VARCHAR, synthetic_notice VARCHAR, messages VARCHAR",
    "doc_fields": "run_id VARCHAR, document_id VARCHAR, field VARCHAR, value VARCHAR, value_type VARCHAR, "
                  "method VARCHAR, status VARCHAR, confidence DOUBLE, validation_status VARCHAR, "
                  "evidence_location VARCHAR, evidence_page INTEGER, evidence_bbox VARCHAR, evidence_snippet VARCHAR, "
                  "ocr_confidence DOUBLE, alternative_values VARCHAR, notes VARCHAR",
    "doc_line_items": "run_id VARCHAR, document_id VARCHAR, line_index INTEGER, position VARCHAR, description VARCHAR, "
                      "quantity DECIMAL(18,4), unit VARCHAR, unit_price DECIMAL(20,6), net_amount DECIMAL(18,2), "
                      "vat_rate DECIMAL(9,4), vat_amount DECIMAL(18,2), gross_amount DECIMAL(18,2), "
                      "vat_category VARCHAR, derived_fields VARCHAR, method VARCHAR, confidence DOUBLE, "
                      "evidence_location VARCHAR",
    "doc_tax_breakdown": "run_id VARCHAR, document_id VARCHAR, row_index INTEGER, category_code VARCHAR, "
                         "rate DECIMAL(9,4), taxable_amount DECIMAL(18,2), tax_amount DECIMAL(18,2), "
                         "exemption_reason VARCHAR, method VARCHAR, confidence DOUBLE",
    "doc_validation_findings": "run_id VARCHAR, document_id VARCHAR, finding_index INTEGER, code VARCHAR, "
                               "severity VARCHAR, field VARCHAR, message VARCHAR, stated_value VARCHAR, "
                               "computed_value VARCHAR, tolerance VARCHAR",
    "doc_discrepancies": "run_id VARCHAR, document_id VARCHAR, discrepancy_index INTEGER, field VARCHAR, "
                         "primary_method VARCHAR, primary_value VARCHAR, other_method VARCHAR, other_value VARCHAR, "
                         "severity VARCHAR, message VARCHAR, resolution VARCHAR",
    "doc_attachments": "run_id VARCHAR, document_id VARCHAR, filename VARCHAR, size_bytes BIGINT, mime_type VARCHAR, "
                       "relationship VARCHAR, is_invoice_xml BOOLEAN, selected BOOLEAN, note VARCHAR",
}


def write_duckdb(batch: BatchResult, db_path: Path, run_id: str, sql_dir: Path | None = None) -> dict[str, int]:
    """Upsert the batch into ``document_intelligence.*`` and rebuild the SQL summary views."""
    import duckdb  # noqa: PLC0415

    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        for table, ddl in _DDL.items():
            con.execute(f"CREATE TABLE IF NOT EXISTS {SCHEMA}.{table} ({ddl})")
        ids = [d.metadata.document_id for d in batch.documents]
        info = run_info(run_id, batch)
        con.execute("BEGIN TRANSACTION")
        if ids:
            placeholders = ", ".join("?" for _ in ids)
            for table in _DDL:
                if table != "doc_processing_runs":
                    con.execute(f"DELETE FROM {SCHEMA}.{table} WHERE document_id IN ({placeholders})", ids)
        for table, (columns, rows) in tables(run_id, batch.documents).items():
            if not rows:
                continue
            sql = (f"INSERT INTO {SCHEMA}.{table} ({', '.join(columns)}) "
                   f"VALUES ({', '.join('?' for _ in columns)})")
            con.executemany(sql, [[row.get(c) for c in columns] for row in rows])
        con.execute(f"DELETE FROM {SCHEMA}.doc_processing_runs WHERE run_id = ?", [run_id])
        con.execute(f"INSERT INTO {SCHEMA}.doc_processing_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            run_id, batch.started_at, batch.finished_at, batch.input_dir, len(batch.documents), batch.validate_only,
            info["validation_errors"], info["validation_warnings"], info["discrepancies"], info["ocr_available"],
            info["ocr_engine_version"], info["ocr_documents"], info["llm_mode"], info["llm_calls"],
            json.dumps(info, ensure_ascii=False)])
        con.execute("COMMIT")
        for path in sorted((sql_dir or Path()).glob("*.sql")) if sql_dir else []:
            con.execute(path.read_text(encoding="utf-8"))
        counts = {t: con.execute(f"SELECT count(*) FROM {SCHEMA}.{t}").fetchone()[0] for t in _DDL}  # type: ignore[index]
    except Exception:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        con.close()
    return counts
