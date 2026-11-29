"""Prediction endpoints (/predictions): model training/registry and predictions."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.crud import ListParams, list_params
from app.api.deps import get_app_settings, get_db_session
from app.core.config import Settings
from app.models import MLModel, Prediction
from app.repositories.base import Repository
from app.schemas.common import Page
from app.schemas.prediction import (
    MLModelRead,
    ModelRef,
    PredictionRead,
    PredictionRequest,
    PredictionResponse,
    RunPredictionItem,
    RunPredictionsResponse,
    TrainingRequest,
    TrainingResponse,
)
from app.services import prediction_service
from intelligence.domain.enums import PredictionTarget

DbSession = Annotated[Session, Depends(get_db_session)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
router = APIRouter(prefix="/predictions", tags=["predictions"])


def _ref(model: MLModel) -> ModelRef:
    return ModelRef(id=model.id, version=model.version, algorithm=model.algorithm)


@router.post(
    "/models/train",
    response_model=TrainingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Simulate a synthetic history, train/evaluate all candidates, activate the "
    "validation-selected model per task",
)
def train_models(
    payload: TrainingRequest, db: DbSession, settings: AppSettings
) -> TrainingResponse:
    run_id, report, rows = prediction_service.train(db, settings, payload)
    return TrainingResponse(
        training_run=run_id, report=report, models=[MLModelRead.model_validate(r) for r in rows]
    )


@router.get("/models", response_model=Page[MLModelRead], summary="List trained models")
def list_models(
    db: DbSession,
    params: Annotated[ListParams, Depends(list_params)],
    task: PredictionTarget | None = None,
    active: bool | None = None,
    training_run: Annotated[str | None, Query(max_length=64)] = None,
) -> Page[MLModelRead]:
    conds = []
    if task is not None:
        conds.append(MLModel.task == task)
    if active is not None:
        conds.append(MLModel.is_active.is_(active))
    if training_run is not None:
        conds.append(MLModel.training_run == training_run)
    items, total = Repository(db, MLModel, "model").list(
        conditions=conds,
        sort=params.sort or "-id",
        sortable=["id", "created_at", "algorithm", "task"],
        limit=params.limit,
        offset=params.offset,
    )
    return Page[MLModelRead](
        items=[MLModelRead.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@router.get("/models/{model_id}", response_model=MLModelRead, summary="Model metadata and metrics")
def get_model(model_id: int, db: DbSession) -> MLModelRead:
    return MLModelRead.model_validate(prediction_service.get_model(db, model_id))


@router.post(
    "/models/{model_id}/activate",
    response_model=MLModelRead,
    summary="Make this model the active one for its task",
)
def activate_model(model_id: int, db: DbSession) -> MLModelRead:
    return MLModelRead.model_validate(prediction_service.activate(db, model_id))


@router.post(
    "",
    response_model=PredictionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Predict waiting time and congestion risk from point-in-time features",
)
def predict(payload: PredictionRequest, db: DbSession, settings: AppSettings) -> PredictionResponse:
    wait, risk, wait_model, risk_model, ids = prediction_service.predict_features(
        db, settings, payload.features, payload.waiting_model_id, payload.risk_model_id
    )
    return PredictionResponse(
        waiting_time_h=wait["waiting_time_h"],
        congestion_risk=risk["risk"],
        risk_probabilities=risk["probabilities"],
        waiting_model=_ref(wait_model),
        risk_model=_ref(risk_model),
        prediction_ids=ids,
    )


@router.post(
    "/simulation-runs/{run_id}",
    response_model=RunPredictionsResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Predict for every visit of a stored simulation run, from its state at arrival",
)
def predict_run(run_id: int, db: DbSession, settings: AppSettings) -> RunPredictionsResponse:
    out = prediction_service.predict_simulation_run(db, settings, run_id)
    return RunPredictionsResponse(
        simulation_run_id=run_id,
        dataset_id=out["dataset_id"],
        waiting_model=_ref(out["wait_model"]),
        risk_model=_ref(out["risk_model"]),
        agreement_with_simulation=out["agreement"],
        items=[RunPredictionItem(**i) for i in out["items"]],
    )


@router.get("", response_model=Page[PredictionRead], summary="Stored predictions")
def list_predictions(
    db: DbSession,
    params: Annotated[ListParams, Depends(list_params)],
    dataset_id: Annotated[int | None, Query(ge=1)] = None,
    target: PredictionTarget | None = None,
    model_version: Annotated[str | None, Query(max_length=160)] = None,
) -> Page[PredictionRead]:
    conds = []
    if dataset_id is not None:
        conds.append(Prediction.dataset_id == dataset_id)
    if target is not None:
        conds.append(Prediction.target == target)
    if model_version is not None:
        conds.append(Prediction.model_version == model_version)
    items, total = Repository(db, Prediction, "prediction").list(
        conditions=conds,
        sort=params.sort or "-id",
        sortable=["id", "predicted_at", "target"],
        limit=params.limit,
        offset=params.offset,
    )
    return Page[PredictionRead](
        items=[PredictionRead.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )
