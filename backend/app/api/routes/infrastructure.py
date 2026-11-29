"""CRUD endpoints for terminal infrastructure: /berths, /cranes, /yard-zones."""

from typing import Annotated

from fastapi import Query

from app.api.crud import EntityFilters, build_crud_router
from app.models import Berth, Crane, YardZone
from app.schemas.terminal import (
    BerthCreate,
    BerthRead,
    BerthUpdate,
    CraneCreate,
    CraneRead,
    CraneUpdate,
    YardZoneCreate,
    YardZoneRead,
    YardZoneUpdate,
)
from app.services import integrity_service as checks
from intelligence.domain.enums import BerthStatus, CraneStatus, YardZoneStatus


class BerthFilters(EntityFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        status: BerthStatus | None = None,
        min_length_m: Annotated[float | None, Query(gt=0)] = None,
        min_depth_m: Annotated[float | None, Query(gt=0)] = None,
    ) -> None:
        super().__init__(dataset_id)
        self.status, self.min_length_m, self.min_depth_m = status, min_length_m, min_depth_m

    def conditions(self, model):
        conds = super().conditions(model)
        if self.status is not None:
            conds.append(model.status == self.status)
        if self.min_length_m is not None:
            conds.append(model.length_m >= self.min_length_m)
        if self.min_depth_m is not None:
            conds.append(model.depth_m >= self.min_depth_m)
        return conds


class CraneFilters(EntityFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        status: CraneStatus | None = None,
    ) -> None:
        super().__init__(dataset_id)
        self.status = status

    def conditions(self, model):
        conds = super().conditions(model)
        if self.status is not None:
            conds.append(model.status == self.status)
        return conds


class YardZoneFilters(EntityFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        status: YardZoneStatus | None = None,
    ) -> None:
        super().__init__(dataset_id)
        self.status = status

    def conditions(self, model):
        conds = super().conditions(model)
        if self.status is not None:
            conds.append(model.status == self.status)
        return conds


berths_router = build_crud_router(
    prefix="/berths",
    tag="berths",
    label="berth",
    model=Berth,
    read_schema=BerthRead,
    create_schema=BerthCreate,
    update_schema=BerthUpdate,
    filters=BerthFilters,
    sortable=["id", "code", "name", "length_m", "depth_m", "position_m", "status"],
    check=checks.check_berth,
    default_sort="code",
)

cranes_router = build_crud_router(
    prefix="/cranes",
    tag="cranes",
    label="crane",
    model=Crane,
    read_schema=CraneRead,
    create_schema=CraneCreate,
    update_schema=CraneUpdate,
    filters=CraneFilters,
    sortable=["id", "code", "name", "productivity_moves_per_hour", "status"],
    check=checks.check_crane,
    default_sort="code",
)

yard_zones_router = build_crud_router(
    prefix="/yard-zones",
    tag="yard-zones",
    label="yard zone",
    model=YardZone,
    read_schema=YardZoneRead,
    create_schema=YardZoneCreate,
    update_schema=YardZoneUpdate,
    filters=YardZoneFilters,
    sortable=["id", "code", "name", "capacity", "initial_occupancy", "status"],
    check=checks.check_yard_zone,
    default_sort="code",
)
