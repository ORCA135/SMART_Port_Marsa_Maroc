"""Synthetic training history and time-aware splitting.

History = consecutive 30-day *episodes* placed end to end on a global timeline. Each episode
is a freshly generated dataset (own seed) run through the SimPy model (FIFO). Regimes cycle
over episodes (normal, higher demand, peak, disruption), so every chronological block
contains every regime.

Split: chronological by episode index (train, then validation, then test). Episodes are
independent simulations, so no state crosses a split boundary. Test episodes are later in
time and use seeds never seen in training.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from intelligence.prediction.features.extract import (
    FEATURES,
    ReplayContext,
    extract_features,
    labels_from_events,
)
from intelligence.simulation import MODEL_VERSION as SIM_VERSION
from intelligence.simulation.config import SimulationConfig, Strategy
from intelligence.simulation.engine import simulate
from intelligence.synthetic import GENERATOR_VERSION
from intelligence.synthetic.config import TerminalConfig, profile_config
from intelligence.synthetic.generator import generate_dataset


class Regime(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    profile: str
    demand_multiplier: float | None = None


DEFAULT_REGIMES = [
    Regime(name="normal", profile="normal"),
    Regime(name="high_demand", profile="normal", demand_multiplier=1.3),
    Regime(name="peak", profile="peak"),
    Regime(name="disruption", profile="disruption"),
]


class TrainingDataSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    episodes: int = Field(80, ge=8, le=400)
    base_seed: int = Field(1000, ge=0, le=2**31)
    regimes: list[Regime] = Field(default_factory=lambda: list(DEFAULT_REGIMES), min_length=1)
    validation_fraction: float = Field(0.2, gt=0, lt=0.5)
    test_fraction: float = Field(0.2, gt=0, lt=0.5)
    strategy: Strategy = Strategy.FIFO

    @model_validator(mode="after")
    def _fractions(self) -> TrainingDataSpec:
        if self.validation_fraction + self.test_fraction >= 0.8:
            raise ValueError("validation + test fractions must leave >= 20% for training")
        self.split_episodes()  # raises if training would not cover a full regime cycle
        return self

    def split_episodes(self) -> tuple[range, range, range]:
        """Validation and test blocks are whole regime cycles, so every split sees every regime."""
        cycle = len(self.regimes)
        n_test = max(1, round(self.episodes * self.test_fraction / cycle)) * cycle
        n_val = max(1, round(self.episodes * self.validation_fraction / cycle)) * cycle
        n_train = self.episodes - n_val - n_test
        if n_train < cycle:
            raise ValueError(
                f"{self.episodes} episodes leave {n_train} for training; need at least one "
                f"full regime cycle ({cycle}). Increase episodes."
            )
        return (
            range(0, n_train),
            range(n_train, n_train + n_val),
            range(n_train + n_val, self.episodes),
        )

    def fingerprint(self) -> str:
        payload = {
            "spec": self.model_dump(mode="json"),
            "generator": GENERATOR_VERSION,
            "sim": SIM_VERSION,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


def _episode_config(spec: TrainingDataSpec, k: int) -> tuple[Regime, TerminalConfig]:
    regime = spec.regimes[k % len(spec.regimes)]
    data = profile_config(regime.profile, seed=spec.base_seed + k).model_dump()
    if regime.demand_multiplier is not None:
        data["demand"]["demand_multiplier"] = regime.demand_multiplier
        data["yard"]["allow_overflow"] = True  # generator yard log is not used here
    return regime, TerminalConfig.model_validate(data)


def build_episode(spec: TrainingDataSpec, k: int) -> list[dict[str, Any]]:
    regime, tc = _episode_config(spec, k)
    ds = generate_dataset(tc)
    cfg = SimulationConfig.from_terminal_config(tc, strategy=spec.strategy, seed=spec.base_seed + k)
    result = simulate(ds, cfg)
    ctx = ReplayContext(
        ds=ds,
        yard_capacity=result.yard_capacity,
        yard_initial=result.yard_initial,
        length_margin_m=cfg.length_margin_m,
        under_keel_clearance_m=cfg.under_keel_clearance_m,
        min_cranes_per_vessel=cfg.min_cranes_per_vessel,
        max_cranes_per_vessel=cfg.max_cranes_per_vessel,
        crane_spacing_m=cfg.crane_spacing_m,
    )
    features = extract_features(result.events, ctx)
    labels = labels_from_events(result.events)
    offset = k * tc.demand.horizon_h
    rows = []
    for visit, feats in features.items():
        if visit not in labels:  # never berthed before the cut-off: no label
            continue
        arrival = next(v.arrival_h for v in result.visits if v.visit_code == visit)
        rows.append(
            {
                **feats,
                "waiting_h": labels[visit],
                "episode": k,
                "regime": regime.name,
                "visit_code": visit,
                "t_global_h": offset + arrival,
            }
        )
    return rows


def build_dataset(spec: TrainingDataSpec) -> pd.DataFrame:
    rows = [row for k in range(spec.episodes) for row in build_episode(spec, k)]
    df = pd.DataFrame(rows).sort_values("t_global_h", kind="stable").reset_index(drop=True)
    missing = set(FEATURES) - set(df.columns)
    if missing:
        raise RuntimeError(f"feature extraction is missing {sorted(missing)}")
    return df


def chronological_split(
    df: pd.DataFrame, spec: TrainingDataSpec
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    train_ep, val_ep, test_ep = spec.split_episodes()
    train = df[df["episode"].isin(train_ep)]
    val = df[df["episode"].isin(val_ep)]
    test = df[df["episode"].isin(test_ep)]
    assert train["t_global_h"].max() < val["t_global_h"].min() < test["t_global_h"].min()
    return train, val, test
