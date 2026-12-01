"""E7 -- what continuous checking costs.

Three costs: running the candidate at all, taking a comparison in process,
and taking it as a query. Comparison cost scales with the number of keys,
because a comparison reads state rather than replaying history.

Method: every quantity is measured ``REPEATS`` times, and the functions being
compared are interleaved within each repetition (in a rotating order), so a
burst of host contention hits all of them rather than one. A result records
every sample, the median and the interquartile range, and each ratio is the
median of the per-repetition (paired) ratios.

Timings are measurements from one machine and move with its load. The release
gate checks that every expected measurement exists and is finite and positive;
it does not turn an ordering or a growth pattern into an invariant, because
contention on a shared host can reverse either.
"""

from __future__ import annotations

import statistics
import time

from _common import ledger_contract, write

from shadowmig.candidates import TruncatedFee
from shadowmig.model import Command, Replica
from shadowmig.service import Account, LegacyLedger
from shadowmig.shadow import abstraction_only, contract_check, naive_diff
from shadowmig.stores import DualStore
from shadowmig.workload import build_workload

SIZES = (200, 1_000, 5_000, 20_000)
REPEATS = 7
SQL_REPEATS = 5
BOUND = 400


def _replicas(n: int):
    """Two replicas with ``n`` orders at one aligned position, a fifth differing."""
    legacy_impl, cand_impl = LegacyLedger(), TruncatedFee()
    for i in range(n):
        amount = 1_000 + (i * 37) % 250_000
        values = dict(authorized=amount, captured=0, refunded=0,
                      charged_back=0, fees=0, status="authorized")
        legacy_impl.accounts[f"o{i}"] = Account(order=f"o{i}", **values)
        cand_impl.accounts[f"o{i}"] = Account(order=f"o{i}", **values)
    legacy, candidate = Replica(legacy_impl), Replica(cand_impl)
    for i in range(n):
        amount = legacy_impl.accounts[f"o{i}"].authorized
        c = Command(seq=i, at=0, kind="CAPTURE", key=f"o{i}",
                    payload={"amount": amount, "ref": "cap-1"})
        legacy.apply(c)
        # Every 50th order is still in flight on the candidate side.
        if i % 50:
            candidate.apply(c)
    return legacy, candidate


def _summary(samples: list[float]) -> dict:
    q1, _, q3 = statistics.quantiles(samples, n=4, method="inclusive")
    return {"median": statistics.median(samples), "q1": q1, "q3": q3,
            "min": min(samples), "max": max(samples), "samples": samples}


def _interleaved(fns: dict, repeats: int = REPEATS) -> dict[str, list[float]]:
    """Milliseconds per call for each function, interleaved in a rotating order."""
    names = list(fns)
    samples: dict[str, list[float]] = {k: [] for k in names}
    for i in range(repeats):
        for name in names[i % len(names):] + names[:i % len(names)]:
            t0 = time.perf_counter()
            fns[name]()
            samples[name].append((time.perf_counter() - t0) * 1000.0)
    return samples


def _paired_ratio(num: list[float], den: list[float]) -> dict:
    return _summary([a / b for a, b in zip(num, den)])


def main() -> None:
    ct = ledger_contract(BOUND)
    rows = []
    for n in SIZES:
        legacy, candidate = _replicas(n)
        sl, sc = legacy.snapshot(10_000), candidate.snapshot(10_000)
        s = _interleaved({
            "naive": lambda: naive_diff(legacy, candidate, 10_000),
            "abstraction": lambda: abstraction_only(sl, sc, ct, 10_000),
            "contract": lambda: contract_check(sl, sc, ct, 10_000),
            "snapshot": lambda: (legacy.snapshot(10_000), candidate.snapshot(10_000)),
        })
        row = {"orders": n}
        for name, xs in s.items():
            summ = _summary(xs)
            row[f"{name}_ms"] = summ["median"]
            row[f"{name}_ms_iqr"] = [summ["q1"], summ["q3"]]
            row[f"{name}_ms_samples"] = xs
        row["contract_vs_naive"] = _paired_ratio(s["contract"], s["naive"])
        row["contract_with_snapshots_vs_naive"] = _paired_ratio(
            [c + p for c, p in zip(s["contract"], s["snapshot"])], s["naive"])
        row["divergent_keys"] = sum(1 for d in contract_check(sl, sc, ct, 10_000)
                                    if d.verdict.value == "divergent")
        rows.append(row)

    w = build_workload(n_orders=500, seed=1)

    def replay_legacy():
        led = LegacyLedger()
        for c in w.commands:
            led.apply(c)

    def replay_both():
        led, cand = LegacyLedger(), TruncatedFee(shadow=True)
        for c in w.commands:
            led.apply(c)
            cand.apply(c)

    rs = _interleaved({"legacy_only": replay_legacy, "both": replay_both})
    replay = {"commands": len(w.commands),
              "legacy_only_ms": statistics.median(rs["legacy_only"]),
              "both_ms": statistics.median(rs["both"]),
              "legacy_only_ms_samples": rs["legacy_only"], "both_ms_samples": rs["both"],
              "both_vs_legacy_only": _paired_ratio(rs["both"], rs["legacy_only"])}

    sql_row = None
    store = DualStore()
    if store.available():
        legacy, candidate = _replicas(5_000)
        store.reset()
        store.load(legacy.snapshot(10_000), candidate.snapshot(10_000))
        qs = _interleaved({"contract_sql": lambda: store.contract(now=10_000, bound=BOUND),
                           "abstraction_sql": store.abstraction_only},
                          repeats=SQL_REPEATS)
        sql_row = {"orders": 5_000, "repeats": SQL_REPEATS}
        for name, xs in qs.items():
            sql_row[f"{name}_ms"] = statistics.median(xs)
            sql_row[f"{name}_ms_samples"] = xs

    biggest = rows[-1]
    write("e7_overhead.json", {
        "config": {"sizes": list(SIZES), "repeats": REPEATS, "sql_repeats": SQL_REPEATS,
                   "statistic": "median of interleaved repetitions; ratios are "
                                "medians of per-repetition paired ratios",
                   "note": "single core, one machine; timings move with host load"},
        "comparison_cost": rows,
        "replay_cost": replay,
        "sql_cost": sql_row,
        "headline": {
            "contract_ms_at_20k_orders": biggest["contract_ms"],
            # The contract compares snapshots; the raw diff reads live state.
            # Counting the snapshot copies is the fair comparison.
            "contract_vs_naive_at_20k": biggest["contract_vs_naive"]["median"],
            "contract_with_snapshots_vs_naive_at_20k":
                biggest["contract_with_snapshots_vs_naive"]["median"],
        },
    })


if __name__ == "__main__":
    main()
