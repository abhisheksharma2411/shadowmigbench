"""E7 -- what continuous checking costs.

Three costs: running the candidate at all, taking a comparison in process,
and taking it as a query. Comparison cost scales with the number of keys,
because a comparison reads state rather than replaying history.

Timings are from one machine. The claim checker asserts ordering and shape,
not milliseconds.
"""

from __future__ import annotations

import time

from _common import ledger_contract, write

from shadowmig.candidates import TruncatedFee
from shadowmig.model import Command, Replica
from shadowmig.service import Account, LegacyLedger
from shadowmig.shadow import abstraction_only, contract_check, naive_diff
from shadowmig.stores import DualStore
from shadowmig.workload import build_workload

SIZES = (200, 1_000, 5_000, 20_000)
REPEATS = 5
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


def _time(fn, repeats: int = REPEATS) -> float:
    best = float("inf")
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best * 1000.0


def main() -> None:
    ct = ledger_contract(BOUND)
    rows = []
    for n in SIZES:
        legacy, candidate = _replicas(n)
        sl, sc = legacy.snapshot(10_000), candidate.snapshot(10_000)
        rows.append({
            "orders": n,
            "naive_ms": _time(lambda: naive_diff(legacy, candidate, 10_000)),
            "abstraction_ms": _time(lambda: abstraction_only(sl, sc, ct, 10_000)),
            "contract_ms": _time(lambda: contract_check(sl, sc, ct, 10_000)),
            "snapshot_ms": _time(lambda: (legacy.snapshot(10_000),
                                          candidate.snapshot(10_000))),
            "divergent_keys": sum(1 for d in contract_check(sl, sc, ct, 10_000)
                                  if d.verdict.value == "divergent"),
        })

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

    legacy_only = _time(replay_legacy, repeats=REPEATS)
    both = _time(replay_both, repeats=REPEATS)

    sql_row = None
    store = DualStore()
    if store.available():
        legacy, candidate = _replicas(5_000)
        store.reset()
        store.load(legacy.snapshot(10_000), candidate.snapshot(10_000))
        sql_row = {
            "orders": 5_000,
            "contract_sql_ms": _time(lambda: store.contract(now=10_000, bound=BOUND),
                                     repeats=3),
            "abstraction_sql_ms": _time(store.abstraction_only, repeats=3),
        }

    biggest = rows[-1]
    write("e7_overhead.json", {
        "config": {"sizes": list(SIZES), "repeats": REPEATS,
                   "note": "best of N, single core, one machine"},
        "comparison_cost": rows,
        "replay_cost": {"commands": len(w.commands),
                        "legacy_only_ms": legacy_only, "both_ms": both},
        "sql_cost": sql_row,
        "headline": {
            "contract_ms_at_20k_orders": biggest["contract_ms"],
            "contract_vs_naive_at_20k": (biggest["contract_ms"] / biggest["naive_ms"]
                                         if biggest["naive_ms"] else None),
            # The contract compares snapshots; the raw diff reads live state.
            # Counting the snapshot copies is the fair comparison.
            "contract_with_snapshots_vs_naive_at_20k": (
                (biggest["contract_ms"] + biggest["snapshot_ms"]) / biggest["naive_ms"]
                if biggest["naive_ms"] else None),
        },
    })


if __name__ == "__main__":
    main()
