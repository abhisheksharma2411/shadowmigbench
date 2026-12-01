# Peer review

## Status

The adversarial review below was run on **v1.0.0** on 2026-09-29. The prepared
release v1.1.0 supersedes the numbers it checked, and several of its "exact" confirmations
concerned figures that were computed correctly from a flawed method: a
final-state ground truth, timestamp progress, separate progress and state reads,
a newest-command lag clock, and amount-based emission identity. Matching the
results files did not reveal those, because the results and the paper shared the
method. The changes are listed in `CHANGELOG.md` and `EXPERIMENTS.md`.

## What the v1.0.0 review got right and still applies

- The central evidence should be the identity case, not the precision figures
  on an authored corpus.
- The emission check is justified by consequence, not by its frequency in a
  corpus we wrote. The paper says so.
- The aggregate bound has a minimum detectable period (`e8_tolerance` reports
  the 50-order period that escapes it). The paper states it.

## What it missed

- The read-ordering argument was tested with only the candidate advancing
  between reads. With both advancing, progress-first fails (E3).
- Ground truth after the whole log mis-scores divergence that reconverges.
- The workload never gave the contract an aligned intermediate prefix.
- The lag clock restarted with every new command.
- Emission identity by amount could cancel a missing capture against a
  duplicated one.

Lesson: re-deriving numbers from the results files checks arithmetic, not
method. A review must also attack the oracle and the protocol.
