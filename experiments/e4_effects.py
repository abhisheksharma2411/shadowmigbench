"""E4 -- state, intended emissions and recorded sink calls are separate checks.

**State**: the contract's DIVERGENT verdicts, decided at aligned positions.
**Effect**: the simulated outward emissions each side intended, matched on
operation identity (type, business key, operation reference), with amount
compared as payload and order outside the contract.
**Emission**: whether the candidate's calls reached the recording sink at all,
which in a shadow deployment they must not. No sink is connected to a payment
provider; a recorded call is one that, connected, would have produced a
duplicate provider call.

The matrix says which defects each check catches. Counts are over the eleven
defective candidates; the reference and the three benign candidates measure
false alarms.
"""

from __future__ import annotations

from _common import ledger_contract, write

from shadowmig.candidates import ALL, DEFECT_CLASS
from shadowmig.runner import run_shadow
from shadowmig.service import LegacyLedger
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 200


def main() -> None:
    ct = ledger_contract(400)
    per: dict[str, dict] = {}
    for seed in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed)
        for cls in (LegacyLedger,) + ALL:
            r = run_shadow(w, cls, ct)
            slot = per.setdefault(cls.name, {
                "class": DEFECT_CLASS.get(cls.name, "(correct)"),
                "is_defective": cls.name in DEFECT_CLASS,
                "runs": 0, "state_keys": 0, "effect_findings": 0,
                "live_effect_keys": 0,
                "sink_calls": 0, "intended_emissions": 0, "effect_kinds": {},
            })
            slot["runs"] += 1
            slot["state_keys"] += len(r.contract.keys_reported)
            slot["effect_findings"] += r.effects.n_divergent
            live = {o.key for o in r.observations if o.effect}
            slot["live_effect_keys"] += len(live)
            slot.setdefault("live_not_final", 0)
            slot["live_not_final"] += len(live - {d.key for d in r.effects.divergences})
            slot["sink_calls"] += r.emitted.n_divergent
            slot["intended_emissions"] += len(r.final_candidate.intended)
            for d in r.effects.divergences:
                slot["effect_kinds"][d.kind] = slot["effect_kinds"].get(d.kind, 0) + 1

    defective = {k: v for k, v in per.items() if v["is_defective"]}
    caught = {
        "state": sorted(k for k, v in defective.items() if v["state_keys"]),
        "effect": sorted(k for k, v in defective.items() if v["effect_findings"]),
        "effect_live": sorted(k for k, v in defective.items() if v["live_effect_keys"]),
        "emission": sorted(k for k, v in defective.items() if v["sink_calls"]),
    }
    union = set(caught["state"]) | set(caught["effect"]) | set(caught["emission"])
    sink = per["emits_in_shadow"]
    write("e4_effects.json", {
        "config": {"seeds": list(SEEDS), "n_orders": N_ORDERS,
                   "effect_identity": ["kind", "key", "operation_reference"],
                   "contract": ct.as_dict()},
        "per_candidate": dict(sorted(per.items())),
        "coverage": {check: {"caught": keys, "n": len(keys),
                             "missed": sorted(set(defective) - set(keys))}
                     for check, keys in caught.items() if check != "effect_live"},
        "coverage_live_effect": caught["effect_live"],
        "headline": {
            "defects": len(defective),
            "caught_by_state": len(caught["state"]),
            "caught_by_effect": len(caught["effect"]),
            "caught_by_effect_live": len(caught["effect_live"]),
            "live_and_final_effect_checks_agree_on_defects":
                caught["effect_live"] == caught["effect"],
            "live_effect_keys_not_found_at_end": sum(
                v["live_not_final"] for v in per.values()),
            "caught_by_emission": len(caught["emission"]),
            "caught_by_any": len(union),
            "state_divergent_but_effect_equivalent": sorted(
                set(caught["state"]) - set(caught["effect"])),
            "invisible_to_state": sorted(set(defective) - set(caught["state"])),
            "only_emission": sorted(set(caught["emission"]) - set(caught["state"])
                                    - set(caught["effect"])),
            "false_alarms_on_correct_candidates": sum(
                v["state_keys"] + v["effect_findings"] + v["sink_calls"]
                for v in per.values() if not v["is_defective"]),
            "sink_calls_emits_in_shadow": sink["sink_calls"],
            "sink_call_runs": sink["runs"],
            "sink_calls_per_run": sink["sink_calls"] // sink["runs"],
            "emits_in_shadow_state_keys": sink["state_keys"],
        },
    })


if __name__ == "__main__":
    main()
