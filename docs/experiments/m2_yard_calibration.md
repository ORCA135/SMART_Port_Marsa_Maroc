# Experiment M2-1: yard assumptions vs. a 5,000-container yard

**Date:** 2026-11-28 · **Generator:** synthetic-generator/1.0.0 · **Method:** 50 seeds (0–49) per
profile, each dataset validated by `validate_dataset`. "Zone peak" = maximum over zones of
(peak occupancy / zone capacity).

All numbers describe *synthetic assumptions*. They say nothing about the real Port of Casablanca.

## 1. Start-of-horizon artifact (bug found and fixed)

The first version clipped export gate-ins that fell before t=0 to t=0. For seed 7 (normal)
this placed 2,130 containers in the yard at t=0, on top of the 1,752-container backlog.
Fix: those lots are part of the initial occupancy (they arrived before the dataset epoch),
and no fake event is emitted.

## 2. Initial assumptions were inconsistent with the yard size

Initial assumptions: import dwell U(2, 6) days, export lead U(1, 4) days, backlog 35%.

| Profile | VALID | INVALID (yard overflow) | Median zone peak | Max zone peak |
|---------|-------|-------------------------|------------------|---------------|
| normal | 41 | 9 | 0.963 | 1.366 |
| peak | 1 | 49 | 1.338 | 1.826 |
| disruption | 42 | 8 | 0.959 | 1.354 |

Rough steady state: ~650 moves/day × (½ × 4 days + ½ × 2.5 days) ≈ 2,100 containers plus the
backlog and arrival clustering. The yard was a *binding* constraint under the normal profile.

## 3. Candidate calibrations (50 seeds each)

| Candidate | normal | peak | disruption |
|-----------|--------|------|------------|
| A: dwell 1.5–4.5 d, lead 0.5–3 d, backlog 25% | 46 valid / 4 invalid (median 0.839) | 21 / 29 | 49 / 1 |
| **B: dwell 1–4 d, lead 0.5–2.5 d, backlog 25%** | **50 / 0 (median 0.759, max 1.000)** | 30 / 20 | **50 / 0** |

**Decision:** B became the default. The normal and disruption profiles are consistent with a
5,000-container yard for all 50 seeds tested.

## 4. Peak demand: an explicit overflow scenario

With B, peak demand (+40% with bursts) still overflows in 20/50 seeds (max zone peak 1.395).
This is reported as a finding rather than tuned away. The peak preset sets
`allow_overflow = true`, so these datasets are stored as `VALID_WITH_WARNINGS` with every
overflow listed. Normal and disruption keep overflow as a hard error.

## 5. Long horizons

With the default rate (1 visit/day) over 300 days, 3 of 5 seeds tested (0–4) overflow at
least once (zone peaks 1.12–1.24). Longer horizons contain more arrival clusters, and the yard
model has **no feedback**: gate-out does not accelerate when the yard is full. The generator
correctly rejects these datasets. Remedies: a larger yard, `allow_overflow` for stress tests,
or yard-blocking dynamics in the SimPy model (Milestone 3).

## 6. Reproduce

```powershell
.\.venv\Scripts\python.exe -c "from intelligence.synthetic.config import profile_config; from intelligence.synthetic.generator import generate_dataset; from intelligence.synthetic.validation import validate_dataset, ValidationRules; import collections; c=collections.Counter(validate_dataset(generate_dataset(cfg:=profile_config('normal', seed=s)), ValidationRules.from_config(cfg)).status.value for s in range(50)); print(c)"
```
