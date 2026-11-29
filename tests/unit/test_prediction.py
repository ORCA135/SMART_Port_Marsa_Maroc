"""Prediction pipeline tests: leakage safety, features, splits, metrics, training protocol."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from intelligence.domain.enums import PredictionTarget
from intelligence.prediction.evaluation.metrics import (
    bootstrap_ci,
    classification_metrics,
    paired_bootstrap_difference,
    regression_metrics,
)
from intelligence.prediction.features.extract import (
    FEATURES,
    NUMERIC_FEATURES,
    ReplayContext,
    extract_features,
    labels_from_events,
)
from intelligence.prediction.models.candidates import (
    CLASSES,
    QueueRuleClassifier,
    QueueRuleRegressor,
    regression_candidates,
    risk_class,
)
from intelligence.prediction.training.dataset_builder import (
    TrainingDataSpec,
    build_dataset,
    chronological_split,
)
from intelligence.prediction.training.trainer import predict_frame, train_all
from intelligence.simulation.config import SimulationConfig
from intelligence.simulation.engine import simulate
from intelligence.simulation.events import EventType
from intelligence.synthetic.config import profile_config
from intelligence.synthetic.generator import generate_dataset
from tests.unit.test_simulation import BASE, terminal

pytestmark = pytest.mark.unit


def _ctx(ds, result, cfg) -> ReplayContext:
    return ReplayContext(ds, result.yard_capacity, result.yard_initial, cfg.length_margin_m,
                         cfg.under_keel_clearance_m, cfg.min_cranes_per_vessel,
                         cfg.max_cranes_per_vessel, cfg.crane_spacing_m)  # fmt: skip


@pytest.fixture(scope="module")
def episode():
    tc = profile_config("peak", seed=21)
    ds = generate_dataset(tc)
    cfg = SimulationConfig.from_terminal_config(tc, seed=21)
    result = simulate(ds, cfg)
    return ds, result, _ctx(ds, result, cfg)


# ------------------------------------------------------------------ leakage safety
def test_features_only_depend_on_the_past_truncation(episode) -> None:
    ds, result, ctx = episode
    full = extract_features(result.events, ctx)
    arrivals = [e for e in result.events if e.event_type is EventType.VESSEL_ARRIVAL]
    for arrival in arrivals[::3]:
        truncated = extract_features(result.events[: arrival.seq + 1], ctx)
        assert truncated[arrival.visit_code] == full[arrival.visit_code]


def test_features_ignore_perturbed_future_events(episode) -> None:
    ds, result, ctx = episode
    cut = result.end_h / 2
    perturbed = [
        replace(e, quantity=(e.quantity or 0) * 7 + 3) if e.time_h > cut else e
        for e in result.events
    ]
    perturbed = [
        e for e in perturbed if not (e.time_h > cut and e.event_type is EventType.VESSEL_DEPARTURE)
    ]
    a, b = extract_features(result.events, ctx), extract_features(perturbed, ctx)
    early = [
        e.visit_code
        for e in result.events
        if e.event_type is EventType.VESSEL_ARRIVAL and e.time_h <= cut
    ]
    assert early and all(a[v] == b[v] for v in early)


def test_labels_are_not_features() -> None:
    forbidden = {
        "waiting_h",
        "berth_start_h",
        "departure_h",
        "service_h",
        "turnaround_h",
        "episode",
        "regime",
    }
    assert not forbidden & set(FEATURES)


def test_hand_checked_features_on_a_deterministic_run() -> None:
    # V1 arrives 0, berths 0, handles 100 moves 1 -> 11; V2 arrives 1 and waits 10.5 h
    ds = terminal([("V1", 150, 3, 60, 40, 0.0), ("V2", 150, 3, 60, 40, 1.0)])
    result = simulate(ds, BASE)
    feats = extract_features(result.events, _ctx(ds, result, BASE))["VIS-V2"]
    assert feats["occupied_berths"] == 1 and feats["free_compatible_berths"] == 0
    assert feats["queue_length"] == 0  # V2 itself is not yet counted
    assert feats["remaining_moves_at_berths"] == 100  # first transfer happens at t = 6
    assert feats["moves"] == 100 and feats["import_share"] == pytest.approx(0.6)
    assert feats["arrival_delay_h"] == 0.0 and feats["arrivals_24h"] == 1
    assert feats["berth_utilization_24h"] == pytest.approx(1.0)  # berth busy during [0, 1]
    assert labels_from_events(result.events) == {"VIS-V1": 0.0, "VIS-V2": pytest.approx(10.5)}


def test_planned_workload_uses_the_published_schedule(episode) -> None:
    ds, result, ctx = episode
    full = extract_features(result.events, ctx)
    arrival = next(
        e for e in result.events if e.event_type is EventType.VESSEL_ARRIVAL and e.time_h > 48
    )
    t0 = arrival.time_h
    expected = sum(1 for v in ds.visits if t0 < v.eta_h <= t0 + 24 and v.code != arrival.visit_code)
    assert full[arrival.visit_code]["planned_arrivals_24h"] == expected


# ------------------------------------------------------------------ dataset & split
@pytest.fixture(scope="module")
def small_history():
    spec = TrainingDataSpec(episodes=12, base_seed=500)
    return spec, build_dataset(spec)


def test_dataset_is_deterministic_and_complete(small_history) -> None:
    spec, df = small_history
    again = build_dataset(spec)
    pd.testing.assert_frame_equal(df, again)
    assert not df[FEATURES].isna().any().any()
    assert (df["waiting_h"] >= 0).all()


def test_chronological_split(small_history) -> None:
    spec, df = small_history
    train, val, test = chronological_split(df, spec)
    assert train["t_global_h"].max() < val["t_global_h"].min()
    assert val["t_global_h"].max() < test["t_global_h"].min()
    assert set(train["episode"]).isdisjoint(test["episode"]) and set(val["episode"]).isdisjoint(
        test["episode"]
    )
    for part in (train, val, test):  # regimes cycle, so every block sees every regime
        assert set(part["regime"]) == {"normal", "high_demand", "peak", "disruption"}


def test_preprocessing_is_fitted_on_training_data_only(small_history) -> None:
    spec, df = small_history
    train, _, _ = chronological_split(df, spec)
    linear = next(c for c in regression_candidates() if c.name == "linear_regression")
    pipe = linear.factory().fit(train[FEATURES], train["waiting_h"])
    scaler = pipe.named_steps["prep"].named_transformers_["num"]
    np.testing.assert_allclose(scaler.mean_, train[NUMERIC_FEATURES].mean().to_numpy())
    assert not np.allclose(scaler.mean_, df[NUMERIC_FEATURES].mean().to_numpy())


def test_risk_classes() -> None:
    assert [risk_class(w) for w in (0, 0.99, 1.0, 11.99, 12.0, 80)] == [0, 0, 1, 1, 2, 2]
    assert CLASSES == ["LOW", "MEDIUM", "HIGH"]


# ------------------------------------------------------------------ baselines & metrics
def test_queue_rule_baselines() -> None:
    X = pd.DataFrame({"queue_length": [0, 0, 1, 1, 5], "free_compatible_berths": [1, 1, 0, 0, 0]})
    reg = QueueRuleRegressor().fit(X, [0.0, 2.0, 4.0, 6.0, 20.0])
    assert reg.predict(X).tolist() == [1.0, 1.0, 5.0, 5.0, 20.0]
    clf = QueueRuleClassifier().fit(X, [0, 0, 1, 2, 2])
    proba = clf.predict_proba(X)
    np.testing.assert_allclose(proba.sum(axis=1), 1.0)
    assert clf.predict(X)[0] == 0 and clf.predict(X)[-1] == 2


def test_metric_values() -> None:
    m = regression_metrics([0, 0, 4, 10], [1, 0, 2, 10])
    assert m["mae_h"] == pytest.approx(0.75) and m["rmse_h"] == pytest.approx(np.sqrt(5 / 4))
    assert m["mae_h_waiting_vessels"] == pytest.approx(1.0) and m[
        "mae_h_non_waiting_vessels"
    ] == pytest.approx(0.5)
    c = classification_metrics([0, 0, 1, 2], [0, 1, 1, 2], None)
    assert c["confusion_matrix"]["rows_true_cols_predicted"] == [[1, 1, 0], [0, 1, 0], [0, 0, 1]]
    assert c["roc_auc_ovr_macro"] is None and "probability" in c["roc_auc_note"]
    missing = classification_metrics([0, 0, 1], [0, 0, 1], np.full((3, 3), 1 / 3))
    assert missing["roc_auc_ovr_macro"] is None and "not every class" in missing["roc_auc_note"]


def test_bootstrap_intervals() -> None:
    rng = np.random.default_rng(1)
    y = rng.exponential(3, 300)
    good, bad = y + rng.normal(0, 0.5, 300), y + rng.normal(0, 3, 300)
    ci = bootstrap_ci(y, good, "mae_h")
    assert ci["low"] <= regression_metrics(y, good)["mae_h"] <= ci["high"]
    diff = paired_bootstrap_difference(y, good, bad, "mae_h")
    assert diff["difference"] < 0 and diff["a_significantly_better"]
    same = paired_bootstrap_difference(y, good, good, "mae_h")
    assert same["difference"] == 0 and not same["a_significantly_better"]


# ------------------------------------------------------------------ training protocol
@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    root = tmp_path_factory.mktemp("models")
    return train_all(TrainingDataSpec(episodes=12, base_seed=500), root), root


def test_training_protocol(trained) -> None:
    result, _ = trained
    assert len(result.models) == 10  # 5 candidates x 2 tasks
    for task in PredictionTarget:
        models = [m for m in result.models if m.task is task]
        selected = [m for m in models if m.selected]
        assert len(selected) == 1
        # selection uses VALIDATION only
        assert selected[0].selection_score == max(m.selection_score for m in models)
        assert {m.kind for m in models} == {"baseline", "learner"}
        assert all("bootstrap_ci" in m.test for m in models)
    report = result.report
    assert report["limitations"] and report["excluded_as_leakage"]
    assert [s["split"] for s in report["splits"]] == ["train", "validation", "test"]


def test_artifacts_round_trip(trained, small_history) -> None:
    result, root = trained
    _, df = small_history
    sample = df[FEATURES].head(20)
    for m in result.models:
        loaded = joblib.load(Path(root) / m.artifact_path)
        assert predict_frame(m.task, loaded, sample) == predict_frame(m.task, m.estimator, sample)
    waits = predict_frame(PredictionTarget.WAITING_TIME_H, result.models[2].estimator, sample)
    assert all(w["waiting_time_h"] >= 0 for w in waits)  # linear model clipped at 0


def test_ui_limitation_text_matches_the_backend() -> None:
    import re

    from intelligence.prediction import LIMITATIONS

    tsx = (
        Path(__file__).resolve().parents[2] / "frontend/src/pages/Predictions/PredictionsPage.tsx"
    ).read_text(encoding="utf-8")
    block = tsx[
        tsx.index("PREDICTION_LIMITATIONS =") : tsx.index(
            ";", tsx.index("PREDICTION_LIMITATIONS =")
        )
    ]
    assert "".join(re.findall(r'"([^"]*)"', block)) == LIMITATIONS
