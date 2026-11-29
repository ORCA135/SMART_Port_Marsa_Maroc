"""Feature catalogue: meaning and *why each feature is available at prediction time*."""

from __future__ import annotations

FEATURE_CATALOG: dict[str, tuple[str, str]] = {
    # name: (description, availability at t0 = vessel arrival)
    "length_m": ("vessel length", "static vessel data"),
    "draft_m": ("vessel draft", "static vessel data"),
    "moves": ("containers to handle in this call", "published cargo plan"),
    "import_share": ("share of discharge moves", "published cargo plan"),
    "priority": ("service priority (1 = highest)", "commercial agreement"),
    "compatible_berths": ("berths the vessel physically fits", "static berth + vessel data"),
    "desired_cranes": ("cranes the vessel can receive", "static rule (length / spacing)"),
    "eta_hour": ("scheduled arrival hour of day", "published schedule"),
    "eta_weekday": ("scheduled arrival weekday", "published schedule"),
    "arrival_delay_h": ("actual - scheduled arrival", "observed at arrival"),
    "queue_length": ("vessels waiting for a berth now", "observed terminal state"),
    "queue_moves": ("moves of the waiting vessels", "observed state + cargo plans"),
    "queue_higher_or_equal_priority": ("waiting vessels with priority >= own", "observed state"),
    "occupied_berths": ("berths occupied now", "observed terminal state"),
    "free_compatible_berths": ("compatible berths free and open now", "observed terminal state"),
    "closed_berths": ("berths closed now", "observed terminal state"),
    "remaining_moves_at_berths": ("moves still to handle on berthed vessels", "observed progress"),
    "cranes_down": ("cranes in maintenance or failure now", "observed terminal state"),
    "cranes_idle": ("operational cranes not assigned now", "observed terminal state"),
    "yard_occupancy_ratio": ("yard occupancy / capacity now", "observed terminal state"),
    "throughput_moves_24h": ("moves handled in the last 24 h", "observed history"),
    "berth_utilization_24h": ("berth occupancy share in the last 24 h", "observed history"),
    "arrivals_24h": ("vessel arrivals in the last 24 h", "observed history"),
    "planned_arrivals_24h": ("vessels scheduled (ETA) in the next 24 h", "published schedule"),
    "planned_moves_24h": ("moves scheduled in the next 24 h", "published schedule"),
    "planned_maintenance_24h": (
        "planned maintenance/closures active in the next 24 h",
        "maintenance plan",
    ),
    "vessel_class": ("FEEDER / REGIONAL / MAINLINE / OTHER", "static vessel data"),
}

EXCLUDED_AS_LEAKAGE = {
    "berthing time / waiting time of this vessel": "it is the label",
    "service, handling or departure time of this vessel": "only known after the prediction",
    "actual arrival times of other vessels after t0": "future information (only ETAs are known)",
    "random crane failures not yet started": "unpredictable, not in any plan",
    "scenario / profile label, dataset seed": "simulation artefacts, unavailable in reality",
    "episode-level aggregates (e.g. mean wait of the month)": "computed with future data",
}
