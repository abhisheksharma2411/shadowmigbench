# Novelty and prior art

Literature checked 2026-11-30 against primary sources (arXiv abstract pages, the
Scientist repository README, the Stripe blog post). Bibliographic data in the
paper is taken from those pages.

## What is claimed, cautiously

1. **A verdict contract for deterministic dual-write runs**: a declared
   observable; a divergent verdict only when both sides' snapshots reflect the
   same per-key log position, read atomically with state; abstention otherwise
   (undetermined, or lagging past a bound measured from the oldest unapplied
   command); and the assumptions under which this is sound.
2. **Separate state, intended-emission and sink-call checks**, with emissions
   identified by a business operation reference and amount compared as payload.
3. **An executable authored corpus** with a prefix-replay oracle, an adversarial
   read-protocol experiment, and an SQL formulation for co-located schemas.

## What is not claimed

A new shadow-execution mechanism; equivalence checking in general; detection
power against defects written by others; anything about how often models
produce these defects; anything about independent stores or concurrent writers.

## Related work and how this differs

**GitHub Scientist** (github.com/github/scientist): runs a control and a
candidate code path and compares results. Its README says it is only safe for
methods that do not change data, and recommends writing to both systems and
verifying at read time. *Difference*: a result comparison at a call site; no
rule for when a difference between two stateful implementations still consuming
commands may be called a divergence.

**Stripe, "Online migrations at scale"** (J. Xu, 2017): the four-step
dual-writing pattern, with Scientist used to verify read paths. *Difference*:
practice, not a verdict rule.

**RepoMod-Bench** (arXiv:2602.22518; Li, Ben-Israel, Raz, Ahmed, Serebro,
Raux): repository modernization evaluated with implementation-agnostic test
suites. **ScarfBench** (arXiv:2605.06754; Pavuluri, McGinn, Saxena, Safta,
Tamilselvam, Pavuluri, Merler, Ray, Krishna): cross-framework Java migration
with an executable oracle. *Difference*: both evaluate a finished migration
against tests; here a stateful service is compared on a command stream.

**Articulate but Wrong** (arXiv:2605.21537; Reddy, Lolla, Sanku): models often
fail to notice their own semantic drift. *Role*: motivation for external
checks; no model-generated migration is run here.

**Runtime verification over out-of-order streams** (Basin, Klaedtke,
Zălinescu; CAV 2017, arXiv:1707.05555; ACM TOCL, arXiv:1909.11593):
three-valued monitoring under delay, loss and reordering. *Difference*: our
undetermined verdict plays a similar role, but both sides share one ordered log,
so progress is read rather than inferred.

**Sibling work.** ReconStream (arXiv:2610.14470) contributed the bound this
contract started from; here the bound only affects the lagging channel.
StreamCheck (arXiv:2611.31298) detects exactly-once violations statically;
`not_idempotent` is a related defect seen from the migration side.

The unpublished provider-aware idempotency manuscript cited by v1.0.0 is no
longer cited or used; emission identity is defined locally.
