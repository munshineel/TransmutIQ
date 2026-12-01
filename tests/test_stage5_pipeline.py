"""Stage 5: batch processing, outputs (JSON/CSV/report/DuckDB), CLI and synthetic samples."""

from __future__ import annotations

import base64
import csv
import json
import re
import shutil
import zlib
from pathlib import Path

import duckdb
import pytest

from tests.stage5_support import OCR, SAMPLES, expectations, field_mismatches, processor, run_cli
from transmutiq.document_intelligence.models import ExtractedInvoiceDocument, ProcessingStatus
from transmutiq.document_intelligence.processing_pipeline import discover_documents, process_batch

EXTRACTED = {"completed", "completed_with_warnings"}


def test_every_sample_reaches_its_expected_outcome(stage5_batch) -> None:
    by_path = {d.metadata.relative_path: d for d in stage5_batch.documents}
    exp = expectations()
    assert set(by_path) == {e["file"] for e in exp}  # README.md is not discovered as an input
    for e in exp:
        doc = by_path[e["file"]]
        status = doc.metadata.processing_status.value
        wanted = e["expected"]
        if wanted.get("status") in ("rejected", "unsupported"):
            assert status == wanted["status"], (e["file"], status)
            continue
        if e["kind"] == "scanned_pdf" and not OCR.available:
            assert status == "ocr_unavailable", e["file"]
            continue
        assert status in EXTRACTED, (e["file"], status, doc.metadata.messages)
        assert doc.metadata.detected_format.value == wanted["format"], e["file"]
        skip = ("supplier.name",) if e["kind"] == "scanned_pdf" else ()
        if "discrepancy_field" not in wanted:
            assert field_mismatches(doc, wanted, skip=skip) == [], e["file"]


def test_batch_continues_after_individual_failures(tmp_path: Path) -> None:
    for name in ("digital_de_classic.pdf", "xrechnung_ubl_de.xml"):
        shutil.copy(SAMPLES / name, tmp_path / name)
    (tmp_path / "broken.pdf").write_bytes(b"%PDF-1.4\n garbage")
    (tmp_path / "empty.xml").write_bytes(b"")
    batch = process_batch(tmp_path, processor())
    statuses = {d.metadata.filename: d.metadata.processing_status for d in batch.documents}
    assert statuses == {"broken.pdf": ProcessingStatus.REJECTED, "empty.xml": ProcessingStatus.REJECTED,
                        "digital_de_classic.pdf": ProcessingStatus.COMPLETED,
                        "xrechnung_ubl_de.xml": ProcessingStatus.COMPLETED}


def test_unexpected_errors_are_contained(monkeypatch: pytest.MonkeyPatch) -> None:
    from transmutiq.document_intelligence import processing_pipeline

    def boom(*_a, **_k):  # type: ignore[no-untyped-def]
        raise RuntimeError("simulated parser crash")

    monkeypatch.setattr(processing_pipeline, "extract_from_xml", boom)
    doc = processor().process_file(SAMPLES / "xrechnung_ubl_de.xml")
    assert doc.metadata.processing_status is ProcessingStatus.FAILED
    assert "simulated parser crash" in doc.metadata.messages[-1]


def test_document_selection_and_discovery() -> None:
    xml_only = discover_documents(SAMPLES, select=["*.xml"])
    assert xml_only and all(p.suffix == ".xml" for p in xml_only)
    edge = discover_documents(SAMPLES, select=["edge_cases/*"])
    assert edge and all(p.parent.name == "edge_cases" for p in edge)
    top = discover_documents(SAMPLES, recursive=False)
    assert all(p.parent == SAMPLES for p in top) and not any(p.name == "README.md" for p in top)
    with pytest.raises(FileNotFoundError):
        discover_documents(SAMPLES / "missing")


def test_validate_only_mode_does_not_extract() -> None:
    batch = process_batch(SAMPLES, processor(), select=["*.xml", "zugferd_*.pdf", "edge_cases/xxe_attempt.xml"])
    p = processor()
    p.validate_only = True
    batch = process_batch(SAMPLES, p, select=["*.xml", "zugferd_*.pdf", "edge_cases/xxe_attempt.xml"])
    by = {d.metadata.relative_path: d for d in batch.documents}
    assert by["xrechnung_ubl_de.xml"].metadata.processing_status is ProcessingStatus.VALIDATED_ONLY
    assert by["xrechnung_ubl_de.xml"].metadata.schema_validation.startswith("valid:")
    assert by["zugferd_en16931_de.pdf"].metadata.schema_validation.startswith("valid: Factur-X")
    assert by["edge_cases/xxe_attempt.xml"].metadata.processing_status is ProcessingStatus.REJECTED
    assert all(fv.value is None for d in batch.documents for _, fv in d.header_fields())


def test_cli_outputs(stage5_cli_run) -> None:
    run = stage5_cli_run
    assert run.exit_code == 0, run.stdout
    assert "synthetic sample documents" in run.stdout and "no invoice is approved" in run.stdout
    out = run.output_dir
    results = json.loads((out / "extraction_results.json").read_text(encoding="utf-8"))
    assert results["run"]["documents"] == len(expectations()) == len(results["documents"])
    for raw in results["documents"]:
        ExtractedInvoiceDocument.model_validate(raw)  # every saved result validates against the schema
    assert len(list((out / "documents").glob("DOC-*.json"))) == len(expectations())
    for name in ("doc_documents", "doc_fields", "doc_line_items", "doc_tax_breakdown", "doc_validation_findings",
                 "doc_discrepancies", "doc_attachments"):
        path = out / "csv" / f"{name}.csv"
        assert b"\r\n" not in path.read_bytes(), name
        with path.open(encoding="utf-8", newline="") as handle:
            assert next(csv.reader(handle))[0] == "run_id"
    report = (out / "processing_report.md").read_text(encoding="utf-8")
    assert "fictional company NordWerk GmbH" in report and "No invoice was approved" in report
    summary = json.loads((out / "processing_summary.json").read_text(encoding="utf-8"))
    assert summary["by_status"].get("rejected") == 5 and summary["by_status"].get("unsupported") == 3


