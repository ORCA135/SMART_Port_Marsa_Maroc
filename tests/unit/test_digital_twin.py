"""Digital twin: state transitions, invariants, synchronisation with simulation events, playback."""

from __future__ import annotations

import json
import random

import pytest

from intelligence.digital_twin.events.apply import TransitionError, apply_event, check_invariants
from intelligence.digital_twin.state.model import CranePhase, VesselPhase, initial_state
from intelligence.digital_twin.synchronization.playback import PlaybackManager
from intelligence.digital_twin.synchronization.replayer import TwinReplayer
from intelligence.simulation.config import SimulationConfig
from intelligence.simulation.engine import simulate
from intelligence.simulation.events import EventType, SimEvent
from intelligence.synthetic.config import profile_config
from intelligence.synthetic.generator import generate_dataset
from tests.unit.test_simulation import BASE, terminal

pytestmark = pytest.mark.unit


def _replayer(ds, result, checkpoint_every: int = 250) -> TwinReplayer:
    return TwinReplayer(
        initial_state(ds, result.yard_capacity, result.yard_initial),
        result.events,
        checkpoint_every,
    )


@pytest.fixture(scope="module")
def two_vessels():
    # V1: berth 0, moored 1, handles 1 -> 11, departs 11.5; V2 arrives 1, waits, berths 11.5
    ds = terminal([("V1", 150, 3, 60, 40, 0.0), ("V2", 150, 3, 60, 40, 1.0)])
    result = simulate(ds, BASE)
    return ds, result, _replayer(ds, result, checkpoint_every=7)


# ------------------------------------------------------------------ hand-checked transitions
def test_state_at_key_moments(two_vessels) -> None:
    _, _, rp = two_vessels
    s = rp.state_at(0.5)
    assert s.vessels["VIS-V1"].phase is VesselPhase.BERTHING and s.berths["B1"].occupant == "VIS-V1"
    assert s.vessels["VIS-V2"].phase is VesselPhase.EXPECTED and s.queue == []

    s = rp.state_at(1.0)
    v1, v2 = s.vessels["VIS-V1"], s.vessels["VIS-V2"]
    assert v1.phase is VesselPhase.HANDLING and v1.cranes == ["QC1"]
    assert s.cranes["QC1"].phase is CranePhase.WORKING and s.cranes["QC1"].vessel == "VIS-V1"
    assert v2.phase is VesselPhase.WAITING and s.queue == ["VIS-V2"]

    s = rp.state_at(6.0)  # first batch: 50 discharged (yard had 80 pre-positioned exports)
    assert s.vessels["VIS-V1"].discharged == 50 and s.yard.occupancy == 80 + 50

    s = rp.state_at(11.25)
    assert (
        s.vessels["VIS-V1"].phase is VesselPhase.UNBERTHING
        and s.vessels["VIS-V1"].moves_done == 100
    )
    assert s.cranes["QC1"].phase is CranePhase.IDLE and s.berths["B1"].occupant == "VIS-V1"

    s = rp.state_at(11.5)
    assert s.vessels["VIS-V1"].phase is VesselPhase.DEPARTED
    assert s.vessels["VIS-V2"].phase is VesselPhase.BERTHING and s.queue == []
    assert s.summary()["vessels_departed"] == 1 and s.summary()["vessels_in_port"] == 1

    s = rp.state_at(rp.end_h)
    assert s.ended and s.departed == 2 and s.yard.occupancy == 80 + 120 - 80


def test_every_intermediate_state_is_consistent(two_vessels) -> None:
    _, _, rp = two_vessels
    for n in range(len(rp) + 1):
        assert check_invariants(rp.state_after(n)) == []


# ------------------------------------------------------------------ invalid transitions
def _ev(seq, t, et, visit=None, berth=None, crane=None, qty=None, **details):
    return SimEvent(seq, t, et, visit, berth, crane, qty, details or None)


@pytest.mark.parametrize(
    ("events", "message"),
    [
        ([_ev(0, 0, EventType.VESSEL_DEPARTURE, "VIS-V1", "B1")], "is EXPECTED"),
        ([_ev(0, 0, EventType.VESSEL_ARRIVAL, "VIS-V1"), _ev(1, 0, EventType.VESSEL_ARRIVAL, "VIS-V1")], "is ARRIVED"),
        ([_ev(0, 0, EventType.VESSEL_ARRIVAL, "VIS-V1"), _ev(1, 0, EventType.BERTHING_START, "VIS-V1", "B1"),
          _ev(2, 0, EventType.VESSEL_ARRIVAL, "VIS-V2"), _ev(3, 0, EventType.BERTHING_START, "VIS-V2", "B1")],
         "already occupied"),
        ([_ev(0, 0, EventType.CRANE_DOWN, crane="QC1", kind="FAILURE"), _ev(1, 0, EventType.VESSEL_ARRIVAL, "VIS-V1"),
          _ev(2, 0, EventType.BERTHING_START, "VIS-V1", "B1"), _ev(3, 1, EventType.BERTHING_COMPLETE, "VIS-V1", "B1"),
          _ev(4, 1, EventType.CRANE_ASSIGNED, "VIS-V1", "B1", "QC1")], "crane QC1 is DOWN"),
        ([_ev(0, 0, EventType.VESSEL_ARRIVAL, "VIS-V1"), _ev(1, 0, EventType.BERTHING_START, "VIS-V1", "B1"),
          _ev(2, 1, EventType.BERTHING_COMPLETE, "VIS-V1", "B1"), _ev(3, 1, EventType.CRANE_ASSIGNED, "VIS-V1", "B1", "QC1"),
          _ev(4, 2, EventType.CRANE_DOWN, crane="QC1")], "released before going down"),
        ([_ev(0, 5, EventType.GATE_OUT, qty=1), _ev(1, 4, EventType.GATE_OUT, qty=1)], "time goes backwards"),
        ([_ev(0, 0, EventType.VESSEL_ARRIVAL, "GHOST")], "unknown visit"),
        ([_ev(0, 0, EventType.CRANE_UP, crane="QC1")], "is not down"),
    ],
)  # fmt: skip
def test_invalid_transitions_are_rejected(two_vessels, events, message) -> None:
    ds, result, _ = two_vessels
    state = initial_state(ds, result.yard_capacity, 0)
    with pytest.raises(TransitionError, match=message):
        for e in events:
            apply_event(state, e)


