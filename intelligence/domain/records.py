"""Plain in-memory records describing one terminal dataset.

Records reference each other by *code* (e.g. ``"B1"``, ``"V0007"``) rather than by
database id, so a dataset can be generated, validated and exported without a database.
Times are hours relative to the dataset epoch (``TerminalDataset.start_time``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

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


@dataclass(frozen=True, slots=True)
class BerthRec:
    code: str
    name: str
    length_m: float
    depth_m: float
    position_m: float
    status: BerthStatus = BerthStatus.AVAILABLE


@dataclass(frozen=True, slots=True)
class CraneRec:
    code: str
    name: str
    productivity_moves_per_hour: float
    status: CraneStatus = CraneStatus.OPERATIONAL


@dataclass(frozen=True, slots=True)
class YardZoneRec:
    code: str
    name: str
    capacity: int
    initial_occupancy: int
    zone_type: YardZoneType = YardZoneType.MIXED
    status: YardZoneStatus = YardZoneStatus.ACTIVE


@dataclass(frozen=True, slots=True)
class VesselRec:
    code: str
    name: str
    vessel_class: VesselClass
    length_m: float
    beam_m: float
    draft_m: float
    capacity_teu: int
    priority: int  # 1 = highest


@dataclass(slots=True)
class VisitRec:
    code: str
    vessel_code: str
    eta_h: float
    import_moves: int
    export_moves: int
    status: VisitStatus = VisitStatus.SCHEDULED
    ata_h: float | None = None
    berthing_h: float | None = None
    handling_start_h: float | None = None
    handling_end_h: float | None = None
    departure_h: float | None = None

    @property
    def moves(self) -> int:
        return self.import_moves + self.export_moves


@dataclass(frozen=True, slots=True)
class BerthAssignmentRec:
    visit_code: str
    berth_code: str
    start_h: float
    end_h: float
    position_m: float | None = None
    source: AssignmentSource = AssignmentSource.GENERATED_FIFO


@dataclass(frozen=True, slots=True)
class CraneAssignmentRec:
    visit_code: str
    crane_code: str
    start_h: float
    end_h: float
    moves_handled: int
    source: AssignmentSource = AssignmentSource.GENERATED_FIFO


@dataclass(frozen=True, slots=True)
class MaintenanceRec:
    resource_type: ResourceType
    resource_code: str
    event_type: MaintenanceType
    start_h: float
    end_h: float
    description: str = ""


@dataclass(frozen=True, slots=True)
class YardEventRec:
    zone_code: str
    event_type: YardEventType
    time_h: float
    container_count: int
    visit_code: str | None = None


@dataclass(slots=True)
class TerminalDataset:
    start_time: datetime
    horizon_h: float
    berths: list[BerthRec] = field(default_factory=list)
    cranes: list[CraneRec] = field(default_factory=list)
    yard_zones: list[YardZoneRec] = field(default_factory=list)
    vessels: list[VesselRec] = field(default_factory=list)
    visits: list[VisitRec] = field(default_factory=list)
    berth_assignments: list[BerthAssignmentRec] = field(default_factory=list)
    crane_assignments: list[CraneAssignmentRec] = field(default_factory=list)
    maintenance: list[MaintenanceRec] = field(default_factory=list)
    yard_events: list[YardEventRec] = field(default_factory=list)

    def to_datetime(self, hours: float) -> datetime:
        return self.start_time + timedelta(hours=hours)

    def to_hours(self, moment: datetime) -> float:
        return (moment - self.start_time).total_seconds() / 3600.0
