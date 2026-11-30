"""E6 -- how much history a defect needs before it shows at all.

The case for checking a migration on live traffic rather than against a test
suite rests on a claim about sequences: these defects need a particular history
before the two implementations differ, and a finite suite of cases is unlikely
to contain it.

That claim is measurable. For each defect, replay the workload command by
command and record the first index at which the observable states diverge, and
how many commands that order had received by then. A defect that shows on the
first command is one a unit test finds; one that needs four commands in a
particular order on the same key is one a suite finds only if somebody thought
of it.

Also recorded: the share of orders that ever exhibit the defect. A defect
present in the code but visible on two per cent of traffic is one a short
shadow run can miss, which bears on how long a rollout has to watch.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import DEFECT_CLASS, DEFECTIVE
from shadowmig.model import MigrationContract
from shadowmig.service import Account, LegacyLedger
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 200


def main() -> None:
    ct = MigrationContract("ledger-v2", convergence_bound=400,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           candidate_may_emit=False)
    per: dict[str, dict] = {}

    for seed in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed)
        commands_per_key: dict[str, int] = {}
        for cls in DEFECTIVE:
            legacy, candidate = LegacyLedger(), cls(shadow=True)
            for order, values in w.preexisting.items():
                legacy.accounts[order] = Account(order=order, **values)
                if cls.__name__ != "MissingInitialState":
                    candidate.accounts[order] = Account(order=order, **values)

            seen: dict[str, int] = {}
            first_index = None
            first_depth = None
            diverged_keys: set[str] = set()
            per_key_depth: list[int] = []

            for i, c in enumerate(w.commands):
                legacy.apply(c)
                candidate.apply(c)
                seen[c.key] = seen.get(c.key, 0) + 1
                diff = legacy.observable().diff(candidate.observable())
                new = {
                    k for k, detail in diff.items()
                    if k not in diverged_keys
                    and (not detail.get("fields")
                         or any(ct.comparable(f) for f in detail["fields"]))
                }
                if new:
                    for k in new:
                        per_key_depth.append(seen.get(k, 0))
                    diverged_keys |= new
                    if first_index is None:
                        first_index = i
                        first_depth = min(seen.get(k, 0) for k in new)

            slot = per.setdefault(cls.name, {
                "defect_class": DEFECT_CLASS[cls.name],
                "runs": 0, "first_index": [], "first_depth": [],
                "orders_affected": 0, "orders_total": 0, "depths": [],
            })
            slot["runs"] += 1
            if first_index is not None:
                slot["first_index"].append(first_index)
                slot["first_depth"].append(first_depth)
            slot["orders_affected"] += len(diverged_keys)
            slot["orders_total"] += len({c.key for c in w.commands}) + len(w.preexisting)
            slot["depths"].extend(per_key_depth)

    for slot in per.values():
        d = slot.pop("depths")
        slot["mean_commands_on_key_before_visible"] = sum(d) / len(d) if d else 0.0
        slot["min_commands_on_key_before_visible"] = min(d) if d else 0
        slot["share_of_orders_affected"] = (
            slot["orders_affected"] / slot["orders_total"] if slot["orders_total"] else 0.0
        )
        slot["mean_first_index"] = (
            sum(slot["first_index"]) / len(slot["first_index"]) if slot["first_index"] else None
        )

    needs_history = [k for k, v in per.items()
                     if v["min_commands_on_key_before_visible"] >= 3]
    rare = sorted(per.items(), key=lambda kv: kv[1]["share_of_orders_affected"])[:3]

    write("e6_manifest.json", {
        "config": {"seeds": SEEDS, "n_orders": N_ORDERS},
        "per_defect": dict(sorted(per.items())),
        "headline": {
            "defects": len(per),
            "needing_three_or_more_commands_on_one_key": sorted(needs_history),
            "n_needing_three_or_more": len(needs_history),
            "rarest": [{"defect": k, "share": v["share_of_orders_affected"]} for k, v in rare],
            "min_share_of_orders_affected": min(
                v["share_of_orders_affected"] for v in per.values()),
            "max_share_of_orders_affected": max(
                v["share_of_orders_affected"] for v in per.values()),
        },
    })


if __name__ == "__main__":
    main()
