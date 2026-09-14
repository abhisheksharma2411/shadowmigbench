"""E5 -- the contract as a query, checked against the reference implementation.

The comparison a shadow rollout needs is a query over two schemas, and stating
it as one is both how an operator would run it and a way of checking the
implementation. Every verdict from the Python checker is compared against the
SQL for the same instant.

Doing it in the database also settles the read-ordering question E3 is about:
one statement sees one snapshot, so progress and state cannot disagree. An
application comparing the two sides has to order its reads carefully; a query
does not.

If PostgreSQL is not reachable the experiment records that and exits rather
than reporting a parity figure it did not measure.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import ALL
from shadowmig.model import MigrationContract
from shadowmig.runner import DEFAULT_LAG, SLOW_LAG
from shadowmig.service import Account, LegacyLedger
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
                              "reason": "no PostgreSQL reachable; run `docker compose up -d`"})
        return

    ct = MigrationContract("ledger-v2", convergence_bound=BOUND,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           candidate_may_emit=True)
    compared = agreed = 0
    abs_compared = abs_agreed = 0
    mismatches = []

    for seed in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed)
        for cls in (LegacyLedger,) + ALL:
            for frac in FRACTIONS:
                now = int(w.horizon * frac)
                lag = SLOW_LAG if cls.name == "slow_but_correct" else DEFAULT_LAG
                legacy, candidate = LegacyLedger(), cls()
                for order, values in w.preexisting.items():
                    legacy.accounts[order] = Account(order=order, **values)
                    if cls.__name__ != "MissingInitialState":
                        candidate.accounts[order] = Account(order=order, **values)

                applied = []
                outstanding: dict[str, int] = {}
                for c in w.commands:
                    if c.at <= now:
                        legacy.apply(c)
                        applied.append(("legacy", c.key, c.seq, c.at))
                        outstanding[c.key] = c.at
                for c in w.commands:
                    if c.at + lag <= now:
                        candidate.apply(c)
                        applied.append(("candidate", c.key, c.seq, c.at))
                        if outstanding.get(c.key) == c.at:
                            outstanding.pop(c.key, None)

                py = {d.key: d.verdict.value
                      for d in contract_check(legacy, candidate, ct, now,
                                              outstanding=outstanding)}
                store.reset()
                store.load(legacy, candidate, applied, now)
                sql = store.contract(now=now, bound=BOUND)

                for key in set(py) | set(sql):
                    compared += 1
                    if py.get(key) == sql.get(key):
                        agreed += 1
                    else:
                        mismatches.append({"candidate": cls.name, "seed": seed,
                                           "fraction": frac, "key": key,
                                           "python": py.get(key), "sql": sql.get(key)})

                py_abs = {d.key for d in abstraction_only(legacy, candidate, ct, now)}
                sql_abs = set(store.abstraction_only())
                abs_compared += len(py_abs | sql_abs)
                abs_agreed += len(py_abs & sql_abs)

    write("e5_sql.json", {
        "status": "ok",
        "engine": "postgres:16.4-alpine",
        "config": {"seeds": SEEDS, "n_orders": N_ORDERS, "bound": BOUND,
                   "fractions": FRACTIONS},
        "contract_parity": {
            "compared": compared, "agreed": agreed,
            "agreement": agreed / compared if compared else 0.0,
        },
        "abstraction_parity": {
            "compared": abs_compared, "agreed": abs_agreed,
            "agreement": abs_agreed / abs_compared if abs_compared else 0.0,
        },
        "mismatches": mismatches[:40],
    })


if __name__ == "__main__":
    main()
