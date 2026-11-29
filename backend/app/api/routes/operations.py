"""CRUD endpoints for /berth-assignments, /crane-assignments, /maintenance-events,
/yard-events."""

from typing import Annotated

from fastapi import Query
from pydantic import AwareDatetime

from app.api.crud import EntityFilters, build_crud_router
from app.models import BerthAssignment, CraneAssignment, MaintenanceEvent, YardEvent
from app.schemas.terminal import (
    BerthAssignmentCreate,
    BerthAssignmentRead,
    BerthAssignmentUpdate,
    CraneAssignmentCreate,
    CraneAssignmentRead,
    CraneAssignmentUpdate,
    MaintenanceEventCreate,
    MaintenanceEventRead,
    MaintenanceEventUpdate,
    YardEventCreate,
    YardEventRead,
    YardEventUpdate,
)
from app.services import integrity_service as checks
from intelligence.domain.enums import MaintenanceType, ResourceType, YardEventType


class _TimeWindowFilters(EntityFilters):
    time_column = "start_time"

    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        start_from: Annotated[AwareDatetime | None, Query(description=">= (ISO 8601)")] = None,
        start_to: Annotated[AwareDatetime | None, Query(description="< (ISO 8601)")] = None,
    ) -> None:
        super().__init__(dataset_id)
        self.start_from, self.start_to = start_from, start_to

    def conditions(self, model):
        conds = super().conditions(model)
        column = getattr(model, self.time_column)
        if self.start_from is not None:
            conds.append(column >= self.start_from)
        if self.start_to is not None:
            conds.append(column < self.start_to)
        return conds


class BerthAssignmentFilters(_TimeWindowFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        start_from: Annotated[AwareDatetime | None, Query()] = None,
        start_to: Annotated[AwareDatetime | None, Query()] = None,
        berth_id: Annotated[int | None, Query(ge=1)] = None,
        visit_id: Annotated[int | None, Query(ge=1)] = None,
    ) -> None:
        super().__init__(dataset_id, start_from, start_to)
        self.berth_id, self.visit_id = berth_id, visit_id

    def conditions(self, model):
        conds = super().conditions(model)
        if self.berth_id is not None:
            conds.append(model.berth_id == self.berth_id)
        if self.visit_id is not None:
            conds.append(model.visit_id == self.visit_id)
        return conds


class CraneAssignmentFilters(_TimeWindowFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        start_from: Annotated[AwareDatetime | None, Query()] = None,
        start_to: Annotated[AwareDatetime | None, Query()] = None,
        crane_id: Annotated[int | None, Query(ge=1)] = None,
        visit_id: Annotated[int | None, Query(ge=1)] = None,
    ) -> None:
        super().__init__(dataset_id, start_from, start_to)
        self.crane_id, self.visit_id = crane_id, visit_id

    def conditions(self, model):
        conds = super().conditions(model)
        if self.crane_id is not None:
            conds.append(model.crane_id == self.crane_id)
        if self.visit_id is not None:
            conds.append(model.visit_id == self.visit_id)
        return conds


class MaintenanceFilters(_TimeWindowFilters):
    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        start_from: Annotated[AwareDatetime | None, Query()] = None,
        start_to: Annotated[AwareDatetime | None, Query()] = None,
        resource_type: ResourceType | None = None,
        event_type: MaintenanceType | None = None,
        crane_id: Annotated[int | None, Query(ge=1)] = None,
        berth_id: Annotated[int | None, Query(ge=1)] = None,
    ) -> None:
        super().__init__(dataset_id, start_from, start_to)
        self.resource_type, self.event_type = resource_type, event_type
        self.crane_id, self.berth_id = crane_id, berth_id

    def conditions(self, model):
        conds = super().conditions(model)
        for attr in ("resource_type", "event_type", "crane_id", "berth_id"):
            value = getattr(self, attr)
            if value is not None:
                conds.append(getattr(model, attr) == value)
        return conds


class YardEventFilters(_TimeWindowFilters):
    time_column = "event_time"

    def __init__(
        self,
        dataset_id: Annotated[int | None, Query(ge=1)] = None,
        start_from: Annotated[AwareDatetime | None, Query(description="event_time >=")] = None,
        start_to: Annotated[AwareDatetime | None, Query(description="event_time <")] = None,
        yard_zone_id: Annotated[int | None, Query(ge=1)] = None,
        visit_id: Annotated[int | None, Query(ge=1)] = None,
        event_type: YardEventType | None = None,
    ) -> None:
        super().__init__(dataset_id, start_from, start_to)
        self.yard_zone_id, self.visit_id, self.event_type = yard_zone_id, visit_id, event_type

    def conditions(self, model):
        conds = super().conditions(model)
        for attr in ("yard_zone_id", "visit_id", "event_type"):
            value = getattr(self, attr)
            if value is not None:
                conds.append(getattr(model, attr) == value)
        return conds


berth_assignments_router = build_crud_router(
    prefix="/berth-assignments",
    tag="assignments",
    label="berth assignment",
    model=BerthAssignment,
    read_schema=BerthAssignmentRead,
    create_schema=BerthAssignmentCreate,
    update_schema=BerthAssignmentUpdate,
    filters=BerthAssignmentFilters,
    sortable=["id", "start_time", "end_time", "berth_id", "visit_id"],
    check=checks.check_berth_assignment,
    default_sort="start_time",
)

crane_assignments_router = build_crud_router(
    prefix="/crane-assignments",
    tag="assignments",
    label="crane assignment",
    model=CraneAssignment,
    read_schema=CraneAssignmentRead,
    create_schema=CraneAssignmentCreate,
    update_schema=CraneAssignmentUpdate,
    filters=CraneAssignmentFilters,
    sortable=["id", "start_time", "end_time", "crane_id", "visit_id", "moves_handled"],
    check=checks.check_crane_assignment,
    default_sort="start_time",
)

maintenance_events_router = build_crud_router(
    prefix="/maintenance-events",
    tag="maintenance-events",
    label="maintenance event",
    model=MaintenanceEvent,
    read_schema=MaintenanceEventRead,
    create_schema=MaintenanceEventCreate,
    update_schema=MaintenanceEventUpdate,
    filters=MaintenanceFilters,
    sortable=["id", "start_time", "end_time", "resource_type", "event_type"],
    check=checks.check_maintenance,
    default_sort="start_time",
)

yard_events_router = build_crud_router(
    prefix="/yard-events",
    tag="yard-events",
    label="yard event",
    model=YardEvent,
    read_schema=YardEventRead,
    create_schema=YardEventCreate,
    update_schema=YardEventUpdate,
    filters=YardEventFilters,
    sortable=["id", "event_time", "event_type", "yard_zone_id", "container_count"],
    check=checks.check_yard_event,
    default_sort="event_time",
)
