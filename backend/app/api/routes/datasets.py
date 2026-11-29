"""Dataset management (/datasets) and synthetic data generation (/data-generation)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.crud import ListParams, list_params
from app.api.deps import get_db_session
from app.models import Dataset
from app.repositories.base import Repository
from app.schemas.common import Page
from app.schemas.dataset import (
    DatasetCreate,
    DatasetDetail,
    DatasetRead,
    DatasetUpdate,
    GenerationPreview,
    GenerationRequest,
    GenerationResult,
)
from app.services import csv_service, dataset_service, generation_service
from intelligence.domain.enums import DatasetKind, DatasetProfile
from intelligence.synthetic import GENERATOR_VERSION
from intelligence.synthetic.config import TerminalConfig, profile_config

DbSession = Annotated[Session, Depends(get_db_session)]

datasets_router = APIRouter(prefix="/datasets", tags=["datasets"])
generation_router = APIRouter(prefix="/data-generation", tags=["data-generation"])


def _detail(db: Session, dataset: Dataset) -> DatasetDetail:
    base = DatasetRead.model_validate(dataset).model_dump()
    return DatasetDetail(
        **base,
        config=dataset.config,
        validation_report=dataset.validation_report,
        counts=dataset_service.entity_counts(db, dataset.id),
    )


# ------------------------------------------------------------------------- datasets
@datasets_router.get("", response_model=Page[DatasetRead], summary="List datasets")
def list_datasets(
    db: DbSession,
    params: Annotated[ListParams, Depends(list_params)],
    kind: DatasetKind | None = None,
    is_baseline: bool | None = None,
) -> Page[DatasetRead]:
    conds = []
    if kind is not None:
        conds.append(Dataset.kind == kind)
    if is_baseline is not None:
        conds.append(Dataset.is_baseline == is_baseline)
    items, total = Repository(db, Dataset, "dataset").list(
        conditions=conds,
        sort=params.sort or "-created_at",
        sortable=["id", "name", "created_at", "kind", "profile"],
        limit=params.limit,
        offset=params.offset,
    )
    return Page[DatasetRead](
        items=[DatasetRead.model_validate(i) for i in items],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


@datasets_router.post(
    "",
    response_model=DatasetDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Create an empty MANUAL dataset",
)
def create_dataset(payload: DatasetCreate, db: DbSession) -> DatasetDetail:
    return _detail(db, dataset_service.create_manual(db, payload))


@datasets_router.get("/{dataset_id}", response_model=DatasetDetail, summary="Dataset details")
def get_dataset(dataset_id: int, db: DbSession) -> DatasetDetail:
    return _detail(db, dataset_service.get_dataset(db, dataset_id))


@datasets_router.patch(
    "/{dataset_id}",
    response_model=DatasetDetail,
    summary="Rename, lock/unlock or mark as baseline (a baseline is always locked)",
)
def update_dataset(dataset_id: int, payload: DatasetUpdate, db: DbSession) -> DatasetDetail:
    dataset = dataset_service.update(db, dataset_service.get_dataset(db, dataset_id), payload)
    return _detail(db, dataset)


@datasets_router.delete(
    "/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an unlocked dataset"
)
def delete_dataset(dataset_id: int, db: DbSession) -> Response:
    dataset_service.delete(db, dataset_service.get_dataset(db, dataset_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@datasets_router.post(
    "/{dataset_id}/validate",
    response_model=DatasetDetail,
    summary="Re-run all physical, temporal, capacity and conservation checks",
)
def validate_dataset(dataset_id: int, db: DbSession) -> DatasetDetail:
    dataset = dataset_service.get_dataset(db, dataset_id)
    dataset_service.validate_persisted(db, dataset)
    return _detail(db, dataset)


@datasets_router.get(
    "/{dataset_id}/export/{entity}.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
    summary="Export one entity of a dataset as CSV",
)
def export_entity(dataset_id: int, entity: str, db: DbSession) -> Response:
    dataset = dataset_service.get_dataset(db, dataset_id)
    content = csv_service.export_csv(db, dataset, entity)
    filename = f"dataset{dataset.id}_{entity}.csv"
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@datasets_router.post(
    "/{dataset_id}/import/{entity}",
    summary="Import vessels or vessel-visits from CSV (request body = CSV text, all-or-nothing)",
    openapi_extra={
        "requestBody": {"content": {"text/csv": {"schema": {"type": "string"}}}, "required": True}
    },
)
async def import_entity(
    dataset_id: int, entity: str, request: Request, db: DbSession
) -> dict[str, Any]:
    dataset = dataset_service.get_dataset(db, dataset_id)
    content = await request.body()
    return csv_service.import_csv(db, dataset, entity, content)


# ------------------------------------------------------------------------- generation
@generation_router.get(
    "/profiles",
    response_model=dict[DatasetProfile, TerminalConfig],
    summary="Preset configurations (assumptions) for each profile",
)
def get_profiles(seed: Annotated[int | None, Query(ge=0, le=2**32 - 1)] = None):
    return {
        p: profile_config(p, seed=seed) for p in DatasetProfile if p is not DatasetProfile.CUSTOM
    }


@generation_router.post(
    "/preview",
    response_model=GenerationPreview,
    summary="Generate and validate in memory without storing anything",
)
def preview(request: Annotated[GenerationRequest, Body()]) -> GenerationPreview:
    config = generation_service.resolve_config(request)
    _, report = generation_service.build(config)
    return GenerationPreview(
        profile=config.profile,
        seed=config.seed,
        generator_version=GENERATOR_VERSION,
        validation=report.to_dict(),
    )


@generation_router.post(
    "",
    response_model=GenerationResult,
    status_code=status.HTTP_201_CREATED,
    summary="Generate, validate and store a synthetic dataset (422 if invalid)",
)
def generate(request: GenerationRequest, db: DbSession) -> GenerationResult:
    dataset, report = generation_service.generate_and_store(db, request)
    return GenerationResult(
        dataset=DatasetRead.model_validate(dataset), validation=report.to_dict()
    )
