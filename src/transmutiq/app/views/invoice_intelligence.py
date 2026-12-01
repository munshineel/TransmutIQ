"""Page 4 — Invoice Intelligence (Stage 5): browse invoices, upload or pick a sample, run extraction, inspect fields,
confidence, provenance, validation findings and discrepancies, download the result. Nothing is approved."""

from __future__ import annotations

import hashlib

import pandas as pd
import streamlit as st

from transmutiq.app import theme
from transmutiq.app.components import charts
from transmutiq.app.components.layout import (
    badge,
    empty_state,
    fmt_number,
    footer,
    kpi_row,
    page_header,
    section,
    table,
)
from transmutiq.app.services import document_service as docs
from transmutiq.app.services.export_service import frame_to_csv_bytes
from transmutiq.app.state import AppContext, q

STATUS_TONE = {"completed": "good", "completed_with_warnings": "warn", "rejected": "bad", "unsupported": "bad",
               "failed": "bad", "ocr_unavailable": "warn"}


def render(ctx: AppContext) -> None:
    page_header("Invoice Intelligence", "Format detection and structured extraction for XRechnung, ZUGFeRD/Factur-X, "
                "digital PDF and scanned PDF invoices (Stage 5).", eyebrow="Automate",
                meta="Deterministic parsing first · LLM off · nothing is approved")
    tabs = st.tabs(["Process a document", "Invoice records", "Stage 5 batch results"])
    with tabs[0]:
        _process_tab(ctx)
    with tabs[1]:
        _records_tab(ctx)
    with tabs[2]:
        _batch_tab(ctx)
    footer()


def _process_tab(ctx: AppContext) -> None:
    c1, c2 = st.columns([1.3, 1])
    with c1:
        upload = st.file_uploader("Upload an invoice (XML or PDF, max 20 MiB)", type=["xml", "pdf"],
                                  key="ii_upload", help="Processed in memory; uploads are not stored.")
    with c2:
        samples = docs.list_samples(ctx.project_root)
        sample = st.selectbox("…or choose a synthetic sample", ["(none)"] + [p.name for p in samples], key="ii_sample")
        ocr = st.radio("OCR for scans", ["auto", "off"], horizontal=True, key="ii_ocr",
                       help="auto uses Tesseract if installed (deu+eng)")
    name, data = None, None
    if upload is not None:
        name, data = upload.name, upload.getvalue()
    elif sample != "(none)":
        path = next(p for p in samples if p.name == sample)
        name, data = path.name, path.read_bytes()
    run = st.button("Run extraction", type="primary", disabled=data is None, key="ii_run")
    if run and data is not None:
        digest = hashlib.sha256(data).hexdigest()
        with st.spinner("Detecting format and extracting fields…"):
            try:
                doc = docs.process_upload(name, data, ocr_mode=ocr)
                st.session_state["ii_result"] = {"digest": digest, "name": name, "doc": doc}
            except docs.UploadRejected as exc:
                st.session_state.pop("ii_result", None)
                st.error(f"File rejected: {exc}")
    res = st.session_state.get("ii_result")
    if not res:
        empty_state("Upload an invoice or choose a sample, then press **Run extraction**.")
        return
    doc = res["doc"]
    md = doc.metadata
    status = md.processing_status.value
    conf = doc.confidence
    kpi_row([
        {"label": "Document", "value": res["name"][:28], "note": f"{md.size_bytes:,} bytes · SHA-256 {md.sha256[:10]}…"},
        {"label": "Detected format", "value": md.detected_format.value, "note": md.profile or md.xml_syntax.value},
        {"label": "Extraction method", "value": md.extraction_method.value,
         "note": f"OCR attempted: {doc.ocr.attempted}" + (f" · word conf. {doc.ocr.mean_word_confidence:.0f}"
                                                          if doc.ocr.mean_word_confidence else "")},
        {"label": "Processing status", "value": status, "tone": STATUS_TONE.get(status, ""),
         "note": f"{len(doc.validation_findings)} findings · {len(doc.discrepancies)} discrepancies"},
        {"label": "Document confidence", "value": f"{conf.score:.2f}" if conf else "—",
         "note": conf.label if conf else ""},
    ])
    for msg in md.messages[:5]:
        st.caption(f"ℹ️ {msg}")
    if md.security_flags:
        st.warning("Security flags: " + ", ".join(md.security_flags))
    if md.synthetic_notice:
        st.caption(md.synthetic_notice)
    fields = docs.fields_frame(doc)
    section("Extracted fields with confidence and provenance")
    show_missing = st.toggle("Show missing fields", value=False, key="ii_missing")
    shown = fields if show_missing else fields[fields.status != "missing"]
    table(shown, column_config={"confidence": st.column_config.ProgressColumn("confidence", min_value=0.0,
                                                                                max_value=1.0, format="%.2f")})
    c3, c4 = st.columns(2)
    with c3:
        section("Validation results")
        f = docs.findings_frame(doc)
        table(f) if not f.empty else st.success("No validation findings.")
    with c4:
        section("Discrepancies between methods")
        d = docs.discrepancies_frame(doc)
        table(d) if not d.empty else st.success("No discrepancies — values agree.")
    li = docs.line_items_frame(doc)
    with st.expander(f"Line items ({len(li)})"):
        table(li)
    st.markdown(badge("ok", "Not approved") + " Extraction only — approval decisions belong to the exception agent and "
                "a human reviewer.", unsafe_allow_html=True)
    c5, c6 = st.columns(2)
    c5.download_button("Download extraction (JSON)", docs.to_json(doc).encode("utf-8"),
                       file_name=f"{md.document_id}.json", mime="application/json", key="ii_dl_json")
    c6.download_button("Download fields (CSV)", frame_to_csv_bytes(fields), file_name=f"{md.document_id}_fields.csv",
                       mime="text/csv", key="ii_dl_csv")