def test_duckdb_tables_and_views(stage5_cli_run) -> None:
    con = duckdb.connect(str(stage5_cli_run.db_path), read_only=True)
    try:
        tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables "
                                            "WHERE table_schema = 'document_intelligence'").fetchall()}
        assert {"doc_documents", "doc_fields", "doc_line_items", "doc_tax_breakdown", "doc_validation_findings",
                "doc_discrepancies", "doc_attachments", "doc_processing_runs", "doc_extraction_summary",
                "doc_field_coverage", "doc_validation_summary"} <= tables
        assert con.execute("SELECT count(*) FROM document_intelligence.doc_documents").fetchone()[0] == len(expectations())
        gross = con.execute("SELECT gross_amount, typeof(gross_amount) FROM document_intelligence.doc_documents "
                            "WHERE relative_path = 'xrechnung_ubl_de.xml'").fetchone()
        assert gross[1].startswith("DECIMAL")
        schemas = {r[0] for r in con.execute("SELECT DISTINCT table_schema FROM information_schema.tables").fetchall()}
        assert schemas == {"document_intelligence"}  # no Stage 2-4 schema is created or touched
        disc = con.execute("SELECT field FROM document_intelligence.doc_discrepancies WHERE severity = 'warning'").fetchall()
        assert ("invoice.gross_amount",) in disc
    finally:
        con.close()


def test_rerun_is_idempotent_and_preserves_other_schemas(tmp_path: Path) -> None:
    db = tmp_path / "stage5.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE SCHEMA gold; CREATE TABLE gold.fact_invoice AS SELECT 1 AS invoice_key, 'kept' AS note")
    con.close()
    first = run_cli(tmp_path, "--select", "*.xml", "--no-xsd")
    second = run_cli(tmp_path, "--select", "*.xml", "--no-xsd")
    assert first.exit_code == second.exit_code == 0
    con = duckdb.connect(str(db), read_only=True)
    try:
        assert con.execute("SELECT note FROM gold.fact_invoice").fetchall() == [("kept",)]
        n_docs = con.execute("SELECT count(*) FROM document_intelligence.doc_documents").fetchone()[0]
        assert n_docs == len(discover_documents(SAMPLES, select=["*.xml"]))
        assert con.execute("SELECT count(*) FROM document_intelligence.doc_processing_runs").fetchone()[0] == 2
    finally:
        con.close()


def test_cli_argument_errors_and_ocr_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from transmutiq.document_intelligence.cli import main

    assert main(["--check-ocr"]) == 0 and "OCR available" in capsys.readouterr().out
    assert main(["--input-dir", str(tmp_path / "nope"), "--output-dir", str(tmp_path / "o"), "--no-db"]) == 2
    assert main(["--reference-date", "31.12.2026", "--no-db"]) == 2


def test_samples_are_synthetic_small_and_documented() -> None:
    files = [p for p in SAMPLES.rglob("*") if p.is_file()]
    assert sum(p.stat().st_size for p in files) < 1_000_000
    readme = (SAMPLES / "README.md").read_text(encoding="utf-8")
    assert "synthetic" in readme.lower() and "fictional" in readme.lower()


def test_processed_samples_carry_a_synthetic_notice(stage5_batch) -> None:
    for doc in stage5_batch.documents:
        if doc.metadata.processing_status.value in EXTRACTED:
            assert doc.metadata.synthetic_notice, doc.metadata.relative_path


_PDF_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\n?endstream", re.S)


def _pdf_canonical(pdf: bytes) -> tuple[list[bytes], bytes]:
    """Decompressed content streams plus the PDF text outside them, with byte lengths and offsets removed."""
    streams = []
    for m in _PDF_STREAM.finditer(pdf):
        data = m.group(1).strip()
        if data.endswith(b"~>"):
            data = base64.a85decode(data[:-2])
        streams.append(zlib.decompress(data))
    skeleton = _PDF_STREAM.sub(b"stream", pdf)
    skeleton = re.sub(rb"/Length \d+", b"/Length N", skeleton)
    skeleton = re.sub(rb"(?s)xref.*", b"", skeleton)  # cross-reference offsets depend on the stream lengths
    return streams, skeleton


def test_sample_generation_is_reproducible(tmp_path: Path) -> None:
    pytest.importorskip("reportlab")
    from tests.stage5_support import ROOT
    from transmutiq.document_intelligence.samples import generate_samples

    manifest = generate_samples(ROOT / "data" / "raw", tmp_path / "s", tmp_path / "exp.json")
    assert json.loads((tmp_path / "exp.json").read_text(encoding="utf-8"))["samples"] == expectations()
    for name in ("xrechnung_ubl_de.xml", "xrechnung_cii_de.xml", "digital_de_classic.pdf", "digital_en_modern.pdf"):
        got, committed = (tmp_path / "s" / name).read_bytes(), (SAMPLES / name).read_bytes()
        if name.endswith(".pdf") and got != committed:
            # zlib builds (e.g. zlib vs zlib-ng) may compress identical content to different bytes; then the
            # decompressed content streams and the PDF structure outside the streams must still be identical
            canonical = _pdf_canonical(got)
            assert canonical[0] and canonical == _pdf_canonical(committed), name
        else:
            assert got == committed, name
    assert len(manifest) == len(expectations())
