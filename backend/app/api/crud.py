"""Generic CRUD router factory for dataset-scoped entities.

NOTE: this module deliberately does NOT use ``from __future__ import annotations``:
FastAPI must see the real schema classes in the endpoint signatures built below.

Behaviour shared by all entities:
* list    GET    /{prefix}?dataset_id=&<filters>&sort=&limit=&offset=   -> Page[Read]
* read    GET    /{prefix}/{id}
* create  POST   /{prefix}                 (201)
* update  PATCH  /{prefix}/{id}            partial; merged with the row and re-validated
* delete  DELETE /{prefix}/{id}            (204)

Mutations: dataset must exist and be unlocked (409 otherwise); the entity-specific
integrity check runs; the dataset is flagged as modified; one transaction per call.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, ValidationError
from sqlalchemy import ColumnElement
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.core.errors import ConflictError, UnprocessableError
from app.database.base import Base
from app.models import Dataset
from app.repositories.base import Repository
from app.schemas.common import Page
from app.services import dataset_service

IntegrityCheck = Callable[[Session, Dataset, Any, Any], None]


@dataclass
class ListParams:
    """Common pagination / sorting query parameters."""

    limit: int
    offset: int
    sort: str | None


def list_params(
    limit: Annotated[int, Query(ge=1, le=500, description="Page size")] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    sort: Annotated[
        str | None,
        Query(description="Comma-separated fields, prefix '-' for descending (e.g. '-eta,id')"),
    ] = None,
) -> ListParams:
    return ListParams(limit=limit, offset=offset, sort=sort)


class EntityFilters:
    """Base filter dependency. Subclasses add query parameters in ``__init__``."""

    def __init__(self, dataset_id: Annotated[int | None, Query(ge=1)] = None) -> None:
        self.dataset_id = dataset_id

    def conditions(self, model: type[Base]) -> list[ColumnElement[bool]]:
        conds: list[ColumnElement[bool]] = []
        if self.dataset_id is not None:
            conds.append(model.dataset_id == self.dataset_id)
        return conds


def _validation_details(exc: ValidationError) -> list[dict[str, Any]]:
    return [
        {"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type")}
        for e in exc.errors()
    ]


def _commit(db: Session, label: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        raise ConflictError(
            f"{label} violates a database constraint" + (f" ({constraint})" if constraint else ""),
        ) from exc


def build_crud_router(
    *,
    prefix: str,
    tag: str,
    label: str,
    model: type[Base],
    read_schema: type[BaseModel],
    create_schema: type[BaseModel],
    update_schema: type[BaseModel],
    filters: type[EntityFilters],
    sortable: Sequence[str],
    check: IntegrityCheck,
    default_sort: str = "id",
    mutable: bool = True,
) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=[tag])
    db_dep = Annotated[Session, Depends(get_db_session)]

    def repo(db: Session) -> Repository:
        return Repository(db, model, label)

    def to_read(obj: Base) -> BaseModel:
        return read_schema.model_validate(obj)

    @router.get("", response_model=Page[read_schema], summary=f"List {label}s")
    def list_items(
        db: db_dep,
        params: Annotated[ListParams, Depends(list_params)],
        flt: Annotated[filters, Depends()],
    ):
        items, total = repo(db).list(
            conditions=flt.conditions(model),
            sort=params.sort or default_sort,
            sortable=sortable,
            limit=params.limit,
            offset=params.offset,
        )
        return Page[read_schema](
            items=[to_read(i) for i in items], total=total, limit=params.limit, offset=params.offset
        )

    @router.get("/{item_id}", response_model=read_schema, summary=f"Get one {label}")
    def get_item(item_id: int, db: db_dep):
        return to_read(repo(db).get_or_404(item_id))

    if not mutable:
        return router

    @router.post(
        "",
        response_model=read_schema,
        status_code=status.HTTP_201_CREATED,
        summary=f"Create a {label}",
    )
    def create_item(payload: create_schema, db: db_dep):
        dataset = dataset_service.get_dataset(db, payload.dataset_id)
        dataset_service.ensure_mutable(dataset)
        check(db, dataset, payload, None)
        obj = model(**payload.model_dump())
        db.add(obj)
        dataset_service.mark_modified(dataset)
        _commit(db, label)
        db.refresh(obj)
        return to_read(obj)

    @router.patch("/{item_id}", response_model=read_schema, summary=f"Update a {label}")
    def update_item(item_id: int, payload: update_schema, db: db_dep):
        obj = repo(db).get_or_404(item_id)
        dataset = dataset_service.get_dataset(db, obj.dataset_id)
        dataset_service.ensure_mutable(dataset)
        current = {f: getattr(obj, f) for f in create_schema.model_fields}
        changes = payload.model_dump(exclude_unset=True)
        try:
            merged = create_schema.model_validate({**current, **changes})
        except ValidationError as exc:
            raise UnprocessableError(
                f"updated {label} is invalid", details=_validation_details(exc)
            ) from exc
        check(db, dataset, merged, obj)
        for key, value in merged.model_dump().items():
            setattr(obj, key, value)
        dataset_service.mark_modified(dataset)
        _commit(db, label)
        db.refresh(obj)
        return to_read(obj)

    @router.delete(
        "/{item_id}", status_code=status.HTTP_204_NO_CONTENT, summary=f"Delete a {label}"
    )
    def delete_item(item_id: int, db: db_dep):
        obj = repo(db).get_or_404(item_id)
        dataset = dataset_service.get_dataset(db, obj.dataset_id)
        dataset_service.ensure_mutable(dataset)
        db.delete(obj)
        dataset_service.mark_modified(dataset)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError(
                f"{label} {item_id} is still referenced by other records; delete those first"
            ) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
