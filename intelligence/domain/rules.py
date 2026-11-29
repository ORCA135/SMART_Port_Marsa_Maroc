"""Physical and logical rules of the terminal, as pure functions.

These rules are the single source of truth used by the synthetic generator,
the dataset validator and the backend's CRUD integrity checks.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime


def berth_fits_vessel(
    *,
    berth_length_m: float,
    berth_depth_m: float,
    vessel_length_m: float,
    vessel_draft_m: float,
    length_margin_m: float,
    under_keel_clearance_m: float,
) -> bool:
    """A vessel fits a (discrete) berth if both safety margins are respected.

    * length: ``vessel_length + length_margin <= berth_length``
    * draft:  ``vessel_draft + under_keel_clearance <= berth_depth``
    """
    return (
        vessel_length_m + length_margin_m <= berth_length_m
        and vessel_draft_m + under_keel_clearance_m <= berth_depth_m
    )


def crane_efficiency(n_cranes: int, efficiency_by_count: Sequence[float]) -> float:
    """Interference factor when ``n_cranes`` work the same vessel (1 crane -> first entry).

    Counts beyond the configured list reuse the last factor.
    """
    if n_cranes < 1:
        raise ValueError("n_cranes must be >= 1")
    idx = min(n_cranes, len(efficiency_by_count)) - 1
    return efficiency_by_count[idx]


def handling_duration_h(
    *,
    moves: int,
    crane_productivities: Sequence[float],
    efficiency_by_count: Sequence[float],
    productivity_multiplier: float = 1.0,
    noise_factor: float = 1.0,
) -> float:
    """Cargo-handling duration in hours.

    ``duration = moves / (sum(productivity_i) * efficiency(k) * multiplier * noise)``

    where productivities are in moves/hour, ``efficiency(k)`` models crane interference
    for ``k`` cranes, ``multiplier`` is a scenario-level productivity change and
    ``noise`` is a per-visit stochastic factor (mean 1).
    """
    if moves < 0:
        raise ValueError("moves must be >= 0")
    if not crane_productivities:
        raise ValueError("at least one crane is required")
    if moves == 0:
        return 0.0
    rate = (
        sum(crane_productivities)
        * crane_efficiency(len(crane_productivities), efficiency_by_count)
        * productivity_multiplier
        * noise_factor
    )
    if rate <= 0:
        raise ValueError("effective handling rate must be > 0")
    return moves / rate


def desired_crane_count(
    *, vessel_length_m: float, crane_spacing_m: float, min_cranes: int, max_cranes: int
) -> int:
    """Number of cranes a vessel can physically receive (one crane per ``spacing`` metres)."""
    by_length = math.floor(vessel_length_m / crane_spacing_m)
    return max(min_cranes, min(max_cranes, by_length))


def intervals_overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> bool:
    """Half-open interval overlap ``[a_start, a_end) ∩ [b_start, b_end) ≠ ∅``.

    Works for floats and datetimes alike.
    """
    return a_start < b_end and b_start < a_end


def visit_timeline_issues(
    *,
    status: str,
    ata: datetime | None,
    berthing_time: datetime | None,
    handling_start: datetime | None,
    handling_end: datetime | None,
    departure_time: datetime | None,
) -> list[str]:
    """Return human-readable inconsistencies of a vessel visit timeline (empty = valid).

    Ordering: ATA <= berthing <= handling start <= handling end <= departure.
    The status must be consistent with the timestamps that are present.
    """
    issues: list[str] = []
    chain = [
        ("ata", ata),
        ("berthing_time", berthing_time),
        ("handling_start", handling_start),
        ("handling_end", handling_end),
        ("departure_time", departure_time),
    ]
    present = [(n, t) for n, t in chain if t is not None]
    for (n1, t1), (n2, t2) in zip(present, present[1:], strict=False):
        if t2 < t1:
            issues.append(f"{n2} must not be earlier than {n1}")

    # A later milestone timestamp implies all earlier ones exist.
    seen_missing: str | None = None
    for name, value in chain:
        if value is None and seen_missing is None:
            seen_missing = name
        elif value is not None and seen_missing is not None:
            issues.append(f"{name} is set but {seen_missing} is missing")
            break

    required = {
        "SCHEDULED": [],
        "CANCELLED": [],
        "ARRIVED": ["ata"],
        "BERTHED": ["ata", "berthing_time"],
        "IN_SERVICE": ["ata", "berthing_time", "handling_start"],
        "COMPLETED": ["ata", "berthing_time", "handling_start", "handling_end"],
        "DEPARTED": ["ata", "berthing_time", "handling_start", "handling_end", "departure_time"],
    }
    forbidden_after = {
        "SCHEDULED": "ata",
        "ARRIVED": "berthing_time",
        "BERTHED": "handling_start",
        "IN_SERVICE": "handling_end",
        "COMPLETED": "departure_time",
    }
    values = dict(chain)
    for name in required.get(status, []):
        if values[name] is None:
            issues.append(f"status {status} requires {name}")
    if status in forbidden_after and values[forbidden_after[status]] is not None:
        issues.append(f"status {status} is inconsistent with {forbidden_after[status]} being set")
    return issues
