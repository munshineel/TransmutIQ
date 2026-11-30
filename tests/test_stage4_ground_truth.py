"""Stage 4 ground-truth protection: prioritisation never reads, loads or exports evaluation labels."""

from __future__ import annotations

import builtins
import io
import re
import shutil
from pathlib import Path

import pytest

from tests.stage2_support import GROUND_TRUTH, ROOT
from tests.stage3_support import copy_warehouse
from tests.stage4_support import run_stage4
from transmutiq.config.data_access import EVALUATION_ONLY_DIRNAME, EVALUATION_ONLY_TABLES, LABEL_COLUMN_NAMES

STAGE4_SRC = ROOT / "src" / "transmutiq" / "prioritization"
#: "label" is also an ordinary word (chart labels); every other label name must not appear at all.
SPECIFIC_LABEL_NAMES = (LABEL_COLUMN_NAMES | EVALUATION_ONLY_TABLES | {EVALUATION_ONLY_DIRNAME}) - {"label"}
GT_ID = re.compile(r"\bGT-\d{5}\b")


def test_prioritization_code_never_names_label_data() -> None:
    files = list(STAGE4_SRC.glob("*.py")) + list((ROOT / "sql" / "prioritization").glob("*.sql"))
    assert len(files) >= 10
    for path in files:
        text = path.read_text(encoding="utf-8")
        hits = [n for n in SPECIFIC_LABEL_NAMES if re.search(rf"\b{re.escape(n)}\b", text)]
        assert not hits, (path.name, hits)
        assert not GT_ID.search(text), path.name


def test_no_label_tables_columns_or_values(prioritization_run) -> None:
    tables = prioritization_run.rows("SELECT table_schema, table_name FROM information_schema.tables "
                                     "WHERE table_schema = 'prioritization' OR table_name LIKE 'automation_%'")
    assert len(tables) >= 13
    names = {t.lower() for _, t in tables}
    assert not names & EVALUATION_ONLY_TABLES and not [t for t in names if "planted" in t or "ground" in t]
    columns = {r[0].lower() for r in prioritization_run.rows(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'prioritization' OR table_name LIKE 'automation_%'")}
    assert not columns & LABEL_COLUMN_NAMES
    text_cols = prioritization_run.rows(
        "SELECT table_schema, table_name, column_name FROM information_schema.columns WHERE data_type = 'VARCHAR' "
        "AND (table_schema = 'prioritization' OR (table_schema = 'gold' AND table_name LIKE 'automation_%'))")
    for schema, table, column in text_cols:
        hits = prioritization_run.scalar(f'SELECT count(*) FROM {schema}."{table}" '
                                         f"WHERE regexp_matches(\"{column}\", 'GT-[0-9]{{5}}')")
        assert hits == 0, f"{schema}.{table}.{column}"


def test_exports_carry_no_labels(prioritization_run) -> None:
    files = [p for p in prioritization_run.output_dir.rglob("*") if p.is_file()]
    assert files
    for path in files:
        assert EVALUATION_ONLY_DIRNAME not in path.name and "planted" not in path.name
        if path.suffix in (".csv", ".json", ".md"):
            assert not GT_ID.search(path.read_text(encoding="utf-8")), path


def test_prioritization_never_opens_ground_truth_files(discovery_run, tmp_path: Path,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """Every Python-level file open during a run, in a project that does contain the label folder."""
    project = tmp_path / "project"
    shutil.copytree(GROUND_TRUTH, project / "data" / EVALUATION_ONLY_DIRNAME)
    gt_root = str((project / "data" / EVALUATION_ONLY_DIRNAME).resolve())
    real_gt = str(GROUND_TRUTH.resolve())
    db = copy_warehouse(discovery_run.db_path, tmp_path / "wh")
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
    result = run_stage4(db, tmp_path / "out", project_root=project)
    monkeypatch.undo()
    assert result.ok, result.error
    assert any(p.startswith(str((tmp_path / "out").resolve())) for p in opened)  # the spy saw the export writes
    assert not [p for p in opened if p.startswith(gt_root) or p.startswith(real_gt)]


def test_prioritization_runs_in_a_project_without_ground_truth(discovery_run, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    db = copy_warehouse(discovery_run.db_path, tmp_path / "wh")
    result = run_stage4(db, None, project_root=project, skip_exports=True)
    assert result.ok, result.error
