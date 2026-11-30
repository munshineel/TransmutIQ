"""Stage 2 documentation: the generated data dictionary is complete and current; required files exist."""

from __future__ import annotations

from pathlib import Path

from tests.stage2_support import ROOT, SQL
from transmutiq.data_platform.database import open_database
from transmutiq.data_platform.dictionary import describe, generate_data_dictionary

DICTIONARY = ROOT / "docs" / "methodology" / "DATA_DICTIONARY.md"


def _generate(warehouse) -> str:
    with open_database(warehouse.db_path, read_only=True) as db:
        return generate_data_dictionary(db, SQL, ROOT / "data" / "raw" / "manifest.json")


def test_every_warehouse_column_is_documented(warehouse) -> None:
    undocumented = [f"{s}.{t}.{c}" for s, t, c in warehouse.rows(
        "SELECT table_schema, table_name, column_name FROM information_schema.columns "
        "WHERE table_schema IN ('bronze', 'silver', 'gold')") if describe(t, c) is None]
    assert not undocumented


def test_committed_data_dictionary_is_current(warehouse) -> None:
    generated = _generate(warehouse)
    committed = DICTIONARY.read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert committed == generated, "run: python scripts/generate_data_dictionary.py"
    for schema in ("bronze", "silver", "gold"):
        for (table,) in warehouse.rows("SELECT table_name FROM information_schema.tables WHERE table_schema = ?",
                                       [schema]):
            assert f"### {schema}.{table}\n" in generated


def test_stage2_required_files_exist() -> None:
    required = [
        "docs/claude_prompts/STAGE_2.md",
        "docs/architecture/STAGE_2_DATA_PLATFORM.md",
        "docs/methodology/DATA_QUALITY_METHODOLOGY.md",
        "docs/methodology/DATA_DICTIONARY.md",
        "sql/databricks/README.md",
        "scripts/run_data_pipeline.py",
        "scripts/generate_data_dictionary.py",
    ]
    assert not [p for p in required if not (ROOT / p).is_file()]
    assert len(list((SQL / "gold").glob("*.sql"))) >= 10 and len(list((SQL / "silver").glob("*.sql"))) >= 8
