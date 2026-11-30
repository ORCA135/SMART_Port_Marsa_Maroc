"""Aggregates all v1 route modules under the versioned prefix.

Only implemented endpoint groups are registered; no placeholder endpoints are exposed.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    auth,
    datasets,
    digital_twin,
    health,
    infrastructure,
    operations,
    optimizations,
    predictions,
    simulations,
    vessels,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(datasets.datasets_router)
api_router.include_router(datasets.generation_router)
api_router.include_router(vessels.vessels_router)
api_router.include_router(vessels.vessel_visits_router)
api_router.include_router(infrastructure.berths_router)
api_router.include_router(infrastructure.cranes_router)
api_router.include_router(infrastructure.yard_zones_router)
api_router.include_router(operations.berth_assignments_router)
api_router.include_router(operations.crane_assignments_router)
api_router.include_router(operations.maintenance_events_router)
api_router.include_router(operations.yard_events_router)
api_router.include_router(simulations.router)
api_router.include_router(optimizations.router)
api_router.include_router(predictions.router)
api_router.include_router(digital_twin.router)
