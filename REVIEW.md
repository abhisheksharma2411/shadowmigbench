# Claim-to-evidence matrix, limitations, readiness

| # | Claim | Evidence | Strength |
|---|---|---|---|
| C1 | A raw shadow diff is dominated by false alarms | E1: 7,524 FP against 1,142 real; 6.6:1 | Strong |
| C2 | It cannot recognise a system as equivalent to itself | E1 identity case: 566 orders reported, contract 0 | **Strongest**; no design choice of ours can flatter it |
| C3 | The declared abstraction contributes little | E1: 13.2% → 13.7% precision | Strong; against our expectation |
| C4 | The catch-up test is what makes the check sound | E2: precision and recall 1.0 at all 10 bounds | **Strong; overturned the contract we set out to write** |
| C5 | The read ordering is a correctness detail | E3: 1,672 false alarms reversed vs 0 | Strong |
| C6 | No single check covers the defects | E4: state 10/11, effect 4/11, emission 1/11, together 11/11 | Strong |
| C7 | These defects need a history | E6: 8/11 need ≥3 commands on one key; one needs 4 | Strong |
| C8 | The SQL formulation agrees with the reference | E5: 1,589/1,589 at three instants per run | Strong |
| C9 | Checking is cheap enough to leave on | E7: linear in open orders, 0.47× the raw diff | Machine-specific absolutes; shape transfers |

## What the evidence does not support

- **Detection power against defects we did not write.** We wrote both. C2 is
  the part immune to this.
- **LLM drift rates.** The candidates are hand-written. The classes are cited
  from published work, not measured here.
- **The abstraction itself.** Ground truth and the contract share it, so the
  precision figures measure the timing rule. That is the intended measurement
  and the paper says so.
- **Concurrency.** Replay is deterministic and single-threaded.
- **Field prevalence.** The share-of-orders figures are properties of our
  workload patterns.

## Adversarial review, and what it changed

1. **The convergence bound was inert.** The whole contract was built on it.
   Sweeping it showed precision and recall unchanged at every value. The
   contract was restated around the catch-up test, and the paper reports the
   sequence rather than presenting the final version as the plan.
2. **"Behind" was reported as "wrong"** — the exact failure the paper criticises
   in existing tooling. A third verdict was added.
3. **The read-ordering experiment initially found nothing**, because the stale
   snapshot was a live reference. Real snapshot, real hazard: 1,672 vs 0.
4. **Ground truth ignored the contract's declarations**, hiding one candidate's
   false alarms. Caught by an unexplained zero in a per-candidate table.
5. **Two corpus patterns could not discriminate** — a duplicate command with no
   room to take effect, and an effects arm with no stubbed sink modelled.
6. **A SQL NULL bug** reported the pre-cutover population as lagging. Caught by
   parity checking against the Python reference.
7. **Timing claims were hard-coded** and would have failed reproduction on any
   other machine. Changed to assert ordering and shape.

## Reproducibility

`make reproduce` runs clean-room. 38 tests. `scripts/verify_claims.py` checks
53 numeric claims and fails the build if one drifts.

## Readiness

Ready to submit. Dependencies: the Zenodo DOI is not minted, and the
LLM-candidate arm is unrun with the reason stated in `BLOCKERS.md` and the
paper's Limitations.
