# Assumptions

## What the verdict needs

These are the assumptions of the correctness argument in
`src/shadowmig/shadow.py` (and Section II-D of the paper). A divergent verdict
is sound only when all of them hold.

**(A1) Identical ordered input, applied without gaps.** Both sides consume one
log, `seq` is a position in it, and each side applies, for every key, an
unbroken prefix of that key's commands, each once. Positions, not timestamps,
decide what has been applied. Each command carries `prev`, the position of the
previous command on its key, and `Replica.apply` refuses a command that would
leave a gap or that it has already applied. Application-level dual writes with
no shared positioned log, and at-least-once delivery without deduplication, do
not meet this assumption.

**(A2) Deterministic replay.** A side's state is a function of its initial
state and the commands it has applied. No background jobs, wall-clock reads or
external reads change it. A service that violates this needs a different
harness.

**(A3) Key locality.** Outside the fields declared free to differ, the
observable row of a key depends only on that key's initial state and the
commands on it. True of this ledger (each order's account is touched only by
its own commands); E1 records, for every observation of every run, that the
verdict equals the oracle at aligned observations. A service
whose rows depend on other keys would need positions over a larger unit.

**(A4) Atomic position-state association.** In each snapshot, a key's position
is the position of the last command reflected in its row. In process, the
`Replica` updates and copies both under one lock. In SQL, each row stores its
own position beside the state, so a writer can update both in one transaction,
and one statement reads one snapshot; this holds because both schemas are in
one PostgreSQL instance. The experiments load the tables from consistent
snapshots, so the transactional write path itself is not exercised, and the
query compares the seven declared fields exactly, without tolerances.
Independent stores do not give it for free: they would need coordinated
checkpoints, versioned state readable at a position, or another common-prefix
mechanism. E3 shows what happens without it.

**(A5) Declared abstraction.** The observable and the declared nondeterministic
fields and tolerances are what equivalence means. The oracle uses the same
declarations, so the evaluation measures the verdict rule, not the declaration.

## Corpus and workload

**We wrote the reference, the defects, the oracle and the checker.** Precision
figures are evidence for the comparison between comparators on identical runs
and for the identity case, not for detection of defects written by others.

**Eleven defective and three benign candidates.** Ten of the defective
candidates change one ledger rule; `emits_in_shadow` is state-equivalent and defective
only as a shadow deployment. The tolerance probes (E8) and the oracle probe
`deferred_partial_fee` are outside the corpus and its counts.

**Per-order gap scales of 1, 2, 4 and 8.** Without them every within-order gap
is shorter than the lag and no intermediate prefix is ever aligned at a
comparison.

**Half the amounts sit near a fee-rounding boundary**, so truncation and
rounding are distinguishable.

**Lag is a constant** (120 ticks; 600 for `slow_but_correct`). Enough to
separate behind from wrong; not a study of lag tails.

## Evaluation

**Unit**: one business key at one comparison instant. **Truth**: whether the
reference and the candidate, replayed from scratch over the log prefix the
legacy had consumed at that instant, disagree on the key. An abstention on a
truly divergent observation counts as a false negative.

**E8 uses the final books**, compared exactly with no tolerance, because its
question is what a per-record tolerance hides in the totals.

## Infrastructure

**PostgreSQL 16.4 in Docker: two schemas in one instance**, deliberately unlike
each other. The SQL experiments load tables from in-process snapshots; the query
is checked against the Python rules, not against concurrent writers.

**Timings are from one machine.** Each is the median of interleaved
repetitions; the release gate checks that every measurement exists and is
finite and positive, and that printed values come from the samples. It asserts
no ordering or growth between them, because host contention can reverse either.

## Deliberate omissions

**No model-generated migrations.** The candidates are hand-written. Running
model-generated migrations through the harness is future work; nothing here
measures how often models produce these defects.

**No cost model.** Divergences are counted, not priced.
