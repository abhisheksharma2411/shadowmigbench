"""Check every number in the paper against the results files.

Run after every re-run and before every release. A figure that survives a
changed experiment is the failure this prevents.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
PAPER = ROOT / "paper" / "shadowmig.tex"


def load(name: str) -> dict | None:
    p = RESULTS / name
    return json.loads(p.read_text()) if p.exists() else None


def pct(x: float) -> float:
    return round(100 * x, 1)


def build_claims() -> list[tuple[str, object, object]]:
    e1, e2, e3 = load("e1_comparators.json"), load("e2_bound.json"), load("e3_read_order.json")
    e4, e5, e6 = load("e4_effects.json"), load("e5_sql.json"), load("e6_manifest.json")
    e7 = load("e7_overhead.json")
    e8 = load("e8_tolerance.json")
    e9 = load("e9_worked_instance.json")
    c: list[tuple[str, object, object]] = []

    if e1:
        t, w, i = e1["totals"], e1["workload"], e1["identity_check"]
        c.append(("commands per workload", 620, w["commands"]))
        c.append(("orders per workload", 200, w["orders"]))
        c.append(("pre-existing orders", 12, w["preexisting"]))
        c.append(("ground truth divergent orders", 1142, t["contract"]["truth"]))
        c.append(("raw diff reported", 8666, t["naive"]["reported"]))
        c.append(("raw diff false positives", 7524, t["naive"]["fp"]))
        c.append(("raw diff precision %", 13.2, pct(t["naive"]["precision"])))
        c.append(("abstraction reported", 8356, t["abstraction"]["reported"]))
        c.append(("abstraction false positives", 7214, t["abstraction"]["fp"]))
        c.append(("abstraction precision %", 13.7, pct(t["abstraction"]["precision"])))
        c.append(("contract reported", 1142, t["contract"]["reported"]))
        c.append(("contract false positives", 0, t["contract"]["fp"]))
        c.append(("contract precision %", 100.0, pct(t["contract"]["precision"])))
        c.append(("contract recall %", 100.0, pct(t["contract"]["recall"])))
        c.append(("raw diff false alarms per real one", 6.6,
                  round(t["naive"]["false_alarm_ratio"], 1)))
        c.append(("identity: raw diff false alarms", 566, i["naive_false_alarms"]))
        c.append(("identity: abstraction false alarms", 546, i["abstraction_false_alarms"]))
        c.append(("identity: contract false alarms", 0, i["contract_false_alarms"]))

    if e2:
        h = e2["headline"]
        c.append(("bounds swept", 10, len(e2["config"]["bounds"])))
        c.append(("correctness invariant to bound", True, h["correctness_invariant_to_bound"]))
        c.append(("distinct precisions across bounds", [1.0], h["distinct_precisions"]))
        c.append(("distinct recalls across bounds", [1.0], h["distinct_recalls"]))
        c.append(("false positives at any bound", 0, h["false_positives_at_any_bound"]))
        c.append(("lagging keys at bound 0", 4022, h["lagging_keys_at_zero"]))
        c.append(("lagging keys at largest bound", 0, h["lagging_keys_at_max"]))
        c.append(("largest bound swept", 100000, max(e2["config"]["bounds"])))

    if e3:
        h = e3["headline"]
        c.append(("false alarms, correct read order", 0, h["false_alarms_correct_order"]))
        c.append(("false alarms, stale read order", 1672, h["false_alarms_stale_reads"]))
        per = e3["per_candidate"]
        c.append(("stale reads false alarms per candidate", [418, 418, 418, 418],
                  sorted(v["stale_reads"] for v in per.values())))

    if e4:
        h = e4["headline"]
        c.append(("defect classes", 11, h["defects"]))
        c.append(("caught by state alone", 10, h["caught_by_state_alone"]))
        c.append(("caught by effect alone", 4, h["caught_by_effect_alone"]))
        c.append(("caught by emission alone", 1, h["caught_by_emission_alone"]))
        c.append(("caught by all three", 11, h["caught_by_all_three"]))
        c.append(("false alarms on correct candidates", 0,
                  h["false_alarms_on_correct_candidates"]))
        c.append(("invisible to state", ["emits_in_shadow"], h["invisible_to_state"]))
        c.append(("state-divergent but effect-equivalent", 6,
                  len(h["state_divergent_but_effect_equivalent"])))

    if e5 and e5.get("status") == "ok":
        cp, ap = e5["contract_parity"], e5["abstraction_parity"]
        c.append(("SQL parity verdicts compared", 1589, cp["compared"]))
        c.append(("SQL parity agreement", 1.0, cp["agreement"]))
        c.append(("SQL abstraction parity compared", 1589, ap["compared"]))
        c.append(("SQL abstraction parity agreement", 1.0, ap["agreement"]))
        c.append(("SQL mismatches", 0, len(e5["mismatches"])))

    e7 = load("e7_overhead.json")
    if e7:
        # Timings are machine-dependent, so what is asserted here are the
        # properties that hold on any machine, not the milliseconds the paper
        # quotes. Hard-coding those would make `make reproduce` fail on
        # hardware other than the one they were measured on, which is the
        # opposite of what a reproduction check is for.
        by = {r["orders"]: r for r in e7["comparison_cost"]}
        c.append(("overhead sizes measured", [200, 1000, 5000, 20000], sorted(by)))
        c.append(("contract cheaper than raw diff at every size", True,
                  all(r["contract_ms"] < r["naive_ms"] for r in e7["comparison_cost"])))
        c.append(("comparison cost grows with order count", True,
                  all(a["contract_ms"] <= b["contract_ms"]
                      for a, b in zip(e7["comparison_cost"], e7["comparison_cost"][1:]))))
        # Roughly linear in the number of orders: cost per order should not
        # change by more than a factor of three across two orders of magnitude.
        per_order = [r["contract_ms"] / r["orders"] for r in e7["comparison_cost"]]
        c.append(("cost per order is roughly flat", True,
                  max(per_order) / min(per_order) < 3.0))
        c.append(("running the candidate costs more than not", True,
                  e7["replay_cost"]["both_ms"] > e7["replay_cost"]["legacy_only_ms"]))
        c.append(("replay commands", 1550, e7["replay_cost"]["commands"]))

    if e6:
        h = e6["headline"]
        c.append(("defects needing 3+ commands on one key", 8, h["n_needing_three_or_more"]))
        c.append(("min share of orders affected %", 0.0,
                  pct(h["min_share_of_orders_affected"])))
        c.append(("max share of orders affected %", 41.8,
                  pct(h["max_share_of_orders_affected"])))
        depths = [v["min_commands_on_key_before_visible"] for v in e6["per_defect"].values()]
        c.append(("deepest defect needs commands", 4, max(depths)))
        pre = e6["per_defect"]["missing_initial_state"]["share_of_orders_affected"]
        c.append(("missing_initial_state share %", 5.7, pct(pre)))
    if e8:
        h = e8["headline"]
        c.append(("smallest blinding tolerance", 2, h["smallest_blinding_tolerance"]))
        c.append(("keys reported at that tolerance", 0, h["keys_reported_there"]))
        c.append(("orders wrong while nothing is reported", 180,
                  h["orders_wrong_while_nothing_is_reported"]))
        c.append(("signed drift of the shave", 240, h["signed_drift_there"]))
        c.append(("signed drift of honest rounding", 36, h["signed_drift_noise"]))
        c.append(("absolute deviation, shave", 240, h["absolute_deviation_shave"]))
        c.append(("absolute deviation, rounding", 240, h["absolute_deviation_noise"]))
        c.append(("the aggregate bound catches every shave", True,
                  h["aggregate_catches_every_shave"]))
        c.append(("the aggregate bound spares honest rounding", True,
                  h["aggregate_never_fires_on_honest_rounding"]))

    if e9:
        h = e9["headline"]
        c.append(("worked instance authorised", 499.0, h["authorized_dollars"]))
        c.append(("worked instance part capture", 249.5, h["part_dollars"]))
        c.append(("reference captured", 499.0, h["reference_captured_dollars"]))
        c.append(("candidate captured", 249.5, h["candidate_captured_dollars"]))
        c.append(("reference fee", 14.48, h["reference_fee_dollars"]))
        c.append(("candidate fee", 7.24, h["candidate_fee_dollars"]))
        c.append(("fee if charged on the total", 14.47,
                  h["fee_if_charged_on_the_total"]))
        c.append(("unrounded fee on one part", 7.2355,
                  round(h["unrounded_fee_on_a_part"], 4)))
        c.append(("fee basis points", 290, h["fee_basis_points"]))
        c.append(("reference status", "captured", h["reference_status"]))
        c.append(("candidate status", "part_captured", h["candidate_status"]))

    if e8 and e8.get("by_order_count"):
        h = e8["headline"]
        by = {(r["orders"], r["candidate"]): r for r in e8["by_order_count"]}
        c.append(("shave signed drift at 50 orders", 60,
                  by[(50, "shaves_within_tolerance")]["signed_fees"]))
        c.append(("shave signed drift at 400 orders", 480,
                  by[(400, "shaves_within_tolerance")]["signed_fees"]))
        c.append(("overcharge is equal and opposite at 400", -480,
                  by[(400, "overcharges_within_tolerance")]["signed_fees"]))
        c.append(("rounding signed drift at 400 orders", -42,
                  by[(400, "rounds_both_ways")]["signed_fees"]))
        c.append(("rounding absolute deviation at 400 orders", 480,
                  by[(400, "rounds_both_ways")]["absolute_fees"]))
        c.append(("the bound fires from this period size", 100,
                  h["smallest_period_where_the_bound_fires"]))
        c.append(("the longest period that escapes it", 50,
                  h["shortest_period_that_escapes"]))
        c.append(("both directions caught above the threshold", True,
                  h["aggregate_catches_both_directions_above_the_threshold"]))
        c.append(("honest rounding spared at every size", True,
                  h["aggregate_spares_rounding_at_every_size"]))

    if e4:
        sink = e4["per_candidate"]["emits_in_shadow"]
        c.append(("effects the unstubbed sink sent, all runs", 1020,
                  sink["emitted"]))
        c.append(("runs it sent them over", 3, sink["runs"]))
        c.append(("effects per run", 340, sink["emitted"] // sink["runs"]))
        c.append(("its state comparison stayed clean", 0, sink["state"]))

    if e7:
        h = e7["headline"]
        # A ratio of two timings on one machine. The paper says "roughly half"
        # and the check allows the range that phrase covers, because asserting
        # the third decimal made the suite fail on a re-run that changed no
        # code.
        c.append(("the contract costs roughly half the raw diff", True,
                  0.35 <= h["contract_vs_naive_at_20k"] <= 0.65))
        rc = e7["replay_cost"]
        c.append(("shadow replay roughly doubles the cost", True,
                  1.5 <= rc["both_ms"] / rc["legacy_only_ms"] <= 2.6))
        c.append(("commands replayed", 1550, rc["commands"]))

    return c


def main() -> int:
    claims = build_claims()
    if not claims:
        print("no results files found; run the experiments first")
        return 1

    bad = []
    for desc, stated, computed in claims:
        if isinstance(stated, float) and isinstance(computed, (int, float)):
            ok = abs(float(stated) - float(computed)) <= 0.051
        else:
            ok = stated == computed
        if not ok:
            bad.append((desc, stated, computed))

    print(f"checked {len(claims)} numeric claims against results/")
    for desc, stated, computed in bad:
        print(f"  MISMATCH  {desc}: paper says {stated!r}, results give {computed!r}")

    text = PAPER.read_text() if PAPER.exists() else ""
    leftovers = [m for m in re.findall(r"[A-Z\\_]*PLACEHOLDER[A-Z\\_]*", text)
                 if m.replace("\\", "") != "ZENODO_DOI_PLACEHOLDER"]
    if leftovers:
        print(f"  LEFTOVER placeholders: {sorted(set(leftovers))}")

    if not bad and not leftovers:
        print("all claims verified")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
