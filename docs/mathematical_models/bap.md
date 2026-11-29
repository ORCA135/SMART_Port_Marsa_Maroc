# Berth Allocation Problem (BAP) and Quay Crane Assignment Problem (QCAP)

Milestone 4. Code: `intelligence/optimization/`. Solver: Google OR-Tools CP-SAT 9.15.
This is a discrete, dynamic BAP (vessels arrive over time; berths are discrete, one vessel at
a time) extended with a time-invariant quay crane assignment.

## 1. Time discretisation

* Slot length τ (hours), default 15 min (`slot_minutes`). All decision times are integers in slots.
* Arrival in slots: `a_i = ⌈ar_i / τ⌉` (ar_i = arrival in hours: ETA by default, or ATA).
  Waiting is measured from the *real* arrival ar_i, so it includes at most one slot of rounding.
* Mooring and unmooring: σ = ⌈berthing_h / τ⌉ and υ = ⌈unberthing_h / τ⌉ slots.
* Planning horizon: H slots. Every vessel must depart by H (`hard_horizon`, default true).
  H defaults to the FIFO baseline's last departure + 24 h (and at least the dataset horizon),
  so a feasible plan always exists unless the user tightens it.

## 2. Sets and parameters

| Symbol | Meaning |
|--------|---------|
| V, B, K | vessels (visits), berths, quay cranes |
| B_i ⊆ B | berths compatible with i: `length_i + margin ≤ L_b` and `draft_i + UKC ≤ D_b` |
| m_i | container moves of visit i (import + export) |
| w_i | priority weight (default priority 1 → 3, 2 → 2, 3 → 1) |
| Q_i = {q_min … q̄_i} | admissible crane counts; q̄_i = min(q_max, ⌊length_i / spacing⌋, \|K\|) and at least q_min |
| π_c | productivity of crane c (moves/h); e_q interference factor for q cranes |
| R_{c,q} = ⌊1000 · π_c · τ · e_q⌋ | integer work capacity of crane c in one slot when q cranes work together (×1000 to stay integral; rounding **down** keeps plans conservative) |
| D_i = ar_i + due allowance | due time (hours) for the lateness term |
| closures_b, downtime_c | fixed unavailability windows (slots, outward-rounded) |

**Work rule** (used identically by the heuristics, the solver models and the checker):
cranes S working p slots handle enough moves iff `Σ_{c∈S} R_{c,|S|} · p ≥ 1000 · m_i`.

## 3. Variables

| Variable | Domain | Meaning |
|----------|--------|---------|
| s_i | [a_i, H] integer | berth start (mooring begins) |
| x_ib | {0,1}, b ∈ B_i | vessel i uses berth b |
| p_i | integer slots | handling duration (fixed p_i⁰ in BAP; variable in QCAP) |
| y_iq | {0,1}, q ∈ Q_i | QCAP: vessel i works with exactly q cranes |
| u_ic | {0,1} | QCAP: crane c works on vessel i (for its whole handling window) |
| z_ic | [0, p̄_i] integer | QCAP: z_ic = p_i · u_ic (crane-slots spent by c on i) |
| L_i | ≥ 0 | lateness slots |

Derived: handling start hs_i = s_i + σ, handling end he_i = hs_i + p_i, departure dep_i = he_i + υ.

## 4. BAP (berths, nominal cranes)

Nominal crane count q⁰_i = q̄_i at mean productivity π̄:
`p_i⁰ = min { p : q⁰_i · ⌊1000 π̄ τ e_{q⁰_i}⌋ · p ≥ 1000 m_i }`.

```
(1)  Σ_{b∈B_i} x_ib = 1                                         ∀i
(2)  s_i ≥ a_i ;  dep_i ≤ H                                     ∀i
(3)  NoOverlap_b( { [s_i, dep_i) : x_ib = 1 } ∪ closures_b )    ∀b   (disjunctive berth)
(4)  Cumulative( { [hs_i, he_i) demand q⁰_i } ∪ { downtime windows demand 1 }, capacity |K| )
```
(4) states that cranes are identical at the BAP level (an aggregate capacity that shrinks
during downtime). Crane identities are assigned by the QCAP.

## 5. QCAP (cranes, given or free berths)

```
(5)  Σ_q y_iq = 1 ;  Σ_c u_ic = Σ_q q · y_iq                     ∀i
(6)  NoOverlap_c( { [hs_i, he_i) : u_ic = 1 } ∪ downtime_c )     ∀c   (no double booking, no work during downtime)
(7)  Σ_c R_{c,q} · z_ic ≥ 1000 · m_i      if y_iq = 1            ∀i, q   (enough work done)
(8)  z_ic ≤ p_i ;  z_ic ≤ p̄_i · u_ic ;  z_ic ≥ p_i − p̄_i (1 − u_ic) ;  z_ic ≥ 0   (exact linearisation of p_i · u_ic)
```
together with (1)–(3), where the berth intervals now have variable size σ + p_i + υ.

