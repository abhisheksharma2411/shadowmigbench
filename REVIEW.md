# Claim-to-evidence matrix, limitations, readiness (prepared release v1.1.0)

| # | Claim | Evidence | Strength |
|---|---|---|---|
| C1 | At aligned positions the verdict equals the prefix oracle | E1: 0 FP, recall 1.0 at aligned observations, recorded for every observation of every run | Follows from the correctness argument; checked, not independent |
| C2 | A raw diff cannot recognise identity | E1 identity: raw diff 883, declared abstraction 826, contract 0 | Strongest; independent of our defects |
| C3 | Abstention has a cost | E1: 883 truly divergent observations abstained, recall 97.7%; 16 truth keys never detected | Measured |
| C4 | Final-state truth mis-scores transient divergence | E1: 1,142 vs 1,178 truth keys; probe: 80 correct reports scored false | Strong; the probe is ours |
| C5 | Separate progress and state reads give false divergences when both sides advance | E3: 723 (progress first), 593 (state first) at a 50-tick gap; state first also 34 false equivalences; atomic snapshots 0 of either everywhere | Strong |
| C6 | The bound only splits abstentions; the lag clock matters | E2: divergent observations identical at 10 bounds (true by construction; confirms the implementation); newest-command clock reports fewer lagging observations up to bound 400 | Strong |
| C7 | No single check covers the defects | E4: state 10/11, intended emission 4/11, emission 1/11, together 11/11 | Strong on our corpus; the emission case is ours |
| C8 | SQL states the same rules | E5: 1,843/1,843 verdicts, all three non-equivalent kinds present | Strong for loaded snapshots; not for concurrent writers |
| C9 | A per-record tolerance hides a systematic shave | E8: tolerance 2, 0 reported, 180/200 wrong; aggregate signed bound of 100 (our choice) fires from 200 orders | Strong for the shave; escapes at 100 orders; a fixed bound would eventually fire on honest rounding over long windows |

## What the evidence does not support

- Detection of defects somebody else would write (C1 and C7 are on our corpus).
- Correctness of the declared abstraction itself (oracle and contract share it).
- Concurrency, non-deterministic replay, or independent stores.
- Dual writes without a shared positioned log, at-least-once delivery without
  deduplication, or services whose rows depend on other keys.
- SQL tolerances (the query compares the seven fields exactly) or the
  transactional write path (tables are loaded from snapshots).
- A cost advantage or any timing ordering: E7 timings are measurements from
  one machine that move with its load, reported with the snapshot copies the
  contract compares and without them; no ordering between them is claimed.
- Anything about model-generated migrations.
- Field prevalence: shares of orders affected are properties of our patterns.

## Reproducibility

`make reproduce` runs preflight, E1-E9 with PostgreSQL, the unit tests, every
gate, the paper and the arXiv archive compiled from a fresh extraction, and
stops the container on success or failure. Test and claim counts are printed by
the commands themselves (`pytest`, `scripts/verify_claims.py`) rather than
recorded here, so this file cannot go stale on them.

## Readiness

The prepared release v1.1.0 is local: its tag, the GitHub release, a DOI and
the arXiv upload are not done and need the author's approval (`BLOCKERS.md`).
