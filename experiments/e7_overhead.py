"""E7 -- what continuous checking costs.

A check that has to be switched off under load is not a check. This measures
the three costs a rollout actually pays: running the candidate at all, taking a
comparison, and doing it in the database rather than in a process.

The comparison cost is the one that decides whether the check can be left on.
It scales with the number of keys, not with the number of commands, because a
comparison reads state rather than replaying history -- so the question is
whether a ledger with a hundred thousand open orders can be compared often
enough to be useful.
"""

from __future__ import annotations

import time

from _common import write

from shadowmig.candidates import TruncatedFee
from shadowmig.model import MigrationContract
from shadowmig.service import Account, LegacyLedger
from shadowmig.shadow import abstraction_only, contract_check, naive_diff
from shadowmig.stores import DualStore
from shadowmig.workload import build_workload

SIZES = (200, 1_000, 5_000, 20_000)
REPEATS = 5
BOUND = 400


def _ledgers(n: int):
    """Two ledgers with ``n`` orders, differing on a realistic share of them."""
    legacy, candidate = LegacyLedger(), TruncatedFee()
    for i in range(n):
        amount = 1_000 + (i * 37) % 250_000
        values = dict(authorized=amount, captured=amount, refunded=0,
                      charged_back=0, fees=int(amount * 290 / 10_000 + 0.5),
                      status="captured")
        legacy.accounts[f"o{i}"] = Account(order=f"o{i}", **values)
        # A fifth of them differ, which is the order of magnitude E1 saw.
        drift = 1 if i % 5 == 0 else 0
        candidate.accounts[f"o{i}"] = Account(
            order=f"o{i}", **{**values, "fees": values["fees"] - drift})
    return legacy, candidate


def _time(fn, repeats: int = REPEATS) -> float:
    best = float("inf")
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best * 1000.0


def main() -> None:
    ct = MigrationContract("ledger-v2", convergence_bound=BOUND,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           candidate_may_emit=True)
    rows = []
    for n in SIZES:
        legacy, candidate = _ledgers(n)
        outstanding = {f"o{i}": 0 for i in range(0, n, 50)}
        rows.append({
            "orders": n,
            "naive_ms": _time(lambda: naive_diff(legacy, candidate, 10_000)),
            "abstraction_ms": _time(lambda: abstraction_only(legacy, candidate, ct, 10_000)),
            "contract_ms": _time(lambda: contract_check(legacy, candidate, ct, 10_000,
                                                        outstanding=outstanding)),
        })

    # Replay cost: running the candidate beside the legacy at all.
    w = build_workload(n_orders=500, seed=1)
    legacy_only = _time(lambda: [LegacyLedger().apply(c) for c in w.commands], repeats=3)
    both = _time(lambda: [(LegacyLedger().apply(c), TruncatedFee(shadow=True).apply(c))
                          for c in w.commands], repeats=3)

    sql_row = None
    store = DualStore()
    if store.available():
        legacy, candidate = _ledgers(5_000)
        applied = [("legacy", f"o{i}", i, 0) for i in range(5_000)]
        applied += [("candidate", f"o{i}", i, 0) for i in range(5_000)]
        store.reset()
        store.load(legacy, candidate, applied, 10_000)
        sql_row = {
            "orders": 5_000,
            "contract_sql_ms": _time(lambda: store.contract(now=10_000, bound=BOUND), repeats=3),
            "abstraction_sql_ms": _time(store.abstraction_only, repeats=3),
        }

    biggest = rows[-1]
    write("e7_overhead.json", {
        "config": {"sizes": SIZES, "repeats": REPEATS, "note": "best of N, single core"},
        "comparison_cost": rows,
        "replay_cost": {
            "commands": len(w.commands),
            "legacy_only_ms": legacy_only,
            "both_ms": both,
        },
        "sql_cost": sql_row,
        "headline": {
            "contract_ms_at_20k_orders": biggest["contract_ms"],
            "contract_us_per_order_at_20k": 1000 * biggest["contract_ms"] / biggest["orders"],
            "comparisons_per_second_at_20k": 1000.0 / biggest["contract_ms"]
            if biggest["contract_ms"] else None,
            "contract_vs_naive_at_20k": biggest["contract_ms"] / biggest["naive_ms"]
            if biggest["naive_ms"] else None,
        },
    })


if __name__ == "__main__":
    main()
