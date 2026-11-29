"""Unit tests for the terminal configuration (assumptions) and profiles."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from intelligence.domain.enums import DatasetProfile
from intelligence.synthetic.config import (
    BerthClosureSpec,
    FloatRange,
    TerminalConfig,
    profile_config,
)

pytestmark = pytest.mark.unit


def test_defaults_match_the_specified_demonstration_assumptions() -> None:
    cfg = TerminalConfig()
    assert len(cfg.berths) == 3
    assert cfg.cranes.count == 6
    assert cfg.demand.n_visits == 30
    assert cfg.demand.horizon_days == 30
    assert cfg.cranes.productivity_moves_per_hour.min == 20
    assert cfg.cranes.productivity_moves_per_hour.max == 30
    assert cfg.yard.total_capacity == 5000
    moves = [vc.moves_per_call for vc in cfg.vessel_classes]
    assert min(m.min for m in moves) == 300 and max(m.max for m in moves) == 1500


def test_config_round_trips_through_json() -> None:
    cfg = profile_config(DatasetProfile.DISRUPTION, seed=11)
    again = TerminalConfig.model_validate(cfg.model_dump(mode="json"))
    assert again == cfg


def test_profiles_apply_their_documented_changes() -> None:
    normal = profile_config(DatasetProfile.NORMAL)
    peak = profile_config(DatasetProfile.PEAK)
    disruption = profile_config(DatasetProfile.DISRUPTION)
    assert peak.demand.effective_visits == 42  # 30 x 1.4
    assert peak.yard.allow_overflow is True  # explicit overflow scenario
    assert normal.yard.allow_overflow is False
    assert disruption.maintenance.failure_mtbf_h is not None
    assert disruption.cranes.productivity_multiplier < 1
    assert disruption.maintenance.berth_closures


def test_seed_override() -> None:
    assert profile_config(DatasetProfile.NORMAL, seed=123).seed == 123


@pytest.mark.parametrize(
    "mutation",
    [
        {
            "vessel_classes": [
                {**TerminalConfig().vessel_classes[0].model_dump(), "probability": 0.5}
            ]
        },
        {"berths": [TerminalConfig().berths[2].model_dump()]},  # mainline vessels fit nowhere
        {"maintenance": {"berth_closures": [{"berth_code": "BX", "start_h": 1, "duration_h": 2}]}},
        {"cranes": {"count": 1, "min_cranes_per_vessel": 2, "max_cranes_per_vessel": 3}},
        {"yard": {"import_dwell_days": {"min": 0.0, "max": 2.0}}},
        {"demand": {"n_visits": 2000, "demand_multiplier": 2.0}},
        {"start_time": "2026-01-01T00:00:00"},  # naive datetime refused
    ],
)
def test_invalid_configurations_are_rejected(mutation: dict) -> None:
    data = TerminalConfig().model_dump()
    for key, value in mutation.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key] = {**data[key], **value}
        else:
            data[key] = value
    with pytest.raises(ValidationError):
        TerminalConfig.model_validate(data)


def test_range_must_be_ordered() -> None:
    with pytest.raises(ValidationError):
        FloatRange(min=5, max=1)


def test_closure_spec_requires_positive_duration() -> None:
    with pytest.raises(ValidationError):
        BerthClosureSpec(berth_code="B1", start_h=0, duration_h=0)
