"""Prediction / ML model schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.common import ApiModel, ReadModel
from intelligence.domain.enums import PredictionTarget, VesselClass
from intelligence.prediction import LIMITATIONS


class TrainingRequest(ApiModel):
    episodes: int = Field(80, ge=8, le=200, description="30-day synthetic episodes to simulate")
    base_seed: int = Field(1000, ge=0, le=2**31)
    validation_fraction: float = Field(0.2, gt=0, lt=0.5)
    test_fraction: float = Field(0.2, gt=0, lt=0.5)


class FeatureInput(ApiModel):
    """Point-in-time features at the vessel's arrival (see the feature catalogue).

    Ranges reject physically impossible inputs; values outside the synthetic training range
    are accepted but should be treated with extra caution (extrapolation).
    """

    length_m: float = Field(gt=0, le=500)
    draft_m: float = Field(gt=0, le=25)
    moves: int = Field(ge=0, le=50_000)
    import_share: float = Field(ge=0, le=1)
    priority: int = Field(ge=1, le=5)
    compatible_berths: int = Field(ge=0, le=50)
    desired_cranes: int = Field(ge=1, le=20)
    eta_hour: float = Field(ge=0, lt=24)
    eta_weekday: int = Field(ge=0, le=6)
    arrival_delay_h: float = Field(ge=-240, le=240)
    queue_length: int = Field(ge=0, le=500)
    queue_moves: int = Field(ge=0, le=1_000_000)
    queue_higher_or_equal_priority: int = Field(ge=0, le=500)
    occupied_berths: int = Field(ge=0, le=50)
    free_compatible_berths: int = Field(ge=0, le=50)
    closed_berths: int = Field(ge=0, le=50)
    remaining_moves_at_berths: int = Field(ge=0, le=1_000_000)
    cranes_down: int = Field(ge=0, le=100)
    cranes_idle: int = Field(ge=0, le=100)
    yard_occupancy_ratio: float = Field(ge=0, le=3)
    throughput_moves_24h: int = Field(ge=0, le=1_000_000)
    berth_utilization_24h: float = Field(ge=0, le=1)
    arrivals_24h: int = Field(ge=0, le=500)
    planned_arrivals_24h: int = Field(ge=0, le=500)
    planned_moves_24h: int = Field(ge=0, le=1_000_000)
    planned_maintenance_24h: int = Field(ge=0, le=500)
    vessel_class: VesselClass


class PredictionRequest(ApiModel):
    features: FeatureInput
    waiting_model_id: int | None = Field(None, description="Default: active waiting-time model")
    risk_model_id: int | None = Field(None, description="Default: active congestion-risk model")


class MLModelRead(ReadModel):
    id: int
    version: str
    task: PredictionTarget
    algorithm: str
    kind: str
    training_run: str
    is_active: bool
    selected_on_validation: bool
    features: list[str]
    hyperparameters: dict[str, Any]
    label_definition: dict[str, Any]
    metrics: dict[str, Any]
    training_spec: dict[str, Any]
    pipeline_version: str
    created_at: datetime


class TrainingResponse(ApiModel):
    training_run: str
    report: dict[str, Any]
    models: list[MLModelRead]
    limitations: str = LIMITATIONS


class ModelRef(ApiModel):
    id: int
    version: str
    algorithm: str


class PredictionResponse(ApiModel):
    waiting_time_h: float
    congestion_risk: str
    risk_probabilities: dict[str, float]
    waiting_model: ModelRef
    risk_model: ModelRef
    prediction_ids: list[int]
    limitations: str = LIMITATIONS


class RunPredictionItem(ApiModel):
    visit_code: str
    predicted_waiting_h: float
    predicted_risk: str
    risk_probabilities: dict[str, float]
    simulated_waiting_h: float | None = Field(description="Outcome in this simulation run")
    simulated_risk: str | None


class RunPredictionsResponse(ApiModel):
    simulation_run_id: int
    dataset_id: int
    waiting_model: ModelRef
    risk_model: ModelRef
    agreement_with_simulation: dict[str, Any]
    items: list[RunPredictionItem]
    limitations: str = LIMITATIONS


class PredictionRead(ReadModel):
    id: int
    dataset_id: int | None
    visit_id: int | None
    target: PredictionTarget
    predicted_value: float | None
    predicted_class: str | None
    model_name: str
    model_version: str
    features: dict[str, Any] | None
    predicted_at: datetime
