"""Train, select, evaluate and persist the waiting-time and congestion-risk models.

Protocol (no test data is used for any decision):
1. Build the synthetic history and split it chronologically (train / validation / test).
2. For every candidate and hyper-parameter setting: fit on TRAIN, score on VALIDATION.
3. Keep each candidate's best setting; its validation metrics come from the train-only fit.
4. Refit that setting on TRAIN + VALIDATION (still strictly before the test period).
5. Evaluate once on TEST.
6. The selected model per task = best VALIDATION score among all candidates, baselines included.
"""

from __future__ import annotations

import json
import platform
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.inspection import permutation_importance
from sklearn.utils.class_weight import compute_sample_weight

from intelligence.domain.enums import PredictionTarget
from intelligence.prediction import LIMITATIONS, PIPELINE_VERSION
from intelligence.prediction.evaluation.metrics import (
    bootstrap_ci,
    classification_metrics,
    paired_bootstrap_difference,
    regression_metrics,
)
from intelligence.prediction.features.catalog import EXCLUDED_AS_LEAKAGE, FEATURE_CATALOG
from intelligence.prediction.features.extract import FEATURES
from intelligence.prediction.models.candidates import (
    CLASS_THRESHOLDS_H,
    CLASSES,
    RANDOM_STATE,
    Candidate,
    classification_candidates,
    regression_candidates,
    risk_class,
)
from intelligence.prediction.training.dataset_builder import (
    TrainingDataSpec,
    build_dataset,
    chronological_split,
)

TASK_SHORT = {PredictionTarget.WAITING_TIME_H: "wait", PredictionTarget.CONGESTION_RISK: "risk"}


def label_definition(task: PredictionTarget) -> dict[str, Any]:
    if task is PredictionTarget.WAITING_TIME_H:
        return {
            "target": "waiting_h",
            "definition": "berth allocation time - actual arrival (hours)",
            "prediction_time": "vessel actual arrival",
        }
    low, high = CLASS_THRESHOLDS_H
    return {
        "target": "congestion_risk",
        "classes": CLASSES,
        "definition": (
            f"LOW: wait < {low} h; MEDIUM: {low} h <= wait < {high} h; HIGH: wait >= {high} h"
        ),
        "decision_rule": "argmax of predicted class probabilities (no threshold tuning)",
        "prediction_time": "vessel actual arrival",
    }


@dataclass
class TrainedModel:
    task: PredictionTarget
    algorithm: str
    kind: str
    params: dict[str, Any]
    estimator: Any
    validation: dict[str, Any]
    test: dict[str, Any]
    selection_score: float
    version: str = ""
    selected: bool = False
    artifact_path: str | None = None
    importances: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class TrainingResult:
    spec: TrainingDataSpec
    fingerprint: str
    run_id: str
    models: list[TrainedModel]
    report: dict[str, Any]


def _fit(cand: Candidate, params: dict, task: PredictionTarget, X: pd.DataFrame, y: np.ndarray):
    est = cand.factory(**params)
    if cand.sample_weighted and task is PredictionTarget.CONGESTION_RISK:
        est.fit(X, y, model__sample_weight=compute_sample_weight("balanced", y))
    else:
        est.fit(X, y)
    return est


def _score(task: PredictionTarget, est, X: pd.DataFrame, y: np.ndarray) -> tuple[dict, float]:
    if task is PredictionTarget.WAITING_TIME_H:
        m = regression_metrics(y, est.predict(X))
        return m, -m["mae_h"]  # higher is better
    proba = est.predict_proba(X) if hasattr(est, "predict_proba") else None
    m = classification_metrics(y, np.asarray(est.predict(X), int), proba)
    return m, m["macro_f1"]


def _split_info(name: str, part: pd.DataFrame) -> dict[str, Any]:
    y_cls = part["waiting_h"].map(risk_class)
    return {
        "split": name,
        "rows": int(len(part)),
        "episodes": sorted(int(e) for e in part["episode"].unique()),
        "t_global_h": [float(part["t_global_h"].min()), float(part["t_global_h"].max())],
        "regimes": {k: int(v) for k, v in part["regime"].value_counts().sort_index().items()},
        "class_balance": {CLASSES[i]: int((y_cls == i).sum()) for i in range(len(CLASSES))},
        "mean_waiting_h": round(float(part["waiting_h"].mean()), 4),
    }


