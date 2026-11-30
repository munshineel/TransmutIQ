"""Stage 5 ground-truth protection: document processing never reads, loads or exports evaluation labels.

The sample expectations file (tests/fixtures/...) is test-only data as well: the pipeline must never open it.
"""

from __future__ import annotations

import builtins
import io
import json
import re
import shutil
from pathlib import Path

import duckdb
import pytest

from tests.stage2_support import GROUND_TRUTH
from tests.stage5_support import EXPECTATIONS, ROOT, SAMPLES, processor
from transmutiq.config.data_access import (
    EVALUATION_ONLY_DIRNAME,
    EVALUATION_ONLY_TABLES,
    LABEL_COLUMN_NAMES,
    ProtectedDataAccessError,
)
from transmutiq.document_intelligence.processing_pipeline import process_batch

PACKAGE = ROOT / "src" / "transmutiq" / "document_intelligence"
#: "label" is also a plain word (field labels on an invoice); every other label name must not appear at all.
SPECIFIC_LABEL_NAMES = (LABEL_COLUMN_NAMES | EVALUATION_ONLY_TABLES | {EVALUATION_ONLY_DIRNAME}) - {"label"}
GT_ID = re.compile(r"\bGT-\d{5}\b")


def test_stage5_code_and_sql_never_name_label_data() -> None:
    files = (list(PACKAGE.glob("*.py")) + list((ROOT / "sql" / "document_intelligence").glob("*.sql"))
             + [ROOT / "scripts" / "process_invoice_documents.py", ROOT / "scripts" / "generate_invoice_samples.py"])
    assert len(files) > 10
    for path in files:
        text = path.read_text(encoding="utf-8")
        hits = [n for n in SPECIFIC_LABEL_NAMES if re.search(rf"\b{re.escape(n)}\b", text)]
        assert not hits, (path.name, hits)
        assert not GT_ID.search(text), path.name


def test_input_inside_label_directory_is_refused(tmp_path: Path) -> None:
    labels = tmp_path / "data" / EVALUATION_ONLY_DIRNAME
    labels.mkdir(parents=True)
    shutil.copy(SAMPLES / "xrechnung_ubl_de.xml", labels / "invoice.xml")
    with pytest.raises(ProtectedDataAccessError):
        process_batch(labels, processor())
    with pytest.raises(ProtectedDataAccessError):
        processor().process_file(labels / "invoice.xml", root=labels)


def test_protected_directory_is_refused(tmp_path: Path) -> None:
    protected = tmp_path / "secret"
    protected.mkdir()
    shutil.copy(SAMPLES / "xrechnung_ubl_de.xml", protected / "invoice.xml")
    proc = processor()
    proc.protected_dirs = (protected,)
    with pytest.raises(ProtectedDataAccessError):
        process_batch(protected, proc)


def test_batch_never_opens_label_files_or_expectations(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    real_open, real_io_open = builtins.open, io.open

    def spy(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(file, str | Path):
            opened.append(str(Path(file).resolve()))
        return real_open(file, *args, **kwargs)

    def spy_io(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(file, str | Path):
            opened.append(str(Path(file).resolve()))
        return real_io_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy_io)
    batch = process_batch(SAMPLES, processor(), select=["*.xml", "digital_*.pdf"])
    monkeypatch.undo()
    assert batch.documents
    assert any(p.startswith(str(SAMPLES.resolve())) for p in opened)  # the spy saw the sample reads
    gt_root, expectations = str(GROUND_TRUTH.resolve()), str(EXPECTATIONS.resolve())
    assert not [p for p in opened if p.startswith(gt_root) or p == expectations]


def test_outputs_and_duckdb_carry_no_labels(stage5_cli_run) -> None:
    assert stage5_cli_run.exit_code == 0
    for path in stage5_cli_run.output_dir.rglob("*"):
        if path.is_file() and path.suffix in (".csv", ".json", ".md"):
            text = path.read_text(encoding="utf-8")
            assert not GT_ID.search(text), path
            assert EVALUATION_ONLY_DIRNAME not in text, path
    summary = json.loads((stage5_cli_run.output_dir / "processing_summary.json").read_text(encoding="utf-8"))
    assert summary
    con = duckdb.connect(str(stage5_cli_run.db_path), read_only=True)
    try:
        cols = con.execute("SELECT table_name, column_name FROM information_schema.columns "
                           "WHERE table_schema = 'document_intelligence'").fetchall()
        assert cols
        assert not {c.lower() for _, c in cols} & LABEL_COLUMN_NAMES
        assert not {t.lower() for t, _ in cols} & EVALUATION_ONLY_TABLES
    finally:
        con.close()


def test_stage5_documentation_exists() -> None:
    for rel in ("docs/architecture/STAGE_5_DOCUMENT_INTELLIGENCE.md",
                "docs/methodology/INVOICE_EXTRACTION_METHODOLOGY.md", "data/invoices/stage5_samples/README.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "synthetic" in text.lower() or "Stage 5" in text, rel
