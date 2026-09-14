# Novelty and prior art

Live search 2026-09-14, plus the guardrails in the project brief.

## What is claimed

**A correctness contract for live dual-write shadow execution**: a statement of
which observed differences between a legacy service and a candidate migration
are equivalence violations, distinguishing a candidate that is *wrong* from one
that is *behind* from one that merely *stores things differently*; an
implementation against dual stores with the contract expressed a second time as
SQL; and a corpus measuring the difference between checking this way and
diffing.

The load-bearing measurement is the comparison between comparators on identical
runs (13.2% precision to 100%), and the identity case where the candidate is
the reference implementation and every report is false by construction.

## What is not claimed

Not claimed: a first shadow-execution system, novelty in equivalence checking
generally, or a measurement of how often LLM migrations produce these defects.
The candidates are hand-written; the drift taxonomy is taken from published
work and cited rather than reproduced.

Not claimed: that the checker finds defects somebody else would write. We wrote
both. What the corpus supports is the relative comparison and the cost.

## Occupied ground, and how this differs

**RepoMod-Bench** (arXiv:2602.22518) — 21 repositories, 8 languages, 1.6M LOC,
11,616 tests, evaluated through standardized CLI and REST interfaces so one
hidden suite validates any implementation. Agent pass rates collapse from
91.3% under 10K LOC to 15.3% above 50K.

*Difference*: offline, against a fixed set of inputs. Our defects need a
particular history on one key before the two implementations differ at all, and
8 of 11 need three or more commands on that key. A suite reaches those only if
somebody anticipated the sequence.

**ScarfBench** (arXiv:2605.06754) — cross-framework application migration in
enterprise Java.

*Difference*: same shape. A benchmark of finished artifacts, not of a rollout.

**"Articulate but Wrong"** (arXiv:2605.21537, Reddy, Lolla and Sanku) — 1,980
modernization attempts across 11 models; behaviour changes in 39.7% of attempts
on problematic code against 7.0% on control, and 31.7% of the drift is endorsed
by the model that produced it. Drift does not correlate with model capability.

*Difference*: this is our motivation, not our competitor. It establishes that
the check has to be external. It evaluates against tests, which inherits the
limitation above for stateful services.

**Shadow execution, dual writes, shadow reads** — established industry
practice, described in engineering writing and patented in several forms
(for example US 12,306,808, live data migration).

*Difference*: practice without a correctness property. Nothing says which
differences are violations, so tooling reports all of them and operators
discount the channel. Supplying the property is the contribution.

**Runtime verification over out-of-order streams** — the three-valued treatment
of partial knowledge (Basin et al.) that P5 draws on.

*Difference*: we started by transplanting P5's duration bound into this setting
and measured that it does nothing. Deciding whether a reconciler may declare a
break turns on a duration because nothing tells you what the bank will do;
deciding whether a candidate has caught up does not, because both sides read
the same ordered log. The transplant was discarded, and saying so is part of
the paper.

## Sibling papers

P5 (ReconStream) contributed the idea this paper started with and then
disproved in this setting — reported in Section VII-B rather than buried.
P6 (StreamCheck) supplies one defect class seen from the migration side.
T8 supplies the operation identity the effect comparison uses.

## Narrowing that happened during the work

1. The contract was built around a convergence bound. Sweeping it showed
   precision and recall invariant across six orders of magnitude. The contract
   was restated around the catch-up test and the bound demoted to an
   operational knob.
2. We expected the declared abstraction to remove most shadow-diff noise. It
   moves precision from 13.2% to 13.7%. Reported as measured.
3. A single state-equivalence check was the original proposal. It misses the
   candidate whose sink was never stubbed, which is the most expensive defect
   in the corpus while it lasts. Three checks now, with a coverage matrix
   showing none subsumes the others.
