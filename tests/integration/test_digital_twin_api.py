"""Digital twin API: layout, historical states, timeline, playback sessions (SQLite + PG)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import V1, error_code, generate, ok

pytestmark = pytest.mark.integration


@pytest.fixture
def run(api: TestClient) -> dict:
    ds = generate(api, "twin", "disruption", 9)["dataset"]["id"]
    return ok(api.post(f"{V1}/simulations", json={"dataset_id": ds, "seed": 9}), 201)


def test_layout_and_state_follow_the_simulation(api: TestClient, run: dict) -> None:
    rid = run["id"]
    layout = ok(api.get(f"{V1}/digital-twin/layout", params={"run_id": rid}))
    assert [b["code"] for b in layout["berths"]] == ["B1", "B2", "B3"]
    assert layout["quay_length_m"] == pytest.approx(690 + 250)
    assert len(layout["cranes"]) == 6 and "not a survey-accurate map" in layout["note"]

    end = ok(api.get(f"{V1}/digital-twin/state", params={"run_id": rid}))  # default: end of run
    assert end["ended"] and end["summary"]["vessels_departed"] == 30
    assert end["event_index"] == run["summary"]["events"]
    assert end["yard"]["occupancy"] == run["summary"]["yard"]["final"]
    assert all(v["phase"] == "DEPARTED" for v in end["vessels"])
    assert "not real time" in end["time_note"]

    start = ok(api.get(f"{V1}/digital-twin/state", params={"run_id": rid, "time_h": 0}))
    assert start["summary"]["vessels_departed"] == 0 and start["sim_time"].startswith(
        "2026-01-05T00:00"
    )

    # mid-run state is consistent with the stored event log
    mid_t = end["end_h"] / 2
    mid = ok(api.get(f"{V1}/digital-twin/state", params={"run_id": rid, "time_h": mid_t}))
    events = ok(
        api.get(f"{V1}/simulations/{rid}/events", params={"to_h": mid_t + 1e-9, "limit": 1})
    )
    assert mid["event_index"] == events["total"]
    occupied = [b["code"] for b in mid["berths"] if b["occupant"]]
    at_berth = [
        v["berth"]
        for v in mid["vessels"]
        if v["phase"] in ("BERTHING", "MOORED", "HANDLING", "UNBERTHING")
    ]
    assert sorted(occupied) == sorted(at_berth)
    assert all(e["time_h"] <= mid_t for e in mid["recent_events"])


def test_timeline_markers(api: TestClient, run: dict) -> None:
    tl = ok(api.get(f"{V1}/digital-twin/timeline", params={"run_id": run["id"]}))
    kinds = [m["event_type"] for m in tl["markers"]]
    assert kinds.count("VESSEL_ARRIVAL") == 30 and kinds.count("VESSEL_DEPARTURE") == 30
    assert "CRANE_DOWN" in kinds and "BERTH_CLOSED" in kinds  # disruption profile
    times = [m["time_h"] for m in tl["markers"]]
    assert times == sorted(times) and tl["event_count"] == run["summary"]["events"]


def test_playback_session_controls(api: TestClient, run: dict) -> None:
    s = ok(api.post(f"{V1}/digital-twin/sessions", json={"run_id": run["id"], "speed": 12}), 201)
    sid = s["id"]
    assert not s["playing"] and s["state"]["time_h"] == 0

    def control(**body):
        return ok(api.post(f"{V1}/digital-twin/sessions/{sid}/control", json=body))

    first = control(action="step")
    assert first["state"]["time_h"] > 0 and not first["playing"]
    second = control(action="step")
    assert second["state"]["time_h"] > first["state"]["time_h"]
    assert second["state"]["event_index"] > first["state"]["event_index"]
    back = control(action="step_back")
    assert back["state"]["time_h"] == pytest.approx(first["state"]["time_h"])

    seek = control(action="seek", time_h=200)
    assert seek["state"]["time_h"] == pytest.approx(200)
    assert control(action="speed", speed=48)["speed"] == 48
    played = control(action="play")
    assert played["playing"] and played["state"]["time_h"] >= 200
    paused = control(action="pause")
    assert not paused["playing"]
    again = ok(api.get(f"{V1}/digital-twin/sessions/{sid}"))
    assert again["state"]["time_h"] == pytest.approx(paused["state"]["time_h"])  # frozen

    assert error_code(
        api.post(f"{V1}/digital-twin/sessions/{sid}/control", json={"action": "seek"}), 422
    )
    assert error_code(
        api.post(f"{V1}/digital-twin/sessions/{sid}/control", json={"action": "rewind"}), 422
    )
    assert api.delete(f"{V1}/digital-twin/sessions/{sid}").status_code == 204
    assert error_code(api.get(f"{V1}/digital-twin/sessions/{sid}"), 404) == "not_found"


def test_unknown_or_deleted_runs(api: TestClient, run: dict) -> None:
    assert (
        error_code(api.get(f"{V1}/digital-twin/state", params={"run_id": 999}), 404) == "not_found"
    )
    ok(api.get(f"{V1}/digital-twin/state", params={"run_id": run["id"]}))  # cached now
    assert api.delete(f"{V1}/simulations/{run['id']}").status_code == 204
    assert (
        error_code(api.get(f"{V1}/digital-twin/state", params={"run_id": run["id"]}), 404)
        == "not_found"
    )
