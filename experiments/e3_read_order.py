"""E3 -- reading progress and state separately while both sides advance.

A checker that reads each side's progress and state in separate reads pairs
a state with a position the state may not reflect. v1.0.0 argued that reading
progress first, then state, is sufficient, and measured it with only the
candidate advancing between the reads. Here both sides keep applying the log
between the two reads, for a read gap ``delta``.

Protocols compared, at every comparison instant ``t``:

``progress_then_state``      positions of both sides at ``t``; both advance;
                             states of both sides at ``t + delta``.
``state_then_progress``      states at ``t``; both advance; positions at
                             ``t + delta``.
``progress_then_state_candidate_only``
                             v1.0.0's set-up: as the first, but only the
                             candidate advances between the reads.
``atomic_legacy_first``      an atomic (state, position) snapshot of the
                             legacy at ``t``; both advance; an atomic snapshot
                             of the candidate at ``t + delta``.
``atomic_candidate_first``   the same with the candidate read first.

In the atomic protocols the two sides are read at different times, as they
would be with independent stores; what keeps them sound is that each state
carries its own position, so the aligned test compares like with like.

Every decided verdict (EQUIVALENT or DIVERGENT) claims both sides were at one
position ``p`` on the key. A DIVERGENT verdict is a false divergence when the
reference and the candidate, replayed from scratch over the log prefix ending
at ``p``, agree on that key (:func:`shadowmig.runner.position_oracle`); an
EQUIVALENT verdict is a false equivalence when they disagree. For the
reference and the three benign candidates every DIVERGENT verdict is false by
construction. Each candidate is run once per seed.
"""

from __future__ import annotations

from _common import ledger_contract, write

from shadowmig.candidates import BENIGN, DEFECT_CLASS, DEFECTIVE
from shadowmig.model import Replica, Snapshot, Verdict
from shadowmig.runner import DEFAULT_LAG, SLOW_LAG, check_instants, position_oracle, seed
from shadowmig.service import LegacyLedger
from shadowmig.shadow import classify
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 150
CADENCE = 200
BOUND = 400
DELTAS = (50, 150)
PROTOCOLS = ("progress_then_state", "state_then_progress",
             "progress_then_state_candidate_only",
             "atomic_legacy_first", "atomic_candidate_first")


class _Sides:
    """The two replicas and how far each has consumed the log."""

    def __init__(self, workload, cls, lag):
        self.cmds, self.lag = workload.commands, lag
        li, ci = LegacyLedger(), cls(shadow=True)
        seed(li, workload.preexisting)
        seed(ci, workload.preexisting)
        self.legacy, self.candidate = Replica(li), Replica(ci)
        self.li = self.ci = 0

    def advance_legacy(self, until):
        while self.li < len(self.cmds) and self.cmds[self.li].at <= until:
            self.legacy.apply(self.cmds[self.li])
            self.li += 1

    def advance_candidate(self, until):
        while self.ci < len(self.cmds) and self.cmds[self.ci].at + self.lag <= until:
            c = self.cmds[self.ci]
            self.candidate.apply(c, arrived=c.at)
            self.ci += 1

    def advance(self, until):
        self.advance_legacy(until)
        self.advance_candidate(until)


def _pair(state: Snapshot, progress: Snapshot) -> Snapshot:
    """What a checker holds after separate reads: one read's state, another's positions."""
    return Snapshot(observable_=state.observable(), position=progress.position,
                    arrivals=progress.arrivals, taken_at=progress.taken_at)


def run(workload, cls, ct, protocol: str, delta: int) -> list[tuple[str, int, bool]]:
    """(key, claimed position, divergent?) for every decided verdict in the run."""
    lag = SLOW_LAG if cls.name == "slow_but_correct" else DEFAULT_LAG
    s = _Sides(workload, cls, lag)
    claims: list[tuple[str, int]] = []
    for t in check_instants(workload, CADENCE):
        s.advance(t)
        later = t + delta
        if protocol == "progress_then_state":
            pl, pc = s.legacy.snapshot(t), s.candidate.snapshot(t)
            s.advance(later)
            sl, sc = s.legacy.snapshot(later), s.candidate.snapshot(later)
            snap_l, snap_c, at = _pair(sl, pl), _pair(sc, pc), later
        elif protocol == "state_then_progress":
            sl, sc = s.legacy.snapshot(t), s.candidate.snapshot(t)
            s.advance(later)
            pl, pc = s.legacy.snapshot(later), s.candidate.snapshot(later)
            snap_l, snap_c, at = _pair(sl, pl), _pair(sc, pc), later
        elif protocol == "progress_then_state_candidate_only":
            pl, pc = s.legacy.snapshot(t), s.candidate.snapshot(t)
            s.advance_candidate(later)
            sl, sc = s.legacy.snapshot(later), s.candidate.snapshot(later)
            snap_l, snap_c, at = _pair(sl, pl), _pair(sc, pc), later
        elif protocol == "atomic_legacy_first":
            snap_l = s.legacy.snapshot(t)
            s.advance(later)
            snap_c, at = s.candidate.snapshot(later), later
        elif protocol == "atomic_candidate_first":
            snap_c = s.candidate.snapshot(t)
            s.advance(later)
            snap_l, at = s.legacy.snapshot(later), later
        else:
            raise ValueError(protocol)
        for key, (verdict, detail) in classify(snap_l, snap_c, ct, at).items():
            if verdict in (Verdict.DIVERGENT, Verdict.EQUIVALENT):
                claims.append((key, detail["legacy_position"],
                               verdict is Verdict.DIVERGENT))
    return claims


