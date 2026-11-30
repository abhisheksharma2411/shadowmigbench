"""Drive both implementations over one workload and compare as it goes.

The candidate trails the legacy by a fixed lag, as a shadow that consumes a
change feed or a replica does. Comparisons are taken on a fixed cadence while
the log is still being applied, so each comparison can catch the candidate
part-way through an order.

At each comparison instant both sides are snapshotted (state and per-key
positions together, see :class:`shadowmig.model.Replica`) and every business
key either side holds becomes one *observation*: ``(instant, key)``. The three
state comparators are run on the same observations.

Ground truth is computed separately by :func:`prefix_oracle`. It replays from
scratch and does not use positions, lag, snapshots or the verdict rule. It
does use the same candidate classes and the same declarations (fields that may
differ, tolerances), compared by its own function :func:`oracle_differs`
rather than the checker's, so a bug in the checker's field comparison is not
silently shared. Under assumptions A1-A5 the contract must agree with it at
every aligned observation; that agreement is a check on the implementation,
not an independent measurement of detection power.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .candidates import SlowButCorrect
from .model import MigrationContract, Millis, Replica, Verdict
from .service import Account, LegacyLedger
from .shadow import (
    Divergence,
    Report,
    abstraction_only,
    aligned_effect_check,
    classify,
    effect_check,
    emission_check,
    naive_diff,
)
from .workload import Workload

#: How far the candidate trails by default, in the workload's own ticks.
DEFAULT_LAG = 120
#: Lag for the candidate that is correct but slow.
SLOW_LAG = 600
#: How often a comparison is taken.
DEFAULT_CADENCE = 200


@dataclass(frozen=True, slots=True)
class Observation:
    """One key at one comparison instant, and what each comparator said."""

    at: Millis
    key: str
    legacy_position: int
    candidate_position: int
    naive: bool
    abstraction: bool
    verdict: Verdict
    #: Intended emissions differ at an aligned position on this key.
    effect: bool
    #: Ground truth: whether the reference and the candidate, replayed from
    #: scratch over the log prefix the legacy had consumed at ``at``, disagree
    #: on ``key`` under the contract.
    truth: bool

    @property
    def aligned(self) -> bool:
        return self.legacy_position == self.candidate_position


@dataclass
class RunResult:
    """Everything one (workload, candidate) run produced."""

    candidate: str
    naive: Report
    abstraction: Report
    contract: Report
    effects: Report
    emitted: Report
    observations: list[Observation] = field(default_factory=list)
    #: Reports by the raw diff on entries that are not business keys (a
    #: candidate with its own storage layout). Each is a false alarm.
    naive_non_business: int = 0
    #: Keys whose observables differ after the whole log has been applied:
    #: the v1.0.0 ground truth, kept only to compare the two oracles.
    final_state_divergent: set[str] = field(default_factory=set)
    lag: Millis = DEFAULT_LAG
    cadence: Millis = DEFAULT_CADENCE
    final_legacy: Any = None
    final_candidate: Any = None

    @property
    def truth_keys(self) -> set[str]:
        return {o.key for o in self.observations if o.truth}

    def as_dict(self) -> dict:
        return {
            "candidate": self.candidate, "lag": self.lag, "cadence": self.cadence,
            "observations": len(self.observations),
            "naive": self.naive.as_dict(), "abstraction": self.abstraction.as_dict(),
            "contract": self.contract.as_dict(), "effects": self.effects.as_dict(),
            "emitted": self.emitted.as_dict(),
        }


def seed(ledger, preexisting: dict[str, dict]) -> None:
    """Carry the pre-cutover accounts into an implementation.

    ``MissingInitialState`` overrides ``seed`` to do nothing, which is its
    defect; every other candidate inherits this.
    """
    if hasattr(ledger, "seed"):
        ledger.seed({k: Account(order=k, **v) for k, v in preexisting.items()})
        return
    for order, values in preexisting.items():
        ledger.accounts[order] = Account(order=order, **values)


def oracle_differs(a: dict | None, b: dict | None, contract: MigrationContract) -> bool:
    """The oracle's own comparison of two observable rows.

    Written separately from :meth:`MigrationContract.differing_fields` on
    purpose: same declarations, different code.
    """
    if a is None or b is None:
        return (a is None) != (b is None)
    for f in set(a).union(b):
        if f in contract.nondeterministic_fields:
            continue
        x, y = a.get(f), b.get(f)
        tol = contract.tolerances.get(f, 0)
        if isinstance(x, int) and isinstance(y, int) and tol:
            if abs(x - y) > tol:
                return True
        elif x != y:
            return True
    return False


def check_instants(workload: Workload, cadence: Millis) -> list[Millis]:
    return list(range(0, workload.horizon + 1, cadence))


def prefix_oracle(workload: Workload, candidate_cls, contract: MigrationContract,
                  instants: list[Millis]) -> dict[Millis, set[str]]:
    """Keys on which the two implementations disagree, per instant.

    For each instant ``t``, fresh instances of the reference and the candidate
    are given the same pre-cutover state and the same log prefix -- every
    command with ``at <= t``, which is what the legacy has consumed at ``t``
    -- and their observables are compared under the contract's declarations.
    The replay is incremental but shares nothing with the shadow run: no lag,
    no positions, no checker. A key on which they disagree is truly divergent
    at that instant whatever the candidate in the shadow run has reached.
    """
    ref, cand = LegacyLedger(), candidate_cls(shadow=True)
    seed(ref, workload.preexisting)
    seed(cand, workload.preexisting)
    cmds, i = workload.commands, 0
    out: dict[Millis, set[str]] = {}
    for t in sorted(instants):
        while i < len(cmds) and cmds[i].at <= t:
            ref.apply(cmds[i])
            cand.apply(cmds[i])
            i += 1
        ol, oc = ref.observable(), cand.observable()
        out[t] = {k for k in ol.keys() | oc.keys()
                  if oracle_differs(ol.values.get(k), oc.values.get(k), contract)}
    return out


def position_oracle(workload: Workload, candidate_cls,
                    contract: MigrationContract) -> dict[tuple[str, int], bool]:
    """Whether the two disagree on a key after the log prefix ending at a position.

    ``out[(k, p)]`` replays the reference and the candidate from scratch over
    every command with ``seq <= p`` (a common prefix whose commands on ``k``
    end at ``p``) and compares their rows for ``k``. ``p = -1`` is the
    pre-cutover state. Used to judge a DIVERGENT verdict that claims both
    sides were at position ``p``.
    """
    ref, cand = LegacyLedger(), candidate_cls(shadow=True)
    seed(ref, workload.preexisting)
    seed(cand, workload.preexisting)
    out: dict[tuple[str, int], bool] = {}
    ol, oc = ref.observable(), cand.observable()
    for k in ol.keys() | oc.keys():
        out[(k, -1)] = oracle_differs(ol.values.get(k), oc.values.get(k), contract)
    for c in workload.commands:
        if (c.key, -1) not in out:
            out[(c.key, -1)] = False      # no row on either side before it
        ref.apply(c)
        cand.apply(c)
        out[(c.key, c.seq)] = oracle_differs(ref.observable().values.get(c.key),
                                             cand.observable().values.get(c.key), contract)
    return out


def run_shadow(
    workload: Workload,
    candidate_cls,
    contract: MigrationContract,
    *,
    lag: Millis | None = None,
    cadence: Millis = DEFAULT_CADENCE,
) -> RunResult:
    """Replay the workload into both sides, comparing on the cadence."""
    if lag is None:
        lag = SLOW_LAG if candidate_cls is SlowButCorrect else DEFAULT_LAG
    legacy_impl, candidate_impl = LegacyLedger(), candidate_cls(shadow=True)
    seed(legacy_impl, workload.preexisting)
    seed(candidate_impl, workload.preexisting)
    legacy, candidate = Replica(legacy_impl), Replica(candidate_impl)

    naive = Report("naive_diff")
    abstraction_report = Report("abstraction_only")
    contract_report = Report("contract_check")

    instants = check_instants(workload, cadence)
    truth = prefix_oracle(workload, candidate_cls, contract, instants)
    cmds = workload.commands
    li = ci = 0
    observations: list[Observation] = []
    naive_non_business = 0

    for now in instants:
        while li < len(cmds) and cmds[li].at <= now:
            legacy.apply(cmds[li])
            li += 1
        while ci < len(cmds) and cmds[ci].at + lag <= now:
            candidate.apply(cmds[ci], arrived=cmds[ci].at)
            ci += 1

        snap_l, snap_c = legacy.snapshot(now), candidate.snapshot(now)
        business = snap_l.observable().keys() | snap_c.observable().keys()

        naive_found = naive_diff(legacy, candidate, now)
        abs_found = abstraction_only(snap_l, snap_c, contract, now)
        verdicts = classify(snap_l, snap_c, contract, now)
        effect_keys = aligned_effect_check(snap_l, snap_c, contract, now)
        for report, found in ((naive, naive_found), (abstraction_report, abs_found)):
            report.comparisons += 1
            report.divergences.extend(found)
        contract_report.comparisons += 1
        naive_keys = {d.key for d in naive_found}
        naive_non_business += len(naive_keys - business)
        abs_keys = {d.key for d in abs_found}
        for key in sorted(business | set(verdicts)):
            verdict, detail = verdicts.get(key, (Verdict.EQUIVALENT, {}))
            if verdict is not Verdict.EQUIVALENT:
                contract_report.divergences.append(
                    Divergence(now, key, "state", verdict, detail))
            observations.append(Observation(
                at=now, key=key,
                legacy_position=snap_l.position_of(key),
                candidate_position=snap_c.position_of(key),
                naive=key in naive_keys, abstraction=key in abs_keys,
                verdict=verdict, effect=key in effect_keys, truth=key in truth[now]))

    # Drain, for the effect comparison and the final-state oracle.
    while li < len(cmds):
        legacy.apply(cmds[li])
        li += 1
    while ci < len(cmds):
        candidate.apply(cmds[ci], arrived=cmds[ci].at)
        ci += 1
    end = max(instants[-1], workload.horizon)
    ol, oc = legacy_impl.observable(), candidate_impl.observable()
    final_divergent = {k for k in ol.keys() | oc.keys()
                       if contract.differing_fields(ol.values.get(k), oc.values.get(k))}

    effects_report = Report("effect_check", comparisons=1)
    effects_report.divergences.extend(
        effect_check(legacy_impl.intended, candidate_impl.intended, contract, end))
    emitted_report = Report("emission_check", comparisons=1)
    emitted_report.divergences.extend(
        emission_check(candidate_impl.sink_calls, contract, end))

    return RunResult(
        candidate=candidate_cls.name,
        naive=naive, abstraction=abstraction_report, contract=contract_report,
        effects=effects_report, emitted=emitted_report,
        observations=observations, naive_non_business=naive_non_business,
        final_state_divergent=final_divergent,
        lag=lag, cadence=cadence,
        final_legacy=legacy_impl, final_candidate=candidate_impl,
    )


def _ratio(a: int, b: int) -> float:
    return a / b if b else 1.0


def score(r: RunResult) -> dict:
    """Observation-level and key-level counts for the three comparators.

    Observation level: one unit per (instant, business key). A report is a
    true positive when the oracle says the key is divergent at that instant.
    The raw diff's reports on non-business entries are added as false
    positives.

    Key level, per run: a *truth key* is divergent at one or more instants.
    A reported key is *clean* if none of its reports was a false positive; a
    truth key is *detected* if at least one report on it was a true positive.
    """
    out: dict[str, dict] = {}
    getters = {
        "naive": lambda o: o.naive,
        "abstraction": lambda o: o.abstraction,
        "contract": lambda o: o.verdict is Verdict.DIVERGENT,
    }
    truth_keys = r.truth_keys
    for name, said in getters.items():
        tp = fp = fn = 0
        reported_keys: set[str] = set()
        false_keys: set[str] = set()
        detected: set[str] = set()
        for o in r.observations:
            s = said(o)
            if s and o.truth:
                tp += 1
                detected.add(o.key)
            elif s:
                fp += 1
                false_keys.add(o.key)
            elif o.truth:
                fn += 1
            if s:
                reported_keys.add(o.key)
        if name == "naive":
            fp += r.naive_non_business
        fp_aligned = sum(1 for o in r.observations
                         if said(o) and not o.truth and o.aligned)
        out[name] = {
            "reported": tp + fp, "tp": tp, "fp": fp, "fn": fn,
            "precision": _ratio(tp, tp + fp), "recall": _ratio(tp, tp + fn),
            "keys_reported": len(reported_keys),
            "keys_with_false_report": len(false_keys),
            "truth_keys": len(truth_keys),
            "truth_keys_detected": len(detected & truth_keys),
            "fp_aligned": fp_aligned,
        }
    aligned = [o for o in r.observations if o.aligned]
    out["contract"].update({
        "observations": len(r.observations),
        "aligned": len(aligned),
        "aligned_truth": sum(o.truth for o in aligned),
        "aligned_detected": sum(o.truth and o.verdict is Verdict.DIVERGENT
                                for o in aligned),
        "abstained": sum(o.verdict in (Verdict.UNDETERMINED, Verdict.LAGGING)
                         for o in r.observations),
        "abstained_on_truth": sum(o.truth and o.verdict in (Verdict.UNDETERMINED,
                                                            Verdict.LAGGING)
                                  for o in r.observations),
        "lagging_observations": sum(o.verdict is Verdict.LAGGING
                                    for o in r.observations),
        "candidate_ahead": sum(o.candidate_position > o.legacy_position
                               for o in r.observations),
    })
    return out
