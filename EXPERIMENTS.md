# Experiment log

## The experiments

| | question | result file |
|---|---|---|
| E1 | Three comparators against the prefix oracle; identity case; final-state vs prefix truth; reconvergence probe | `e1_comparators.json` |
| E2 | What the convergence bound controls; oldest- vs newest-command lag clock | `e2_bound.json` |
| E3 | Reading progress and state separately while both sides advance, vs atomic snapshots | `e3_read_order.json` |
| E4 | State, intended-emission and emission checks: which defects each reports | `e4_effects.json` |
| E5 | SQL formulation vs Python rules, on PostgreSQL 16.4 | `e5_sql.json` |
| E6 | Commands on one key before a defect is visible; share of orders affected | `e6_manifest.json` |
| E7 | Cost of a comparison, of snapshots, of running the candidate, of the SQL query | `e7_overhead.json` |
| E8 | What a per-record tolerance hides; the aggregate signed bound | `e8_tolerance.json` |
| E9 | The worked instance, run rather than described | `e9_worked_instance.json` |

## Protocol

Three seeds; 200 orders over 620 commands per workload, one of ten patterns per
order, per-order gap scales of 1, 2, 4 and 8, plus 12 pre-cutover orders. The
corpus is the reference run against itself and 14 candidates (11 defective, 3
benign). Lag 120 ticks (600 for `slow_but_correct`), comparisons every 200,
bound 400 unless swept. Shadow contract: the candidate may not reach a sink;
`internal_id` may differ.

Evaluation unit: one business key at one comparison instant. Truth: a fresh
reference and a fresh candidate, replayed over the log prefix the legacy had
consumed, disagree on the key. The oracle uses no positions, lag, snapshots or
verdict rule, and compares rows with its own function; it shares the candidate
classes and the declarations, so its agreement with the contract at aligned
observations checks the implementation, not detection power.

Workflow: commit code, run every experiment from the clean tree, commit
results. `scripts/check_provenance.py` rejects results from a dirty tree or from
more than one commit.

## Iterations for the prepared release v1.1.0 that changed the design

**Positions replaced timestamps.** v1.0.0 decided "caught up" by comparing the
time of the last applied command on each side, and its SQL compared a key
whenever the candidate's time was at least the legacy's, so a candidate ahead of
the legacy reading was compared against an older legacy row. Progress is now the
per-key log position, and only equal positions are compared.

**Progress and state became one read.** v1.0.0 read progress and state
separately and argued that reading progress first was sufficient. It measured
that with only the candidate advancing between the reads. E3 now lets both sides
advance: progress-first and state-first both produce false divergences; atomic
per-side snapshots produce none, even when the two sides are read at different
times.

**The lag clock runs from the oldest unapplied command.** v1.0.0 measured from
the newest, which restarts with every command; E2 shows it under-reports lag at
every bound up to 400, and a unit test shows a busy key with a stalled candidate
is never lagging under it.

**Ground truth became prefix-indexed.** v1.0.0's truth was taken after the whole
log. It misses divergence that later reconverges (36 keys of
`status_on_partial_refund` across the three seeds: 156 truth keys under the
prefix oracle, 120 under the final-state one) and would score 20 correct reports
on them as false. The oracle probe `deferred_partial_fee` makes this
explicit: no final-state truth at all, 80 correct reports.

**The workload needed longer gaps.** In v1.0.0 every within-order gap was
shorter than the lag, so the contract could decide only at an order's last
command. Per-order gap scales give intermediate aligned prefixes.

**Emission identity became the operation reference.** v1.0.0 identified an
emission by (type, key, amount): two equal-amount captures were one identity,
and a missing capture could be cancelled by a duplicated one. Unit tests
exhibit both cases.

## Earlier iterations (v1.0.0, still relevant)

- The duplicate-command pattern repeats a *partial* capture, so the repeat has
  somewhere to go even without idempotency.
- A properly stubbed shadow sink is modelled; without it every candidate
  "emitted" and the emission check could not discriminate.
- A key with no commands on either side is aligned (both at position -1), not
  infinitely behind; an early SQL version reported the pre-cutover population
  as lagging.
- Timing claims moved from milliseconds to ordering and growth, and then (see
  the negative results below) to measurements checked only for being present,
  finite and positive.

## Negative and null results

- The contract abstains on 883 truly divergent observations (recall 97.7%):
  the cost of not deciding while a key is in flight.
- 16 truth keys are never detected: their divergence lasted only while the
  candidate was behind.
- The probe's detection rate is 45.7% of its truth keys.
- The emission check reports one defect, which we wrote.
- v1.0.0 reported the contract's cost against the raw diff without the
  snapshot copies the contract compares. E7 now reports the ratio with and
  without them (Table V; `results/e7_overhead.json`).
- E7 timings are not reproducible as orderings. A clean-tree run on a host at
  load average ~84 reversed the contract/raw-diff order at 20,000 orders and
  made per-order cost non-flat, and the then-current gate failed on it. Each
  timing is now the median of 7 interleaved repetitions with its samples and
  interquartile range recorded; ratios are medians of paired per-repetition
  ratios; the gate checks only that every measurement exists and is finite and
  positive, and that printed values are recomputed from the samples.
- Separate state-then-progress reads hide real divergences too: 34 false
  equivalent verdicts on defective candidates at a 50-tick gap (atomic: 0).
- A fixed aggregate bound misses a 100-order period (the shave equals the
  bound) and, since honest rounding is a random walk, would eventually fire on
  it over long enough windows.
