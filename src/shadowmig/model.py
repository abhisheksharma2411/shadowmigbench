"""What a migration is, and what it would mean for one to be correct.

A stateful service is being replaced. The legacy implementation is
authoritative and the candidate runs beside it on the same commands, keeping
its own state and emitting its own effects. Teams call this shadow execution or
dual-write, and what they do with it is diff the two and look at the
differences.

The trouble is that most differences are not defects. The candidate may be
behind and about to catch up; it may represent the same fact differently, with
its own identifier scheme or column order; it may legitimately differ where the
specification permits it to, on a generated id or a timestamp. A diff that
reports all of these produces a stream nobody reads, and the genuine divergence
arrives inside it.

So this module separates three things that a naive diff conflates:

``ConcreteState``  what an implementation actually stores, which is its own
                   business and may differ freely between the two.
``Observable``     the projection of that state through a declared abstraction,
                   which is what the two are required to agree on.
``Effect``         an outward action, compared modulo the operation identity
                   of T8 rather than byte-for-byte.

Everything downstream is stated against the observable, never against the
concrete state, which is what lets a migration change its storage layout
without every such change being reported as a divergence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

Millis = int


class Verdict(str, Enum):
    """What the checker can say about a difference.

    ``LAGGING`` earns its place. A candidate that has not yet applied the
    commands the legacy has is *behind*, and if it has been behind longer than
    the contract allows that is a real finding -- but it is a finding about
    throughput, not about semantics, and it has a different owner and a
    different fix. Folding it into ``DIVERGENT`` was the first version of this
    checker and it reported a correct-but-slow implementation as wrong.
    """

    EQUIVALENT = "equivalent"
    #: A difference that is still allowed to resolve itself.
    UNDETERMINED = "undetermined"
    #: The candidate has not applied everything the legacy has, and has been
    #: behind for longer than the contract permits.
    LAGGING = "lagging"
    #: The candidate has applied everything and still disagrees.
    DIVERGENT = "divergent"


@dataclass(frozen=True, slots=True)
class Command:
    """One input both implementations receive, in the same order."""

    seq: int
    at: Millis
    kind: str
    key: str
    payload: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"seq": self.seq, "at": self.at, "kind": self.kind,
                "key": self.key, "payload": dict(self.payload)}


@dataclass(frozen=True, slots=True)
class Effect:
    """An outward action: money moved, a message sent, a row written elsewhere.

    ``identity`` is what makes two effects the same action in the sense of T8.
    Comparison is on identity and amount, never on the whole record, because an
    implementation is entitled to its own request ids and timestamps.
    """

    at: Millis
    kind: str
    key: str
    amount: int
    idempotency_key: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def identity(self) -> tuple[str, str, int]:
        return (self.kind, self.key, self.amount)

    def as_dict(self) -> dict:
        return {"at": self.at, "kind": self.kind, "key": self.key,
                "amount": self.amount, "idempotency_key": self.idempotency_key}


@dataclass
class Observable:
    """The projection both implementations must agree on.

    A mapping from business key to a dictionary of values. What goes in it is
    the migration's declared contract; what stays out is each implementation's
    private business.
    """

    values: dict[str, dict[str, Any]] = field(default_factory=dict)

    def keys(self) -> set[str]:
        return set(self.values)

    def diff(self, other: "Observable") -> dict[str, dict]:
        """Per-key differences, with the fields that disagree."""
        out: dict[str, dict] = {}
        for k in self.keys() | other.keys():
            a, b = self.values.get(k), other.values.get(k)
            if a is None or b is None:
                out[k] = {"missing_in": "candidate" if b is None else "legacy",
                          "legacy": a, "candidate": b}
                continue
            fields = {f for f in set(a) | set(b) if a.get(f) != b.get(f)}
            if fields:
                out[k] = {"fields": sorted(fields),
                          "legacy": {f: a.get(f) for f in fields},
                          "candidate": {f: b.get(f) for f in fields}}
        return out


#: An abstraction function: concrete state to observable. Declared per
#: migration, and the thing that makes a representational change not a
#: divergence.
Abstraction = Callable[[dict], Observable]


@dataclass
class MigrationContract:
    """What the two implementations have agreed to agree on.

    Two properties, and separating them took a measurement. The first
    formulation of this contract said a difference becomes a divergence once it
    outlives ``convergence_bound``, on the model of P5's horizon. Sweeping the
    bound from zero to a hundred seconds showed precision and recall unchanged
    at every value, which means the bound was not what made the check sound.

    What makes it sound is the **catch-up test**: a difference is a divergence
    only once the candidate has applied every command the legacy has applied
    for that key. Until then the candidate may be about to agree and the
    evidence says nothing. That test needs no tuning and is available wherever
    both sides consume the same ordered log, which is every dual-write
    deployment.

    ``convergence_bound`` survives as a weaker and separate property: how far
    behind the candidate may fall before being behind is itself reportable.
    That is an operational finding about throughput, not a semantic one about
    correctness, and it has a different fix.

    **Read ordering matters.** An application reading the two sides
    separately must read *progress first, then state*. Read the other way
    round, progress can include commands the state snapshot predates, the
    catch-up test passes on stale state, and a false divergence is reported --
    the one direction of error the contract exists to prevent. Running the
    check as a single query inside the database avoids the question entirely,
    since one statement sees one snapshot.

    ``nondeterministic_fields`` names what the specification lets the two
    differ on -- generated identifiers, timestamps -- so that a checker does not
    report a difference the contract permits.
    """

    name: str
    convergence_bound: Millis = 5_000
    nondeterministic_fields: frozenset[str] = frozenset()
    #: Fields compared with a tolerance rather than for equality, with the
    #: tolerance in minor units. Money is integer cents throughout, so a
    #: non-zero tolerance here is itself a declaration worth reviewing.
    tolerances: dict[str, int] = field(default_factory=dict)
    #: Whether the candidate is permitted to emit real external effects. In a
    #: shadow deployment it is not, and an emitted effect is a defect however
    #: equivalent it looks.
    candidate_may_emit: bool = False
    #: The aggregate counterpart to ``tolerances``: a bound on the *summed*
    #: signed difference across all keys. A per-record allowance says a single
    #: comparison may be off by a cent; it says nothing about being off by a
    #: cent every time, which is what a systematic shave is. A field given a
    #: tolerance and no aggregate bound is one the contract cannot police in
    #: total, and :func:`shadowmig.shadow.aggregate_drift` measures what that
    #: leaves open.
    aggregate_bounds: dict[str, int] = field(default_factory=dict)

    def comparable(self, field_name: str) -> bool:
        return field_name not in self.nondeterministic_fields

    def within_tolerance(self, field_name: str, a: Any, b: Any) -> bool:
        tol = self.tolerances.get(field_name, 0)
        if tol and isinstance(a, int) and isinstance(b, int):
            return abs(a - b) <= tol
        return a == b

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "convergence_bound": self.convergence_bound,
            "nondeterministic_fields": sorted(self.nondeterministic_fields),
            "tolerances": dict(self.tolerances),
            "candidate_may_emit": self.candidate_may_emit,
            "aggregate_bounds": dict(self.aggregate_bounds),
        }
