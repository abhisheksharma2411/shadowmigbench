"""E5 -- the contract as a query, checked against the Python rules.

At several instants in each run both sides are snapshotted (state and per-key
positions together), the snapshots are loaded into the two schemas of one
PostgreSQL 16.4 instance, and the verdict of the SQL query for every
non-equivalent key is compared with the Python verdict for the same
snapshots. The abstraction-only query is compared the same way.

This checks that the SQL states the same rules. It does not test concurrent
writers: the tables are loaded from snapshots that are already consistent.

If PostgreSQL is not reachable the experiment records that and exits rather
than reporting a parity figure it did not measure.
"""

from __future__ import annotations

from _common import ledger_contract, write

from shadowmig.candidates import ALL
from shadowmig.model import Replica
from shadowmig.runner import DEFAULT_LAG, SLOW_LAG, seed
from shadowmig.service import LegacyLedger
from shadowmig.shadow import abstraction_only, contract_check
from shadowmig.stores import DualStore
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 120
BOUND = 400
#: Several instants through the run, so parity is not checked at one moment.
FRACTIONS = (0.25, 0.5, 0.75)


def main() -> None:
    store = DualStore()
    if not store.available():
        write("e5_sql.json", {"status": "skipped",
                              "reason": "no PostgreSQL reachable; run `make up`"})
        return

    ct = ledger_contract(BOUND)
    compared = agreed = 0
    abs_compared = abs_agreed = 0
    by_verdict: dict[str, int] = {}
    mismatches = []

    for seed_ in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed_)
        for cls in (LegacyLedger,) + ALL:
            lag = SLOW_LAG if cls.name == "slow_but_correct" else DEFAULT_LAG
            for frac in FRACTIONS:
                now = int(w.horizon * frac)
                li, ci = LegacyLedger(), cls(shadow=True)
                seed(li, w.preexisting)
                seed(ci, w.preexisting)
                legacy, candidate = Replica(li), Replica(ci)
                for c in w.commands:
                    if c.at <= now:
                        legacy.apply(c)
                    if c.at + lag <= now:
                        candidate.apply(c, arrived=c.at)
                snap_l, snap_c = legacy.snapshot(now), candidate.snapshot(now)

                py = {d.key: d.verdict.value
                      for d in contract_check(snap_l, snap_c, ct, now)}
                store.reset()
                store.load(snap_l, snap_c)
                sql = store.contract(now=now, bound=BOUND)

                for key in set(py) | set(sql):
                    compared += 1
                    if py.get(key) == sql.get(key):
                        agreed += 1
                        by_verdict[py[key]] = by_verdict.get(py[key], 0) + 1
                    else:
                        mismatches.append({"candidate": cls.name, "seed": seed_,
                                           "fraction": frac, "key": key,
                                           "python": py.get(key), "sql": sql.get(key)})

                py_abs = {d.key for d in abstraction_only(snap_l, snap_c, ct, now)}
                sql_abs = set(store.abstraction_only())
                abs_compared += len(py_abs | sql_abs)
                abs_agreed += len(py_abs & sql_abs)

    write("e5_sql.json", {
        "status": "ok",
        "engine": "postgres:16.4-alpine, two schemas in one instance",
        "config": {"seeds": list(SEEDS), "n_orders": N_ORDERS, "bound": BOUND,
                   "fractions": list(FRACTIONS)},
        "contract_parity": {
            "compared": compared, "agreed": agreed,
            "agreement": agreed / compared if compared else 0.0,
            "agreed_by_verdict": dict(sorted(by_verdict.items())),
        },
        "abstraction_parity": {
            "compared": abs_compared, "agreed": abs_agreed,
            "agreement": abs_agreed / abs_compared if abs_compared else 0.0,
        },
        "mismatches": mismatches[:40],
        "n_mismatches": len(mismatches),
    })


if __name__ == "__main__":
    main()
