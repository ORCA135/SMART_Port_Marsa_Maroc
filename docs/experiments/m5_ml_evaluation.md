# Experiment M5-1: waiting-time and congestion-risk models

**Date:** 2026-11-28 · **Pipeline:** prediction-pipeline/1.0.0 · scikit-learn 1.9.1, XGBoost 3.4.1
· **Script:** `python scripts/experiments/m5_ml_evaluation.py` (deterministic: fixed seeds)

> All results describe models trained and tested on **synthetic** data. They measure how well
> the synthetic assumptions can be learned, **not** how well real waiting times at the Port of
> Casablanca could be predicted.

## Data

| Split | Episodes | Rows | LOW / MEDIUM / HIGH | Mean wait |
|-------|----------|-----:|--------------------:|----------:|
| train | 0–47 | 1,692 | 1,468 / 134 / 90 | 1.76 h |
| validation | 48–63 | 564 | 485 / 39 / 40 | 2.13 h |
| test | 64–79 | 564 | 491 / 38 / 35 | 1.61 h |

Each split contains all four regimes (normal, high demand, peak, disruption).

## Waiting-time regression (test set, hours)

| Model | Val MAE | Test MAE [95% CI] | RMSE | R² | MAE (waited) | MAE (no wait) |
|-------|--------:|------------------:|-----:|---:|-------------:|--------------:|
| mean baseline | 3.392 | 2.984 [2.658, 3.324] | 5.017 | −0.002 | 10.04 | 1.852 |
| queue-rule baseline | 1.316 | 0.928 [0.708, 1.189] | 3.130 | 0.610 | 6.69 | 0.003 |
| linear regression | 2.644 | 2.007 [1.756, 2.276] | 3.789 | 0.428 | 5.78 | 1.401 |
| **random forest** (selected) | **0.757** | **0.675 [0.493, 0.886]** | 2.518 | 0.748 | 4.83 | 0.007 |
| XGBoost | 0.806 | 0.676 [0.490, 0.887] | 2.440 | 0.763 | 4.63 | 0.042 |

Paired bootstrap on the same test rows, selected model vs best baseline (queue rule):
ΔMAE = **−0.253 h [−0.429, −0.062]**, significantly better.

## Congestion-risk classification (test set)

| Model | Val macro-F1 | Test macro-F1 [95% CI] | Accuracy | ROC-AUC | Recall LOW / MED / HIGH |
|-------|-------------:|-----------------------:|---------:|--------:|------------------------:|
| majority baseline | 0.308 | 0.310 [0.305, 0.315] | 0.871 | 0.500 | 1.00 / 0.00 / 0.00 |
| queue-rule baseline | 0.703 | 0.682 [0.598, 0.752] | 0.933 | 0.974 | 0.99 / 0.63 / 0.46 |
| logistic regression | 0.873 | 0.836 [0.767, 0.892] | 0.963 | 0.986 | 0.99 / 0.79 / 0.77 |
| random forest | 0.890 | 0.830 [0.761, 0.892] | 0.963 | 0.986 | 0.99 / 0.74 / 0.80 |
| **XGBoost** (selected) | **0.924** | **0.809 [0.739, 0.873]** | 0.957 | 0.987 | 0.99 / 0.71 / 0.77 |

Confusion matrix of the selected model (rows = true LOW/MEDIUM/HIGH):
`[[486, 5, 0], [0, 27, 11], [0, 8, 27]]`. Errors happen almost only between MEDIUM and HIGH.
Paired bootstrap vs the queue-rule baseline: Δmacro-F1 = **+0.127 [+0.026, +0.228]**,
significantly better.

**Honest reading:** XGBoost was selected on validation but is not the best model on test.
Logistic regression (0.836) and Random Forest (0.830) score higher, and all three 95% CIs
overlap widely. With only 38 MEDIUM and 35 HIGH test cases, the learners cannot be ranked
reliably. The model choice was **not** revised after looking at the test set.

## Interpretation

* **Most predictive features** (permutation importance on test, selected models): free
  compatible berth now ≫ remaining moves of the vessels at berth > throughput of the last 24 h
  > moves already queued > idle cranes. This is consistent with the queueing mechanism of the
  simulator.
* The physically motivated **queue-rule baseline is strong**: R² 0.61 and near-perfect on
  vessels that do not wait. Learned models improve mainly on vessels that do wait.
* **Linear regression is worse than the queue rule** (MAE 2.0 h vs 0.93 h). The zero-inflated,
  threshold-like waiting process is not linear in the features. Logistic regression is
  competitive for the *classification* task.
* Errors grow with congestion. Per-regime test MAE of the selected regressor: normal 0.27 h,
  disruption 0.50 h, high demand 0.55 h, peak 1.20 h.

## Leakage ablation

Adding one **leaky** feature, the actual time until a compatible berth frees up (known only
afterwards from future departures), to the same Random Forest:

| Features | Test MAE | RMSE | R² |
|----------|---------:|-----:|---:|
| leakage-safe (production) | 0.675 | 2.518 | 0.748 |
| + leaky future feature | **0.470** | 2.418 | 0.767 |

A leaky pipeline would report MAE about 30% better than what is achievable at prediction time.
The production pipeline excludes this information by construction and by test.

## Distribution shift (demand levels never seen in training)

| Demand | Mean wait | Share waiting | Max queue | MAE | RMSE | R² | Macro-F1 |
|--------|----------:|--------------:|----------:|----:|-----:|---:|---------:|
| ×1.6 | 1.94 h | 18% | 2 | 0.69 | 2.15 | 0.825 | 0.870 |
| ×2.2 | 3.61 h | 30% | 5 | 1.41 | 3.57 | 0.803 | 0.863 |
| ×3.0 | 8.91 h | 52% | 8 | **3.40** | 6.74 | 0.768 | 0.837 |

In training, the queue never exceeded 5 vessels, and 92% of training samples have an empty
queue. Absolute errors therefore grow five-fold at ×3.0. R² stays high only because the
waiting times themselves grow. Predictions for terminal states outside the training range
must be treated as extrapolation.

## Limitations

1. Synthetic data only. The models learn the generator's and simulator's assumptions (FIFO,
   lognormal productivity, exponential failures, …), with no real-data validation.
2. A small number of congested cases (MEDIUM/HIGH ≈ 13% of rows) makes model rankings uncertain.
3. A single prediction time (arrival). The FIFO policy is learned implicitly.
4. Out-of-range terminal states degrade accuracy markedly (see the distribution shift above).
