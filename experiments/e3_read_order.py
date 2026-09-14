"""E3 -- the read ordering is a correctness detail, not a convenience.

The catch-up test asks whether the candidate has applied everything the legacy
has for a key. An application answering that question reads two things: how far
each side has progressed, and what each side's state is. Those reads are not
simultaneous, and the order decides whether the check is sound.

Read progress *first*, then state, and any command counted in progress is
already reflected in the state that follows it: the test is conservative and
may only under-report catching up, which costs a little latency.

Read state first and progress after, and progress can include commands the
state snapshot predates. A key then looks caught up while the state in hand is
stale, and the checker reports a divergence that is not one -- the single
direction of error the whole contract exists to prevent.

This measures the cost of getting it backwards, on runs where the candidate is
correct and every report is therefore a false alarm.
"""

from __future__ import annotations

from _common import write

from shadowmig.candidates import BENIGN
from shadowmig.model import MigrationContract, Verdict
from shadowmig.service import Account, LegacyLedger
from shadowmig.shadow import contract_check
from shadowmig.workload import build_workload

SEEDS = (1, 2, 3)
N_ORDERS = 150
LAG = 120
CADENCE = 200
BOUND = 400


class _Snapshot:
    """An immutable view of one implementation, so a stale read is really stale."""

    def __init__(self, observable):
        self._observable = observable

    def observable(self):
        return self._observable


def _frozen(ledger) -> _Snapshot:
    from shadowmig.model import Observable

    return _Snapshot(Observable({k: dict(v) for k, v in ledger.observable().values.items()}))


def run(workload, cls, contract, *, stale_reads: bool):
    """Replay, taking the progress reading before or after the state snapshot.

    ``stale_reads`` models the wrong order: progress is read after the state,
    so it can vouch for commands the state does not yet include.
    """
    legacy, candidate = LegacyLedger(), cls()
    for order, values in workload.preexisting.items():
        legacy.accounts[order] = Account(order=order, **values)
        candidate.accounts[order] = Account(order=order, **values)

    cmds = workload.commands
    li = ci = 0
    now = 0
    reported: set[str] = set()
    legacy_progress: dict[str, int] = {}
    candidate_progress: dict[str, int] = {}

    while now <= workload.horizon:
        while li < len(cmds) and cmds[li].at <= now:
            legacy.apply(cmds[li])
            legacy_progress[cmds[li].key] = cmds[li].at
            li += 1

        if stale_reads:
            # The wrong order: take the state snapshot first, let the candidate
            # advance, then read progress. A real snapshot is needed here, not a
            # reference to the live object -- the first version of this
            # experiment aliased the candidate and found no hazard because
            # nothing was ever actually stale.
            snap_l = _frozen(legacy)
            snap_c = _frozen(candidate)
            while ci < len(cmds) and cmds[ci].at + LAG <= now:
                candidate.apply(cmds[ci])
                candidate_progress[cmds[ci].key] = cmds[ci].at
                ci += 1
            # Progress now vouches for commands the snapshot above predates.
            outstanding = {k: v for k, v in legacy_progress.items()
                           if candidate_progress.get(k, -1) < v}
        else:
            # Progress first, then state.
            while ci < len(cmds) and cmds[ci].at + LAG <= now:
                candidate.apply(cmds[ci])
                candidate_progress[cmds[ci].key] = cmds[ci].at
                ci += 1
            outstanding = {k: v for k, v in legacy_progress.items()
                           if candidate_progress.get(k, -1) < v}
            snap_l, snap_c = _frozen(legacy), _frozen(candidate)

        for d in contract_check(snap_l, snap_c, contract, now,
                                outstanding=outstanding):
            if d.verdict is Verdict.DIVERGENT:
                reported.add(d.key)
        now += CADENCE

    while ci < len(cmds):
        candidate.apply(cmds[ci])
        ci += 1
    # Ground truth has to honour the same declarations the checker does. The
    # first version of this line did not filter the fields the contract
    # permits to differ, so a candidate that stamps its own identifiers had
    # every key counted as genuinely divergent -- which made its false alarms
    # vanish into a ground truth that was wrong.
    final = legacy.observable().diff(candidate.observable())
    truth = {
        key for key, detail in final.items()
        if not detail.get("fields")
        or any(contract.comparable(f) for f in detail["fields"])
    }
    return reported, truth


def main() -> None:
    ct = MigrationContract("ledger-v2", convergence_bound=BOUND,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           candidate_may_emit=True)
    out = {"correct_order": {"false_alarms": 0, "missed": 0},
           "stale_reads": {"false_alarms": 0, "missed": 0}}
    per_candidate: dict[str, dict] = {}

    for seed in SEEDS:
        w = build_workload(n_orders=N_ORDERS, seed=seed)
        # Only candidates that are correct: every report is a false alarm.
        for cls in (LegacyLedger,) + BENIGN:
            for label, stale in (("correct_order", False), ("stale_reads", True)):
                reported, truth = run(w, cls, ct, stale_reads=stale)
                fp = len(reported - truth)
                fn = len(truth - reported)
                out[label]["false_alarms"] += fp
                out[label]["missed"] += fn
                slot = per_candidate.setdefault(cls.name, {})
                slot[label] = slot.get(label, 0) + fp

    write("e3_read_order.json", {
        "config": {"seeds": SEEDS, "n_orders": N_ORDERS, "lag": LAG,
                   "cadence": CADENCE, "convergence_bound": BOUND,
                   "candidates": "correct implementations only, so every report is a false alarm"},
        "totals": out,
        "per_candidate": dict(sorted(per_candidate.items())),
        "headline": {
            "false_alarms_correct_order": out["correct_order"]["false_alarms"],
            "false_alarms_stale_reads": out["stale_reads"]["false_alarms"],
        },
    })


if __name__ == "__main__":
    main()
