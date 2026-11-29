"""Request/response schemas for terminal entities.

Convention per entity: ``XCreate`` (full, validated), ``XUpdate`` (partial PATCH) and
``XRead``. Updates are merged with the stored row and re-validated with ``XCreate``,
so invariants hold after every change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Self

from pydantic import Field, StringConstraints, computed_field, model_validator

from app.schemas.common import ApiModel, ReadModel, UtcDatetime
from intelligence.domain.enums import (
    AssignmentSource,
    BerthStatus,
    CraneStatus,
    MaintenanceType,
    ResourceType,
    VesselClass,
    VisitStatus,
    YardEventType,
    YardZoneStatus,
    YardZoneType,
)
from intelligence.domain.rules import visit_timeline_issues

_CODE_PATTERN = r"^[A-Za-z0-9_\-]+$"
CodeStr = Annotated[str, StringConstraints(min_length=1, max_length=16, pattern=_CODE_PATTERN)]
LongCodeStr = Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=_CODE_PATTERN)]


# ---------------------------------------------------------------- berths
class BerthCreate(ApiModel):
    dataset_id: int
    code: CodeStr
    name: str = Field(min_length=1, max_length=64)
    length_m: float = Field(gt=0, le=2000)
    depth_m: float = Field(gt=0, le=30)
    position_m: float = Field(0.0, ge=0)
    status: BerthStatus = BerthStatus.AVAILABLE


class BerthUpdate(ApiModel):
    code: CodeStr | None = None
    name: str | None = Field(None, min_length=1, max_length=64)
    length_m: float | None = Field(None, gt=0, le=2000)
    depth_m: float | None = Field(None, gt=0, le=30)
    position_m: float | None = Field(None, ge=0)
    status: BerthStatus | None = None


class BerthRead(ReadModel):
    id: int
    dataset_id: int
    code: str
    name: str
    length_m: float
    depth_m: float
    position_m: float
    status: BerthStatus
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def is_available(self) -> bool:
        return self.status is BerthStatus.AVAILABLE


# ---------------------------------------------------------------- cranes
class CraneCreate(ApiModel):
    dataset_id: int
    code: CodeStr
    name: str = Field(min_length=1, max_length=64)
    productivity_moves_per_hour: float = Field(gt=0, le=100)
    status: CraneStatus = CraneStatus.OPERATIONAL


class CraneUpdate(ApiModel):
    code: CodeStr | None = None
    name: str | None = Field(None, min_length=1, max_length=64)
    productivity_moves_per_hour: float | None = Field(None, gt=0, le=100)
    status: CraneStatus | None = None


class CraneRead(ReadModel):
    id: int
    dataset_id: int
    code: str
    name: str
    productivity_moves_per_hour: float
    status: CraneStatus
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def is_available(self) -> bool:
        return self.status is CraneStatus.OPERATIONAL


# ---------------------------------------------------------------- yard zones
class YardZoneCreate(ApiModel):
    dataset_id: int
    code: CodeStr
    name: str = Field(min_length=1, max_length=64)
    zone_type: YardZoneType = YardZoneType.MIXED
    capacity: int = Field(gt=0, le=1_000_000)
    initial_occupancy: int = Field(0, ge=0)
    status: YardZoneStatus = YardZoneStatus.ACTIVE

    @model_validator(mode="after")
    def _occupancy(self) -> Self:
        if self.initial_occupancy > self.capacity:
            raise ValueError("initial_occupancy must not exceed capacity")
        return self


class YardZoneUpdate(ApiModel):
    code: CodeStr | None = None
    name: str | None = Field(None, min_length=1, max_length=64)
    zone_type: YardZoneType | None = None
    capacity: int | None = Field(None, gt=0, le=1_000_000)
    initial_occupancy: int | None = Field(None, ge=0)
    status: YardZoneStatus | None = None


class YardZoneRead(ReadModel):
    id: int
    dataset_id: int
    code: str
    name: str
    zone_type: YardZoneType
    capacity: int
    initial_occupancy: int
    status: YardZoneStatus
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- vessels
class VesselCreate(ApiModel):
    dataset_id: int
    code: LongCodeStr
    name: str = Field(min_length=1, max_length=120)
    vessel_class: VesselClass = VesselClass.OTHER
    length_m: float = Field(gt=0, le=500)
    beam_m: float = Field(gt=0, le=80)
    draft_m: float = Field(gt=0, le=25)
    capacity_teu: int = Field(0, ge=0, le=30_000)
    priority: int = Field(3, ge=1, le=5, description="1 = highest priority")


class VesselUpdate(ApiModel):
    code: LongCodeStr | None = None
    name: str | None = Field(None, min_length=1, max_length=120)
    vessel_class: VesselClass | None = None
    length_m: float | None = Field(None, gt=0, le=500)
    beam_m: float | None = Field(None, gt=0, le=80)
    draft_m: float | None = Field(None, gt=0, le=25)
    capacity_teu: int | None = Field(None, ge=0, le=30_000)
    priority: int | None = Field(None, ge=1, le=5)


class VesselRead(ReadModel):
    id: int
    dataset_id: int
    code: str
    name: str
    vessel_class: VesselClass
    length_m: float
    beam_m: float
    draft_m: float
    capacity_teu: int
    priority: int
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- vessel visits
class VesselVisitCreate(ApiModel):
    dataset_id: int
    vessel_id: int
    visit_code: LongCodeStr
    status: VisitStatus = VisitStatus.SCHEDULED
    eta: UtcDatetime
    ata: UtcDatetime | None = None
    berthing_time: UtcDatetime | None = None
    handling_start: UtcDatetime | None = None
    handling_end: UtcDatetime | None = None
    departure_time: UtcDatetime | None = None
    import_moves: int = Field(0, ge=0, le=50_000)
    export_moves: int = Field(0, ge=0, le=50_000)

    @model_validator(mode="after")
    def _timeline(self) -> Self:
        issues = visit_timeline_issues(
            status=self.status.value,
            ata=self.ata,
            berthing_time=self.berthing_time,
            handling_start=self.handling_start,
            handling_end=self.handling_end,
            departure_time=self.departure_time,
        )
        if issues:
            raise ValueError("; ".join(issues))
        return self


class VesselVisitUpdate(ApiModel):
    vessel_id: int | None = None
    visit_code: LongCodeStr | None = None
    status: VisitStatus | None = None
    eta: UtcDatetime | None = None
    ata: UtcDatetime | None = None
    berthing_time: UtcDatetime | None = None
    handling_start: UtcDatetime | None = None
    handling_end: UtcDatetime | None = None
    departure_time: UtcDatetime | None = None
    import_moves: int | None = Field(None, ge=0, le=50_000)
    export_moves: int | None = Field(None, ge=0, le=50_000)


class VesselVisitRead(ReadModel):
    id: int
    dataset_id: int
    vessel_id: int
    visit_code: str
    status: VisitStatus
    eta: datetime
    ata: datetime | None
    berthing_time: datetime | None
    handling_start: datetime | None
    handling_end: datetime | None
    departure_time: datetime | None
    import_moves: int
    export_moves: int
    container_volume: int
    waiting_time_h: float | None = Field(description="ATA -> berthing, hours (derived)")
    service_time_h: float | None = Field(description="Handling start -> end, hours (derived)")
    turnaround_time_h: float | None = Field(description="ATA -> departure, hours (derived)")
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- assignments
class _Interval(ApiModel):
    start_time: UtcDatetime
    end_time: UtcDatetime

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class BerthAssignmentCreate(_Interval):
    dataset_id: int
    visit_id: int
    berth_id: int
    position_m: float | None = Field(None, ge=0)
    source: AssignmentSource = AssignmentSource.MANUAL


class BerthAssignmentUpdate(ApiModel):
    visit_id: int | None = None
    berth_id: int | None = None
    start_time: UtcDatetime | None = None
    end_time: UtcDatetime | None = None
    position_m: float | None = Field(None, ge=0)


class BerthAssignmentRead(ReadModel):
    id: int
    dataset_id: int
    visit_id: int
    berth_id: int
    start_time: datetime
    end_time: datetime
    position_m: float | None
    source: AssignmentSource
    created_at: datetime
    updated_at: datetime


class CraneAssignmentCreate(_Interval):
    dataset_id: int
    visit_id: int
    crane_id: int
    moves_handled: int = Field(0, ge=0, le=50_000)
    source: AssignmentSource = AssignmentSource.MANUAL


class CraneAssignmentUpdate(ApiModel):
    visit_id: int | None = None
    crane_id: int | None = None
    start_time: UtcDatetime | None = None
    end_time: UtcDatetime | None = None
    moves_handled: int | None = Field(None, ge=0, le=50_000)


class CraneAssignmentRead(ReadModel):
    id: int
    dataset_id: int
    visit_id: int
    crane_id: int
    start_time: datetime
    end_time: datetime
    moves_handled: int
    source: AssignmentSource
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- maintenance
class MaintenanceEventCreate(_Interval):
    dataset_id: int
    resource_type: ResourceType
    crane_id: int | None = None
    berth_id: int | None = None
    event_type: MaintenanceType
    description: str | None = Field(None, max_length=500)

    @model_validator(mode="after")
    def _single_resource(self) -> Self:
        if self.resource_type is ResourceType.CRANE and (self.crane_id is None or self.berth_id):
            raise ValueError("CRANE events need crane_id and no berth_id")
        if self.resource_type is ResourceType.BERTH and (self.berth_id is None or self.crane_id):
            raise ValueError("BERTH events need berth_id and no crane_id")
        return self


class MaintenanceEventUpdate(ApiModel):
    event_type: MaintenanceType | None = None
    start_time: UtcDatetime | None = None
    end_time: UtcDatetime | None = None
    description: str | None = Field(None, max_length=500)


class MaintenanceEventRead(ReadModel):
    id: int
    dataset_id: int
    resource_type: ResourceType
    crane_id: int | None
    berth_id: int | None
    event_type: MaintenanceType
    start_time: datetime
    end_time: datetime
    description: str | None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------- yard events
class YardEventCreate(ApiModel):
    dataset_id: int
    yard_zone_id: int
    visit_id: int | None = None
    event_type: YardEventType
    event_time: UtcDatetime
    container_count: int = Field(gt=0, le=100_000)
    source: AssignmentSource = AssignmentSource.MANUAL


class YardEventUpdate(ApiModel):
    event_time: UtcDatetime | None = None
    container_count: int | None = Field(None, gt=0, le=100_000)


class YardEventRead(ReadModel):
    id: int
    dataset_id: int
    yard_zone_id: int
    visit_id: int | None
    event_type: YardEventType
    event_time: datetime
    container_count: int
    source: AssignmentSource
