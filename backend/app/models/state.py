"""Shared state for stateless (serverless) deployments.

Two features keep state outside the database on a single long-lived server: trained-model
files (``MODELS_DIR``) and Digital Twin playback sessions (process memory). On a platform where
every request may reach a different, short-lived instance with a read-only, ephemeral
filesystem (Vercel Functions), neither survives. With ``MODEL_STORAGE=database`` and
``TWIN_SESSION_STORE=database`` they are kept in these two tables instead; the default
(filesystem / memory) keeps the local and Docker behaviour unchanged.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.database.types import UTCDateTime
from app.models.mixins import utcnow


class MLArtifact(Base):
    """One file written by a training run (a joblib estimator or the run's report.json).

    ``path`` is the same relative path that ``ml_models.artifact_path`` stores, so a model row
    resolves to its artefact identically in filesystem and database mode. Artefacts are written
    only by the training service and never accepted from clients (joblib uses pickle).
    """

    __tablename__ = "ml_artifacts"

    path: Mapped[str] = mapped_column(String(300), primary_key=True)
    training_run: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class TwinPlaybackSession(Base):
    """A Digital Twin playback session (play / pause / seek over simulated time).

    ``anchor`` is a wall-clock UNIX timestamp, so any instance can compute the current
    simulated time of a playing session. Sessions hold no business data: they are deleted with
    their run, and idle ones are pruned.
    """

    __tablename__ = "twin_playback_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("simulation_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    end_h: Mapped[float] = mapped_column(Float, nullable=False)
    cursor_h: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    speed: Mapped[float] = mapped_column(Float, nullable=False)
    playing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    anchor: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow, index=True
    )
