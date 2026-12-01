"""Stage 1 export (CSV / Parquet), ground-truth separation on disk, CLI and committed dataset."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from transmutiq.data_generation.stage1.cli import main
from transmutiq.data_generation.stage1.config import SMALL_PROFILE, GenerationConfig
from transmutiq.data_generation.stage1.export import (
    PARQUET_AVAILABLE,
    GroundTruthAccessError,
    load_dataset,
    load_ground_truth,
    load_operational,
    write_dataset,
)
from transmutiq.data_generation.stage1.generator import generate_dataset
from transmutiq.data_generation.stage1.models import (
    GROUND_TRUTH_ENTITIES,
    OPERATIONAL_ENTITIES,
    Stage1Dataset,
)

ROOT = Path(__file__).resolve().parents[1]
SMALL = GenerationConfig(**SMALL_PROFILE)


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory, stage1_small: Stage1Dataset) -> Path:
    out = tmp_path_factory.mktemp("stage1")
    write_dataset(stage1_small, out, SMALL, ("csv", "parquet"), {"status": "PASS"}, "# report\n", "test")
    return out


# --- G. export ---------------------------------------------------------------------------------
def test_csv_round_trip(written: Path, stage1_small: Stage1Dataset) -> None:
    assert load_dataset(written, "csv").model_dump() == stage1_small.model_dump()


@pytest.mark.skipif(not PARQUET_AVAILABLE, reason="pyarrow not installed")
def test_parquet_round_trip(written: Path, stage1_small: Stage1Dataset) -> None:
    assert load_dataset(written, "parquet").model_dump() == stage1_small.model_dump()


@pytest.mark.skipif(not PARQUET_AVAILABLE, reason="pyarrow not installed")
def test_parquet_readable_with_pandas(written: Path, stage1_small: Stage1Dataset) -> None:
    import pandas as pd

    df = pd.read_parquet(written / "raw" / "invoices" / "invoices.parquet")
    assert len(df) == len(stage1_small.invoices)
    assert df["invoice_id"].iloc[0] == stage1_small.invoices[0].invoice_id


def test_german_characters_survive(written: Path, stage1_small: Stage1Dataset) -> None:
    text = (written / "raw" / "emails" / "emails.csv").read_text(encoding="utf-8")
    assert any(ch in text for ch in "äöüß")
    names = {s.legal_name for s in stage1_small.suppliers}
    reloaded = {s.legal_name for s in load_operational(written)["suppliers"]}
    assert names == reloaded and any(re.search("[äöüÄÖÜß]", n) for n in names | {
        e.body for e in stage1_small.emails})


def test_manifest_describes_files(written: Path, stage1_small: Stage1Dataset) -> None:
    manifest = json.loads((written / "raw" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True and manifest["seed"] == SMALL.seed
    assert manifest["record_counts"] == stage1_small.operational_counts()
    assert manifest["configuration"]["invoices"] == SMALL.invoices
    for _name, entry in manifest["tables"].items():
        assert (written / entry["files"]["csv"]["path"]).is_file()
        assert [c["name"] for c in entry["schema"]][0] == csv.DictReader(
            (written / entry["files"]["csv"]["path"]).open(encoding="utf-8")).fieldnames[0]
    assert "generated_at" not in json.dumps(manifest)  # nondeterministic data lives elsewhere
    assert (written / "ground_truth" / "generation_metadata" / "run_metadata.json").is_file()


# --- ground-truth separation on disk --------------------------------------------------------------
def test_ground_truth_physically_separated(written: Path) -> None:
    raw_files = {p.name for p in (written / "raw").rglob("*") if p.is_file()}
    assert not any(name.startswith(("planted_errors", "communication_links")) for name in raw_files)
    assert {p.name for p in (written / "raw").iterdir() if p.is_dir()} == set(OPERATIONAL_ENTITIES)
    for name in GROUND_TRUTH_ENTITIES:
        assert (written / "ground_truth" / name / f"{name}.csv").is_file()


def test_operational_files_contain_no_labels(written: Path, stage1_small: Stage1Dataset) -> None:
    gt_ids = {g.gt_id for g in stage1_small.planted_errors}
    for path in (written / "raw").rglob("*.csv"):
        text = path.read_text(encoding="utf-8")
        header = text.splitlines()[0].lower()
        assert not re.search(r"error_category|planted|ground_truth|gt_id|injection", header), path
        assert not any(gt in text for gt in gt_ids), path
        assert "ground truth" not in text.lower() and "planted" not in text.lower(), path


def test_operational_loader_refuses_ground_truth(written: Path) -> None:
    with pytest.raises(GroundTruthAccessError):
        load_operational(written / "ground_truth")
    ops = load_operational(written)
    assert set(ops) == set(OPERATIONAL_ENTITIES)  # no ground-truth tables in the operational load
    assert set(load_ground_truth(written)) == set(GROUND_TRUTH_ENTITIES)


def test_downstream_packages_do_not_reference_ground_truth() -> None:
    """Only the generator (and config path helpers) may know where ground truth lives."""
    allowed = {"data_generation", "config"}
    offenders = []
    for path in (ROOT / "src" / "transmutiq").rglob("*.py"):
        rel = path.relative_to(ROOT / "src" / "transmutiq")
        if rel.parts[0] in allowed:
            continue
        if re.search(r"ground_truth|planted_errors|load_ground_truth", path.read_text(encoding="utf-8")):
            offenders.append(str(rel))
    assert offenders == []


# --- F. CLI ------------------------------------------------------------------------------------------
def test_cli_default_generation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--output-dir", str(tmp_path), "--formats", "csv", "--sample-documents", "4"]) == 0
    out = capsys.readouterr().out
    assert "FICTIONAL" in out and "PASS" in out
    manifest = json.loads((tmp_path / "raw" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["record_counts"]["invoices"] == GenerationConfig().invoices
    report = json.loads((tmp_path / "ground_truth" / "quality_reports" / "quality_report.json").read_text("utf-8"))
    assert report["status"] == "PASS"
    assert (tmp_path / "ground_truth" / "quality_reports" / "quality_report.md").is_file()
    samples = list((tmp_path / "invoices" / "stage1_samples").glob("INV-*.json"))
    assert len(samples) == 4


def test_cli_custom_sizes_and_output_dir(tmp_path: Path) -> None:
    out = tmp_path / "custom"
    args = ["--profile", "small", "--seed", "11", "--suppliers", "35", "--invoices", "180",
            "--purchase-orders", "60", "--goods-receipts", "55", "--output-dir", str(out), "--sample-documents", "0"]
    assert main(args) == 0
    counts = json.loads((out / "raw" / "manifest.json").read_text(encoding="utf-8"))["record_counts"]
    assert (counts["suppliers"], counts["invoices"], counts["purchase_orders"], counts["goods_receipts"]) == (
        35, 180, 60, 55)
    assert not (out / "invoices").exists()


@pytest.mark.parametrize("args,message", [
    (["--invoices", "-3"], "non-negative"),
    (["--invoices", "abc"], "whole number"),
    (["--start-date", "2025-13-01"], "YYYY-MM-DD"),
])
def test_cli_rejects_malformed_arguments(args: list[str], message: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("args,message", [
    (["--goods-receipts", "5"], "goods_receipts"),
    (["--invoices", "41"], "invoices"),
    (["--formats", "xlsx"], "unsupported format"),
])
def test_cli_rejects_invalid_settings(args: list[str], message: str, tmp_path: Path,
                                      capsys: pytest.CaptureFixture[str]) -> None:
    assert main([*args, "--output-dir", str(tmp_path)]) == 2
    assert message in capsys.readouterr().err
    assert not (tmp_path / "raw").exists()


def test_sample_documents_have_no_labels(tmp_path: Path, stage1_small: Stage1Dataset) -> None:
    from transmutiq.data_generation.stage1.documents import write_sample_documents

    index = write_sample_documents(stage1_small, tmp_path, 8, SMALL.seed)
    assert len(index) == 8 and {row["format"] for row in index} >= {"xrechnung_xml", "pdf"}
    for path in tmp_path.iterdir():
        text = path.read_text(encoding="utf-8")
        assert "GT-" not in text and "planted" not in text.lower()
    xml = next(tmp_path.glob("*.xml")).read_text(encoding="utf-8")
    assert "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" in xml


# --- committed dataset -----------------------------------------------------------------------------
def test_committed_dataset_matches_generator() -> None:
    """data/raw + data/ground_truth must be exactly what the recorded configuration produces."""
    manifest_path = ROOT / "data" / "raw" / "manifest.json"
    if not manifest_path.exists():
        pytest.skip("Stage 1 dataset not generated yet")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    committed = load_dataset(ROOT / "data")
    regenerated = generate_dataset(GenerationConfig(**manifest["configuration"]))
    assert committed.model_dump() == regenerated.model_dump()
    assert manifest["synthetic"] is True


# --- line endings (Windows checkouts) ---------------------------------------------------------------
def test_generated_text_never_contains_carriage_returns(stage1_small: Stage1Dataset) -> None:
    """CRLF normalisation on load is only lossless if the generator never writes '\r' itself."""
    dumped = json.dumps(stage1_small.model_dump(mode="json"), ensure_ascii=False)
    assert "\\r" not in dumped


def test_csv_load_is_immune_to_crlf_conversion(written: Path, stage1_small: Stage1Dataset,
                                                 tmp_path: Path) -> None:
    """Regression: Git with core.autocrlf=true turns LF into CRLF, also inside quoted e-mail bodies."""
    shutil.copytree(written, tmp_path / "crlf")
    converted = 0
    for path in (tmp_path / "crlf").rglob("*.csv"):
        data = path.read_bytes()
        path.write_bytes(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        converted += data.count(b"\n")
    assert converted and b"\r\n" in (tmp_path / "crlf" / "raw" / "emails" / "emails.csv").read_bytes()
    assert load_dataset(tmp_path / "crlf", "csv").model_dump() == stage1_small.model_dump()


def _in_git_checkout() -> bool:
    return shutil.which("git") is not None and (ROOT / ".git").exists()


@pytest.mark.skipif(not _in_git_checkout(), reason="not a git checkout")
def test_git_never_converts_line_endings_in_data() -> None:
    for rel in ("data/raw/emails/emails.csv", "data/ground_truth/planted_errors/planted_errors.csv",
                "data/raw/manifest.json"):
        out = subprocess.run(["git", "check-attr", "text", "--", rel], cwd=ROOT, capture_output=True, text=True)
        assert out.stdout.strip().endswith("text: unset"), out.stdout


def test_committed_csv_files_match_manifest_hashes() -> None:
    """The committed CSVs must be byte-identical to what the generator wrote (hashes in the manifest)."""
    manifest_path = ROOT / "data" / "raw" / "manifest.json"
    if not manifest_path.exists():
        pytest.skip("Stage 1 dataset not generated yet")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    changed = [entry["files"]["csv"]["path"] for entry in manifest["tables"].values()
               if hashlib.sha256((ROOT / "data" / entry["files"]["csv"]["path"]).read_bytes()).hexdigest()
               != entry["files"]["csv"]["sha256"]]
    assert changed == [], (
        f"{len(changed)} CSV files differ from data/raw/manifest.json (e.g. {changed[:3]}). If they contain CRLF "
        "line endings from an older Windows checkout, restore the committed bytes with: "
        "git rm -r -q --cached data && git checkout HEAD -- data   (overwrites local edits under data/ only)."
    )
