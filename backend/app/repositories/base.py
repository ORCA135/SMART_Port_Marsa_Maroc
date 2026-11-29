"""Generic data-access helpers: get, paginated listing with whitelisted sorting."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnprocessableError
from app.database.base import Base


def parse_sort(model: type[Base], sort: str | None, allowed: Sequence[str]) -> list:
    """Parse ``"field,-other"`` into ORDER BY clauses; only whitelisted columns."""
    clauses = []
    for token in (sort or "").split(","):
        token = token.strip()
        if not token:
            continue
        desc = token.startswith("-")
        name = token.lstrip("-+")
        if name not in allowed:
            raise UnprocessableError(
                f"cannot sort by {name!r}",
                details=[{"allowed_sort_fields": list(allowed)}],
            )
        column = getattr(model, name)
        clauses.append(column.desc() if desc else column.asc())
    clauses.append(model.id.asc())  # deterministic pagination
    return clauses


class Repository[M: Base]:
    def __init__(self, db: Session, model: type[M], label: str) -> None:
        self.db = db
        self.model = model
        self.label = label

    def get(self, obj_id: int) -> M | None:
        return self.db.get(self.model, obj_id)

    def get_or_404(self, obj_id: int) -> M:
        obj = self.get(obj_id)
        if obj is None:
            raise NotFoundError(f"{self.label} {obj_id} not found")
        return obj

    def list(
        self,
        *,
        conditions: Sequence[ColumnElement[bool]],
        sort: str | None,
        sortable: Sequence[str],
        limit: int,
        offset: int,
    ) -> tuple[list[M], int]:
        base = select(self.model).where(*conditions)
        total = self.db.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self.db.scalars(
            base.order_by(*parse_sort(self.model, sort, sortable)).limit(limit).offset(offset)
        ).all()
        return list(rows), total
