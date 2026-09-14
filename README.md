# ShadowMigBench

**Behind is not wrong.** A correctness contract for checking a stateful
migration against live traffic, and a corpus that measures what it is worth.

Teams replacing a stateful service run old and new side by side and diff them.
The diff is unusable: most differences are the candidate not having processed a
command yet, or storing the same fact under another name. The real divergence
arrives inside that noise, into a channel everyone has stopped reading.

## The contract

At any instant, for a business key where the two observables differ:

| verdict | when | means |
|---|---|---|
| **divergent** | the candidate has applied everything the legacy has, and still disagrees | the migration is wrong |
| **undetermined** | a command on that key is still in flight | the evidence doesn't say yet |
| **lagging** | in flight, and behind longer than declared | a throughput problem, different owner |

Plus **effect equivalence** (compared on T8 operation identity) and the blunt
question a shadow rollout must ask first: **did the candidate emit anything at
all?**

## What we found

- **A raw diff reports 6.6 false alarms for every real one** — 7,524 orders
  that were never wrong, against 1,142 that were. The contract reports the
  1,142 and nothing else.
- **Run the legacy against itself**, where every report is false by
  construction: raw diff **566**, contract **0**.
- **The convergence bound doesn't matter.** Swept over six orders of magnitude,
  precision and recall stay at 100%. What makes the check sound is the
  *catch-up test*, not the bound. This overturned the contract we set out to
  write.
- **The catch-up test has a read-ordering hazard.** Progress before state: 0
  false alarms. State before progress: **1,672**.
- **Three checks, none redundant.** State catches 10 of 11 defects, effect 4,
  emission 1 — the one that's invisible to every state comparison, a candidate
  whose outward calls were never stubbed and which sends 102 real effects per
  run while comparing perfectly clean.
- **8 of 11 defects need ≥3 commands on one key** before any difference
  appears, which is why a finite test suite is the wrong instrument.
- **Checking is cheaper than diffing** (0.47×) and linear in open orders.

## Reproducing

```bash
make reproduce     # stores up, E1-E7, figures, paper, tests, claim check
make fast          # everything that doesn't need PostgreSQL
make verify        # check every number in the paper against results/
```

## Layout

```
src/shadowmig/
  model.py       observable, contract, the three verdicts
  service.py     the settlement ledger being migrated (the reference)
  candidates.py  11 defective migrations + 3 correct-but-different
  shadow.py      three comparators: raw diff, +abstraction, +catch-up test
  runner.py      drive both sides with lag, compare on a cadence
  workload.py    command sequences built so defects need a history
  stores.py      dual PostgreSQL schemas; the contract again as SQL
experiments/     E1-E7, each writing one JSON to results/
```

## Honest limitations

We wrote both the defects and the checker, so the precision figures are
evidence for the *comparison between comparators* on identical runs, and for
the identity case where no design choice of ours can make a false alarm
correct — not for finding defects somebody else would write.

The candidates are hand-written mutations, not LLM output. The defect classes
come from the published taxonomy of modernization drift; the harness doesn't
care where a migration came from, but we haven't run model-generated
migrations through it and don't claim to have measured how often models
produce these. The adapter is here; the experiment needs an API key.

Replay is deterministic and single-threaded. See `ASSUMPTIONS.md` and the
paper's Limitations.

## Licence

MIT. Author: Abhishek Sharma (ORCID 0009-0007-1103-2103).