def main() -> None:
    ct = ledger_contract(BOUND)
    correct = (LegacyLedger,) + BENIGN
    rows = []
    for delta in DELTAS:
        for protocol in PROTOCOLS:
            agg = {"protocol": protocol, "delta": delta,
                   "false_divergent_correct": 0, "false_keys_correct": 0,
                   "false_divergent_defective": 0,
                   "true_divergent_defective": 0,
                   "false_equivalent_defective": 0, "per_candidate": {}}
            for seed_ in SEEDS:
                w = build_workload(n_orders=N_ORDERS, seed=seed_)
                for cls in correct + DEFECTIVE:
                    oracle = position_oracle(w, cls, ct)
                    claims = run(w, cls, ct, protocol, delta)
                    div = [(k, p) for k, p, d in claims if d]
                    eqv = [(k, p) for k, p, d in claims if not d]
                    false = [c for c in div if not oracle.get(c, False)]
                    false_eq = [c for c in eqv if oracle.get(c, False)]
                    true = len(div) - len(false)
                    pc = agg["per_candidate"].setdefault(
                        cls.name, {"false": 0, "true": 0, "false_equivalent": 0, "runs": 0})
                    pc["runs"] += 1
                    pc["false"] += len(false)
                    pc["true"] += true
                    pc["false_equivalent"] += len(false_eq)
                    if cls in correct:
                        agg["false_divergent_correct"] += len(false)
                        agg["false_keys_correct"] += len({k for k, _ in false})
                    elif cls.name in DEFECT_CLASS:
                        agg["false_divergent_defective"] += len(false)
                        agg["true_divergent_defective"] += true
                        agg["false_equivalent_defective"] += len(false_eq)
            rows.append(agg)

    def get(protocol, delta, field):
        return next(r[field] for r in rows
                    if r["protocol"] == protocol and r["delta"] == delta)

    d0 = DELTAS[0]
    write("e3_read_order.json", {
        "config": {"seeds": list(SEEDS), "n_orders": N_ORDERS, "lag": DEFAULT_LAG,
                   "slow_lag": SLOW_LAG, "cadence": CADENCE, "convergence_bound": BOUND,
                   "deltas": list(DELTAS), "protocols": list(PROTOCOLS),
                   "unit": "DIVERGENT verdict on one key at one comparison"},
        "rows": rows,
        "headline": {
            "delta": d0,
            "false_progress_then_state": get("progress_then_state", d0, "false_divergent_correct"),
            "false_state_then_progress": get("state_then_progress", d0, "false_divergent_correct"),
            "false_candidate_only": get("progress_then_state_candidate_only", d0,
                                        "false_divergent_correct"),
            "false_atomic_legacy_first": get("atomic_legacy_first", d0, "false_divergent_correct"),
            "false_atomic_candidate_first": get("atomic_candidate_first", d0,
                                                "false_divergent_correct"),
            "atomic_false_anywhere": sum(
                r["false_divergent_correct"] + r["false_divergent_defective"]
                for r in rows if r["protocol"].startswith("atomic")),
            "atomic_true_divergent_defective": get("atomic_legacy_first", d0,
                                                   "true_divergent_defective"),
            "atomic_false_equivalent_anywhere": sum(
                r["false_equivalent_defective"] for r in rows
                if r["protocol"].startswith("atomic")),
            "false_equivalent_progress_then_state": get(
                "progress_then_state", d0, "false_equivalent_defective"),
            "false_equivalent_state_then_progress": get(
                "state_then_progress", d0, "false_equivalent_defective"),
        },
    })


if __name__ == "__main__":
    main()
