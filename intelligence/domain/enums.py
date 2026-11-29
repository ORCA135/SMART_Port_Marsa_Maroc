"""Enumerations of the terminal domain (string values are persisted as-is)."""

from __future__ import annotations

from enum import StrEnum


class DatasetKind(StrEnum):
    SYNTHETIC = "SYNTHETIC"  # produced by the seeded generator
    MANUAL = "MANUAL"  # created / edited through CRUD screens
    IMPORTED = "IMPORTED"  # loaded from CSV


class DatasetProfile(StrEnum):
    NORMAL = "normal"
    PEAK = "peak"
    DISRUPTION = "disruption"
    CUSTOM = "custom"


class ValidationStatus(StrEnum):
    NOT_VALIDATED = "NOT_VALIDATED"
    VALID = "VALID"
    VALID_WITH_WARNINGS = "VALID_WITH_WARNINGS"
    INVALID = "INVALID"


class VesselClass(StrEnum):
    FEEDER = "FEEDER"
    REGIONAL = "REGIONAL"
    MAINLINE = "MAINLINE"
    OTHER = "OTHER"


class VisitStatus(StrEnum):
    SCHEDULED = "SCHEDULED"  # only ETA known
    ARRIVED = "ARRIVED"  # at anchorage, waiting for a berth
    BERTHED = "BERTHED"  # moored, handling not started
    IN_SERVICE = "IN_SERVICE"  # cargo handling in progress
    COMPLETED = "COMPLETED"  # handling finished, not yet departed
    DEPARTED = "DEPARTED"
    CANCELLED = "CANCELLED"


class BerthStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    MAINTENANCE = "MAINTENANCE"
    CLOSED = "CLOSED"


class CraneStatus(StrEnum):
    OPERATIONAL = "OPERATIONAL"
    MAINTENANCE = "MAINTENANCE"
    FAILED = "FAILED"
    OUT_OF_SERVICE = "OUT_OF_SERVICE"


class YardZoneStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CLOSED = "CLOSED"


class YardZoneType(StrEnum):
    IMPORT = "IMPORT"
    EXPORT = "EXPORT"
    MIXED = "MIXED"


class YardEventType(StrEnum):
    DISCHARGE = "DISCHARGE"  # vessel -> yard (import)
    LOAD = "LOAD"  # yard -> vessel (export)
    GATE_IN = "GATE_IN"  # truck/rail -> yard (export)
    GATE_OUT = "GATE_OUT"  # yard -> truck/rail (import)

    @property
    def is_inbound(self) -> bool:
        return self in (YardEventType.DISCHARGE, YardEventType.GATE_IN)


class ResourceType(StrEnum):
    CRANE = "CRANE"
    BERTH = "BERTH"


class MaintenanceType(StrEnum):
    PLANNED_MAINTENANCE = "PLANNED_MAINTENANCE"
    FAILURE = "FAILURE"
    CLOSURE = "CLOSURE"


class RunStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class SolverStatus(StrEnum):
    """Reported verbatim; an infeasible model is never presented as a solution."""

    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"
    TIME_LIMIT = "TIME_LIMIT"
    MODEL_INVALID = "MODEL_INVALID"


class PredictionTarget(StrEnum):
    WAITING_TIME_H = "WAITING_TIME_H"
    CONGESTION_RISK = "CONGESTION_RISK"


class AssignmentSource(StrEnum):
    GENERATED_FIFO = "GENERATED_FIFO"  # synthetic operations log (greedy FIFO dispatch)
    MANUAL = "MANUAL"
    IMPORTED = "IMPORTED"
