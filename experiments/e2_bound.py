"""E2 -- what the convergence bound actually controls.

The contract began with the bound as its central quantity: a difference
becomes a divergence once it has outlived the bound. This sweeps the bound
across six orders of magnitude to see how precision and recall move with it.

They do not. That is the result, and it forced the contract to be restated.
What keeps the check sound is the catch-up test -- whether the candidate has
applied everything the legacy has for that key -- and the bound only decides
how a not-yet-converged difference is labelled. A bound of zero is as sound as
a bound of a hundred seconds; what a small bound produces is noise in the
lagging channel, and what a large one produces is silence about a shadow that
is falling behind.

Worth knowing because a tuning parameter that does not affect correctness can
be set from operational preference rather than argued about.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import ALL
from shadowmig.model import MigrationContract
from shadowmig.runner import run_shadow
from shadowmig.service import LegacyLedger
from shadowmig.workload import build_workload

SEEDS = (1, 2)
N_ORDERS = 150
BOUNDS = (0, 50, 100, 200, 400, 800, 1600, 5000, 20000, 100000)


def main() -> None:
    rows = []
    for bound in BOUNDS:
        ct = MigrationContract("ledger-v2", convergence_bound=bound,
                               nondeterministic_fields=frozenset({"internal_id"}),
                               candidate_may_emit=True)
        tp = fp = fn = lag_keys = undet = 0
        for seed in SEEDS:
            w = build_workload(n_orders=N_ORDERS, seed=seed)
            for cls in (LegacyLedger,) + ALL:
                r = run_shadow(w, cls, ct)
                truth, rep = r.truly_divergent, r.contract.keys_reported
                tp += len(rep & truth)
                fp += len(rep - truth)
                fn += len(truth - rep)
                lag_keys += len(r.contract.keys_lagging)
                undet += r.contract.n_undetermined
        rows.append({
            "bound": bound,
            "precision": tp / (tp + fp) if (tp + fp) else 1.0,
            "recall": tp / (tp + fn) if (tp + fn) else 1.0,
            "false_positives": fp, "false_negatives": fn,
            "lagging_keys": lag_keys, "undetermined_events": undet,
        })

    precisions = {r["precision"] for r in rows}
    recalls = {r["recall"] for r in rows}
    write("e2_bound.json", {
        "config": {"seeds": SEEDS, "n_orders": N_ORDERS, "bounds": BOUNDS},
        "sweep": rows,
        "headline": {
            "distinct_precisions": sorted(precisions),
            "distinct_recalls": sorted(recalls),
            "correctness_invariant_to_bound": len(precisions) == 1 and len(recalls) == 1,
            "false_positives_at_any_bound": max(r["false_positives"] for r in rows),
            "lagging_keys_at_zero": rows[0]["lagging_keys"],
            "lagging_keys_at_max": rows[-1]["lagging_keys"],
        },
    })


if __name__ == "__main__":
    main()
