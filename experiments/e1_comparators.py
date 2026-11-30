"""E1 -- three comparators on the same shadow runs, against a prefix oracle.

``naive``        raw concrete state, no abstraction, no progress rule
``abstraction``  the declared observable, still no progress rule
``contract``     the declared observable, decided only at aligned positions

Evaluation unit: one observation per (comparison instant, business key).
Ground truth for an observation is whether the reference and the candidate,
replayed from scratch over the log prefix the legacy had consumed at that
instant, disagree on that key under the contract's declarations
(:func:`shadowmig.runner.prefix_oracle`). It does not use the checker.

The corpus is the reference run against itself plus fourteen candidates:
eleven defective, three benign. The reconvergence probe is reported
separately, under this oracle and under the final-state oracle v1.0.0 used.
"""

from __future__ import annotations

from _common import ledger_contract, ratio, write

from shadowmig.candidates import ALL, BENIGN_CLASS, DEFECT_CLASS, ORACLE_PROBES
from shadowmig.runner import run_shadow, score
from shadowmig.service import LegacyLedger
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 200
BOUND = 400
COMPARATORS = ("naive", "abstraction", "contract")
COUNTS = ("reported", "tp", "fp", "fn", "keys_reported", "keys_with_false_report",
          "truth_keys", "truth_keys_detected", "fp_aligned")
CONTRACT_EXTRA = ("observations", "aligned", "aligned_truth", "aligned_detected",
                  "abstained", "abstained_on_truth", "lagging_observations",
                  "candidate_ahead")


def _finish(m: dict) -> dict:
    m["precision"] = ratio(m["tp"], m["tp"] + m["fp"])
    m["recall"] = ratio(m["tp"], m["tp"] + m["fn"])
    m["key_precision"] = ratio(m["keys_reported"] - m["keys_with_false_report"],
                               m["keys_reported"])
    m["key_recall"] = ratio(m["truth_keys_detected"], m["truth_keys"])
    return m


def _empty() -> dict:
    out = {c: {k: 0 for k in COUNTS} for c in COMPARATORS}
    out["contract"].update({k: 0 for k in CONTRACT_EXTRA})
    return out


def _add(acc: dict, s: dict) -> None:
    for c in COMPARATORS:
        for k in acc[c]:
            acc[c][k] += s[c][k]


def main() -> None:
    ct = ledger_contract(BOUND)
    per_candidate: dict[str, dict] = {}
    totals = _empty()
    probe: dict[str, dict] = {}

    for seed in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed)
        for cls in (LegacyLedger,) + ALL + ORACLE_PROBES:
            r = run_shadow(w, cls, ct)
            s = score(r)
            reported_keys = r.contract.keys_reported
            final = r.final_state_divergent
            if cls in ORACLE_PROBES:
                p = probe.setdefault(cls.name, {
                    "runs": 0, "prefix_oracle": _empty(),
                    "final_state_oracle": {"truth_keys": 0, "keys_reported": 0,
                                           "reported_keys_not_in_truth": 0}})
                p["runs"] += 1
                _add(p["prefix_oracle"], s)
                f = p["final_state_oracle"]
                f["truth_keys"] += len(final)
                f["keys_reported"] += len(reported_keys)
                f["reported_keys_not_in_truth"] += len(reported_keys - final)
                continue
            slot = per_candidate.setdefault(cls.name, {
                "class": (DEFECT_CLASS.get(cls.name) or BENIGN_CLASS.get(cls.name)
                          or "reference"),
                "is_defective": cls.name in DEFECT_CLASS,
                "runs": 0, "metrics": _empty(),
                "final_state_truth_keys": 0,
                "contract_keys_not_in_final_state_truth": 0,
            })
            slot["runs"] += 1
            _add(slot["metrics"], s)
            _add(totals, s)
            slot["final_state_truth_keys"] += len(final)
            slot["contract_keys_not_in_final_state_truth"] += len(reported_keys - final)

    for c in COMPARATORS:
        _finish(totals[c])
        for slot in per_candidate.values():
            _finish(slot["metrics"][c])
        for p in probe.values():
            _finish(p["prefix_oracle"][c])
    t = totals["contract"]
    t["aligned_recall"] = ratio(t["aligned_detected"], t["aligned_truth"])
    for p in probe.values():
        pc = p["prefix_oracle"]["contract"]
        pc["aligned_recall"] = ratio(pc["aligned_detected"], pc["aligned_truth"])

    identity = per_candidate["legacy"]["metrics"]
    w0 = build_workload(n_orders=N_ORDERS, seed=SEEDS[0])
    write("e1_comparators.json", {
        "config": {"seeds": list(SEEDS), "n_orders": N_ORDERS,
                   "convergence_bound": BOUND, "contract": ct.as_dict(),
                   "corpus": {"reference": 1, "defective": len(DEFECT_CLASS),
                              "benign": len(BENIGN_CLASS)},
                   "unit": "observation = (comparison instant, business key)",
                   "oracle": "prefix replay of reference and candidate over the "
                             "log prefix the legacy had consumed"},
        "workload": w0.stats(),
        "workloads": {str(s): build_workload(n_orders=N_ORDERS, seed=s).stats()
                      for s in SEEDS},
        "totals": totals,
        "per_candidate": dict(sorted(per_candidate.items())),
        "identity_check": {
            "note": "candidate is the reference; every report is a false alarm",
            "naive_false_alarms": identity["naive"]["fp"],
            "abstraction_false_alarms": identity["abstraction"]["fp"],
            "contract_false_alarms": identity["contract"]["fp"],
            "naive_keys": identity["naive"]["keys_reported"],
            "abstraction_keys": identity["abstraction"]["keys_reported"],
            "contract_keys": identity["contract"]["keys_reported"],
        },
        "oracle_probe": probe,
        "oracle_comparison": {
            "truth_keys_prefix": sum(v["metrics"]["contract"]["truth_keys"]
                                     for v in per_candidate.values()),
            "truth_keys_final_state": sum(v["final_state_truth_keys"]
                                          for v in per_candidate.values()),
            "candidates_with_transient_truth_keys": sorted(
                k for k, v in per_candidate.items()
                if v["metrics"]["contract"]["truth_keys"] > v["final_state_truth_keys"]),
            "contract_keys_a_final_state_oracle_would_call_false": sum(
                v["contract_keys_not_in_final_state_truth"]
                for v in per_candidate.values()),
        },
    })


if __name__ == "__main__":
    main()
