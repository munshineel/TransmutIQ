"""Stage 3 ground-truth protection: discovery never reads, loads or exports evaluation labels."""

from __future__ import annotations

import builtins
import io
import re
import shutil
from pathlib import Path

import pytest

from tests.stage2_support import GROUND_TRUTH, ROOT
from tests.stage3_support import copy_warehouse, run_mock_discovery
from transmutiq.config.data_access import EVALUATION_ONLY_DIRNAME, EVALUATION_ONLY_TABLES, LABEL_COLUMN_NAMES

DISCOVERY_SRC = ROOT / "src" / "transmutiq" / "discovery"
#: "label" is also the plain word for chart / Petri-net labels; every other label name must not appear at all.
SPECIFIC_LABEL_NAMES = (LABEL_COLUMN_NAMES | EVALUATION_ONLY_TABLES | {EVALUATION_ONLY_DIRNAME}) - {"label"}
GT_ID = re.compile(r"\bGT-\d{5}\b")


def test_discovery_code_never_names_label_data() -> None:
    files = list(DISCOVERY_SRC.glob("*.py")) + list((ROOT / "sql" / "discovery").glob("*.sql"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        hits = [n for n in SPECIFIC_LABEL_NAMES if re.search(rf"\b{re.escape(n)}\b", text)]
        assert not hits, (path.name, hits)
        assert not GT_ID.search(text), path.name


def test_no_label_tables_columns_or_values_after_discovery(discovery_run) -> None:
    tables = discovery_run.rows("SELECT table_schema, table_name FROM information_schema.tables "
                                "WHERE table_schema IN ('discovery', 'gold')")
    assert tables
    names = {t.lower() for _, t in tables}
    assert not names & EVALUATION_ONLY_TABLES and not [t for t in names if "planted" in t or "ground" in t]
    columns = {r[0].lower() for r in discovery_run.rows(
        "SELECT column_name FROM information_schema.columns WHERE table_schema IN ('discovery', 'gold')")}
    assert not columns & LABEL_COLUMN_NAMES
    text_cols = discovery_run.rows("SELECT table_schema, table_name, column_name FROM information_schema.columns "
                                   "WHERE table_schema = 'discovery' AND data_type = 'VARCHAR'")
    for schema, table, column in text_cols:
        hits = discovery_run.scalar(f'SELECT count(*) FROM {schema}."{table}" '
                                    f"WHERE regexp_matches(\"{column}\", 'GT-[0-9]{{5}}')")
        assert hits == 0, f"{schema}.{table}.{column}"


def test_exports_carry_no_labels(discovery_run) -> None:
    for path in discovery_run.output_dir.rglob("*"):
        if not path.is_file():
            continue
        assert EVALUATION_ONLY_DIRNAME not in path.name and "planted" not in path.name
        if path.suffix in (".csv", ".json", ".md", ".xes"):
            assert not GT_ID.search(path.read_text(encoding="utf-8")), path


def test_discovery_never_opens_ground_truth_files(warehouse, tmp_path: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """Every Python-level file open during a run, in a project that does contain the label folder."""
    project = tmp_path / "project"
    shutil.copytree(GROUND_TRUTH, project / "data" / EVALUATION_ONLY_DIRNAME)
    gt_root = str((project / "data" / EVALUATION_ONLY_DIRNAME).resolve())
    real_gt = str(GROUND_TRUTH.resolve())
    db = copy_warehouse(warehouse.db_path, tmp_path / "wh")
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
    result = run_mock_discovery(db, tmp_path / "out", project_root=project, skip_visualizations=True)
    monkeypatch.undo()
    assert result.ok, result.error
    assert any(p.startswith(str((tmp_path / "out").resolve())) for p in opened)  # the spy saw the export writes
    assert not [p for p in opened if p.startswith(gt_root) or p.startswith(real_gt)]


def test_discovery_runs_in_a_project_without_ground_truth(warehouse, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    assert not (project / "data" / EVALUATION_ONLY_DIRNAME).exists()
    db = copy_warehouse(warehouse.db_path, tmp_path / "wh")
    result = run_mock_discovery(db, tmp_path / "out", project_root=project, skip_visualizations=True,
                                skip_exports=True)
    assert result.ok, result.error
