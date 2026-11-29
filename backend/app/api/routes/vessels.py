"""CRUD endpoints for /vessels and /vessel-visits."""

from typing import Annotated

from fastapi import Query
from pydantic import AwareDatetime

from app.api.crud import EntityFilters, build_crud_router
from app.models import Vessel, VesselVisit
from app.schemas.terminal import (
    VesselCreate,
    VesselRead,
    VesselUpdate,
    VesselVisitCreate,
    VesselVisitRead,
    VesselVisitUpdate,
)
from app.services import integrity_service as checks
from intelligence.domain.enums import VesselClass, VisitStatus


class VesselFilters(EntityFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        vessel_class: VesselClass | None = None,
        priority: Annotated[int | None, Query(ge=1, le=5)] = None,
        q: Annotated[str | None, Query(max_length=64, description="Name/code contains")] = None,
    ) -> None:
        super().__init__(dataset_id)
        self.vessel_class, self.priority, self.q = vessel_class, priority, q

    def conditions(self, model):
        conds = super().conditions(model)
        if self.vessel_class is not None:
            conds.append(model.vessel_class == self.vessel_class)
        if self.priority is not None:
            conds.append(model.priority == self.priority)
        if self.q:
            pattern = f"%{self.q.lower()}%"
            conds.append(model.name.ilike(pattern) | model.code.ilike(pattern))
        return conds


class VisitFilters(EntityFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        status: VisitStatus | None = None,
        vessel_id: Annotated[int | None, Query(ge=1)] = None,
        eta_from: Annotated[
            AwareDatetime | None, Query(description="ETA >= (ISO 8601, UTC)")
        ] = None,
        eta_to: Annotated[AwareDatetime | None, Query(description="ETA < (ISO 8601, UTC)")] = None,
    ) -> None:
        super().__init__(dataset_id)
        self.status, self.vessel_id = status, vessel_id
        self.eta_from, self.eta_to = eta_from, eta_to

    def conditions(self, model):
        conds = super().conditions(model)
        if self.status is not None:
            conds.append(model.status == self.status)
        if self.vessel_id is not None:
            conds.append(model.vessel_id == self.vessel_id)
        if self.eta_from is not None:
            conds.append(model.eta >= self.eta_from)
        if self.eta_to is not None:
            conds.append(model.eta < self.eta_to)
        return conds


vessels_router = build_crud_router(
    prefix="/vessels",
    tag="vessels",
    label="vessel",
    model=Vessel,
    read_schema=VesselRead,
    create_schema=VesselCreate,
    update_schema=VesselUpdate,
    filters=VesselFilters,
    sortable=[
        "id",
        "code",
        "name",
        "vessel_class",
        "length_m",
        "draft_m",
        "capacity_teu",
        "priority",
    ],
    check=checks.check_vessel,
    default_sort="code",
)

vessel_visits_router = build_crud_router(
    prefix="/vessel-visits",
    tag="vessel-visits",
    label="vessel visit",
    model=VesselVisit,
    read_schema=VesselVisitRead,
    create_schema=VesselVisitCreate,
    update_schema=VesselVisitUpdate,
    filters=VisitFilters,
    sortable=["id", "visit_code", "eta", "ata", "berthing_time", "departure_time", "status"],
    check=checks.check_visit,
    default_sort="eta",
)
