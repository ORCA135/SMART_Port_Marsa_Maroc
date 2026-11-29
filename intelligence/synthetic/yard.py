"""Yard flow generation: gate and quay events, allocated to yard zones.

Container flows (batched, one event row per batch and zone):

* initial inventory  -> GATE_OUT spread evenly over ``initial_clearance_days``
* import lot (visit) -> DISCHARGE during handling  -> GATE_OUT after a sampled dwell
* export lot (visit) -> GATE_IN before berthing    -> LOAD during handling

Events are processed chronologically. At equal timestamps, outbound flows are applied
before inbound ones. Inbound containers go to the active zone with the most free
space and may be split across zones. Outbound containers leave the zones where their
own lot was stored, so per-zone conservation holds by construction.

If total yard capacity is insufficient, containers are still placed (so the overflow
is visible) and the dataset validator reports a ``yard_capacity_exceeded`` error
unless the configuration explicitly allows overflow.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, replace

import numpy as np

from intelligence.domain.enums import YardEventType, YardZoneStatus
from intelligence.domain.records import TerminalDataset, YardEventRec
from intelligence.synthetic.config import TerminalConfig

# Outbound before inbound at identical timestamps.
EVENT_ORDER = {
    YardEventType.GATE_OUT: 0,
    YardEventType.LOAD: 1,
    YardEventType.DISCHARGE: 2,
    YardEventType.GATE_IN: 3,
}


def _to_minute(hours: float) -> float:
    return round(hours * 60.0) / 60.0


def _split_even(total: int, parts: int) -> list[int]:
    base, rem = divmod(total, parts)
    return [base + (1 if i < rem else 0) for i in range(parts)]


@dataclass(frozen=True)
class _Flow:
    time_h: float
    event_type: YardEventType
    count: int
    lot: str
    visit_code: str | None


def generate_yard_events(
    ds: TerminalDataset, config: TerminalConfig, rng: np.random.Generator
) -> list[YardEventRec]:
    ycfg = config.yard
    flows: list[_Flow] = []
    prepositioned: dict[str, int] = defaultdict(int)

    # Initial inventory leaves through the gate in daily batches.
    n_days = max(1, math.ceil(ycfg.initial_clearance_days))
    step = ycfg.initial_clearance_days * 24.0 / n_days
    for zone in ds.yard_zones:
        for k, count in enumerate(_split_even(zone.initial_occupancy, n_days)):
            if count:
                flows.append(
                    _Flow(
                        _to_minute((k + 1) * step),
                        YardEventType.GATE_OUT,
                        count,
                        f"INIT:{zone.code}",
                        None,
                    )
                )

    for visit in sorted(ds.visits, key=lambda v: v.code):
        if visit.handling_start_h is None or visit.handling_end_h is None:
            continue
        hs, he = visit.handling_start_h, visit.handling_end_h
        n_batches = max(1, math.ceil((he - hs) / ycfg.handling_batch_h))
        quay_times = [_to_minute(hs + (k + 1) * (he - hs) / n_batches) for k in range(n_batches)]
        g = ycfg.gate_batches_per_lot

        dwell = np.sort(rng.uniform(ycfg.import_dwell_days.min, ycfg.import_dwell_days.max, size=g))
        lead = np.sort(
            rng.uniform(
                ycfg.export_arrival_days_before.min, ycfg.export_arrival_days_before.max, size=g
            )
        )[::-1]

        imp_lot, exp_lot = f"IMP:{visit.code}", f"EXP:{visit.code}"
        for t, c in zip(quay_times, _split_even(visit.import_moves, n_batches), strict=True):
            if c:
                flows.append(_Flow(t, YardEventType.DISCHARGE, c, imp_lot, visit.code))
        for d, c in zip(dwell, _split_even(visit.import_moves, g), strict=True):
            if c:
                flows.append(
                    _Flow(
                        _to_minute(he + float(d) * 24.0),
                        YardEventType.GATE_OUT,
                        c,
                        imp_lot,
                        visit.code,
                    )
                )
        for d, c in zip(lead, _split_even(visit.export_moves, g), strict=True):
            if c:
                raw = hs - float(d) * 24.0
                if raw < 0:
                    # Gate-in happened before the dataset epoch: the containers are
                    # already in the yard at t=0 (part of the initial occupancy).
                    prepositioned[exp_lot] += c
                else:
                    flows.append(
                        _Flow(_to_minute(raw), YardEventType.GATE_IN, c, exp_lot, visit.code)
                    )
        for t, c in zip(quay_times, _split_even(visit.export_moves, n_batches), strict=True):
            if c:
                flows.append(_Flow(t, YardEventType.LOAD, c, exp_lot, visit.code))

    flows.sort(key=lambda f: (f.time_h, EVENT_ORDER[f.event_type], f.lot))
    return _allocate(ds, flows, prepositioned)


def _allocate(
    ds: TerminalDataset, flows: list[_Flow], prepositioned: dict[str, int]
) -> list[YardEventRec]:
    """Allocate flows to zones. Updates ``ds.yard_zones`` initial occupancy in place
    with the export containers already present at t=0."""
    capacity = {z.code: z.capacity for z in ds.yard_zones if z.status is YardZoneStatus.ACTIVE}
    if not capacity:
        raise RuntimeError("no active yard zone")
    occupancy = {z.code: z.initial_occupancy for z in ds.yard_zones}
    holdings: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for z in ds.yard_zones:
        holdings[f"INIT:{z.code}"][z.code] = z.initial_occupancy

    for lot in sorted(prepositioned):
        remaining = prepositioned[lot]
        while remaining > 0:
            zone = min(capacity, key=lambda z: (-(capacity[z] - occupancy[z]), z))
            free = capacity[zone] - occupancy[zone]
            take = remaining if free <= 0 else min(free, remaining)
            occupancy[zone] += take
            holdings[lot][zone] += take
            remaining -= take
    ds.yard_zones = [replace(z, initial_occupancy=occupancy[z.code]) for z in ds.yard_zones]

    events: list[YardEventRec] = []
    for f in flows:
        if f.event_type.is_inbound:
            remaining = f.count
            while remaining > 0:
                zone = min(capacity, key=lambda z: (-(capacity[z] - occupancy[z]), z))
                free = capacity[zone] - occupancy[zone]
                take = remaining if free <= 0 else min(free, remaining)  # overflow kept visible
                occupancy[zone] += take
                holdings[f.lot][zone] += take
                events.append(YardEventRec(zone, f.event_type, f.time_h, take, f.visit_code))
                remaining -= take
        else:
            remaining = f.count
            for zone in sorted(holdings[f.lot]):
                if remaining == 0:
                    break
                take = min(holdings[f.lot][zone], remaining)
                if take == 0:
                    continue
                holdings[f.lot][zone] -= take
                occupancy[zone] -= take
                events.append(YardEventRec(zone, f.event_type, f.time_h, take, f.visit_code))
                remaining -= take
            if remaining:
                raise RuntimeError(
                    f"yard flow inconsistency: {f.event_type} of lot {f.lot} at t={f.time_h:.2f}h "
                    f"exceeds containers present ({remaining} missing)"
                )
    return events
