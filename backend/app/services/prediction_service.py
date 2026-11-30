"""Training, model registry and predictions.

Artefacts are joblib files written by this platform into ``Settings.models_dir``
(``MODEL_STORAGE=filesystem``, the default) or into the ``ml_artifacts`` table
(``MODEL_STORAGE=database``, for serverless deployments without a persistent filesystem).
joblib uses pickle: artefacts are only loaded from that directory or table, are written only
by the training service and are never accepted from users.
"""

from __future__ import annotations

import hashlib
import io
import logging
import tempfile
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session, object_session

from app.core.config import ModelStorage, Settings
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.models import MLArtifact, MLModel, Prediction, SimulationEvent, SimulationRun, VesselVisit
from app.schemas.prediction import FeatureInput, TrainingRequest
from app.services.dataset_service import get_dataset, load_records
from intelligence.domain.enums import PredictionTarget, RunStatus
from intelligence.prediction import PIPELINE_VERSION
from intelligence.prediction.evaluation.metrics import classification_metrics, regression_metrics
from intelligence.prediction.features.extract import (
    FEATURES,
    ReplayContext,
    extract_features,
    labels_from_events,
)
from intelligence.prediction.models.candidates import CLASSES, risk_class
from intelligence.prediction.training.dataset_builder import TrainingDataSpec
from intelligence.prediction.training.trainer import label_definition, predict_frame, train_all
from intelligence.simulation.events import EventType, SimEvent

logger = logging.getLogger("app.prediction")


