# ShadowMigBench

**Behind is not wrong.** A verdict contract for comparing a legacy service and
its replacement while both consume the same command log, and an executable
corpus that measures it. The setting is deterministic dual-write migrations.

Release **v1.1.0** (2026-12-09).
Paper: *Behind Is Not Wrong: Live State and Effect Equivalence for Deterministic
Dual-Write Migrations* (`paper/shadowmig.pdf`). DOI [10.5281/zenodo.25027869](https://doi.org/10.5281/zenodo.25027869).

## The contract

Both sides consume one ordered log; each command has a log position `seq`. A
side's *position* on a business key is the `seq` of the last command on that key
it has applied (`-1` for none). A *snapshot* is the declared observable together
with the per-key positions, read atomically: each row's position is the position
of the last command that row reflects.

For key `k`, with positions `pL`, `pC` and rows `oL`, `oC` from the two
snapshots, and `a(k)` the arrival time of the oldest command on `k` the legacy
has applied and the candidate has not:

| verdict | condition |
|---|---|
| **equivalent** | `pL = pC` and the rows agree under the declarations |
| **divergent** | `pL = pC` and they do not |
| **lagging** | `pC < pL` and `now - a(k) > bound` |
| **undetermined** | `pC < pL` and `now - a(k) <= bound`, or `pC > pL` |

The lag age runs from the oldest unapplied command, so a busy key with a stalled
candidate is not reset by each new command. A candidate ahead of the legacy
reading is not comparable.

Separately: **intended emissions** are compared on operation identity (type,
business key, operation reference), with amount as payload and order outside
the contract unless declared; and the **emission check** reports any call that
reached the candidate's recording sink, which in a shadow deployment must be
stubbed. Nothing is connected to a payment provider.

**Assumptions** (stated with a correctness argument in `src/shadowmig/shadow.py`
and Section II-D of the paper): identical ordered input, deterministic replay
with no unmodelled side effects, key-local state, atomic position-state
association, and the declared abstraction.

## Results (3 seeds, reference + 14 candidates)

Scored per (comparison instant, business key) against a prefix-replay oracle:
fresh reference and candidate replayed over the log prefix the legacy had
consumed. The oracle uses no positions, lag or verdict rule and has its own
comparison function; it shares the candidates and the declarations, so its
agreement with the contract at aligned positions checks the implementation,
not detection power.

| comparator | reported | TP | FP | FN | precision | recall |
|---|---|---|---|---|---|---|
| raw diff | 96,572 | 38,532 | 58,040 | 20 | 39.9% | 99.9% |
| + declared abstraction | 51,855 | 38,475 | 13,380 | 77 | 74.2% | 99.8% |
| + aligned positions (contract) | 37,669 | 37,669 | 0 | 883 | 100.0% | 97.7% |

- The contract's misses are all abstentions while the candidate is behind. At
  aligned observations it equals the oracle in every case, as the
  correctness argument predicts.
- These rates depend on the corpus mix and run length: a divergent key counts
  once per comparison for as long as it lasts. By key, 8,534 of the 8,912 keys
  the raw diff reports carry a false positive.
- **Identity case** (the reference as its own candidate, every report false):
  raw diff 883, declared abstraction 826, contract 0.
- **Ground truth matters.** A final-state oracle finds 1,142 truth keys where
  the prefix oracle finds 1,178, and would score 20 correct contract reports as
  false. On the reconverging probe `deferred_partial_fee` it has no truth keys
  and would score all 80 keys the contract reports as false.
- **Read protocol (E3)**, both sides advancing between reads 50 ticks apart:
  progress-then-state 723 false divergences on correct candidates,
  state-then-progress 593, atomic snapshots 0 in every configuration.
  State-then-progress also gives 34 false *equivalent* verdicts on defective
  candidates (atomic: 0). v1.0.0's set-up (only the candidate advancing) gives
  0 at that gap and 354 at 150.
- **Coverage (E4)**: of 11 defects, state reports 10, intended-emission
  comparison 4, emission check 1 (`emits_in_shadow`, whose sink recorded 1,020
  calls over 3 runs); together 11, none on correct candidates. Intended
  emissions are also compared at every aligned observation; that live check
  reports the same 4 defects.
- **SQL (E5)**: query and Python agree on all 1,843 non-equivalent verdicts,
  for this contract (no tolerances), on loaded snapshots.
- **Tolerance (E8)**: at a per-record tolerance of 2, nothing is reported while
  180 of 200 orders are wrong in the final books; an aggregate bound on the
  signed sum (100, a value we chose) catches it from 200 orders; at 100
  orders the shave equals the bound and escapes it.

Timings (E7) are from one machine and are in the paper, not here.

## Reproducing

```bash
make preflight   # python, git, docker (daemon, compose, port 55433), TeX, poppler
make reproduce   # clean room: E1-E9 with PostgreSQL, tests, every gate, paper,
                 # arXiv archive compiled from a fresh extraction; always stops
                 # the PostgreSQL container, including on failure
make check       # every gate on the committed results, without re-running
```

`make verify` runs `scripts/verify_claims.py` (invariants recomputed from
per-item results, every printed value and the main tables parsed from the TeX
and recomputed, generated files checked fresh, overstated wording rejected),
`scripts/check_provenance.py` (every result from one clean commit) and
`scripts/check_prose_numbers.py`. `make check-paper` fails on any LaTeX
warning, overfull or underfull box in either build, on metadata counts that
differ from the PDF, on a title that differs from the metadata, on an abstract
over 1,800 characters or not ASCII, on any DOI or archive claim, on a requested
cross-list (the submission is cs.SE only), and on any claim that v1.1.0 is
released before its tag exists and points at HEAD.

E7's timings are measurements: each is the median of interleaved repetitions
and is checked only for being present, finite and positive, so host contention
cannot fail the reproduction by reordering them.

## Layout

```
src/shadowmig/
  model.py       commands, effects (operation identity), snapshots, Replica
  shadow.py      comparators, verdict rules, correctness argument, effect and
                 emission checks, aggregate drift
  runner.py      shadow runs, the prefix and position oracles, scoring
  service.py     the settlement ledger (the reference)
  candidates.py  11 defective + 3 benign candidates; tolerance and oracle probes
  workload.py    command patterns, per-order gap scales, boundary amounts
  stores.py      two schemas in one PostgreSQL 16.4 instance; the rules as SQL
experiments/     E1-E9, each writing one JSON to results/
scripts/         emit_results (numbers and tables), verify_claims, check_paper,
                 make_arxiv, check_provenance, check_prose_numbers, preflight;
                 release (version, tag, DOI follow-up rules), finalize_release,
                 insert_doi
```

## Limitations

We wrote the reference, the defects, the oracle and the checker, so the
precision figures follow from the correctness argument holding on this corpus;
the identity case is the part no design choice of ours can flatter. The oracle
and the contract share the declared abstraction. One synthetic service, a
constant lag, single-threaded deterministic replay. The SQL formulation is
atomic only because both schemas share one instance; independent stores would
need coordinated checkpoints, versioned state or another common-prefix
mechanism. The candidates are hand-written; model-generated migrations are
future work.

## Changes since v1.0.0

The full history is in `CHANGELOG.md`.

v1.0.0 measured progress by timestamps, read progress and state separately and
argued that progress-first was sufficient (tested with only the candidate
advancing), measured lag from the newest unapplied command, took ground truth
after the whole log, identified emissions by amount, depended on an unpublished
identity definition, and described one PostgreSQL instance as dual stores. Its
workload had every within-order gap shorter than the lag, so the contract only
ever decided at an order's last command. Its headline (raw diff 13.2%
precision against 100% per key, 1,672 false alarms from reversed reads,
identity case 566 vs 0) is superseded by the figures above. Every table and
repeated number in the paper is now generated from `results/`.

## Licence

MIT. Author: Abhishek Sharma (ORCID 0009-0007-1103-2103).
