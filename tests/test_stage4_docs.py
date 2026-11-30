"""Stage 4 documentation exists, covers the required topics and reports the ranking the pipeline produces."""

from __future__ import annotations

import re

from tests.stage2_support import ROOT

METHODOLOGY = ROOT / "docs" / "methodology" / "AUTOMATION_SCORING_METHODOLOGY.md"
BUSINESS_CASE = ROOT / "docs" / "business_case.md"


def test_methodology_covers_required_topics() -> None:
    text = METHODOLOGY.read_text(encoding="utf-8").lower()
    for topic in ("opportunity catalogue", "scoring dimensions", "normalisation", "weights", "missing metrics",
                  "evidence quality", "roi", "payback", "scenarios", "sensitivity", "limitations",
                  "double-counting", "synthetic"):
        assert topic in text, topic


def test_business_case_covers_required_topics() -> None:
    text = BUSINESS_CASE.read_text(encoding="utf-8").lower()
    for topic in ("synthetic", "ranked automation backlog", "financial assumptions", "benefit layers",
                  "scenario results", "payback", "sensitivity", "evidence quality", "recommendations",
                  "limitations", "not achieved savings"):
        assert topic in text, topic


def test_business_case_ranking_matches_the_pipeline(prioritization_run) -> None:
    """The documented backlog order and scores are the ones the pipeline calculates on the seed-42 data."""
    text = BUSINESS_CASE.read_text(encoding="utf-8")
    section = text.split("## 3. Ranked automation backlog", 1)[1].split("\n## ", 1)[0]
    documented = re.findall(r"^\| (\d+) \| (OPP-\d+) [^|]+\| ([\d.]+) \|", section, flags=re.M)
    assert len(documented) == 8
    actual = [(r["priority_rank"], r["opportunity_id"], r["priority_score"])
              for r in prioritization_run.result.summary["ranking"]]
    assert [(int(a), b, float(c)) for a, b, c in documented] == [(a, b, round(c, 2)) for a, b, c in actual]


def test_readme_and_status_mention_stage4() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "run_prioritization.py" in readme and "business_case.md" in readme
    status = (ROOT / "BUILD_STATUS.md").read_text(encoding="utf-8")
    assert "## Stage 4" in status
