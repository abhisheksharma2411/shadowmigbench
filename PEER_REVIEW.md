# Peer review — ShadowMigBench

Adversarial review run 2026-09-29. Every number below was re-derived from
`results/*.json` directly, not read from the prose and not taken from
`scripts/verify_claims.py`, because a verifier written alongside a paper can
encode the same mistake twice.

**Recommendation: accept with minor revision.** The central claim is carried by
the identity case rather than by the precision figures, which is the right way
round, and the paper says so itself. The limitations section exhibits its worst
case instead of describing it. Two things below are worth tightening; neither
is a correctness defect.

---

## Claims checked against the artifact

| Claim | Source | Verdict |
|---|---|---|
| Raw diff reports 7,524 never-wrong orders beside 1,142 real | `e1_comparators.totals.naive` `fp=7524`, `tp=1142` | exact |
| Contract reports the 1,142 and nothing else | `totals.contract` `fp=0`, `tp=1142`, precision 1.0 | exact |
| Identity case: raw diff 566, contract 0 | `identity_check` `naive_false_alarms=566`, `contract_false_alarms=0` | exact |
| Convergence bound changes neither precision nor recall | `e2_bound.distinct_precisions=[1.0]`, `distinct_recalls=[1.0]` | exact |
| Read-ordering hazard produces 1,672 false alarms | `e3_read_order` `1672` stale / `0` correct | exact |
| Tolerance 2: nothing reported while 180 of 200 wrong | `e8_tolerance` rows, `keys_reported=0`, `truly_divergent=180` | exact |
| Effect equivalence misses six ledger-corrupting defects | `e4_effects.state_divergent_but_effect_equivalent` — 6 entries | exact |

I initially read "effect equivalence misses the six defects" as inconsistent
with `caught_by_effect_alone: 4` (which implies seven missed). It is not: the
seventh is `emits_in_shadow`, which is not a ledger corruption. The sentence is
scoped precisely and the apparent conflict is mine, not the paper's.

## Minor

### 1. "Three checks are needed" rests on one defect for the state blind spot

`caught_by_state_alone` is 10 of 11. The only defect invisible to state
comparison is `emits_in_shadow`. The argument in the paper is about blind spots
rather than counts, and it is a good argument — an unstubbed sink charges every
customer for the length of a rollout, so its severity is not proportional to
its frequency. But a reader who counts will see the state check doing almost
all the work, and the defect that justifies the third check is one the authors
wrote. Worth one sentence saying the emission check is justified by consequence,
not by corpus frequency.

### 2. The aggregate bound's own gap is in the artifact but not the abstract

`e8_tolerance.aggregate_misses_a_short_period` is `true`, and
`shortest_period_that_escapes` is 50. The abstract says the aggregate bound
"closes that case"; the artifact says it closes it except over short periods.
The body should carry that qualifier.

## Scope, correctly stated by the paper

One synthetic settlement ledger; eleven defective and three correct migrations
written by the same author as the checker; deterministic dual-write only, with
no concurrency between the sides. Precision and recall of 1.0 are reported as a
property of an authored corpus and the paper declines to lean on them.

**AI-written style score: 1/10.** Scanned the rendered PDF for the usual
markers (delve, crucial, leverage, robust, comprehensive, furthermore, realm,
landscape, tapestry, seamless, pivotal, underscore): zero occurrences. Prose
leads with the weakest evidence and exhibits its own failure case.
