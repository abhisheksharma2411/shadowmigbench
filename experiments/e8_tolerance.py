"""E8 -- what a per-record tolerance leaves open.

Every other experiment here measures false alarms, and the contract does well
on them. This one measures the other error, on the one class the contract does
not merely detect poorly but declares itself unable to detect.

A migration contract lets a field be compared with a tolerance, and the
declaration is sensible: two implementations may round a fee differently, and
failing a migration over a cent helps nobody. It is also an allowance made one
comparison at a time with no aggregate counterpart. A candidate short by
exactly the tolerance on every order is inside the allowance at every
comparison and short by the tolerance times the order count in total.

Two candidates and the difference between them is the whole experiment.
``shaves_within_tolerance`` takes a cent off every capture, always the same
way. ``rounds_both_ways`` is off by a cent in either direction depending on the
business key, which is the case the tolerance exists for. A per-record check
cannot tell them apart and must not: both are inside the allowance everywhere.

The fix is an aggregate bound on the summed *signed* difference. Genuine
rounding goes both ways and cancels; a systematic shave does not. To show the
sign is what does the work, the absolute deviation is reported beside it --
identical for the two candidates, so a check on total deviation would fail both
or neither.

"Wrong" here means the final books: keys whose observable differs, compared
exactly (no tolerance), after the whole log has been applied to both sides.
That is the quantity a per-record tolerance hides, so it is stated as such
rather than borrowed from E1's prefix oracle.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import (RoundsBothWays, ShavesWithinTolerance,
                                  TOLERANCE_PROBES)
from shadowmig.model import MigrationContract
from shadowmig.runner import run_shadow
from shadowmig.shadow import aggregate_drift
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 200
#: The aggregate bound is a fixed number of minor units, so whether it fires
#: depends on how many orders the period holds. Sweeping the count says where
#: the bound stops working rather than leaving it to be assumed.
ORDER_COUNTS = (50, 100, 200, 400)
BOUND = 400
TOLERANCES = (0, 1, 2, 5, 10)
#: The per-record tolerance used while the period length is swept.
VOLUME_TOLERANCE = 5
#: The aggregate allowance, in minor units. Set well above the cancelling
#: drift of honest rounding and well below a systematic shave, which is the
#: gap the experiment is measuring.
AGGREGATE_BOUND = 100


def contract(tolerance: int, *, aggregate: bool) -> MigrationContract:
    return MigrationContract(
        name=f"ledger-v2-tol{tolerance}",
        convergence_bound=BOUND,
        nondeterministic_fields=frozenset({"internal_id"}),
        tolerances={"fees": tolerance, "net": tolerance},
        aggregate_bounds=({"fees": AGGREGATE_BOUND, "net": AGGREGATE_BOUND}
                          if aggregate else {}),
        candidate_may_emit=False,
    )


def wrong_in_final_books(r) -> set[str]:
    """Keys whose final observables differ with no tolerance applied."""
    exact = MigrationContract(name="exact",
                              nondeterministic_fields=frozenset({"internal_id"}))
    ol, oc = r.final_legacy.observable(), r.final_candidate.observable()
    return {k for k in ol.keys() | oc.keys()
            if exact.differing_fields(ol.values.get(k), oc.values.get(k))}


def main() -> None:
    ShavesWithinTolerance.shave = 1
    rows = []
    volume = []
    for seed in SEEDS:
        workload = build_workload(seed=seed, n_orders=N_ORDERS)
        for cls in TOLERANCE_PROBES:
            for tol in TOLERANCES:
                ct = contract(tol, aggregate=True)
                r = run_shadow(workload, cls, ct)
                drift = aggregate_drift(r.final_legacy, r.final_candidate, ct)
                wrong = wrong_in_final_books(r)
                rows.append({
                    "seed": seed, "candidate": cls.name, "tolerance": tol,
                    "keys_reported": len(r.contract.keys_reported),
                    "wrong_in_final_books": len(wrong),
                    "missed": len(wrong - r.contract.keys_reported),
                    "signed_fees": drift["signed"]["fees"],
                    "absolute_fees": drift["absolute"]["fees"],
                    "aggregate_breached": drift["breached"],
                })

    # How the aggregate bound behaves as the period grows. A systematic drift
    # accumulates with the order count and honest rounding does not, so the
    # gap between the two should widen; if it did not, the bound would only
    # work at the one size we happened to test.
    for n in ORDER_COUNTS:
        workload = build_workload(seed=SEEDS[0], n_orders=n)
        ct = contract(VOLUME_TOLERANCE, aggregate=True)
        for cls in TOLERANCE_PROBES:
            r = run_shadow(workload, cls, ct)
            drift = aggregate_drift(r.final_legacy, r.final_candidate, ct)
            volume.append({
                "orders": n, "candidate": cls.name,
                "signed_fees": drift["signed"]["fees"],
                "absolute_fees": drift["absolute"]["fees"],
                "keys_reported": len(r.contract.keys_reported),
                "aggregate_breached": drift["breached"],
            })

    def pick(candidate: str, tol: int) -> list[dict]:
        return [r for r in rows if r["candidate"] == candidate
                and r["tolerance"] == tol]

    shave = {t: pick("shaves_within_tolerance", t) for t in TOLERANCES}
    noise = {t: pick("rounds_both_ways", t) for t in TOLERANCES}

    per_record_blind = sorted(
        t for t in TOLERANCES if all(r["keys_reported"] == 0 for r in shave[t]))
    smallest_blind = per_record_blind[0] if per_record_blind else None

    caught_by_aggregate = (
        all(r["aggregate_breached"] for t in TOLERANCES for r in shave[t])
        if TOLERANCES else False)
    control_never_breaches = not any(
        r["aggregate_breached"] for t in TOLERANCES for r in noise[t])

    at_blind = shave[smallest_blind] if smallest_blind is not None else []
    noise_at_blind = noise[smallest_blind] if smallest_blind is not None else []

    write("e8_tolerance.json", {
        "config": {"seeds": list(SEEDS), "n_orders": N_ORDERS,
                   "tolerances": list(TOLERANCES),
                   "aggregate_bound": AGGREGATE_BOUND,
                   "volume_tolerance": VOLUME_TOLERANCE,
                   "order_counts": list(ORDER_COUNTS),
                   "shave": ShavesWithinTolerance.shave},
        "rows": rows,
        "by_order_count": volume,
        "headline": {
            "tolerances_where_the_per_record_check_sees_nothing": per_record_blind,
            "smallest_blinding_tolerance": smallest_blind,
            "orders_wrong_while_nothing_is_reported": (
                max((r["wrong_in_final_books"] for r in at_blind), default=0)),
            "keys_reported_there": max((r["keys_reported"] for r in at_blind),
                                       default=None),
            "signed_drift_there": max((r["signed_fees"] for r in at_blind),
                                      default=None),
            "aggregate_catches_every_shave": caught_by_aggregate,
            "aggregate_never_fires_on_honest_rounding": control_never_breaches,
            "absolute_deviation_shave": max(
                (r["absolute_fees"] for r in at_blind), default=None),
            "absolute_deviation_noise": max(
                (r["absolute_fees"] for r in noise_at_blind), default=None),
            "signed_drift_noise": max(
                (abs(r["signed_fees"]) for r in noise_at_blind), default=None),
            "note": ("the absolute deviations are comparable and the signed "
                     "drifts are not, which is why the aggregate bound is on "
                     "the signed sum"),
            "drift_is_signed_by_direction": {
                r["candidate"]: r["signed_fees"] for r in volume
                if r["orders"] == max(ORDER_COUNTS)},
            # Only where the period is large enough for the drift to reach a
            # fixed bound. Shorter periods escape it; that is the limit of
            # this fix, reported as `shortest_period_that_escapes`.
            "aggregate_catches_both_directions_above_the_threshold": all(
                r["aggregate_breached"] for r in volume
                if r["candidate"].endswith("_within_tolerance")
                and r["orders"] >= min((v["orders"] for v in volume
                                        if v["candidate"] == "shaves_within_tolerance"
                                        and v["aggregate_breached"]), default=0)),
            "aggregate_misses_a_short_period": any(
                not r["aggregate_breached"] for r in volume
                if r["candidate"].endswith("_within_tolerance")),
            "shortest_period_that_escapes": max(
                (r["orders"] for r in volume
                 if r["candidate"].endswith("_within_tolerance")
                 and not r["aggregate_breached"]), default=None),
            "aggregate_spares_rounding_at_every_size": not any(
                r["aggregate_breached"] for r in volume
                if r["candidate"] == "rounds_both_ways"),
            "smallest_period_where_the_bound_fires": min(
                (r["orders"] for r in volume
                 if r["candidate"] == "shaves_within_tolerance"
                 and r["aggregate_breached"]), default=None),
        },
    })


if __name__ == "__main__":
    main()