* **BAP→QCAP** (sequential): the berths x_ib are fixed to the BAP solution. Start times stay
  free, so the QCAP can shift vessels when the real crane mix is slower than nominal.
* **Integrated**: x_ib, s_i, y, u, z are decided together.

## 6. Objective (all terms in hours)

```
W_i = s_i·τ − ar_i            waiting (h)
T_i = dep_i·τ − ar_i          turnaround (h)
C   = τ · Σ_i Σ_c z_ic        crane-hours (BAP: τ · Σ_i q⁰_i p⁰_i, a constant)
L_i = max(0, dep_i·τ − D_i)   lateness (h)

min Z = α Σ_i w_i W_i + β Σ_i T_i + γ C + δ Σ_i L_i
```

Defaults: α = 1, β = 0.2, γ = 0.05, δ = 2.

* All terms are **hours** (vessel-hours or crane-hours), so the weights are dimensionless
  trade-off rates. Example: γ = 0.05 means that saving 20 crane-hours is worth one priority-1
  vessel-hour of waiting.
* β counts the time at berth again (turnaround = waiting + service), so it rewards faster
  handling. It competes with γ: with interference (e_q < 1), more cranes means a shorter stay
  but more crane-hours.
* Each term is reported separately, raw and weighted, so the scale of each contribution is visible.
* CP-SAT needs integer coefficients. The solver objective uses round(1000·weight) per slot
  (constants −ar_i dropped). The evaluator recomputes Z exactly in hours from the returned plan
  and reports both values.

## 7. Statuses (never fabricated)

| Status | Meaning |
|--------|---------|
| OPTIMAL | CP-SAT proved optimality (for the discretised model) |
| FEASIBLE | a solution was found, optimality not proven, stopped before the time limit; also used for feasible heuristic plans |
| TIME_LIMIT | time limit reached; `has_solution` says whether the best plan found so far is returned, with its bound and gap |
| INFEASIBLE | proven infeasible: by a pre-check or by CP-SAT; diagnostics list the responsible constraints |
| UNKNOWN | no solution and no proof, or a heuristic plan that violates a hard constraint |
| MODEL_INVALID | internal modelling error (reported, never hidden) |

Every returned plan, from a heuristic or the solver, goes through an independent feasibility
checker (`plan.check_plan`). A solver plan that fails it marks the run FAILED: it is never
presented as a solution.

## 8. Infeasibility diagnostics

1. **Pre-checks, no solver:** vessel fits no berth; fewer operational cranes than q_min;
   `a_i + σ + p_i^min + υ > H` (the horizon is too short even with the fastest crane set).
2. **Solver core:** each relaxable constraint group gets an assumption literal: vessel i must
   depart by H, berth closure k, crane downtime k. When the main solve is INFEASIBLE, a second
   single-worker solve uses `sufficient_assumptions_for_infeasibility()`. It returns a subset
   of constraints that cannot all hold together, translated into readable messages.

## 9. Heuristic baselines

Non-delay dispatching, the same online rule as the simulation. At each step the vessel that
can start earliest is committed. Ties go by arrival (**FIFO**) or by priority then arrival
(**PRIORITY**), so a berth is never left idle for a vessel that has not arrived yet. A
vessel's earliest start is searched over event times (arrival, ends of berth occupations
and closures, ends of crane work and downtime). Compatible berths are tried smallest first,
and the largest admissible set of the most productive idle cranes is tried first. Earliest
starts never decrease as reservations accumulate, so a lazy priority queue is exact
(O(n²) re-evaluations in the worst case). The same work rule and discretisation as the
models are used, so baseline and optimised plans are directly comparable. Heuristic plans
are reported as FEASIBLE (never OPTIMAL), or as UNKNOWN when they violate a hard
constraint such as a user-tightened horizon.

## 10. Simplifications (documented)

* Cranes stay with a vessel for its whole handling window (no re-allocation during service).
* Non-crossing and crane travel between berths are not modelled. A correct formulation needs
  quay positions per crane and pairwise ordering constraints. It is left out rather than
  approximated incorrectly.
* Deterministic planning data: no stochastic arrivals or productivity. Robustness is assessed
  later by simulating the plans (Milestone 8).
* Discrete berths: one vessel per berth at a time.
