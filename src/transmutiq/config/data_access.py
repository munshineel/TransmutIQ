"""Access rules for evaluation-only data (Stage 2+).

Only the generator and this configuration package know where the ground-truth
labels live. Operational code (data platform, discovery, agents, chatbot) asks
this module whether a path is allowed instead of naming the label directory
itself, so the rule "labels are never an operational input" is enforced in one
place. See DECISIONS.md ADR-014 and ADR-024.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from transmutiq.data_generation.stage1.export import GT_DIRNAME, GroundTruthAccessError, load_ground_truth
from transmutiq.data_generation.stage1.models import GROUND_TRUTH_ENTITIES
from transmutiq.data_generation.stage1.quality import LABEL_COLUMNS

__all__ = [
    "EVALUATION_ONLY_DIRNAME", "EVALUATION_ONLY_TABLES", "LABEL_COLUMN_NAMES", "LABEL_NAME_FRAGMENTS",
    "ProtectedDataAccessError", "assert_operational_path", "is_within", "load_evaluation_labels",
]

ProtectedDataAccessError = GroundTruthAccessError

#: Folder name of the evaluation-only label store (anywhere in a path).
EVALUATION_ONLY_DIRNAME: str = GT_DIRNAME
#: Table names of the label store.
EVALUATION_ONLY_TABLES: frozenset[str] = frozenset(GROUND_TRUTH_ENTITIES)
#: Column names that would indicate labels leaking into operational or analytical data.
LABEL_COLUMN_NAMES: frozenset[str] = frozenset(LABEL_COLUMNS | {
    "relevant_fields", "detection_rule", "baseline_detected", "independently_detectable",
    "expected_value", "actual_value", "interacts_with",
})
#: Fragments that must not appear in operational table names.
LABEL_NAME_FRAGMENTS: tuple[str, ...] = (GT_DIRNAME, "planted")


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def assert_operational_path(path: Path, protected_dirs: Iterable[Path] = ()) -> None:
    """Raise ProtectedDataAccessError if ``path`` is (inside) an evaluation-only location."""
    resolved = Path(path).resolve()
    if EVALUATION_ONLY_DIRNAME in {p.name for p in [resolved, *resolved.parents]}:
        raise ProtectedDataAccessError(f"refusing to read evaluation-only (label) data: {path}")
    for protected in protected_dirs:
        if is_within(resolved, protected):
            raise ProtectedDataAccessError(f"refusing to read from a protected directory: {path}")


def load_evaluation_labels(data_dir: Path) -> list:  # list[GroundTruthRecord]
    """Explicit, evaluation-only access to the Stage 1 error labels (Stage 6+ evaluation modules only).

    ``data_dir`` is the folder that contains the label store (``data/``). Operational code must never call this:
    the agent package is tested not to import it, and the evaluation reads the agent's stored results instead
    of running inside the agent.
    """
    tables = load_ground_truth(Path(data_dir))
    return list(tables[next(iter(GROUND_TRUTH_ENTITIES))])
