# Experiment log

## Iterations that changed the design

**The convergence bound turned out to be inert.** The contract was built around
it, on the model of P5's lateness horizon: a difference becomes a divergence
once it outlives the bound. Sweeping the bound from 0 to 100,000 ticks left
precision and recall at exactly 1.0 throughout, with zero false positives at
every value. What makes the check sound is the catch-up test — has the
candidate applied everything the legacy has for this key — which needs no
tuning. The contract was restated and the bound demoted to deciding when a
candidate that is behind gets reported for it. Two thirds of the paper was
written around the bound before the sweep was run.

**The abstraction does far less than expected.** Declaring which fields mean
the same thing across two schemas is the intuitive fix for shadow-diff noise.
It moves precision from 13.2% to 13.7%. Representational differences affect one
implementation in the corpus; being mid-flight affects all of them.

**"Behind" and "wrong" were the same verdict.** The first checker reported a
correct-but-slow candidate as divergent, which is exactly the failure the paper
complains about in existing tooling. A third verdict was added, and with it the
distinction between a semantic problem and a throughput one.

**The read-ordering experiment found nothing, because it was wrong.** The
"stale" snapshot was a reference to the live object, so it advanced along with
it and was never stale. With a real frozen snapshot the hazard is 1,672 false
alarms against zero.

**Ground truth ignored the contract's own declarations.** E3's local truth
computation did not filter fields the contract permits to differ, so the
candidate that stamps its own identifiers had every key counted as genuinely
divergent — and its false alarms vanished into a ground truth that was wrong.
Caught by an unexplained zero in a per-candidate table.

**The duplicate-command pattern could not discriminate.** It repeated a capture
that had already taken the whole authorisation, so the repeat changed nothing
even in an implementation with no idempotency at all. Changed to a partial
capture, which leaves the repeat somewhere to go.

**The effects arm did not discriminate either.** Every candidate "emitted"
because nothing modelled a properly stubbed shadow sink. Added the sink, and a
candidate that ignores it — which turned out to be the most interesting defect
in the corpus, being invisible to every state comparison.

**A SQL NULL bug reported the whole pre-cutover population as lagging.** A key
with no commands on either side has a NULL progress row; the query treated that
as infinitely behind rather than as caught up. Found by 12 mismatches in a
Python-vs-SQL parity check that was otherwise at 100%.

## The experiments

| | question | result file |
|---|---|---|
| E1 | Three comparators against ground truth | `e1_comparators.json` |
| E2 | What does the convergence bound control? | `e2_bound.json` |
| E3 | Does the read ordering matter? | `e3_read_order.json` |
| E4 | Does any single check cover the defects? | `e4_effects.json` |
| E5 | Does the SQL formulation agree with the reference? | `e5_sql.json` |
| E6 | How much history does a defect need? | `e6_manifest.json` |
| E7 | What does continuous checking cost? | `e7_overhead.json` |

## Protocol

Three seeds, 200 orders over 620 commands each, plus 12 pre-cutover orders.
Fourteen implementations: the reference, eleven defective, three correct and
visibly different. Ground truth is taken after the whole stream has been
applied to both, honouring the contract's declarations.

Timing results assert ordering and shape rather than milliseconds, so a
reproduction on other hardware does not fail on a number that never
transferred.

## Negative and null results

- The convergence bound does **not** affect correctness (E2).
- The declared abstraction contributes **0.5 percentage points** of precision.
- Effect comparison alone misses **6 of 11** defects.
- State comparison alone misses the unstubbed sink, which is **1 of 11** and
  the most expensive while it lasts.
- One defect (`emits_in_shadow`) has **zero** state divergence by construction,
  and the table says so rather than hiding it.
