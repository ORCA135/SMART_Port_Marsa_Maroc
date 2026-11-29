"""Persistence foundation for scenarios, runs, predictions and KPI results.

Created in Milestone 2 so that every later engine stores its provenance (parameters,
random seed, algorithm/model version) from day one. These tables are written only by
the engines of Milestones 3-5; no endpoint exposes them yet.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.types import JSONType, UTCDateTime
from app.models.mixins import TimestampMixin, enum_type, utcnow
from intelligence.domain.enums import PredictionTarget, RunStatus, SolverStatus


class Scenario(TimestampMixin, Base):
    __tablename__ = "scenarios"
    __table_args__ = (UniqueConstraint("dataset_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    random_seed: Mapped[int | None] = mapped_column(BigInteger)
    is_predefined: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class SimulationRun(TimestampMixin, Base):
    __tablename__ = "simulation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scenario_id: Mapped[int | None] = mapped_column(
        ForeignKey("scenarios.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[RunStatus] = mapped_column(
        enum_type(RunStatus, "run_status"), nullable=False, default=RunStatus.PENDING
    )
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    random_seed: Mapped[int] = mapped_column(BigInteger, nullable=False)
    replication_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    error_message: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[dict[str, Any] | None] = mapped_column(
        JSONType, doc="Run statistics, verification checks, end reason (Milestone 3)"
    )


class SimulationEvent(Base):
    """One entry of a simulation's event log (append-only, written once per run).

    ``sim_hours`` is simulated time since the dataset epoch; ``sim_time`` is the same
    instant as a UTC timestamp (epoch + hours). Neither is real wall-clock time.
    Entities are referenced by *code* so the log stays readable even if the dataset is
    edited later.
    """

    __tablename__ = "simulation_events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq"),
        Index("ix_simulation_events_run_type", "run_id", "event_type"),
        Index("ix_simulation_events_run_visit", "run_id", "visit_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("simulation_runs.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    sim_hours: Mapped[float] = mapped_column(Float, nullable=False)
    sim_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    visit_code: Mapped[str | None] = mapped_column(String(32))
    berth_code: Mapped[str | None] = mapped_column(String(16))
    crane_code: Mapped[str | None] = mapped_column(String(16))
    quantity: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType)


class OptimizationRun(TimestampMixin, Base):
    __tablename__ = "optimization_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    problem: Mapped[str] = mapped_column(String(16), nullable=False)  # BAP | QCAP | BAP_QCAP
    status: Mapped[RunStatus] = mapped_column(
        enum_type(RunStatus, "run_status"), nullable=False, default=RunStatus.PENDING
    )
    solver: Mapped[str] = mapped_column(String(32), nullable=False)
    solver_status: Mapped[SolverStatus | None] = mapped_column(
        enum_type(SolverStatus, "solver_status")
    )
    objective_weights: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    objective_value: Mapped[float | None] = mapped_column(Float)
    runtime_s: Mapped[float | None] = mapped_column(Float)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    algorithm_version: Mapped[str] = mapped_column(String(64), nullable=False)
    random_seed: Mapped[int | None] = mapped_column(BigInteger)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    error_message: Mapped[str | None] = mapped_column(Text)


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        CheckConstraint(
            "predicted_value IS NOT NULL OR predicted_class IS NOT NULL", name="has_output"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    visit_id: Mapped[int | None] = mapped_column(
        ForeignKey("vessel_visits.id", ondelete="CASCADE"), index=True
    )
    target: Mapped[PredictionTarget] = mapped_column(
        enum_type(PredictionTarget, "prediction_target"), nullable=False
    )
    predicted_value: Mapped[float | None] = mapped_column(Float)
    predicted_class: Mapped[str | None] = mapped_column(String(16))
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    features: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    predicted_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class KPIResult(Base):
    __tablename__ = "kpi_results"
    __table_args__ = (
        CheckConstraint(
            "(simulation_run_id IS NOT NULL) <> (optimization_run_id IS NOT NULL)",
            name="exactly_one_run",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    simulation_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("simulation_runs.id", ondelete="CASCADE"), index=True
    )
    optimization_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("optimization_runs.id", ondelete="CASCADE"), index=True
    )
    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float | None] = mapped_column(Float)  # NULL = undefined (e.g. zero denominator)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class MLModel(Base):
    """Registry of trained prediction models (artefacts live in ``Settings.models_dir``).

    All candidates of a training run are registered; the one selected on the VALIDATION
    split becomes active for its task (at most one active model per task, enforced by the
    service). Metrics, hyper-parameters, feature list and training specification are stored
    for traceability.
    """

    __tablename__ = "ml_models"

    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    task: Mapped[PredictionTarget] = mapped_column(
        enum_type(PredictionTarget, "prediction_target"), nullable=False, index=True
    )
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # baseline | learner
    training_run: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    selected_on_validation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    artifact_path: Mapped[str] = mapped_column(String(300), nullable=False)
    features: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    hyperparameters: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    label_definition: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    training_spec: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
