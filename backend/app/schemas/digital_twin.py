"""Digital twin schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import ApiModel

TIME_NOTE = (
    "Simulated time (hours from the dataset epoch), replayed from a stored simulation run. "
    "This is not real time and not live terminal data."
)


class TwinEventOut(ApiModel):
    seq: int
    time_h: float
    event_type: str
    visit_code: str | None
    berth_code: str | None
    crane_code: str | None
    quantity: int | None
    details: dict[str, Any] | None


class TwinStateOut(ApiModel):
    run_id: int
    time_h: float = Field(description="Simulated hours since the dataset epoch")
    sim_time: datetime = Field(description="Simulated instant (UTC); not wall-clock time")
    end_h: float
    event_index: int
    ended: bool
    summary: dict[str, Any]
    queue: list[str]
    vessels: list[dict[str, Any]]
    berths: list[dict[str, Any]]
    cranes: list[dict[str, Any]]
    yard: dict[str, Any]
    recent_events: list[TwinEventOut]
    time_note: str = TIME_NOTE


class LayoutOut(ApiModel):
    run_id: int
    dataset_id: int
    dataset_name: str
    strategy: str
    seed: int
    epoch: datetime
    end_h: float
    quay_length_m: float
    berths: list[dict[str, Any]]
    cranes: list[dict[str, Any]]
    yard: dict[str, Any]
    note: str = (
        "Schematic layout derived from the synthetic dataset (berth lengths and chainage). "
        "It is not a survey-accurate map of the Port of Casablanca."
    )


class TimelineMarker(ApiModel):
    time_h: float
    event_type: str
    label: str


class TimelineOut(ApiModel):
    run_id: int
    end_h: float
    event_count: int
    markers: list[TimelineMarker]


class SessionCreate(ApiModel):
    run_id: int
    speed: float = Field(6.0, gt=0, le=720, description="Simulated hours per real second")


class SessionControl(ApiModel):
    action: Literal["play", "pause", "step", "step_back", "seek", "speed"]
    time_h: float | None = Field(None, ge=0, description="Required for 'seek'")
    speed: float | None = Field(None, gt=0, le=720, description="Required for 'speed'")


class SessionOut(ApiModel):
    id: str
    run_id: int
    playing: bool
    speed: float
    end_h: float
    state: TwinStateOut
