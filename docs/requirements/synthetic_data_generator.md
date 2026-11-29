# Synthetic data generator (Milestone 2)

Code: `intelligence/synthetic/` (framework-independent).
Version string stored with every dataset: `synthetic-generator/1.0.0`.

> Everything produced here is **synthetic**. Parameters are configurable assumptions
> inspired by a Casablanca-type container terminal. They are not Marsa Maroc data.

## Pipeline

```
TerminalConfig (validated) ──► generate_dataset ──► validate_dataset ──► persist (one transaction)
                                    │                     │
             seeded independent streams          errors → HTTP 422, nothing stored
```

## Reproducibility

* The master `seed` feeds `numpy.random.SeedSequence(seed).spawn(6)`, giving one independent
  stream each for infrastructure, vessels, arrivals, productivity noise, maintenance and yard.
* Changing one parameter group leaves the others' random draws unchanged. For example,
  changing the yard leaves arrivals and vessels identical (tested). This is the basis for
  common random numbers in later scenario comparisons.
* The same `config` + `seed` + generator version always produces identical rows (tested at
  unit level and through the API, on SQLite and PostgreSQL).
* Timestamps are rounded to whole minutes. Rounding is monotone and every resource boundary
  is minute-aligned, so rounding cannot create overlaps.

## Generation steps

| Step | Model |
|------|-------|
| Berths | From configuration (default 3 berths: 350 m/14.0 m, 300 m/12.5 m, 250 m/11.0 m) |
| Quay cranes | `count` cranes. Nominal productivity ~ U(20, 30) moves/h. |
| Yard zones | 4 × 1250 = 5000 containers. Initial occupancy = backlog ratio × capacity, plus exports pre-positioned before t=0 (see below). |
| Vessels | Class drawn from {FEEDER 35%, REGIONAL 35%, MAINLINE 30%}, then dimensions, TEU capacity and moves per call drawn uniformly within class ranges (overall 300–1500 moves). Import share ~ U(0.4, 0.6). Priority 1/2/3 with probabilities 0.15/0.35/0.50. |
| Arrivals (ETA) | `poisson`: a Poisson process conditioned on *n* arrivals in the horizon (sorted uniforms). `uniform`: evenly spaced with jitter. Optional bursts: a share of arrivals is moved to random burst centres (peak profile). |
| Actual arrival (ATA) | ETA + N(0, 3 h), clipped at t ≥ 0 |
| Maintenance | Planned: every 10 days for 6 h per crane (staggered start). Failures: exponential MTBF/MTTR (disruption profile only), never overlapping planned maintenance. Berth closures from configuration. |
| Operations log | Greedy FIFO dispatcher (below) |
| Yard flows | Batched events allocated to zones (below) |

## Greedy FIFO dispatcher (synthetic operations log)

It produces *internally consistent history*: berthing, crane assignments, handling times and
departures. It is **not** the optimiser (Milestone 4) and **not** the SimPy simulation
(Milestone 3).

1. Visits are served in order of actual arrival (FIFO). Priority is ignored.
2. The vessel takes the compatible berth that frees up first (length and draft safety
   margins, skipping closures). Ties go to the smallest suitable berth.
3. Cranes: operational, idle and not in downtime at handling start, most productive first.
   Desired count = `clamp(floor(length / 70 m), 1, 3)`. Fewer cranes are accepted down to
   the minimum; below it the vessel waits at anchorage.
4. Handling duration = `moves / (Σ productivity × efficiency(k) × multiplier × noise)`, with
   `efficiency = 1.00, 0.95, 0.90, 0.85` for 1, 2, 3, 4+ cranes and lognormal noise
   (mean 1, CV 0.10).
5. A crane is never assigned across one of its downtime windows, and a berth never across a
   closure.
6. Berthing (mooring) takes 1 h before handling and unberthing 0.5 h after.

**Simplifications:** downtime is treated as known in advance (mid-operation breakdowns are
left to the SimPy model); cranes stay with one vessel for its whole handling window; there
are no crane non-crossing constraints.

## Yard flows

* Import lot: DISCHARGE in batches (every 2 h of handling), then GATE_OUT in 3 batches after
  a dwell time ~ U(1, 4) days.
* Export lot: GATE_IN in 3 batches U(0.5, 2.5) days before handling, then LOAD in batches
  during handling. If a gate-in would fall before t=0, those containers are counted in the
  initial occupancy. Clipping them to t=0 had created an artificial spike of about 2,000
  containers (found and fixed during this milestone).
* Initial backlog (25% of capacity) leaves through the gate over 4 days.
* Zone allocation: inbound containers go to the active zone with the most free space and
  may be split. Outbound containers leave from the zones where their own lot was stored.
  At equal timestamps, outbound is applied before inbound.
* Overflow is never hidden. If capacity is insufficient, the placement still happens and the
  validator reports `yard_capacity_exceeded`: as an error by default, or as a warning when the
  configuration explicitly sets `allow_overflow` (only the *peak* profile does).

## Profiles (assumption sets)

| Profile | Changes vs. normal |
|---------|--------------------|
| `normal` | Defaults above (30 visits / 30 days) |
| `peak` | Demand ×1.4 (42 visits) and 30% of arrivals in bursts. **Explicit yard-overflow scenario** (`allow_overflow = true`). |
| `disruption` | Crane failures (MTBF 150 h, MTTR 8 h), productivity ×0.85, berth B2 closed 48 h from t = 240 h |
| `custom` | Any user-supplied configuration (always labelled `custom`) |

## Validation checks (`intelligence/synthetic/validation.py`)

Errors (dataset rejected or marked INVALID): duplicate codes, unknown references, vessel
fits no berth, timeline ordering and status consistency, missing or extra berth assignment,
incompatible berth, berth double-booking, assignment during a berth closure, crane
double-booking, crane during maintenance or failure, crane outside the handling window,
crane count outside [min, max], move conservation (crane moves = visit moves), yard occupancy
below 0 or above capacity, yard conservation (discharged = import moves, loaded = export moves).

Warnings: waits longer than 7 days ("demand may exceed capacity under FIFO"), assignment to a
crane whose *current* status is not operational, yard overflow when explicitly allowed.

Statistics describe the dataset's own FIFO log. They are explicitly labelled as such and are
**not** KPIs of an optimised or simulated plan.
