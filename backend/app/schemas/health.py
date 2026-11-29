"""Response schemas for the health endpoints."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class ComponentStatus(StrEnum):
    UP = "up"
    DOWN = "down"
    DISABLED = "disabled"


class ComponentHealth(BaseModel):
    status: ComponentStatus
    latency_ms: float | None = Field(default=None, description="Measured round-trip time")
    detail: str | None = None


class HealthReport(BaseModel):
    status: Literal["ok", "degraded", "down"]
    app: str
    version: str
    environment: str
    server_time_utc: datetime = Field(description="Real wall-clock time (not simulated time)")
    data_notice: str = Field(
        default=(
            "All terminal data in this platform is SYNTHETIC and only inspired by the "
            "operational context of the Port of Casablanca. It is not Marsa Maroc data."
        )
    )
    components: dict[str, ComponentHealth]


class LivenessReport(BaseModel):
    status: Literal["alive"] = "alive"
