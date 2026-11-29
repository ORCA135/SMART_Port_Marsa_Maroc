"""Evaluation metrics (regression and classification)."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_recall_fscore_support,
    r2_score,
    roc_auc_score,
)

from intelligence.prediction.models.candidates import CLASSES


def _r(x: float) -> float:
    return round(float(x), 6)


def regression_metrics(y_true, y_pred) -> dict[str, Any]:
    y_true, y_pred = np.asarray(y_true, float), np.asarray(y_pred, float)
    waited = y_true >= 1 / 60
    out: dict[str, Any] = {
        "n": int(len(y_true)),
        "mae_h": _r(mean_absolute_error(y_true, y_pred)),
        "rmse_h": _r(np.sqrt(mean_squared_error(y_true, y_pred))),
        "r2": _r(r2_score(y_true, y_pred)) if len(y_true) > 1 and y_true.std() > 0 else None,
        # the label is zero-inflated: report both regimes separately
        "mae_h_waiting_vessels": _r(mean_absolute_error(y_true[waited], y_pred[waited]))
        if waited.any()
        else None,
        "mae_h_non_waiting_vessels": _r(mean_absolute_error(y_true[~waited], y_pred[~waited]))
        if (~waited).any()
        else None,
        "share_waiting": _r(waited.mean()),
    }
    return out


def classification_metrics(y_true, y_pred, proba: np.ndarray | None) -> dict[str, Any]:
    labels = list(range(len(CLASSES)))
    y_true, y_pred = np.asarray(y_true, int), np.asarray(y_pred, int)
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=labels, zero_division=0
    )
    out: dict[str, Any] = {
        "n": int(len(y_true)),
        "accuracy": _r(accuracy_score(y_true, y_pred)),
        "macro_f1": _r(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0)),
        "per_class": {
            CLASSES[i]: {
                "precision": _r(precision[i]),
                "recall": _r(recall[i]),
                "f1": _r(f1[i]),
                "support": int(support[i]),
            }
            for i in labels
        },
        "confusion_matrix": {
            "labels": CLASSES,
            "rows_true_cols_predicted": confusion_matrix(y_true, y_pred, labels=labels).tolist(),
        },
        "class_balance": {CLASSES[i]: int((y_true == i).sum()) for i in labels},
    }
    present = np.unique(y_true)
    if proba is None:
        out["roc_auc_ovr_macro"] = None
        out["roc_auc_note"] = "model has no probability output"
    elif len(present) < len(labels):
        out["roc_auc_ovr_macro"] = None
        out["roc_auc_note"] = "undefined: not every class is present in this split"
    else:
        out["roc_auc_ovr_macro"] = _r(
            roc_auc_score(y_true, proba, multi_class="ovr", average="macro", labels=labels)
        )
    return out


def bootstrap_ci(
    y_true, y_pred, metric: str, n_resamples: int = 1000, seed: int = 0, level: float = 0.95
) -> dict[str, Any]:
    """Percentile bootstrap CI of a test metric (resampling test rows with replacement).

    ``metric``: "mae_h" (regression) or "macro_f1" (classification). It quantifies the
    sampling uncertainty of the *test set*, not of the model training.
    """
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    rng = np.random.default_rng(seed)
    labels = list(range(len(CLASSES)))
    values = []
    for _ in range(n_resamples):
        idx = rng.integers(0, len(y_true), len(y_true))
        if metric == "mae_h":
            values.append(mean_absolute_error(y_true[idx], y_pred[idx]))
        else:
            values.append(
                f1_score(y_true[idx], y_pred[idx], labels=labels, average="macro", zero_division=0)
            )
    lo, hi = np.percentile(values, [100 * (1 - level) / 2, 100 * (1 + level) / 2])
    return {
        "metric": metric,
        "level": level,
        "low": _r(lo),
        "high": _r(hi),
        "resamples": n_resamples,
    }


def paired_bootstrap_difference(
    y_true, pred_a, pred_b, metric: str, n_resamples: int = 1000, seed: int = 0, level: float = 0.95
) -> dict[str, Any]:
    """CI of metric(model A) - metric(model B) on the SAME resampled test rows (paired).

    For "mae_h" a negative difference means A is better; for "macro_f1" a positive one does.
    """
    y_true, pred_a, pred_b = np.asarray(y_true), np.asarray(pred_a), np.asarray(pred_b)
    rng = np.random.default_rng(seed)
    labels = list(range(len(CLASSES)))

    def score(y, p):
        if metric == "mae_h":
            return mean_absolute_error(y, p)
        return f1_score(y, p, labels=labels, average="macro", zero_division=0)

    diffs = []
    for _ in range(n_resamples):
        idx = rng.integers(0, len(y_true), len(y_true))
        diffs.append(score(y_true[idx], pred_a[idx]) - score(y_true[idx], pred_b[idx]))
    lo, hi = np.percentile(diffs, [100 * (1 - level) / 2, 100 * (1 + level) / 2])
    better = (hi < 0) if metric == "mae_h" else (lo > 0)
    return {
        "metric": metric,
        "difference": _r(score(y_true, pred_a) - score(y_true, pred_b)),
        "low": _r(lo),
        "high": _r(hi),
        "level": level,
        "a_significantly_better": bool(better),
    }
