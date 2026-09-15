"""Drive both implementations over one workload and compare as it goes.

The candidate trails the legacy. That is not a defect and it is not optional:
a shadow deployment reads from a replica, or consumes a change feed, or is
simply on a slower machine, and a harness that fed both sides in lockstep
would be evaluating a comparison problem that does not arise in practice.

Comparisons are taken on a fixed cadence while the stream is still running,
which is what a real shadow rollout does -- nobody waits for traffic to stop.
Each comparison therefore catches the candidate mid-flight, and how each
comparator handles that is the measurement.

``outstanding`` is the bookkeeping that makes the contract checkable: for each
business key, the instant of the most recent command the legacy has applied and
the candidate has not. A difference on a key with something outstanding is
undetermined rather than divergent.
"""

from __future__ import annotations

from typing import Any

from dataclasses import dataclass, field

from .candidates import SlowButCorrect
from .model import Command, MigrationContract, Millis, Verdict
from .service import Account, LegacyLedger
from .shadow import (
    Divergence,
    Report,
    abstraction_only,
    contract_check,
    effect_check,
    naive_diff,
)
from .workload import Workload

#: How far the candidate trails by default, in the workload's own ticks.
DEFAULT_LAG = 120
#: Extra lag for the candidate that is correct but slow.
SLOW_LAG = 600
#: How often a comparison is taken.
DEFAULT_CADENCE = 200


@dataclass
class RunResult:
    """Both comparators' verdicts on one (workload, candidate) pair."""

    candidate: str
    naive: Report
    abstraction: Report
    contract: Report
    effects: Report
    #: Effects the candidate actually sent while running in shadow. Should be
    #: empty; anything here is the rollout charging customers twice.
    emitted: Report = field(default_factory=lambda: Report("shadow_emitted"))
    #: Keys where the two implementations really do end up different, computed
    #: once the whole stream has been applied to both. Ground truth.
    truly_divergent: set[str] = field(default_factory=set)
    lag: Millis = DEFAULT_LAG
    cadence: Millis = DEFAULT_CADENCE
    #: Both implementations once the whole stream has been applied. Kept so an
    #: aggregate check can be run over the final books without replaying, and
    #: because a per-record comparator is the wrong instrument for a question
    #: about totals.
    final_legacy: Any = None
    final_candidate: Any = None

    def as_dict(self) -> dict:
        return {
            "candidate": self.candidate,
            "lag": self.lag,
            "cadence": self.cadence,
            "naive": self.naive.as_dict(),
            "abstraction": self.abstraction.as_dict(),
            "contract": self.contract.as_dict(),
            "effects": self.effects.as_dict(),
            "emitted": self.emitted.as_dict(),
            "truly_divergent": len(self.truly_divergent),
        }


def _seed(ledger, preexisting: dict[str, dict]) -> None:
    """Carry the pre-cutover accounts into an implementation.

    ``MissingInitialState`` overrides ``seed`` to do nothing, which is its
    defect; every other candidate inherits this.
    """
    if hasattr(ledger, "seed") and type(ledger).seed is not LegacyLedger.__dict__.get("seed"):
        ledger.seed({k: Account(order=k, **v) for k, v in preexisting.items()})
        return
    for order, values in preexisting.items():
        ledger.accounts[order] = Account(order=order, **values)


def run_shadow(
    workload: Workload,
    candidate_cls,
    contract: MigrationContract,
    *,
    lag: Millis | None = None,
    cadence: Millis = DEFAULT_CADENCE,
) -> RunResult:
    """Replay the workload into both, comparing on the cadence."""
    legacy = LegacyLedger()
    candidate = candidate_cls(shadow=True)      # the candidate observes
    if lag is None:
        lag = SLOW_LAG if candidate_cls is SlowButCorrect else DEFAULT_LAG

    _seed(legacy, workload.preexisting)
    _seed(candidate, workload.preexisting)

    naive = Report("naive_diff")
    abstraction_report = Report("abstraction_only")
    contract_report = Report("contract_check")
    effects_report = Report("effect_check")

    pending: list[Command] = list(workload.commands)
    li = ci = 0
    outstanding: dict[str, Millis] = {}
    now = 0

    while now <= workload.horizon:
        # The legacy applies a command as it arrives.
        while li < len(pending) and pending[li].at <= now:
            c = pending[li]
            legacy.apply(c)
            outstanding[c.key] = c.at
            li += 1
        # The candidate applies it `lag` later.
        while ci < len(pending) and pending[ci].at + lag <= now:
            c = pending[ci]
            candidate.apply(c)
            # Only clear the key if nothing newer is still in flight.
            if outstanding.get(c.key) == c.at:
                outstanding.pop(c.key, None)
            ci += 1

        naive.comparisons += 1
        abstraction_report.comparisons += 1
        contract_report.comparisons += 1
        naive.divergences.extend(naive_diff(legacy, candidate, now))
        abstraction_report.divergences.extend(
            abstraction_only(legacy, candidate, contract, now)
        )
        contract_report.divergences.extend(
            contract_check(legacy, candidate, contract, now, outstanding=outstanding)
        )
        now += cadence

    # Drain, then take the ground truth: what actually ends up different.
    while ci < len(pending):
        candidate.apply(pending[ci])
        ci += 1
    final = legacy.observable().diff(candidate.observable())
    truly = {
        key for key, detail in final.items()
        if not detail.get("fields")
        or any(contract.comparable(f) for f in detail["fields"])
    }

    effects_report.comparisons = 1
    effects_report.divergences.extend(
        effect_check(legacy.intended, candidate.intended, contract, workload.horizon)
    )
    # Separately: did the shadow actually act on the world? Nothing about the
    # state comparison can answer this, and it is the first thing a rollout
    # has to be sure of.
    emitted_report = Report("shadow_emitted")
    emitted_report.comparisons = 1
    if candidate.effects:
        from .shadow import Divergence
        for e in candidate.effects:
            emitted_report.divergences.append(
                Divergence(e.at, e.key, "extra_effect", Verdict.DIVERGENT,
                           {"emitted_in_shadow": e.as_dict()})
            )

    return RunResult(
        emitted=emitted_report,
        candidate=candidate_cls.name,
        naive=naive,
        abstraction=abstraction_report,
        contract=contract_report,
        effects=effects_report,
        truly_divergent=truly,
        lag=lag,
        cadence=cadence,
        final_legacy=legacy,
        final_candidate=candidate,
    )


def outstanding_snapshot(legacy_applied: dict[str, Millis],
                         candidate_applied: dict[str, Millis]) -> dict[str, Millis]:
    """Keys the candidate has not caught up on, from two progress readings.

    Separated out because the ordering is a correctness detail rather than a
    convenience: both arguments must be read before the state snapshot they
    will be compared against. Taken afterwards, a key can look caught up while
    the state in hand predates the commands that caught it up, and the checker
    would call a stale difference a divergence.
    """
    out: dict[str, Millis] = {}
    for key, at in legacy_applied.items():
        if candidate_applied.get(key, -1) < at:
            out[key] = at
    return out
