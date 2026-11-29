"""Vessel lifecycle process.

VESSEL_ARRIVAL -> WAITING_FOR_BERTH -> BERTHING_START -> BERTHING_COMPLETE
-> CRANE_ASSIGNED -> HANDLING_START -> YARD_TRANSFER (discharge, then load)
-> HANDLING_COMPLETE -> VESSEL_DEPARTURE

Cargo handling is rate-based. The current rate is
``sum(productivity of assigned cranes) x efficiency(k) x multiplier x noise`` (moves/h).
Work proceeds in batches of ``handling_batch_moves``. When the crane set changes
mid-batch (failure, maintenance, extra crane), the moves completed so far
(``floor(rate x elapsed)``) are committed and the batch restarts at the new rate. At most
one fractional move is lost per change (documented approximation).
Discharge needs reserved yard space (downstream blocking). Loading needs export
containers already in the yard.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import TYPE_CHECKING

from intelligence.simulation.entities.vessel import SimVessel
from intelligence.simulation.events import EventType

if TYPE_CHECKING:
    from intelligence.simulation.engine import TerminalSimulation


def vessel_process(sim: TerminalSimulation, v: SimVessel) -> Generator:
    env, log, cfg = sim.env, sim.log, sim.cfg
    yield env.timeout(v.arrival_h)
    log.add(env.now, EventType.VESSEL_ARRIVAL, visit=v.visit_code, priority=v.priority,
            moves=v.moves, eta_h=v.eta_h)  # fmt: skip

    berth = yield sim.berths.request(v)
    v.berth_code, v.berth_start_h = berth.code, env.now
    log.add(env.now, EventType.BERTHING_START, visit=v.visit_code, berth=berth.code,
            waited_h=round(env.now - v.arrival_h, 6))  # fmt: skip
    yield env.timeout(cfg.berthing_duration_h)
    v.berthed_h = env.now
    log.add(env.now, EventType.BERTHING_COMPLETE, visit=v.visit_code, berth=berth.code)

    v.desired_cranes = sim.desired_cranes(v)
    sim.cranes.register(v)
    yield from _handle(sim, v)
    sim.cranes.unregister(v)
    v.handling_end_h = env.now
    log.add(env.now, EventType.HANDLING_COMPLETE, visit=v.visit_code, berth=berth.code,
            moves=v.moves_done)  # fmt: skip

    yield env.timeout(cfg.unberthing_duration_h)
    sim.berths.release(berth.code, v)
    v.departure_h = env.now
    log.add(env.now, EventType.VESSEL_DEPARTURE, visit=v.visit_code, berth=berth.code)
    sim.vessel_departed()


def _handle(sim: TerminalSimulation, v: SimVessel) -> Generator:
    env, log, cfg, yard = sim.env, sim.log, sim.cfg, sim.yard
    remaining = {"DISCHARGE": v.import_moves, "LOAD": v.export_moves}

    while remaining["DISCHARGE"] + remaining["LOAD"] > 0:
        if not v.cranes:
            t0 = env.now
            v.change = env.event()
            yield v.change
            v.crane_wait_h += env.now - t0
            continue

        if remaining["DISCHARGE"] > 0:
            direction = "DISCHARGE"
            qty = min(cfg.handling_batch_moves, remaining["DISCHARGE"])
            reservation = yard.reserve(qty)
            if not reservation.triggered:
                t0 = env.now
                log.add(env.now, EventType.YARD_BLOCKED, visit=v.visit_code, berth=v.berth_code,
                        quantity=qty, yard_occupancy=yard.occupancy)  # fmt: skip
                yield reservation
                v.yard_blocked_h += env.now - t0
                log.add(env.now, EventType.YARD_UNBLOCKED, visit=v.visit_code, berth=v.berth_code,
                        blocked_h=round(env.now - t0, 6))  # fmt: skip
            if not v.cranes:  # all cranes lost while blocked: give the space back
                yard.commit_in(0, qty, "DISCHARGE")
                continue
        else:
            direction = "LOAD"
            stock = yard.export_stock[v.visit_code]
            if stock <= 0:
                t0 = env.now
                log.add(env.now, EventType.EXPORT_WAIT, visit=v.visit_code, berth=v.berth_code,
                        remaining=remaining["LOAD"])  # fmt: skip
                yield yard.wait_export(v.visit_code)
                v.export_wait_h += env.now - t0
                log.add(env.now, EventType.EXPORT_READY, visit=v.visit_code, berth=v.berth_code)
                continue
            qty = min(cfg.handling_batch_moves, remaining["LOAD"], stock)
            yard.export_stock[v.visit_code] -= qty

        if v.handling_start_h is None:
            v.handling_start_h = env.now
            log.add(env.now, EventType.HANDLING_START, visit=v.visit_code, berth=v.berth_code,
                    cranes=len(v.cranes))  # fmt: skip

        working = [sim.cranes.open_intervals[c] for c in v.cranes]
        rate = sim.handling_rate(v)
        start = env.now
        v.change = env.event()
        finished = env.timeout(qty / rate)
        outcome = yield finished | v.change
        # Completed batch, or partial work floor(rate x elapsed) when the crane set changed.
        done = qty if finished in outcome else min(qty, int(rate * (env.now - start) + 1e-9))

        if done:
            total = sum(sim.cranes.productivity(i.crane_code) for i in working)
            for interval in working:
                interval.moves += done * sim.cranes.productivity(interval.crane_code) / total

        if direction == "DISCHARGE":
            yard.commit_in(done, qty, "DISCHARGE")
            if done:
                env.process(sim.import_gate_out(v, done))
        else:
            yard.export_stock[v.visit_code] += qty - done
            if done:
                yard.remove(done, "LOAD")
        remaining[direction] -= done
        v.moves_done += done
        if done:
            log.add(env.now, EventType.YARD_TRANSFER, visit=v.visit_code, berth=v.berth_code,
                    quantity=done, direction=direction, cranes=len(working),
                    rate_moves_per_h=round(rate, 4))  # fmt: skip
    v.change = None
