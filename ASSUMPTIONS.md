# Assumptions

## Modelling

**Both sides consume the same ordered log.** The catch-up test needs each side
to record how far it has got, which every dual-write deployment already has.
Without it the contract degrades to the convergence bound, which E2 shows is
not enough on its own.

**One candidate, one observable, one migration at a time.** Several candidates
or a staged migration generalise on paper and are untested.

**The observable is declared, not inferred.** Deciding which fields the two
implementations must agree on is the migration's contract and a human
judgement. A tool that inferred it would be guessing at the specification.

**Lag is a constant.** Real shadow lag is a distribution with a tail. A
constant is enough to separate "behind" from "wrong", which is what the
contract turns on, and is not enough to study lag-tail behaviour.

**Replay is deterministic and single-threaded.** A defect that is a race
between the two sides would need a different harness.

## Corpus

**We wrote the defects and the checker.** The precision numbers are therefore
evidence for the comparison between comparators on identical runs, not for
detection power against defects somebody else would write. The identity case —
the reference implementation as its own candidate — is the part no design
choice of ours can flatter.

**The defect classes come from published work**, not from our imagination:
numeric semantics, missing guards, accumulation, state transitions, sign,
idempotency, initial state, and an unstubbed sink. The first is the class
"Articulate but Wrong" reports as hardest.

**Amounts are drawn so half land near a rounding boundary.** A workload of
round numbers never separates truncation from rounding — the same reason that
defect survives a real test suite.

**Ground truth honours the contract's declarations.** An early version did not,
and a candidate that stamps its own identifiers had every key counted as
genuinely divergent, which hid its false alarms inside a ground truth that was
wrong.

## Infrastructure

**PostgreSQL 16.4, two schemas in one instance.** Deliberately unlike each
other, because a migration that did not change the schema would not need a
shadow rollout.

**Timings are from one machine.** The claim verifier asserts the ordering and
the shape rather than the milliseconds, so a reproduction on other hardware
does not fail on a number that was never transferable.

## Deliberate omissions

**No LLM.** The harness does not care where a migration came from. Running
model-generated candidates needs an API key we did not have, and the paper
does not claim to have measured model drift rates.

**No cost model.** The observable is a count of divergent orders, not a dollar
figure. What a divergence costs depends on remediation practices we have no
data on.
