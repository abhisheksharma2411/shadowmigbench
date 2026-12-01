# Changelog

## 1.1.0 (prepared, not yet tagged or published)

The method behind v1.0.0's headline figures was corrected, and every figure was
regenerated. This history was a section of the paper in earlier drafts; it lives
here so the paper describes the method rather than its revisions.

### What v1.0.0 did

v1.0.0 decided progress by timestamps rather than log positions, read progress
and state separately and argued that reading progress first was sufficient
(tested with only the candidate advancing), measured lag from the newest
unapplied command, took ground truth after the whole log, identified emissions
by amount, depended on an unpublished identity definition, and described one
PostgreSQL instance as dual stores. Its headline figures (a raw-diff precision
of 13.2% against 100% for the contract, 1,672 false alarms from reversed reads,
and an identity case of 566 raw-diff false alarms against 0) were computed per
key against final-state truth, on a workload in which every gap within an order
was shorter than the candidate's lag, so the contract could decide only at each
order's last command.

### Method changes

- **Positions.** Progress is a per-key log position read atomically with the
  state. Verdicts are equivalent or divergent only at the same position on a
  key; undetermined when the candidate is behind within the bound or ahead;
  lagging when the oldest unapplied command is older than the bound.
- **No gaps.** Each command carries the position of the previous command on
  its key, and a side refuses a command that would leave a gap or that it has
  already applied.
- **Ground truth.** A prefix-replay oracle labels each (instant, key)
  observation with its own comparison function; results are true and false
  positives and false negatives with stated denominators. A reconverging
  oracle probe (`deferred_partial_fee`) was added.
- **Effect identity.** Operation type, business key and operation reference;
  the amount is payload. Duplicate and extra emissions are distinguished.
- **Read protocols (E3).** Both sides advance between separate reads, and
  false equivalent verdicts are counted as well as false divergences.
- **Live effects (E4).** Intended emissions are also compared at every aligned
  observation.
- **Cost (E7).** Snapshot copies are counted; every timing is the median of
  interleaved repetitions, and the release gate no longer treats an ordering
  or growth between timings as an invariant.
- **SQL.** Rows store their position; lag runs from the oldest unapplied
  command.
- **Traceability.** Every table and repeated number in the paper is generated
  from `results/`; claim, provenance, prose, paper and package gates run in
  `make reproduce`.
- **Release hygiene.** The paper and arXiv COMMENTS name only the repository
  until the release tag exists; `scripts/finalize_release.py` inserts the
  release and its date, and `scripts/check_paper.py` refuses a release claim
  until the tag points at HEAD. The arXiv metadata requests cs.SE only.

### Headline figures, v1.0.0 and now

| | v1.0.0 | 1.1.0 |
|---|---|---|
| Raw-diff precision | 13.2% (per key, final-state truth) | 39.9% (per observation, prefix oracle) |
| Contract precision / recall | 100% / 100% | 100.0% / 97.7% |
| Identity case, raw diff vs contract | 566 vs 0 | 883 vs 0 |
| False divergences from separate reads | 1,672 | 723 (progress first), 593 (state first), 0 (atomic), at a 50-tick gap |

## 1.0.0 (2026-09-29)

Initial release. Superseded by the corrections above.
