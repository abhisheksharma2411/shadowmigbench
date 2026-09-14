"""E4 -- what the candidate does to the outside world.

A shadow deployment's first rule is that the candidate observes and does not
act. If it calls the payment provider, the migration charges every customer
twice for the length of the rollout, and no amount of state equivalence makes
that acceptable. The contract has a flag for it and this measures what the flag
catches.

Three checks are available and none of them subsumes the others, which is the
result. **State** equivalence compares the observable. **Effect** equivalence
compares what each side would have sent, on operation identity in the sense of
T8, so a candidate that stamps its own request ids is not thereby different.
**Emission** asks the blunt question: did the shadow send anything at all?

Each catches something the other two miss, and the coverage matrix below says
by how much.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import ALL, DEFECT_CLASS
from shadowmig.model import MigrationContract
from shadowmig.runner import run_shadow
from shadowmig.service import LegacyLedger
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 200


def main() -> None:
    ct = MigrationContract("ledger-v2", convergence_bound=400,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           candidate_may_emit=True)
    per: dict[str, dict] = {}
    for seed in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed)
        for cls in (LegacyLedger,) + ALL:
            r = run_shadow(w, cls, ct)
            slot = per.setdefault(cls.name, {
                "defect_class": DEFECT_CLASS.get(cls.name, "(correct)"),
                "is_defective": cls.name in DEFECT_CLASS,
                "runs": 0, "state": 0, "effect": 0, "emitted": 0,
            })
            slot["runs"] += 1
            slot["state"] += len(r.contract.keys_reported)
            slot["effect"] += r.effects.n_divergent
            slot["emitted"] += r.emitted.n_divergent

    defective = {k: v for k, v in per.items() if v["is_defective"]}
    caught = {
        "state": sorted(k for k, v in defective.items() if v["state"]),
        "effect": sorted(k for k, v in defective.items() if v["effect"]),
        "emitted": sorted(k for k, v in defective.items() if v["emitted"]),
    }
    union = set().union(*caught.values())
    n = len(defective)

    write("e4_effects.json", {
        "config": {"seeds": SEEDS, "n_orders": N_ORDERS},
        "per_candidate": dict(sorted(per.items())),
        "coverage": {
            check: {"caught": sorted(keys), "n": len(keys), "missed": sorted(set(defective) - set(keys))}
            for check, keys in caught.items()
        },
        "headline": {
            "defects": n,
            "caught_by_state_alone": len(caught["state"]),
            "caught_by_effect_alone": len(caught["effect"]),
            "caught_by_emission_alone": len(caught["emitted"]),
            "caught_by_all_three": len(union),
            "state_divergent_but_effect_equivalent": sorted(
                set(caught["state"]) - set(caught["effect"])),
            "invisible_to_state": sorted(set(defective) - set(caught["state"])),
            "false_alarms_on_correct_candidates": sum(
                v["state"] + v["effect"] + v["emitted"]
                for k, v in per.items() if not v["is_defective"]
            ),
        },
    })


if __name__ == "__main__":
    main()