def models_root(settings: Settings) -> Path:
    root = Path(settings.models_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


@lru_cache(maxsize=32)
def _load_artifact(path: str):
    import joblib

    return joblib.load(path)


class _StoredArtifactCache:
    """Small per-instance cache of estimators loaded from ``ml_artifacts``.

    Artefact paths contain the training-run id and are never rewritten, so a cached entry can
    only go stale if the row disappears; the checksum is part of the key to be safe.
    """

    def __init__(self, capacity: int = 8) -> None:
        self.capacity = capacity
        self._items: OrderedDict[tuple[str, str], Any] = OrderedDict()
        self._lock = threading.Lock()

    def get_or_load(self, key: tuple[str, str], load) -> Any:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        value = load()
        with self._lock:
            self._items[key] = value
            while len(self._items) > self.capacity:
                self._items.popitem(last=False)
        return value


_stored_cache = _StoredArtifactCache()


def _load_stored_estimator(model: MLModel) -> Any:
    import joblib

    db = object_session(model)
    if db is None:  # pragma: no cover - models always come from a session here
        raise ConflictError(f"model {model.version} is not attached to a database session")
    digest = db.scalar(select(MLArtifact.sha256).where(MLArtifact.path == model.artifact_path))
    if digest is None:
        raise ConflictError(f"artefact of model {model.version} is missing from the database")

    def load() -> Any:
        content = db.scalar(
            select(MLArtifact.content).where(MLArtifact.path == model.artifact_path)
        )
        if content is None or hashlib.sha256(content).hexdigest() != digest:
            raise ConflictError(f"artefact of model {model.version} is missing or corrupted")
        return joblib.load(io.BytesIO(content))

    return _stored_cache.get_or_load((model.artifact_path, digest), load)


def store_artifacts(db: Session, root: Path, run_id: str) -> list[MLArtifact]:
    """Add every file of a training run (under ``root/run_id``) to ``ml_artifacts``.

    Not committed here: the caller commits them together with the model rows.
    """
    rows: list[MLArtifact] = []
    for file in sorted((root / run_id).rglob("*")):
        if not file.is_file():
            continue
        content = file.read_bytes()
        rows.append(
            MLArtifact(
                path=file.relative_to(root).as_posix(),
                training_run=run_id,
                content=content,
                size_bytes=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
            )
        )
    db.add_all(rows)
    return rows


def load_estimator(settings: Settings, model: MLModel) -> Any:
    if settings.model_storage is ModelStorage.DATABASE:
        return _load_stored_estimator(model)
    root = models_root(settings)
    path = (root / model.artifact_path).resolve()
    if root not in path.parents or not path.is_file():
        raise ConflictError(
            f"artefact of model {model.version} is missing or outside the models directory"
        )
    return _load_artifact(str(path))


# ---------------------------------------------------------------------------- training
def train(
    db: Session, settings: Settings, request: TrainingRequest
) -> tuple[str, dict, list[MLModel]]:
    cap = settings.training_episodes_cap
    if cap is not None and request.episodes > cap:
        # Refused, not silently reduced: each episode is a full simulated 30-day scenario.
        raise UnprocessableError(
            f"episodes {request.episodes} exceeds this deployment's limit of {cap} simulated "
            "training episodes (MAX_TRAINING_EPISODES)",
            details=[{"loc": ["episodes"], "msg": f"must be <= {cap}"}],
        )
    try:
        spec = TrainingDataSpec(
            episodes=request.episodes,
            base_seed=request.base_seed,
            validation_fraction=request.validation_fraction,
            test_fraction=request.test_fraction,
        )
    except ValidationError as exc:  # e.g. too few episodes for a time-aware split
        raise UnprocessableError(
            "invalid training specification",
            details=[{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()],
        ) from exc
    if settings.model_storage is ModelStorage.DATABASE:
        # Train into a temporary directory (the only writable place on serverless), then keep
        # the files in ml_artifacts, committed in the same transaction as the model rows.
        with tempfile.TemporaryDirectory(prefix="smartport-models-") as tmp:
            result = train_all(spec, Path(tmp))
            store_artifacts(db, Path(tmp), result.run_id)
    else:
        result = train_all(spec, models_root(settings))
    rows: list[MLModel] = []
    for m in result.models:
        rows.append(
            MLModel(
                version=m.version,
                task=m.task,
                algorithm=m.algorithm,
                kind=m.kind,
                training_run=result.run_id,
                is_active=False,
                selected_on_validation=m.selected,
                artifact_path=m.artifact_path,
                features=list(FEATURES),
                hyperparameters=m.params,
                label_definition=label_definition(m.task),
                metrics={"validation": m.validation, "test": m.test, "importances": m.importances},
                training_spec={
                    **spec.model_dump(mode="json"),
                    "fingerprint": result.fingerprint,
                    "splits": result.report["splits"],
                },
                pipeline_version=PIPELINE_VERSION,
            )
        )
    db.add_all(rows)
    for task in PredictionTarget:
        selected = [r for r in rows if r.task is task and r.selected_on_validation]
        if selected:
            db.execute(update(MLModel).where(MLModel.task == task).values(is_active=False))
            selected[0].is_active = True
    db.commit()
    for r in rows:
        db.refresh(r)
    logger.info(
        "ml_training run=%s models=%s seconds=%s",
        result.run_id,
        len(rows),
        result.report["training_seconds"],
    )
    return result.run_id, result.report, rows


def get_model(db: Session, model_id: int) -> MLModel:
    model = db.get(MLModel, model_id)
    if model is None:
        raise NotFoundError(f"model {model_id} not found")
    return model


def activate(db: Session, model_id: int) -> MLModel:
    model = get_model(db, model_id)
    db.execute(update(MLModel).where(MLModel.task == model.task).values(is_active=False))
    model.is_active = True
    db.commit()
    db.refresh(model)
    return model


def resolve_model(db: Session, task: PredictionTarget, model_id: int | None) -> MLModel:
    if model_id is not None:
        model = get_model(db, model_id)
        if model.task is not task:
            raise UnprocessableError(
                f"model {model_id} predicts {model.task.value}, not {task.value}"
            )
        return model
    model = db.scalar(select(MLModel).where(MLModel.task == task, MLModel.is_active.is_(True)))
    if model is None:
        raise ConflictError(
            f"no active {task.value} model: train models first (POST /predictions/models/train)"
        )
    return model


# ---------------------------------------------------------------------------- predictions
def _predict(settings: Settings, wait_model: MLModel, risk_model: MLModel, X: pd.DataFrame):
    if wait_model.features != FEATURES or risk_model.features != FEATURES:
        raise ConflictError("model feature list differs from the current feature pipeline; retrain")
    waits = predict_frame(PredictionTarget.WAITING_TIME_H, load_estimator(settings, wait_model), X)
    risks = predict_frame(PredictionTarget.CONGESTION_RISK, load_estimator(settings, risk_model), X)
    return waits, risks


def _store(
    db, wait_model, risk_model, features, wait, risk, dataset_id=None, visit_id=None
) -> list[Prediction]:
    rows = [
        Prediction(
            dataset_id=dataset_id,
            visit_id=visit_id,
            target=PredictionTarget.WAITING_TIME_H,
            predicted_value=wait["waiting_time_h"],
            model_name=wait_model.algorithm,
            model_version=wait_model.version,
            features=features,
        ),
        Prediction(
            dataset_id=dataset_id,
            visit_id=visit_id,
            target=PredictionTarget.CONGESTION_RISK,
            predicted_class=risk["risk"],
            model_name=risk_model.algorithm,
            model_version=risk_model.version,
            features={**features, "probabilities": risk["probabilities"]},
        ),
    ]
    db.add_all(rows)
    return rows


def predict_features(
    db: Session,
    settings: Settings,
    features: FeatureInput,
    wait_id: int | None,
    risk_id: int | None,
) -> tuple[dict, dict, MLModel, MLModel, list[int]]:
    wait_model = resolve_model(db, PredictionTarget.WAITING_TIME_H, wait_id)
    risk_model = resolve_model(db, PredictionTarget.CONGESTION_RISK, risk_id)
    values = features.model_dump(mode="json")
    waits, risks = _predict(settings, wait_model, risk_model, pd.DataFrame([values]))
    rows = _store(db, wait_model, risk_model, values, waits[0], risks[0])
    db.commit()
    return waits[0], risks[0], wait_model, risk_model, [r.id for r in rows]


def predict_simulation_run(db: Session, settings: Settings, run_id: int) -> dict[str, Any]:
    """Predict, for every visit of a stored simulation run, from its state at arrival."""
    run = db.get(SimulationRun, run_id)
    if run is None:
        raise NotFoundError(f"simulation run {run_id} not found")
    if run.status is not RunStatus.COMPLETED or not run.summary:
        raise UnprocessableError("only COMPLETED simulation runs can be used")
    wait_model = resolve_model(db, PredictionTarget.WAITING_TIME_H, None)
    risk_model = resolve_model(db, PredictionTarget.CONGESTION_RISK, None)
    dataset = get_dataset(db, run.dataset_id)
    records = load_records(db, dataset)
    cfg = run.configuration
    ctx = ReplayContext(
        ds=records,
        yard_capacity=run.summary["yard"]["capacity"],
        yard_initial=run.summary["yard"]["initial"],
        length_margin_m=cfg["length_margin_m"],
        under_keel_clearance_m=cfg["under_keel_clearance_m"],
        min_cranes_per_vessel=cfg["min_cranes_per_vessel"],
        max_cranes_per_vessel=cfg["max_cranes_per_vessel"],
        crane_spacing_m=cfg["crane_spacing_m"],
    )
    events = [
        SimEvent(
            r.seq,
            r.sim_hours,
            EventType(r.event_type),
            r.visit_code,
            r.berth_code,
            r.crane_code,
            r.quantity,
            r.details,
        )
        for r in db.scalars(
            select(SimulationEvent)
            .where(SimulationEvent.run_id == run.id)
            .order_by(SimulationEvent.seq)
        )
    ]
    features = extract_features(events, ctx)
    if not features:
        raise UnprocessableError("the run contains no vessel arrival")
    actual = labels_from_events(events)
    codes = sorted(features)
    X = pd.DataFrame([features[c] for c in codes])
    waits, risks = _predict(settings, wait_model, risk_model, X)
    visit_ids = dict(
        db.execute(
            select(VesselVisit.visit_code, VesselVisit.id).where(
                VesselVisit.dataset_id == dataset.id
            )
        ).all()
    )
    items = []
    for code, w, r in zip(codes, waits, risks, strict=True):
        _store(db, wait_model, risk_model, features[code], w, r, dataset.id, visit_ids.get(code))
        sim = actual.get(code)
        items.append(
            {
                "visit_code": code,
                "predicted_waiting_h": w["waiting_time_h"],
                "predicted_risk": r["risk"],
                "risk_probabilities": r["probabilities"],
                "simulated_waiting_h": None if sim is None else round(sim, 4),
                "simulated_risk": None if sim is None else CLASSES[risk_class(sim)],
            }
        )
    db.commit()
    known = [i for i in items if i["simulated_waiting_h"] is not None]
    note = "comparison with the outcomes of THIS simulated run (synthetic, single run)"
    trained_on = str((wait_model.training_spec or {}).get("strategy", "FIFO"))
    if run.strategy != trained_on:
        # Training episodes are simulated with one berth policy (FIFO, see LIMITATIONS).
        note += (
            f"; this run uses the {run.strategy} policy, while the models were trained on "
            f"{trained_on}-policy simulations only, so its predictions are out of the training "
            "distribution"
        )
    agreement: dict[str, Any] = {
        "note": note,
        "visits_compared": len(known),
        "run_strategy": run.strategy,
    }
    if known:
        reg = regression_metrics(
            [i["simulated_waiting_h"] for i in known], [i["predicted_waiting_h"] for i in known]
        )
        cls = classification_metrics(
            [CLASSES.index(i["simulated_risk"]) for i in known],
            [CLASSES.index(i["predicted_risk"]) for i in known],
            None,
        )
        agreement.update(
            {
                "mae_h": reg["mae_h"],
                "rmse_h": reg["rmse_h"],
                "risk_accuracy": cls["accuracy"],
                "risk_macro_f1": cls["macro_f1"],
                "confusion_matrix": cls["confusion_matrix"],
            }
        )
    return {
        "run": run,
        "dataset_id": dataset.id,
        "wait_model": wait_model,
        "risk_model": risk_model,
        "items": items,
        "agreement": agreement,
    }