def train_all(spec: TrainingDataSpec, artifacts_dir: Path | None = None) -> TrainingResult:
    started = time.perf_counter()
    df = build_dataset(spec)
    train, val, test = chronological_split(df, spec)
    train_val = pd.concat([train, val])
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    fingerprint = spec.fingerprint()
    run_id = f"{stamp}-{fingerprint}"
    models: list[TrainedModel] = []

    tasks = [
        (
            PredictionTarget.WAITING_TIME_H,
            regression_candidates(),
            lambda d: d["waiting_h"].to_numpy(float),
        ),
        (
            PredictionTarget.CONGESTION_RISK,
            classification_candidates(),
            lambda d: d["waiting_h"].map(risk_class).to_numpy(int),
        ),
    ]
    for task, candidates, target in tasks:
        y_tr, y_va, y_te, y_tv = target(train), target(val), target(test), target(train_val)
        task_models = []
        for cand in candidates:
            best: tuple[float, dict, dict] | None = None
            for params in cand.grid:
                est = _fit(cand, params, task, train[FEATURES], y_tr)
                metrics, score = _score(task, est, val[FEATURES], y_va)
                if best is None or score > best[0]:
                    best = (score, params, metrics)
            assert best is not None
            score, params, val_metrics = best
            final = _fit(cand, params, task, train_val[FEATURES], y_tv)
            test_metrics, _ = _score(task, final, test[FEATURES], y_te)
            metric = "mae_h" if task is PredictionTarget.WAITING_TIME_H else "macro_f1"
            test_metrics["bootstrap_ci"] = bootstrap_ci(y_te, final.predict(test[FEATURES]), metric)
            task_models.append(
                TrainedModel(
                    task,
                    cand.name,
                    cand.kind,
                    params,
                    final,
                    val_metrics,
                    test_metrics,
                    score,
                    version=f"{TASK_SHORT[task]}-{cand.name}-{fingerprint}-{stamp}",
                )
            )
        chosen = max(task_models, key=lambda m: (m.selection_score, m.kind == "baseline"))
        chosen.selected = True
        baseline = max(
            (m for m in task_models if m.kind == "baseline"), key=lambda m: m.selection_score
        )
        if chosen is not baseline:
            metric = "mae_h" if task is PredictionTarget.WAITING_TIME_H else "macro_f1"
            chosen.test["vs_best_baseline"] = {
                "baseline": baseline.algorithm,
                **paired_bootstrap_difference(
                    y_te,
                    chosen.estimator.predict(test[FEATURES]),
                    baseline.estimator.predict(test[FEATURES]),
                    metric,
                ),
            }
        scoring = (
            "neg_mean_absolute_error" if task is PredictionTarget.WAITING_TIME_H else "f1_macro"
        )
        imp = permutation_importance(
            chosen.estimator,
            test[FEATURES],
            y_te,
            scoring=scoring,
            n_repeats=5,
            random_state=RANDOM_STATE,
        )
        chosen.importances = sorted(
            (
                {
                    "feature": f,
                    "importance_mean": round(float(m), 6),
                    "importance_std": round(float(s), 6),
                }
                for f, m, s in zip(FEATURES, imp.importances_mean, imp.importances_std, strict=True)
            ),
            key=lambda r: -r["importance_mean"],
        )
        models.extend(task_models)

    report = {
        "pipeline_version": PIPELINE_VERSION,
        "run_id": run_id,
        "fingerprint": fingerprint,
        "spec": spec.model_dump(mode="json"),
        "splits": [
            _split_info(n, p) for n, p in (("train", train), ("validation", val), ("test", test))
        ],
        "protocol": __doc__.strip(),
        "features": {
            f: {"description": d, "available_because": a} for f, (d, a) in FEATURE_CATALOG.items()
        },
        "excluded_as_leakage": EXCLUDED_AS_LEAKAGE,
        "labels": {t.value: label_definition(t) for t, _, _ in tasks},
        "limitations": LIMITATIONS,
        "environment": {
            "python": platform.python_version(),
            "scikit_learn": sklearn.__version__,
            "xgboost": xgboost.__version__,
            "numpy": np.__version__,
            "pandas": pd.__version__,
        },
        "training_seconds": round(time.perf_counter() - started, 3),
        "models": [
            {
                "task": m.task.value,
                "algorithm": m.algorithm,
                "kind": m.kind,
                "params": m.params,
                "selected": m.selected,
                "version": m.version,
                "validation": m.validation,
                "test": m.test,
                "importances": m.importances[:10],
            }
            for m in models
        ],
    }
    if artifacts_dir is not None:
        root = artifacts_dir / run_id
        for m in models:
            path = root / TASK_SHORT[m.task] / f"{m.algorithm}.joblib"
            path.parent.mkdir(parents=True, exist_ok=True)
            joblib.dump(m.estimator, path)
            m.artifact_path = path.relative_to(artifacts_dir).as_posix()
        (root / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return TrainingResult(spec, fingerprint, run_id, models, report)


def predict_frame(task: PredictionTarget, estimator: Any, X: pd.DataFrame) -> list[dict[str, Any]]:
    """Predictions for a feature frame (columns = FEATURES)."""
    X = X[FEATURES]
    if task is PredictionTarget.WAITING_TIME_H:
        return [{"waiting_time_h": round(max(0.0, float(v)), 4)} for v in estimator.predict(X)]
    proba = estimator.predict_proba(X)
    return [
        {
            "risk": CLASSES[int(np.argmax(p))],
            "probabilities": {c: round(float(p[i]), 4) for i, c in enumerate(CLASSES)},
        }
        for p in proba
    ]
