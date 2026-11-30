"""Stage 4 configuration (validation, JSON round trip, extensibility) and command-line interface."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.stage4_support import config_with
from transmutiq.prioritization.catalogue import default_config
from transmutiq.prioritization.cli import main
from transmutiq.prioritization.config import PrioritizationConfig, load_config

REQUIRED = {"Invoice data extraction", "Duplicate invoice detection", "Purchase order matching",
            "Goods receipt matching", "VAT validation", "Supplier communication", "Invoice status inquiries",
            "Approval routing"}


def test_default_catalogue_contains_the_eight_required_opportunities() -> None:
    cfg = default_config()
    assert REQUIRED <= {o.name for o in cfg.opportunities}
    assert {s.name for s in cfg.scenarios} == {"conservative", "base", "optimistic"}


def test_catalogue_never_contains_measured_numbers() -> None:
    """Measured evidence is referenced by metric key; the configuration only holds assumptions."""
    for opp in default_config().opportunities:
        for key in (opp.volume_metric, opp.error_metric, opp.rework_metric, opp.standardization_metric):
            assert key is None or isinstance(key, str)


def test_json_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "cfg.json"
    path.write_text(default_config().to_json(), encoding="utf-8")
    assert load_config(path) == default_config()


def test_catalogue_is_extensible_without_code_changes(tmp_path: Path) -> None:
    data = json.loads(default_config().to_json())
    new = dict(data["opportunities"][1], opportunity_id="OPP-09", name="Payment proposal checks",
               pool_claims=[{"pool_id": "P_VALIDATION", "share": 0.1, "share_metric": None, "basis": "test"}])
    data["opportunities"].append(new)
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    cfg = load_config(path)
    assert "OPP-09" in {o.opportunity_id for o in cfg.enabled_opportunities}


@pytest.mark.parametrize("updates, message", [
    ({"scenarios": []}, "base"),
    ({"missing_policy": "guess"}, "missing_policy"),
    ({"confidence_thresholds": (0.3, 0.6)}, "thresholds"),
])
def test_invalid_configuration_is_rejected(updates: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        config_with(**updates)


def test_duplicate_ids_and_unknown_pools_are_rejected() -> None:
    data = default_config().model_dump()
    data["opportunities"] = [*data["opportunities"], data["opportunities"][0]]
    with pytest.raises(ValidationError, match="unique"):
        PrioritizationConfig.model_validate(data)
    data = default_config().model_dump()
    data["opportunities"][0]["pool_claims"] = [{"pool_id": "P_NOPE", "share": 0.5}]
    with pytest.raises(ValidationError, match="unknown pool"):
        PrioritizationConfig.model_validate(data)


def test_claim_needs_exactly_one_share_source() -> None:
    data = default_config().model_dump()
    data["opportunities"][0]["pool_claims"] = [{"pool_id": "P_REGISTRATION", "share": 0.5,
                                                "share_metric": "exception_mix_capture"}]
    with pytest.raises(ValidationError, match="exactly one"):
        PrioritizationConfig.model_validate(data)


def test_cli_writes_default_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "cfg" / "prioritization.json"
    assert main(["--write-default-config", str(out)]) == 0
    assert load_config(out) == default_config()


def test_cli_rejects_invalid_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = json.loads(default_config().to_json())
    data["weights"]["weights"]["error_rate"] = 50
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data), encoding="utf-8")
    assert main(["--config", str(bad)]) == 2
    assert "sum to 100" in capsys.readouterr().err


def test_cli_reports_missing_warehouse(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--db-path", str(tmp_path / "none.duckdb"), "--skip-exports"]) == 3
    assert "warehouse not found" in capsys.readouterr().out
