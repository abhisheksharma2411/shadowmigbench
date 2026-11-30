"""The comparators, and the contract's verdict rules.

Three state comparators are implemented so the difference between them can be
measured rather than asserted:

``naive_diff``        compare concrete state and report every difference.
``abstraction_only``  compare the declared observable, honour declared
                      nondeterministic fields, and report every difference.
``contract_check``    as above, and decide a difference only when both sides'
                      observables reflect the same prefix of that key's
                      commands; otherwise abstain.

Effect equivalence (``effect_check``) and the emission check
(``emission_check``) are separate questions with separate inputs.

Correctness argument
--------------------
Write ``p_L(k)`` and ``p_C(k)`` for the positions recorded in the legacy and
candidate snapshots for key ``k`` (``-1`` if no command on ``k`` has been
applied), and ``o_L(k)``, ``o_C(k)`` for the observable rows in the same
snapshots. The state verdict for ``k`` at instant ``t`` is:

* ``EQUIVALENT``    iff ``p_L(k) = p_C(k)`` and the rows agree under the
  contract (declared fields, declared tolerances);
* ``DIVERGENT``     iff ``p_L(k) = p_C(k)`` and they do not;
* ``LAGGING``       iff ``p_C(k) < p_L(k)`` and ``t - a(k) > B``, where
  ``a(k)`` is the arrival time of the oldest command on ``k`` the legacy has
  applied and the candidate has not, and ``B`` the convergence bound;
* ``UNDETERMINED``  iff ``p_C(k) < p_L(k)`` and ``t - a(k) <= B``, or
  ``p_C(k) > p_L(k)``.

A candidate ahead of the legacy reading is not comparable: the legacy row is
older than the candidate's, and nothing says what the legacy will hold at the
candidate's position. The lag age is measured from ``a(k)``, so a key that
keeps receiving commands while the candidate is stalled ages from the first
command it missed and is not reset by newer ones.

*Assumptions.* (A1) identical ordered input, applied without gaps: both sides
consume one log, ``seq`` is a position in it, and each side applies, for
every key, an unbroken prefix of that key's commands, each once (enforced by
:meth:`shadowmig.model.Replica.apply`, which refuses a command whose ``prev``
is not the side's current position on the key); (A2) deterministic replay: an implementation's
state is a function of its initial state and the commands applied, with no
unmodelled side effects (background jobs, wall-clock reads, external reads);
(A3) key locality: outside the fields declared free to differ, the
observable row of ``k`` depends only on ``k``'s initial state and the
commands on ``k``; (A4) atomic progress/state
association: in each snapshot, ``p(k)`` is the position of the last command
on ``k`` reflected in ``o(k)``; (A5) the declared abstraction and contract
declarations are what equivalence means.

*Proposition.* Under (A1)-(A5), ``DIVERGENT`` is returned for ``k`` exactly
when ``p_L(k) = p_C(k) = p`` and the reference and the candidate, each
replayed from its initial state over any common log prefix whose commands on
``k`` are those with ``seq <= p``, disagree on ``k`` under the contract.

*Argument.* By (A4) each row reflects the commands on ``k`` up to ``p``,
by (A1) all of them and the same ones on both sides. By (A2) and
(A3) each row equals the row a from-scratch replay of that prefix produces,
whatever else either side has applied on other keys. The contract's
comparison is then the comparison the oracle makes, so it neither invents
nor misses a disagreement at an aligned position. Nothing is claimed when
positions differ; those verdicts abstain.

If (A4) fails -- progress and state read separately while either side
advances -- a recorded position can describe a different row, and the
aligned test can compare rows from different prefixes. ``experiments/
e3_read_order.py`` constructs that case. When both sides live in one
database, a single statement reading positions stored in the same rows as
the state satisfies (A4); independent stores need coordinated checkpoints,
versioned state or another common-prefix mechanism.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .model import Effect, MigrationContract, Millis, Snapshot, Verdict


@dataclass
class Divergence:
    """One reported finding, with what it was about."""

    at: Millis
    key: str
    kind: str      # state | missing_effect | duplicate_effect | amount_mismatch
                   # | reordered_effect | sink_call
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
        """Distinct business keys with at least one DIVERGENT finding."""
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
            "n_keys_reported": len(self.keys_reported),
            "n_keys_lagging": len(self.keys_lagging),
        }


def _flatten(value: Any) -> Any:
    """Normalise for comparison without interpreting.

    Deliberately weak: it does not turn ``"12.34"`` into ``1234``, because a
    comparator that reconciled representations would be doing the
    abstraction's job.
    """
    if isinstance(value, dict):
        return {k: _flatten(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_flatten(v) for v in value]
    if isinstance(value, set):
        return sorted(str(v) for v in value)
    return value


def naive_diff(legacy, candidate, at: Millis) -> list[Divergence]:
    """Compare concrete state and report every top-level entry that differs.

    No abstraction, no notion of progress, no permitted nondeterminism. When
    the two concrete states share no keys (a candidate with its own storage
    layout), every differing top-level entry is reported under its own name,
    which is not a business key.
    """
    a, b = _flatten(legacy.concrete()), _flatten(candidate.concrete())
    if a == b:
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        keys = set(a) | set(b)
    else:
        keys = {"<whole state>"}
    out = []
    for k in sorted(keys):
        av = a.get(k) if isinstance(a, dict) else a
        bv = b.get(k) if isinstance(b, dict) else b
        if av != bv:
            out.append(Divergence(at, str(k), "state", Verdict.DIVERGENT))
    return out


def abstraction_only(legacy, candidate, contract: MigrationContract,
                     at: Millis) -> list[Divergence]:
    """Compare the declared observable and report every difference.

    Honours the declared nondeterministic fields and tolerances, and has no
    progress rule, so a candidate that is merely behind is still reported.
    """
    ol, oc = legacy.observable(), candidate.observable()
    out: list[Divergence] = []
    for key in sorted(ol.keys() | oc.keys()):
        fields = contract.differing_fields(ol.values.get(key), oc.values.get(key))
        if fields:
            out.append(Divergence(at, key, "state", Verdict.DIVERGENT,
                                  {"fields": fields}))
    return out


def classify(legacy: Snapshot, candidate: Snapshot, contract: MigrationContract,
             at: Millis) -> dict[str, tuple[Verdict, dict]]:
    """The state verdict for every key either snapshot knows about.

    See the module docstring for the rules and the assumptions they need.
    """
    ol, oc = legacy.observable(), candidate.observable()
    keys = ol.keys() | oc.keys() | set(legacy.position) | set(candidate.position)
    out: dict[str, tuple[Verdict, dict]] = {}
    for key in keys:
        pl, pc = legacy.position_of(key), candidate.position_of(key)
        detail: dict = {"legacy_position": pl, "candidate_position": pc}
        if pl == pc:
            fields = contract.differing_fields(ol.values.get(key), oc.values.get(key))
            if fields is None:
                out[key] = (Verdict.EQUIVALENT, detail)
            else:
                out[key] = (Verdict.DIVERGENT, {**detail, "fields": fields})
        elif pc > pl:
            out[key] = (Verdict.UNDETERMINED, {**detail, "candidate_ahead": True})
        else:
            oldest = legacy.oldest_after(key, pc)
            age = at - oldest if oldest is not None else 0
            detail["behind_for"] = age
            # For comparison only: the age v1.0.0 used, measured from the
            # newest unapplied command, which restarts with every new command.
            arr = legacy.arrivals.get(key, ())
            detail["since_newest"] = at - arr[-1][1] if arr else 0
            verdict = (Verdict.LAGGING if age > contract.convergence_bound
                       else Verdict.UNDETERMINED)
            out[key] = (verdict, detail)
    return out


def contract_check(legacy: Snapshot, candidate: Snapshot,
                   contract: MigrationContract, at: Millis) -> list[Divergence]:
    """Every key whose verdict is not EQUIVALENT, as findings."""
    return [Divergence(at, key, "state", verdict, detail)
            for key, (verdict, detail) in sorted(
                classify(legacy, candidate, contract, at).items())
            if verdict is not Verdict.EQUIVALENT]


def effect_check(legacy_effects: list[Effect], candidate_effects: list[Effect],
                 contract: MigrationContract, at: Millis) -> list[Divergence]:
    """Compare the simulated outward emissions each side intended.

    Emissions are matched on operation identity (type, business key,
    operation reference). For each identity the number of emissions must
    match -- fewer is a missing emission; more is a duplicate if the legacy
    also emitted that operation and an extra emission if it did not -- and,
    where the numbers match, so must the amounts. Order is compared, per key,
    only if the contract makes it part of the specification and the key has
    no other finding.
    """
    def bag(effects):
        out: dict[tuple, list[int]] = {}
        for e in effects:
            out.setdefault(e.identity, []).append(e.amount)
        return out

    a, b = bag(legacy_effects), bag(candidate_effects)
    out: list[Divergence] = []
    for identity in sorted(set(a) | set(b)):
        la, ca = a.get(identity, []), b.get(identity, [])
        info = {"identity": list(identity), "legacy": sorted(la), "candidate": sorted(ca)}
        if len(ca) < len(la):
            out.append(Divergence(at, identity[1], "missing_effect",
                                  Verdict.DIVERGENT, info))
        elif len(ca) > len(la):
            kind = "duplicate_effect" if la else "extra_effect"
            out.append(Divergence(at, identity[1], kind, Verdict.DIVERGENT, info))
        elif sorted(la) != sorted(ca):
            out.append(Divergence(at, identity[1], "amount_mismatch",
                                  Verdict.DIVERGENT, info))

    if contract.effect_order_matters:
        def seqs(effects):
            s: dict[str, list[tuple]] = {}
            for e in effects:
                s.setdefault(e.key, []).append(e.identity)
            return s
        sa, sb = seqs(legacy_effects), seqs(candidate_effects)
        flagged = {d.key for d in out}
        for key in sorted((set(sa) | set(sb)) - flagged):
            if sa.get(key, []) != sb.get(key, []):
                out.append(Divergence(at, key, "reordered_effect", Verdict.DIVERGENT,
                                      {"legacy": sa.get(key, []),
                                       "candidate": sb.get(key, [])}))
    return out


def aligned_effect_check(legacy: Snapshot, candidate: Snapshot,
                         contract: MigrationContract, at: Millis) -> set[str]:
    """Keys at aligned positions whose intended emissions differ.

    The same rule as the state verdict: emissions on a key are compared only
    when both snapshots are at the same position on it, so both have applied
    exactly the same commands there and should have intended the same
    emissions.
    """
    keys = set(legacy.position) | set(candidate.position)
    out = set()
    for key in keys:
        if legacy.position_of(key) != candidate.position_of(key):
            continue
        if effect_check(list(legacy.effects.get(key, ())),
                        list(candidate.effects.get(key, ())), contract, at):
            out.add(key)
    return out


def emission_check(sink_calls: list[Effect], contract: MigrationContract,
                   at: Millis) -> list[Divergence]:
    """Did the candidate reach a sink it was not permitted to reach?

    In a shadow deployment the candidate's outward calls are stubbed. A call
    recorded by an unstubbed sink is a defect whatever the state comparison
    says: connected to a real provider it would have produced a duplicate
    provider call.
    """
    if contract.candidate_may_emit:
        return []
    return [Divergence(e.at, e.key, "sink_call", Verdict.DIVERGENT,
                       {"recorded_sink_call": e.as_dict()})
            for e in sink_calls]


def aggregate_drift(legacy, candidate, contract: MigrationContract) -> dict:
    """Sum the signed per-key differences on every field with a tolerance.

    A tolerance is an allowance made one comparison at a time. A candidate
    short by exactly the tolerance on every order is inside the allowance at
    every comparison and short by the tolerance times the order count in
    total. The signed sum separates that from rounding that goes both ways
    and cancels; the absolute deviation is reported beside it.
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
