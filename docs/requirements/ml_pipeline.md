# Machine-learning pipeline (Milestone 5)

Code: `intelligence/prediction/` (framework-independent) · API: `/api/v1/predictions` ·
Pipeline version: `prediction-pipeline/1.0.0`.

> **Limitation (shown in every API response and report).** The models are trained only on
> synthetic data produced by this platform's generator and SimPy simulation (FIFO berth
> policy). They show that the *synthetic assumptions* can be learned. They are **not**
> validated for the Port of Casablanca / Marsa Maroc and must not be used for operational
> decisions.

## Tasks

| Task | Target | Definition |
|------|--------|------------|
| Regression | `WAITING_TIME_H` | berth allocation time − actual arrival (hours) |
| Classification | `CONGESTION_RISK` | LOW: wait < 1 h · MEDIUM: 1 h ≤ wait < 12 h · HIGH: wait ≥ 12 h |

**Prediction time t0 = the vessel's actual arrival.** The class thresholds were chosen from
the label distribution: 86% of vessels do not wait, and the median of positive waits is
about 10 h. A 1 h / 4 h split would have left MEDIUM with about 3% of samples; 1 h / 12 h
gives roughly 87% / 7% / 6%. They are documented assumptions, not port standards. The decision
rule is the argmax of the class probabilities, with no threshold tuned on test data.

## Leakage-safe features (point-in-time)

Features are produced by **replaying the simulation event log** up to the vessel's
`VESSEL_ARRIVAL` event (`features/extract.py`). Only events with a smaller sequence number
are used, plus static information known in advance: vessel data, the published schedule
(ETAs, moves) and *planned* maintenance and closures.

| Group | Features |
|-------|----------|
| Vessel / call | length, draft, moves, import share, priority, compatible berths, desired cranes, vessel class |
| Schedule | ETA hour, ETA weekday, arrival delay (ATA − ETA, observed at arrival) |
| Terminal state at t0 | queue length, queue moves, waiting vessels with priority ≥ own, occupied berths, free compatible berths, closed berths, remaining moves at berths, cranes down, cranes idle, yard occupancy ratio |
| Last 24 h | moves handled, berth utilisation, arrivals |
| Next 24 h (published plans only) | scheduled arrivals, scheduled moves, planned maintenance/closures |

The full catalogue, with *why each feature is available at t0*, is
`features/catalog.py` and is included in every training report.

**Deliberately excluded (leakage):** the vessel's own berthing, service or departure times;
other vessels' actual arrival or berthing times after t0 (only ETAs are known); random crane
failures not yet started; scenario/profile labels and seeds; any aggregate computed over a
period that includes the future.

**Tests that enforce it:**
* *Truncation test:* features extracted from the log cut right after the arrival equal the
  features extracted from the full log.
* *Perturbation test:* altering every event after time T, including deleting departures,
  leaves the features of vessels that arrived before T unchanged.
* A guard that no label-derived column is in `FEATURES`.
* A hand-checked feature vector on a deterministic two-vessel run. This test found and
  fixed a window-boundary bug: an arrival at exactly t = 0 had been pruned from the 24 h window.

## Data and time-aware split

* 80 consecutive 30-day **episodes** (= 6.6 years of synthetic history, 2,820 vessel calls),
  each a freshly generated dataset simulated with FIFO. Regimes cycle per episode:
  normal, high demand (×1.3), peak (×1.4 with bursts), disruption.
* **Chronological split at episode boundaries:** episodes 0–47 train, 48–63 validation,
  64–79 test. The validation and test blocks are whole regime cycles, so every split
  contains every regime. Episodes are independent simulations, so no state crosses a
  boundary. Test episodes use seeds never seen in training.

## Protocol (no test data in any decision)

1. Fit each candidate and hyper-parameter setting on TRAIN; score on VALIDATION
   (regression: MAE; classification: macro-F1).
2. Keep each candidate's best setting. Its validation metrics come from the train-only fit.
3. Refit on TRAIN + VALIDATION (strictly before the test period) and evaluate once on TEST.
4. The active model per task is the best on **validation**, baselines included. It is
   *not* re-chosen on test, even when another model scores higher on test.
5. Preprocessing (scaling, one-hot encoding) lives inside each scikit-learn Pipeline, so it
   is fitted only on the data that model is fitted on (tested).

## Candidates

| Kind | Regression | Classification |
|------|------------|----------------|
| Baseline | training mean | majority class (prior) |
| Baseline | queue rule: mean wait per (queue 0/1/2/3+, compatible berth free?) | most frequent class per bucket |
| Linear | Linear Regression (scaled, one-hot; predictions clipped at 0 h) | multinomial Logistic Regression (class-balanced; C ∈ {0.1, 1, 10}) |
| Random Forest | 300 trees, min_samples_leaf ∈ {1, 5, 10} | 300 trees, balanced subsample, leaf ∈ {1, 5, 10} |
| XGBoost | depth ∈ {3, 5} × trees ∈ {200, 400}, lr 0.05 | same grid, class-balanced sample weights |

## Metrics

* Regression: MAE, RMSE, R², and MAE separately for vessels that waited and vessels that did
  not (the label is zero-inflated).
* Classification: accuracy, macro-F1, per-class precision/recall/F1/support, confusion matrix,
  one-vs-rest macro ROC-AUC (`null` with a reason if a class is absent or the model has no
  probabilities), and class balance per split.
* Uncertainty: a percentile **bootstrap 95% CI** of the main test metric for every model, and a
  **paired bootstrap** of the selected model against the best baseline on the same test rows.

## Persistence and registry

* Artefacts: `<MODELS_DIR>/<run_id>/<wait|risk>/<algorithm>.joblib`, plus `report.json`
  (spec, splits, protocol, feature catalogue, leakage exclusions, metrics, library versions).
* Table `ml_models`: version, task, algorithm, kind, training run, active flag, hyper-parameters,
  metrics, feature list, label definition and training specification (with a data fingerprint
  covering the generator and simulation versions).
* joblib uses pickle: artefacts are only loaded from `MODELS_DIR` (resolved paths are checked)
  and are never accepted from clients.
* Every prediction is stored in `predictions` with its model name, model version and input
  features.

## Simplifications

* One labelled sample per vessel at its arrival. Predictions made before arrival (e.g. at
  ETA − 24 h) would need another feature snapshot and are not covered.
* The models learn the FIFO policy of the simulator. Waiting times under other policies
  (PRIORITY, optimised plans) differ. `POST /predictions/simulation-runs/{id}` therefore
  returns `agreement_with_simulation.run_strategy` and, when the run's policy differs from the
  model's training policy, a note saying that its predictions are out of the training
  distribution.
* Congestion risk is derived from the vessel's own waiting time, not from a terminal-level
  congestion index.
