# Data model (Milestone 2)

Migration: `backend/alembic/versions/20261128_89e9104c2b39_initial_terminal_schema.py`.
Target database: PostgreSQL 16+ (tested on 16.14). SQLite is supported for development and tests only.

## Isolation unit: the dataset

Every terminal entity belongs to exactly one **dataset** and is deleted with it
(`ON DELETE CASCADE`). A dataset is a self-contained terminal: its infrastructure,
its traffic and its operations log.

| Field | Purpose |
|-------|---------|
| `kind` | `SYNTHETIC` (generator), `MANUAL` (CRUD), `IMPORTED` |
| `profile`, `random_seed`, `generator_version`, `config` | Full provenance. A synthetic dataset can be regenerated bit-for-bit from `config` + `random_seed` + `generator_version`. |
| `start_time`, `horizon_hours` | Dataset epoch (UTC) and horizon. Simulated hours are measured from `start_time`. |
| `is_baseline`, `is_locked` | A baseline is always locked (`CHECK (NOT is_baseline OR is_locked)`). A locked dataset rejects every data mutation (HTTP 409). |
| `modified_after_generation` | Set by any edit of a synthetic dataset, which can then no longer be reproduced from its seed. |
| `validation_status`, `validation_report`, `validated_at` | Latest validation result. Any edit resets it to `NOT_VALIDATED`. |

Scenario runs (Milestones 3–8) will *reference* datasets and write to their own tables.
They never modify a dataset, so baseline data is never overwritten.

## Entity–relationship diagram

```mermaid
erDiagram
    datasets ||--o{ berths : owns
    datasets ||--o{ cranes : owns
    datasets ||--o{ yard_zones : owns
    datasets ||--o{ vessels : owns
    datasets ||--o{ vessel_visits : owns
    vessels ||--o{ vessel_visits : "calls (dataset_id, vessel_id)"
    vessel_visits ||--o| berth_assignments : "1 berth per visit"
    berths ||--o{ berth_assignments : "no overlap"
    vessel_visits ||--o{ crane_assignments : ""
    cranes ||--o{ crane_assignments : "no overlap"
    cranes ||--o{ maintenance_events : "CRANE"
    berths ||--o{ maintenance_events : "BERTH"
    yard_zones ||--o{ yard_events : ""
    vessel_visits ||--o{ yard_events : "optional"
    datasets ||--o{ scenarios : ""
    datasets ||--o{ simulation_runs : ""
    datasets ||--o{ optimization_runs : ""
    simulation_runs ||--o{ kpi_results : ""
    optimization_runs ||--o{ kpi_results : ""
    vessel_visits ||--o{ predictions : ""
```

## Integrity guarantees enforced by the database

| Rule | Mechanism |
|------|-----------|
| References stay inside one dataset | `UNIQUE (dataset_id, id)` on parents plus **composite foreign keys** `(dataset_id, parent_id)` on children |
| Codes unique per dataset | `UNIQUE (dataset_id, code)` (and `visit_code`) |
| Positive dimensions, capacities, moves; priority 1–5 | `CHECK` constraints |
| Yard zone initial occupancy within `[0, capacity]` | `CHECK` |
| Visit timeline ATA ≤ berthing ≤ handling start ≤ handling end ≤ departure | `CHECK` (nullable-aware) |
| Assignment and maintenance intervals have positive duration | `CHECK end_time > start_time` |
| Maintenance targets exactly one resource consistent with `resource_type` | `CHECK` |
| Exactly one run per KPI result | `CHECK` |
| **No overlapping berth / crane assignments** | PostgreSQL: GiST **exclusion constraints** `EXCLUDE USING gist (berth_id WITH =, tstzrange(start_time, end_time, '[)') WITH &&)` (extension `btree_gist`). SQLite: service layer only. |
| Referenced rows cannot be deleted | FK `NO ACTION`, mapped to HTTP 409 |
| Enum values | `VARCHAR` + `CHECK` (no native PG enum, so adding a value needs no `ALTER TYPE`) |

All timestamps are `timestamptz` and stored in UTC. The `UTCDateTime` column type rejects
naive datetimes, and the API accepts only timezone-aware timestamps.

## Rules enforced by the service layer (both backends)

These need several rows or the dataset configuration, so they cannot be expressed as SQL
constraints. They return HTTP 422 with an explanation:

* vessel ↔ berth compatibility: `length + margin ≤ berth length` and `draft + UKC ≤ berth depth`;
* no assignment during a crane maintenance/failure or a berth closure, and no new
  maintenance window over an existing assignment;
* crane must be `OPERATIONAL` to be assigned;
* at most `max_cranes_per_vessel` simultaneous cranes per visit (conservative check);
* crane assignment inside the visit's handling window;
* yard zone occupancy replayed over time stays within `[0, capacity]` (unless the
  dataset configuration explicitly allows overflow);
* editing vessel or berth dimensions cannot invalidate existing berth assignments;
* PATCH payloads are merged with the stored row and re-validated with the full schema.

## Derived values (never stored)

`waiting_time_h = berthing_time − ATA`, `service_time_h = handling_end − handling_start`,
`turnaround_time_h = departure_time − ATA` and `container_volume = import + export moves`
are computed when read. Storing them could let them drift from the timestamps.

## Foundation tables for later milestones

`scenarios`, `simulation_runs`, `optimization_runs`, `predictions` and `kpi_results` exist
so that every engine records its provenance (parameters, random seed, algorithm or model
version, solver status) from day one. No endpoint writes to them yet, and they may be
extended by later migrations.

## Simplifications (documented)

* **Discrete berths**: one vessel per berth at a time. `position_m` is the berth start
  (schematic chainage). A continuous quay with several vessels per berth segment is not
  modelled yet.
* **One berth per visit**: no shifting between berths.
* **Yard events are batched** (one row per batch and zone), not one row per container.
* **Status fields** of berths and cranes describe the *current* state. Historical
  availability is described by `maintenance_events`.
