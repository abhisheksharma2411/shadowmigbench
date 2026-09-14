"""E1 -- three comparators on the same shadow runs.

What a shadow rollout does today is diff the two systems' state and read the
differences. This asks what that costs, by running the same workloads through
three comparators that differ in exactly two features.

``naive``        raw state, no abstraction, no convergence rule
``abstraction``  the declared observable, still no convergence rule
``contract``     both

Precision and recall are computed against ground truth taken after the whole
stream has been applied to both implementations: the set of business keys on
which they genuinely end up different. A comparator reporting a key that later
agrees has raised a false alarm, however reasonable it looked at the time.

The decomposition is the point. If the abstraction alone fixed the problem, the
convergence rule would be unnecessary complexity; if the convergence rule alone
fixed it, declaring an abstraction would be. Measuring them separately says
which.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import ALL, BENIGN_CLASS, DEFECT_CLASS
from shadowmig.model import MigrationContract
from shadowmig.runner import run_shadow
from shadowmig.service import LegacyLedger
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 200
BOUND = 400


def contract() -> MigrationContract:
    return MigrationContract(
        name="ledger-v2",
        convergence_bound=BOUND,
        nondeterministic_fields=frozenset({"internal_id"}),
        candidate_may_emit=True,      # E4 studies the shadow-emits case
    )


def prf(reported: set[str], truth: set[str]) -> dict:
    tp = len(reported & truth)
    fp = len(reported - truth)
    fn = len(truth - reported)
    return {
        "reported": len(reported), "truth": len(truth),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if (tp + fp) else 1.0,
        "recall": tp / (tp + fn) if (tp + fn) else 1.0,
    }


def main() -> None:
    ct = contract()
    per_candidate: dict[str, dict] = {}
    totals = {c: {"tp": 0, "fp": 0, "fn": 0, "reported": 0, "truth": 0}
              for c in ("naive", "abstraction", "contract")}

    for seed in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed)
        for cls in (LegacyLedger,) + ALL:
            r = run_shadow(w, cls, ct)
            truth = r.truly_divergent
            reports = {
                "naive": {d.key for d in r.naive.divergences},
                "abstraction": r.abstraction.keys_reported,
                "contract": r.contract.keys_reported,
            }
            slot = per_candidate.setdefault(cls.name, {
                "defect_class": DEFECT_CLASS.get(cls.name) or BENIGN_CLASS.get(cls.name) or "reference",
                "is_defective": cls.name in DEFECT_CLASS,
                "runs": 0, "truth": 0, "lagging_keys": 0,
                "comparators": {c: {"tp": 0, "fp": 0, "fn": 0, "reported": 0} for c in reports},
            })
            slot["runs"] += 1
            slot["truth"] += len(truth)
            slot["lagging_keys"] += len(r.contract.keys_lagging)
            for name, keys in reports.items():
                m = prf(keys, truth)
                for k in ("tp", "fp", "fn", "reported"):
                    slot["comparators"][name][k] += m[k]
                    totals[name][k] += m[k]
                totals[name]["truth"] += m["truth"]

    for name, t in totals.items():
        t["precision"] = t["tp"] / (t["tp"] + t["fp"]) if (t["tp"] + t["fp"]) else 1.0
        t["recall"] = t["tp"] / (t["tp"] + t["fn"]) if (t["tp"] + t["fn"]) else 1.0
        t["false_alarm_ratio"] = t["fp"] / t["truth"] if t["truth"] else float(t["fp"])

    # The sharpest case: the candidate is the legacy implementation itself, so
    # every key any comparator reports is a false alarm.
    identity = per_candidate["legacy"]["comparators"]

    for slot in per_candidate.values():
        for name, m in slot["comparators"].items():
            m["precision"] = m["tp"] / (m["tp"] + m["fp"]) if (m["tp"] + m["fp"]) else 1.0
            m["recall"] = m["tp"] / (m["tp"] + m["fn"]) if (m["tp"] + m["fn"]) else 1.0

    write("e1_comparators.json", {
        "config": {"seeds": SEEDS, "n_orders": N_ORDERS, "convergence_bound": BOUND,
                   "contract": ct.as_dict()},
        "workload": build_workload(n_orders=N_ORDERS, seed=SEEDS[0]).stats(),
        "totals": totals,
        "per_candidate": dict(sorted(per_candidate.items())),
        "identity_check": {
            "note": "candidate is the legacy implementation; every report is a false alarm",
            "naive_false_alarms": identity["naive"]["fp"],
            "abstraction_false_alarms": identity["abstraction"]["fp"],
            "contract_false_alarms": identity["contract"]["fp"],
        },
    })


if __name__ == "__main__":
    main()
