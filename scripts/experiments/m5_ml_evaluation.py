"""Experiment M5-1: leakage-safe ML evaluation, leakage ablation and distribution shift.

Usage (repository root, venv active):  python scripts/experiments/m5_ml_evaluation.py
Results are documented in docs/experiments/m5_ml_evaluation.md.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from intelligence.domain.enums import PredictionTarget
from intelligence.prediction.evaluation.metrics import classification_metrics, regression_metrics
from intelligence.prediction.features.extract import (
    FEATURES,
    ReplayContext,
    extract_features,
    labels_from_events,
)
from intelligence.prediction.models.candidates import regression_candidates, risk_class
from intelligence.prediction.training.dataset_builder import (
    Regime,
    TrainingDataSpec,
    _episode_config,
    build_dataset,
    chronological_split,
)
from intelligence.prediction.training.trainer import train_all
from intelligence.simulation.config import SimulationConfig
from intelligence.simulation.engine import simulate
from intelligence.synthetic.generator import generate_dataset


def main() -> None:
    spec = TrainingDataSpec()
    with tempfile.TemporaryDirectory() as tmp:
        result = train_all(spec, Path(tmp))
    print("== splits ==")
    for s in result.report["splits"]:
        print(
            s["split"],
            s["rows"],
            "episodes",
            f"{s['episodes'][0]}-{s['episodes'][-1]}",
            s["regimes"],
            s["class_balance"],
            "mean wait",
            s["mean_waiting_h"],
        )

    print("\n== regression (waiting time, hours) ==")
    for m in result.models:
        if m.task is PredictionTarget.WAITING_TIME_H:
            t, ci = m.test, m.test["bootstrap_ci"]
            print(
                f"{m.algorithm:20s} sel={m.selected!s:5s} val MAE {m.validation['mae_h']:.3f} | "
                f"test MAE {t['mae_h']:.3f} [{ci['low']:.3f},{ci['high']:.3f}] RMSE {t['rmse_h']:.3f} "
                f"R2 {t['r2']:.3f} MAE(waited) {t['mae_h_waiting_vessels']:.3f} "
                f"MAE(no wait) {t['mae_h_non_waiting_vessels']:.3f} params {m.params}"
            )
    print("\n== classification (congestion risk) ==")
    for m in result.models:
        if m.task is PredictionTarget.CONGESTION_RISK:
            t, ci = m.test, m.test["bootstrap_ci"]
            pc = t["per_class"]
            print(
                f"{m.algorithm:20s} sel={m.selected!s:5s} val F1 {m.validation['macro_f1']:.3f} | "
                f"test macroF1 {t['macro_f1']:.3f} [{ci['low']:.3f},{ci['high']:.3f}] acc {t['accuracy']:.3f} "
                f"AUC {t['roc_auc_ovr_macro']} P/R LOW {pc['LOW']['precision']:.2f}/{pc['LOW']['recall']:.2f} "
                f"MED {pc['MEDIUM']['precision']:.2f}/{pc['MEDIUM']['recall']:.2f} "
                f"HIGH {pc['HIGH']['precision']:.2f}/{pc['HIGH']['recall']:.2f} params {m.params}"
            )
    for m in result.models:
        if m.selected:
            print(
                f"\nSELECTED {m.task.value}: {m.algorithm} vs best baseline: {m.test.get('vs_best_baseline')}"
            )
            if m.task is PredictionTarget.CONGESTION_RISK:
                print(
                    "confusion (rows true LOW/MED/HIGH):",
                    m.test["confusion_matrix"]["rows_true_cols_predicted"],
                )
            print(
                "top permutation importances (test):",
                [(i["feature"], round(i["importance_mean"], 3)) for i in m.importances[:8]],
            )

    # per-regime test error of the selected regressor
    df = build_dataset(spec)
    _, _, test = chronological_split(df, spec)
    reg = next(m for m in result.models if m.selected and m.task is PredictionTarget.WAITING_TIME_H)
    clf = next(
        m for m in result.models if m.selected and m.task is PredictionTarget.CONGESTION_RISK
    )
    print("\n== selected models per regime (test) ==")
    for regime, part in test.groupby("regime"):
        r = regression_metrics(part["waiting_h"], reg.estimator.predict(part[FEATURES]))
        c = classification_metrics(
            part["waiting_h"].map(risk_class), clf.estimator.predict(part[FEATURES]), None
        )
        print(
            f"{regime:12s} n={r['n']:4d} mean wait {part['waiting_h'].mean():.2f} h  MAE {r['mae_h']:.3f}  "
            f"macroF1 {c['macro_f1']:.3f}"
        )

    leakage_ablation(spec)
    distribution_shift(reg, clf)


def _leaky_episode(spec: TrainingDataSpec, k: int) -> pd.DataFrame:
    """Same features + a LEAKY one: hours until a compatible berth actually frees up (future)."""
    regime, tc = _episode_config(spec, k)
    ds = generate_dataset(tc)
    cfg = SimulationConfig.from_terminal_config(tc, strategy=spec.strategy, seed=spec.base_seed + k)
    res = simulate(ds, cfg)
    ctx = ReplayContext(
        ds,
        res.yard_capacity,
        res.yard_initial,
        cfg.length_margin_m,
        cfg.under_keel_clearance_m,
        cfg.min_cranes_per_vessel,
        cfg.max_cranes_per_vessel,
        cfg.crane_spacing_m,
    )
    feats, labels = extract_features(res.events, ctx), labels_from_events(res.events)
    occ = res.berth_occupations
    vessels = {x.code: x for x in ds.vessels}
    rows = []
    for v in res.visits:
        if v.visit_code not in labels:
            continue
        t0 = v.arrival_h
        vessel = vessels[v.vessel_code]
        compatible = {
            b.code
            for b in ds.berths
            if b.length_m >= vessel.length_m + cfg.length_margin_m
            and b.depth_m >= vessel.draft_m + cfg.under_keel_clearance_m
        }
        # FUTURE information: actual end of the current occupations of compatible berths
        busy_until = [
            o.end_h for o in occ if o.resource in compatible and o.start_h <= t0 < o.end_h
        ]
        leak = (
            (min(busy_until) - t0)
            if busy_until and feats[v.visit_code]["free_compatible_berths"] == 0
            else 0.0
        )
        rows.append(
            {
                **feats[v.visit_code],
                "LEAK_next_berth_free_h": leak,
                "waiting_h": labels[v.visit_code],
                "episode": k,
                "regime": regime.name,
                "t_global_h": k * 720 + t0,
            }
        )
    return pd.DataFrame(rows)


def leakage_ablation(spec: TrainingDataSpec) -> None:
    df = pd.concat([_leaky_episode(spec, k) for k in range(spec.episodes)]).sort_values(
        "t_global_h"
    )
    train, val, test = chronological_split(df, spec)
    rf = next(c for c in regression_candidates() if c.name == "random_forest")
    print("\n== leakage ablation (random forest, test) ==")
    for label, cols in (
        ("leakage-safe features", FEATURES),
        ("+ leaky future feature", [*FEATURES, "LEAK_next_berth_free_h"]),
    ):
        model = rf.factory(n_estimators=300, min_samples_leaf=1)
        prep = model.named_steps["prep"]
        prep.transformers[0] = ("num", "passthrough", [c for c in cols if c != "vessel_class"])
        model.fit(pd.concat([train, val])[cols], pd.concat([train, val])["waiting_h"])
        m = regression_metrics(test["waiting_h"], model.predict(test[cols]))
        print(f"{label:24s} MAE {m['mae_h']:.3f} RMSE {m['rmse_h']:.3f} R2 {m['r2']:.3f}")


def distribution_shift(reg, clf) -> None:
    print("\n== distribution shift: demand multipliers never seen in training (normal profile) ==")
    for mult in (1.6, 2.2, 3.0):
        regime = Regime(name=f"demand_x{mult}", profile="normal", demand_multiplier=mult)
        df = build_dataset(TrainingDataSpec(episodes=16, base_seed=90_000, regimes=[regime]))
        pred = reg.estimator.predict(df[FEATURES])
        r = regression_metrics(df["waiting_h"], pred)
        c = classification_metrics(
            df["waiting_h"].map(risk_class), clf.estimator.predict(df[FEATURES]), None
        )
        print(
            f"x{mult}: n={r['n']} mean wait {df['waiting_h'].mean():6.2f} h  "
            f"waiting {r['share_waiting']:.3f}  max queue {int(df['queue_length'].max()):2d}  "
            f"MAE {r['mae_h']:7.3f}  RMSE {r['rmse_h']:7.3f}  R2 {r['r2']:.3f}  "
            f"macroF1 {c['macro_f1']:.3f}  mean predicted {pred.mean():.2f} h"
        )


if __name__ == "__main__":
    np.set_printoptions(precision=3)
    main()
