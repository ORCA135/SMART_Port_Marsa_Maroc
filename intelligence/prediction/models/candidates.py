"""Candidate models (baselines + learners) as scikit-learn compatible pipelines.

Every learner is a Pipeline(ColumnTransformer -> estimator). The transformer (scaling,
one-hot encoding) is part of the pipeline, so it is fitted only on the data the pipeline is
fitted on (the training split). It can never see validation or test data.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin, RegressorMixin, clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier, XGBRegressor

from intelligence.prediction.features.extract import CATEGORICAL_FEATURES, NUMERIC_FEATURES

RANDOM_STATE = 42

# Congestion risk classes, derived from the vessel's realised waiting time (hours).
CLASSES = ["LOW", "MEDIUM", "HIGH"]
CLASS_THRESHOLDS_H = (1.0, 12.0)  # LOW < 1 h <= MEDIUM < 12 h <= HIGH


def risk_class(waiting_h: float) -> int:
    low, high = CLASS_THRESHOLDS_H
    return 0 if waiting_h < low else (1 if waiting_h < high else 2)


def _preprocessor(scale: bool) -> ColumnTransformer:
    return ColumnTransformer(
        [
            ("num", StandardScaler() if scale else "passthrough", NUMERIC_FEATURES),
            (
                "cat",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                CATEGORICAL_FEATURES,
            ),
        ],
        verbose_feature_names_out=False,
    )


# ---------------------------------------------------------------------------- baselines
def _bucket(df: pd.DataFrame) -> pd.Series:
    """Queue rule bucket: vessels already waiting (0, 1, 2, 3+) x a compatible berth free now."""
    q = df["queue_length"].clip(upper=3).astype(int)
    free = (df["free_compatible_berths"] > 0).astype(int)
    return q * 2 + free


class QueueRuleRegressor(RegressorMixin, BaseEstimator):
    """Predicts the training mean waiting time of the vessel's (queue, free berth) bucket."""

    def fit(self, X: pd.DataFrame, y) -> QueueRuleRegressor:
        y = np.asarray(y, dtype=float)
        buckets = _bucket(X).to_numpy()
        self.global_mean_ = float(y.mean())
        self.table_ = {int(b): float(y[buckets == b].mean()) for b in np.unique(buckets)}
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.array([self.table_.get(int(b), self.global_mean_) for b in _bucket(X)])


class QueueRuleClassifier(ClassifierMixin, BaseEstimator):
    """Training class frequencies per (queue, free berth) bucket; predicts the most frequent."""

    def fit(self, X: pd.DataFrame, y) -> QueueRuleClassifier:
        y = np.asarray(y, dtype=int)
        self.classes_ = np.arange(len(CLASSES))
        buckets = _bucket(X).to_numpy()
        prior = np.bincount(y, minlength=len(CLASSES)) / len(y)
        self.prior_ = prior
        self.table_ = {
            int(b): np.bincount(y[buckets == b], minlength=len(CLASSES)) / (buckets == b).sum()
            for b in np.unique(buckets)
        }
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return np.vstack([self.table_.get(int(b), self.prior_) for b in _bucket(X)])

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self.predict_proba(X).argmax(axis=1)


class NonNegativeRegressor(RegressorMixin, BaseEstimator):
    """Wraps a regressor and clips predictions at 0 h (a waiting time cannot be negative)."""

    def __init__(self, estimator: Any = None) -> None:
        self.estimator = estimator

    def fit(self, X, y, **kwargs) -> NonNegativeRegressor:
        self.estimator_ = clone(self.estimator).fit(X, y, **kwargs)
        return self

    def predict(self, X) -> np.ndarray:
        return np.clip(self.estimator_.predict(X), 0.0, None)


# ---------------------------------------------------------------------------- candidates
@dataclass
class Candidate:
    name: str
    kind: str  # "baseline" | "learner"
    factory: Callable[..., Any]
    grid: list[dict[str, Any]] = field(default_factory=lambda: [{}])
    sample_weighted: bool = False  # XGBoost classifier: balance classes via sample weights


def regression_candidates() -> list[Candidate]:
    return [
        Candidate("mean_baseline", "baseline", lambda: DummyRegressor(strategy="mean")),
        Candidate("queue_rule_baseline", "baseline", lambda: QueueRuleRegressor()),
        Candidate(
            "linear_regression",
            "learner",
            lambda: Pipeline(
                [("prep", _preprocessor(True)), ("model", NonNegativeRegressor(LinearRegression()))]
            ),
        ),
        Candidate(
            "random_forest",
            "learner",
            lambda n_estimators, min_samples_leaf: Pipeline(
                [
                    ("prep", _preprocessor(False)),
                    (
                        "model",
                        RandomForestRegressor(
                            n_estimators=n_estimators,
                            min_samples_leaf=min_samples_leaf,
                            random_state=RANDOM_STATE,
                            n_jobs=-1,
                        ),
                    ),
                ]
            ),
            grid=[{"n_estimators": 300, "min_samples_leaf": leaf} for leaf in (1, 5, 10)],
        ),
        Candidate(
            "xgboost",
            "learner",
            lambda max_depth, n_estimators: Pipeline(
                [
                    ("prep", _preprocessor(False)),
                    (
                        "model",
                        NonNegativeRegressor(
                            XGBRegressor(
                                max_depth=max_depth,
                                n_estimators=n_estimators,
                                learning_rate=0.05,
                                subsample=0.8,
                                colsample_bytree=0.8,
                                random_state=RANDOM_STATE,
                                n_jobs=4,
                                tree_method="hist",
                            )
                        ),
                    ),
                ]
            ),
            grid=[{"max_depth": d, "n_estimators": n} for d in (3, 5) for n in (200, 400)],
        ),
    ]


def classification_candidates() -> list[Candidate]:
    return [
        Candidate("majority_baseline", "baseline", lambda: DummyClassifier(strategy="prior")),
        Candidate("queue_rule_baseline", "baseline", lambda: QueueRuleClassifier()),
        Candidate(
            "logistic_regression",
            "learner",
            lambda C: Pipeline(
                [
                    ("prep", _preprocessor(True)),
                    ("model", LogisticRegression(C=C, class_weight="balanced", max_iter=5000)),
                ]
            ),
            grid=[{"C": c} for c in (0.1, 1.0, 10.0)],
        ),
        Candidate(
            "random_forest",
            "learner",
            lambda min_samples_leaf: Pipeline(
                [
                    ("prep", _preprocessor(False)),
                    (
                        "model",
                        RandomForestClassifier(
                            n_estimators=300,
                            min_samples_leaf=min_samples_leaf,
                            class_weight="balanced_subsample",
                            random_state=RANDOM_STATE,
                            n_jobs=-1,
                        ),
                    ),
                ]
            ),
            grid=[{"min_samples_leaf": leaf} for leaf in (1, 5, 10)],
        ),
        Candidate(
            "xgboost",
            "learner",
            lambda max_depth, n_estimators: Pipeline(
                [
                    ("prep", _preprocessor(False)),
                    (
                        "model",
                        XGBClassifier(
                            max_depth=max_depth,
                            n_estimators=n_estimators,
                            learning_rate=0.05,
                            subsample=0.8,
                            colsample_bytree=0.8,
                            objective="multi:softprob",
                            num_class=len(CLASSES),
                            random_state=RANDOM_STATE,
                            n_jobs=4,
                            tree_method="hist",
                        ),
                    ),
                ]
            ),
            grid=[{"max_depth": d, "n_estimators": n} for d in (3, 5) for n in (200, 400)],
            sample_weighted=True,
        ),
    ]
