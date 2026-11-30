"""E2 -- what the convergence bound controls, and how lag age is measured.

Under the contract a difference becomes DIVERGENT only when both sides are at
the same position on that key, so the bound cannot change which observations
are DIVERGENT; it only splits the abstaining observations between
UNDETERMINED and LAGGING. This sweep checks that the DIVERGENT observations
are identical at every bound, and measures the lagging channel.

It also compares two lag clocks on the same runs. The contract's clock
measures from the oldest command the candidate has not applied. The clock
v1.0.0 used measured from the newest, which restarts whenever the key
receives another command.
"""

from __future__ import annotations

from _common import ledger_contract, ratio, write

from shadowmig.candidates import ALL
from shadowmig.model import Verdict
from shadowmig.runner import run_shadow, score
from shadowmig.service import LegacyLedger
from shadowmig.workload import build_workload

SEEDS = (1, 2)
N_ORDERS = 150
BOUNDS = (0, 50, 100, 200, 400, 800, 1600, 5000, 20000, 100000)


def main() -> None:
    rows = []
    divergent_sets = []
    for bound in BOUNDS:
        ct = ledger_contract(bound)
        tp = fp = fn = 0
        lag_obs = lag_obs_newest = 0
        lag_keys: set = set()
        lag_keys_newest: set = set()
        divergent: set = set()
        for seed in SEEDS:
            w = build_workload(n_orders=N_ORDERS, seed=seed)
            for cls in (LegacyLedger,) + ALL:
                r = run_shadow(w, cls, ct)
                s = score(r)["contract"]
                tp, fp, fn = tp + s["tp"], fp + s["fp"], fn + s["fn"]
                for o in r.observations:
                    if o.verdict is Verdict.DIVERGENT:
                        divergent.add((seed, cls.name, o.at, o.key))
                for d in r.contract.divergences:
                    tag = (seed, cls.name, d.key)
                    if d.verdict is Verdict.LAGGING:
                        lag_obs += 1
                        lag_keys.add(tag)
                    if d.detail.get("since_newest", -1) > bound:
                        lag_obs_newest += 1
                        lag_keys_newest.add(tag)
        divergent_sets.append(divergent)
        rows.append({
            "bound": bound, "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
            "false_positives": fp, "false_negatives": fn,
            "divergent_observations": len(divergent),
            "lagging_observations": lag_obs, "lagging_keys": len(lag_keys),
            "lagging_observations_newest_clock": lag_obs_newest,
            "lagging_keys_newest_clock": len(lag_keys_newest),
        })

    write("e2_bound.json", {
        "config": {"seeds": list(SEEDS), "n_orders": N_ORDERS, "bounds": list(BOUNDS)},
        "sweep": rows,
        "headline": {
            "divergent_observations_identical_at_every_bound":
                all(d == divergent_sets[0] for d in divergent_sets),
            "distinct_precisions": sorted({r["precision"] for r in rows}),
            "distinct_recalls": sorted({r["recall"] for r in rows}),
            "false_positives_at_any_bound": max(r["false_positives"] for r in rows),
            "lagging_keys_at_zero": rows[0]["lagging_keys"],
            "lagging_keys_at_max": rows[-1]["lagging_keys"],
            "newest_clock_never_reports_more": all(
                r["lagging_observations_newest_clock"] <= r["lagging_observations"]
                for r in rows),
            "bounds_where_newest_clock_reports_fewer": [
                r["bound"] for r in rows
                if r["lagging_observations_newest_clock"] < r["lagging_observations"]],
        },
    })


if __name__ == "__main__":
    main()