def _records_tab(ctx: AppContext) -> None:
    inv = q(ctx, "ii_invoices")
    if inv is None:
        empty_state("Invoice records are missing.", "Run the Stage 2 pipeline.")
        return
    c1, c2, c3, c4 = st.columns([1.4, 1.2, 1.2, 1])
    search = c1.text_input("Search invoice number / ID", key="ii_search")
    sup = c2.multiselect("Supplier", sorted(inv.supplier_name.dropna().unique()), key="ii_sup")
    stat = c3.multiselect("Processing status", sorted(inv.processing_status.unique()), key="ii_stat")
    fmt = c4.multiselect("Format", sorted(inv.invoice_format.unique()), key="ii_fmt")
    f = inv
    if search:
        s = search.strip().lower()
        f = f[f.invoice_number.str.lower().str.contains(s, regex=False) | f.invoice_id.str.lower().str.contains(s, regex=False)]
    if sup:
        f = f[f.supplier_name.isin(sup)]
    if stat:
        f = f[f.processing_status.isin(stat)]
    if fmt:
        f = f[f.invoice_format.isin(fmt)]
    st.caption(f"{len(f)} of {len(inv)} invoices")
    table(f, height=420)
    st.download_button("Download filtered invoices (CSV)", frame_to_csv_bytes(f), "invoices_filtered.csv", "text/csv",
                       key="ii_dl_inv")
    by_fmt = inv.groupby("invoice_format", as_index=False).size().rename(columns={"size": "invoices"})
    charts.show(charts.donut(by_fmt, "invoice_format", "invoices", title="Incoming invoice formats (all invoices)"))


def _batch_tab(ctx: AppContext) -> None:
    d = q(ctx, "ii_documents")
    if d is None or d.empty:
        empty_state("No Stage 5 batch results.", "Run `python scripts/process_invoice_documents.py`.")
        return
    done = d.processing_status.isin(["completed", "completed_with_warnings"]).sum()
    kpi_row([
        {"label": "Documents processed", "value": str(len(d)), "basis": "measured"},
        {"label": "Extracted", "value": str(int(done)), "basis": "measured", "tone": "good"},
        {"label": "Rejected / unsupported", "value": str(int(len(d) - done)), "basis": "measured", "tone": "warn",
         "note": "edge cases: corrupt, encrypted, empty, unsupported"},
        {"label": "Avg. confidence (extracted)",
         "value": fmt_number(d.loc[d.processing_status.str.startswith("completed"), "confidence_score"].mean(), 2),
         "basis": "measured"},
    ])
    by = d.groupby(["detected_format", "processing_status"], as_index=False).size().rename(columns={"size": "docs"})
    charts.show(charts.bar(by, "detected_format", "docs", color="processing_status",
                           title="Stage 5 sample batch by format and outcome",
                           color_map={"completed": theme.GREEN, "completed_with_warnings": theme.AMBER,
                                      "rejected": theme.RED, "unsupported": theme.GREY},
                           labels={"detected_format": "", "docs": "Documents"}))
    table(d, height=360)
    _ = pd