def test_invariants_detect_a_corrupted_state(two_vessels) -> None:
    _, _, rp = two_vessels
    s = rp.state_at(2.0)
    s.berths["B1"].occupant = None
    s.cranes["QC1"].vessel = "VIS-V2"
    s.queue.append("VIS-V1")
    problems = " | ".join(check_invariants(s))
    assert "berth disagrees" in problems and "crane QC1" in problems and "queue" in problems


# ------------------------------------------------------------------ synchronisation with real runs
@pytest.mark.parametrize("profile", ["normal", "peak", "disruption"])
def test_twin_follows_simulation_runs(profile: str) -> None:
    for seed in range(3):
        tc = profile_config(profile, seed=seed)
        ds = generate_dataset(tc)
        cfg = SimulationConfig.from_terminal_config(tc, seed=seed, failure_mtbf_h=60.0)
        result = simulate(ds, cfg)
        state = initial_state(ds, result.yard_capacity, result.yard_initial)
        for event in result.events:  # strict mode + invariants after EVERY event
            apply_event(state, event)
            assert check_invariants(state, allow_yard_overflow=cfg.allow_yard_overflow) == []
        # end state equals the simulation outcome
        assert state.ended and state.departed == len(result.visits)
        assert state.yard.occupancy == result.yard_final
        for v in result.visits:
            twin = state.vessels[v.visit_code]
            assert twin.phase is VesselPhase.DEPARTED
            assert twin.moves_done == v.moves_done
            assert (twin.berth, twin.berth_start_h, twin.departure_h) == (
                v.berth_code,
                v.berth_start_h,
                v.departure_h,
            )
        assert all(c.phase is not CranePhase.WORKING for c in state.cranes.values())


def test_checkpoint_seek_equals_linear_replay() -> None:
    tc = profile_config("disruption", seed=5)
    ds = generate_dataset(tc)
    result = simulate(ds, SimulationConfig.from_terminal_config(tc, seed=5))
    fast = _replayer(ds, result, checkpoint_every=50)
    rng = random.Random(0)
    for t in [0.0, result.end_h, *(rng.uniform(0, result.end_h) for _ in range(15))]:
        linear = initial_state(ds, result.yard_capacity, result.yard_initial)
        for e in result.events:
            if e.time_h > t:
                break
            apply_event(linear, e)
        linear.time_h = t
        assert fast.state_at(t).to_dict() == linear.to_dict()


def test_replayer_navigation(two_vessels) -> None:
    _, result, rp = two_vessels
    assert rp.state_at(-5).time_h == 0.0 and rp.state_at(1e9).time_h == rp.end_h == result.end_h
    assert rp.next_event_time(0.0) == 1.0  # next events after t=0 happen at t=1
    assert rp.previous_event_time(1.0) == 0.0
    assert rp.next_event_time(rp.end_h) == rp.end_h
    json.dumps(rp.state_at(5.0).to_dict(), default=str)  # serialisable


def test_replayer_rejects_an_inconsistent_log(two_vessels) -> None:
    ds, result, _ = two_vessels
    broken = [e for e in result.events if e.event_type is not EventType.BERTHING_START]
    with pytest.raises(TransitionError):
        TwinReplayer(initial_state(ds, result.yard_capacity, result.yard_initial), broken)


# ------------------------------------------------------------------ playback
class FakeClock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t


def test_playback_controls() -> None:
    clock = FakeClock()
    mgr = PlaybackManager(clock=clock)
    s = mgr.create(run_id=1, end_h=100.0, speed=10.0)
    assert mgr.current_time(s) == 0.0 and not s.playing
    mgr.play(s)
    clock.t += 2.5  # 2.5 real seconds x 10 h/s
    assert mgr.current_time(s) == pytest.approx(25.0)
    mgr.pause(s)
    clock.t += 100
    assert mgr.current_time(s) == pytest.approx(25.0)  # frozen while paused
    mgr.set_speed(s, 2.0)
    mgr.play(s)
    clock.t += 5
    assert mgr.current_time(s) == pytest.approx(35.0)
    mgr.seek(s, 90.0)
    clock.t += 10  # would reach 110 > end: clamps and stops
    assert mgr.current_time(s) == 100.0 and not s.playing
    mgr.step_to(s, 42.0)
    assert mgr.current_time(s) == 42.0 and not s.playing
    with pytest.raises(ValueError):
        mgr.set_speed(s, 0)
    assert mgr.get(s.id) is s and mgr.delete(s.id) and mgr.get(s.id) is None


def test_playback_sessions_are_bounded() -> None:
    mgr = PlaybackManager(clock=FakeClock(), max_sessions=3)
    ids = [mgr.create(1, 10.0).id for _ in range(5)]
    assert [i for i in ids if mgr.get(i)] == ids[2:]
