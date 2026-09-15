"""Run both implementations on the same commands, and compare them two ways.

The harness feeds one stream of commands to the legacy ledger and to the
candidate, and takes a comparison at intervals while the stream is still
running. That timing is the whole difficulty. A comparison taken at an
arbitrary instant catches the candidate mid-flight: it has not processed the
last few commands yet, so it disagrees, and it is not wrong.

Two comparators are implemented so the difference between them can be measured
rather than asserted.

``naive_diff``       what a shadow deployment does today. Compare concrete
                     state, report every difference.

``contract_check``   compare the declared observable, ignore fields the
                     contract permits to differ, and call a difference a
                     divergence only once it has outlived the convergence
                     bound with no command outstanding that could resolve it.

The second is the paper's proposal and the first is its baseline. Everything
else is machinery for measuring the gap.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .model import Command, Effect, MigrationContract, Millis, Observable, Verdict


@dataclass
class Divergence:
    """One reported difference, with what it was about."""

    at: Millis
    key: str
    kind: str                      # state | effect | extra_effect | missing_effect
    verdict: Verdict
    detail: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"at": self.at, "key": self.key, "kind": self.kind,
                "verdict": self.verdict.value, "detail": dict(self.detail)}


@dataclass
class Report:
    """What one comparator said about one run."""

    comparator: str
    divergences: list[Divergence] = field(default_factory=list)
    comparisons: int = 0

    @property
    def keys_reported(self) -> set[str]:
        """Distinct business keys called divergent.

        The primary unit throughout. A comparison is taken on a cadence, so one
        wrong order is reported at every comparison until the run ends;
        counting events would make a single defect look like hundreds and would
        reward a comparator for being run less often.
        """
        return {d.key for d in self.divergences if d.verdict is Verdict.DIVERGENT}

    @property
    def keys_lagging(self) -> set[str]:
        return {d.key for d in self.divergences if d.verdict is Verdict.LAGGING}

    @property
    def n_divergent(self) -> int:
        return sum(1 for d in self.divergences if d.verdict is Verdict.DIVERGENT)

    @property
    def n_undetermined(self) -> int:
        return sum(1 for d in self.divergences if d.verdict is Verdict.UNDETERMINED)

    @property
    def n_lagging(self) -> int:
        return sum(1 for d in self.divergences if d.verdict is Verdict.LAGGING)

    def as_dict(self) -> dict:
        return {
            "comparator": self.comparator,
            "comparisons": self.comparisons,
            "divergent_events": self.n_divergent,
            "undetermined_events": self.n_undetermined,
            "lagging_events": self.n_lagging,
            "keys_reported": sorted(self.keys_reported),
            "n_keys_reported": len(self.keys_reported),
            "n_keys_lagging": len(self.keys_lagging),
        }


def _flatten(value: Any) -> Any:
    """Normalise for comparison without interpreting.

    Deliberately weak: it will not turn ``"12.34"`` into ``1234``, because a
    comparator that silently reconciled representations would be doing the
    abstraction's job and the experiment would have nothing to measure.
    """
    if isinstance(value, dict):
        return {k: _flatten(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_flatten(v) for v in value]
    if isinstance(value, set):
        return sorted(str(v) for v in value)
    return value


def naive_diff(legacy, candidate, at: Millis) -> list[Divergence]:
    """Compare concrete state, report everything that differs.

    This is what a shadow deployment does: dump both sides and diff. It has no
    notion of an abstraction, so a renamed field is a difference; no notion of
    convergence, so a candidate that is merely behind is a difference; and no
    notion of permitted nondeterminism, so a generated identifier is a
    difference.
    """
    a, b = _flatten(legacy.concrete()), _flatten(candidate.concrete())
    if a == b:
        return []
    keys = set()
    if isinstance(a, dict) and isinstance(b, dict):
        keys = set(a) | set(b)
    else:
        keys = {"<whole state>"}
    out = []
    for k in sorted(keys):
        av = a.get(k) if isinstance(a, dict) else a
        bv = b.get(k) if isinstance(b, dict) else b
        if av != bv:
            out.append(Divergence(at, str(k), "state", Verdict.DIVERGENT,
                                  {"legacy": av, "candidate": bv}))
    if not out and a != b:
        out.append(Divergence(at, "<whole state>", "state", Verdict.DIVERGENT,
                              {"note": "structures differ but share no keys"}))
    return out


def abstraction_only(legacy, candidate, contract: MigrationContract,
                     at: Millis) -> list[Divergence]:
    """Compare the declared observable and report every difference.

    The middle comparator. It has the abstraction, so a renamed field or a
    different status encoding is not a difference, and it has no convergence
    rule, so a candidate that is merely behind still is. Reporting it
    separately is what lets the evaluation say how much of the improvement
    comes from declaring an abstraction and how much from waiting.
    """
    out: list[Divergence] = []
    for key, detail in legacy.observable().diff(candidate.observable()).items():
        fields = detail.get("fields", [])
        comparable = [f for f in fields if contract.comparable(f)]
        if fields and not comparable:
            continue
        out.append(Divergence(at, key, "state", Verdict.DIVERGENT, detail))
    return out


def contract_check(
    legacy,
    candidate,
    contract: MigrationContract,
    at: Millis,
    *,
    outstanding: dict[str, Millis],
) -> list[Divergence]:
    """Compare the declared observable, and say which of three things it is.

    ``outstanding`` maps a business key to the instant of the most recent
    command the legacy has applied and the candidate has not. Three cases, and
    separating them is the whole proposal:

    nothing outstanding, still different
        The candidate has seen everything the legacy has and disagrees anyway.
        A semantic divergence, and the only one of the three that means the
        migration is wrong. This test, not the bound, is what keeps the check
        sound: sweeping the bound leaves precision and recall untouched.

        The caller must compute ``outstanding`` from a progress reading taken
        *before* the state snapshot it is comparing. The other order lets
        progress run ahead of the state it is vouching for, which would pass
        the catch-up test on stale state and report a divergence that is not
        one.

    outstanding, inside the convergence bound
        Undetermined. The candidate may be about to agree and the evidence
        does not yet say otherwise.

    outstanding, past the bound
        The candidate is behind by more than it declared. A real finding, and
        about throughput rather than semantics: the fix is capacity, not code.
    """
    obs_l = legacy.observable()
    obs_c = candidate.observable()
    out: list[Divergence] = []

    for key, detail in obs_l.diff(obs_c).items():
        fields = detail.get("fields", [])
        # Fields the contract says may differ are not differences.
        comparable = [f for f in fields if contract.comparable(f)]
        if fields and not comparable:
            continue
        if comparable:
            lv, cv = detail["legacy"], detail["candidate"]
            real = [f for f in comparable
                    if not contract.within_tolerance(f, lv.get(f), cv.get(f))]
            if not real:
                continue
            detail = {"fields": real,
                      "legacy": {f: lv.get(f) for f in real},
                      "candidate": {f: cv.get(f) for f in real}}

        last = outstanding.get(key)
        if last is None:
            out.append(Divergence(at, key, "state", Verdict.DIVERGENT, detail))
        elif (at - last) <= contract.convergence_bound:
            out.append(Divergence(at, key, "state", Verdict.UNDETERMINED, detail))
        else:
            detail = {**detail, "behind_by": at - last}
            out.append(Divergence(at, key, "state", Verdict.LAGGING, detail))
    return out


def effect_check(
    legacy_effects: list[Effect],
    candidate_effects: list[Effect],
    contract: MigrationContract,
    at: Millis,
) -> list[Divergence]:
    """Compare what each side did to the outside world.

    Two questions, and the first is the one a shadow deployment must never get
    wrong. A candidate running in shadow is not permitted to emit at all: if it
    does, the migration is charging customers twice for the duration of the
    rollout, whatever its state says. The second question is whether the
    effects it *would* have emitted match, compared on operation identity in
    the sense of T8 rather than byte for byte.
    """
    out: list[Divergence] = []
    if candidate_effects and not contract.candidate_may_emit:
        for e in candidate_effects:
            out.append(Divergence(at, e.key, "extra_effect", Verdict.DIVERGENT,
                                  {"emitted_in_shadow": e.as_dict()}))
        return out

    def bag(effects):
        counts: dict[tuple, int] = {}
        for e in effects:
            counts[e.identity] = counts.get(e.identity, 0) + 1
        return counts

    a, b = bag(legacy_effects), bag(candidate_effects)
    for identity in sorted(set(a) | set(b), key=str):
        na, nb = a.get(identity, 0), b.get(identity, 0)
        if na == nb:
            continue
        kind = "missing_effect" if nb < na else "extra_effect"
        out.append(Divergence(at, identity[1], kind, Verdict.DIVERGENT,
                              {"identity": list(identity), "legacy": na, "candidate": nb}))
    return out


def aggregate_drift(legacy, candidate, contract: MigrationContract) -> dict:
    """Sum the signed per-key differences on every field with a tolerance.

    A tolerance is an allowance made one comparison at a time, and it is the
    only part of a migration contract with no aggregate counterpart. A
    candidate short by exactly the tolerance on every order is inside the
    allowance at every comparison and short by the tolerance times the order
    count in total, which the per-record check cannot see because it never
    adds anything up.

    The signed sum is what distinguishes the two cases a tolerance is meant to
    permit. Genuine rounding differences go both ways and cancel, so the sum
    stays near zero while the absolute deviation grows. A systematic shave goes
    one way and the sum grows with the order count. Reporting both means the
    check does not fire on the case the tolerance exists for.
    """
    obs_l, obs_c = legacy.observable(), candidate.observable()
    fields = sorted(contract.tolerances)
    signed = {f: 0 for f in fields}
    absolute = {f: 0 for f in fields}
    keys = set(obs_l.values) | set(obs_c.values)

    for key in keys:
        lrow, crow = obs_l.values.get(key, {}), obs_c.values.get(key, {})
        for f in fields:
            lv, cv = lrow.get(f), crow.get(f)
            if isinstance(lv, int) and isinstance(cv, int):
                signed[f] += lv - cv
                absolute[f] += abs(lv - cv)

    breaches = []
    for f in fields:
        bound = contract.aggregate_bounds.get(f)
        if bound is not None and abs(signed[f]) > bound:
            breaches.append({"field": f, "signed": signed[f], "bound": bound})

    return {"keys": len(keys), "signed": signed, "absolute": absolute,
            "breaches": breaches, "breached": bool(breaches)}
