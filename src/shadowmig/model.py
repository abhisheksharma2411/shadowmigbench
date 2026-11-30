"""What a migration is, and what it means for one to agree with the reference.

A stateful service is being replaced. The legacy implementation is
authoritative and the candidate runs beside it on the same ordered command
log, keeping its own state and recording the outward emissions it would make.
This is usually called shadow execution or dual-write, and the usual practice
is to diff the two.

Most differences such a diff reports are not defects. The candidate may not
yet have applied the commands the legacy has; it may store the same fact under
another name; it may legitimately differ on a generated identifier. This
module separates the pieces a comparison needs:

``Observable``   the projection of an implementation's state through a
                 declared abstraction, which is what the two must agree on.
``Snapshot``     an observable together with, for every business key, the
                 log position the observable reflects. The two are read
                 together, so a reader never pairs a state with a position it
                 does not correspond to.
``Effect``       a simulated outward emission, identified by a business
                 operation reference rather than by its amount.

The verdict rules, and the assumptions under which they are sound, are in
:func:`shadowmig.shadow.contract_check`.
"""

from __future__ import annotations

import copy
import threading
from bisect import bisect_right
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

Millis = int

#: The log position of a key no command has touched: the empty prefix.
#: Pre-cutover state carried into both sides sits at this position.
NO_POSITION = -1


class Verdict(str, Enum):
    """What the checker can say about one key at one comparison.

    ``EQUIVALENT`` and ``DIVERGENT`` are decided only when both observables
    reflect the same prefix of that key's commands. Otherwise the comparison
    abstains: ``UNDETERMINED`` while the candidate is behind for no longer
    than the declared bound (or is ahead of the legacy reading), and
    ``LAGGING`` once it has been behind for longer. Lagging is a throughput
    finding, not a semantic one.
    """

    EQUIVALENT = "equivalent"
    UNDETERMINED = "undetermined"
    LAGGING = "lagging"
    DIVERGENT = "divergent"


@dataclass(frozen=True, slots=True)
class Command:
    """One entry in the ordered log both implementations consume.

    ``seq`` is the command's position in that log. Restricted to one business
    key it is strictly increasing, which is what makes it usable as a per-key
    progress measure. ``at`` is a timestamp, used only for lag ages and never
    to decide what has been applied.
    """

    seq: int
    at: Millis
    kind: str
    key: str
    payload: dict[str, Any] = field(default_factory=dict)
    #: ``seq`` of the previous command on the same key (``-1`` for the first),
    #: so a side can tell that it is about to skip one. ``None`` when the
    #: producer does not supply it; then gaps cannot be detected.
    prev: int | None = None

    @property
    def ref(self) -> str:
        """The business operation reference: the caller's, else the log position."""
        return str(self.payload.get("ref") or f"seq-{self.seq}")

    def as_dict(self) -> dict:
        return {"seq": self.seq, "at": self.at, "kind": self.kind,
                "key": self.key, "payload": dict(self.payload)}


@dataclass(frozen=True, slots=True)
class Effect:
    """A simulated outward emission: a settlement, refund or reversal call.

    Two emissions are the same operation when they share ``identity``: the
    operation type, the business key and the operation reference carried by
    the command that caused it. ``amount`` is payload and is compared, not
    used to identify. Identifying by amount would make two legitimate
    equal-amount captures indistinguishable, and would let a missing capture
    be cancelled by a duplicated one of the same amount.
    """

    at: Millis
    kind: str
    key: str
    ref: str
    amount: int
    meta: dict[str, Any] = field(default_factory=dict)
    #: Log position of the command that caused it.
    seq: int = -1

    @property
    def identity(self) -> tuple[str, str, str]:
        return (self.kind, self.key, self.ref)

    @property
    def idempotency_key(self) -> str:
        return ":".join(self.identity)

    def as_dict(self) -> dict:
        return {"at": self.at, "kind": self.kind, "key": self.key,
                "ref": self.ref, "amount": self.amount}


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

    def copy(self) -> "Observable":
        return Observable({k: dict(v) for k, v in self.values.items()})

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


#: An abstraction function: concrete state to observable.
Abstraction = Callable[[dict], Observable]


@dataclass(frozen=True)
class Snapshot:
    """An observable and the per-key log positions it reflects, read together.

    ``position[k]`` is the ``seq`` of the last command on key ``k`` the
    implementation had applied when the observable was read. ``arrivals[k]``
    lists the ``(seq, at)`` of every command on ``k`` it had applied, in log
    order; on the legacy side the lag clock reads the oldest of these the
    candidate has not reached.
    """

    observable_: Observable
    position: dict[str, int]
    arrivals: dict[str, tuple[tuple[int, Millis], ...]]
    taken_at: Millis
    concrete_: Any = None
    #: Intended emissions per key, read with the state and positions.
    effects: dict[str, tuple["Effect", ...]] = field(default_factory=dict)

    def observable(self) -> Observable:
        return self.observable_

    def concrete(self) -> Any:
        return self.concrete_

    def position_of(self, key: str) -> int:
        return self.position.get(key, NO_POSITION)

    def oldest_after(self, key: str, position: int) -> Millis | None:
        """Arrival time of the first command on ``key`` after ``position``."""
        arr = self.arrivals.get(key, ())
        i = bisect_right([s for s, _ in arr], position)
        return arr[i][1] if i < len(arr) else None


class Replica:
    """An implementation together with the log positions it has applied.

    ``apply`` updates the implementation's state and the key's position under
    one lock, and ``snapshot`` copies both under the same lock, so a snapshot
    cannot pair a state with a position it does not reflect. Replay in this
    harness is single-threaded and the lock is never contended; it is there to
    make the atomicity the correctness argument relies on explicit.
    """

    def __init__(self, impl) -> None:
        self.impl = impl
        self.position: dict[str, int] = {}
        self.arrivals: dict[str, list[tuple[int, Millis]]] = {}
        self._lock = threading.Lock()

    def apply(self, c: Command, *, arrived: Millis | None = None) -> None:
        """Apply one command, refusing one that is out of order or skips another.

        Redelivery of an already-applied position is refused too: the
        harness assumes each side applies each command once, in order, with
        no gaps (assumption A1). A deployment with at-least-once delivery
        would deduplicate by ``seq`` before this point.
        """
        with self._lock:
            prev = self.position.get(c.key, NO_POSITION)
            if c.seq <= prev:
                raise ValueError(
                    f"command {c.seq} on {c.key} is not after position {prev}: "
                    "both sides must consume one ordered log")
            if c.prev is not None and c.prev != prev:
                raise ValueError(
                    f"command {c.seq} on {c.key} follows {c.prev}, but this side is "
                    f"at {prev}: applying it would leave a gap")
            self.impl.apply(c)
            self.position[c.key] = c.seq
            self.arrivals.setdefault(c.key, []).append(
                (c.seq, c.at if arrived is None else arrived))

    def snapshot(self, at: Millis, *, concrete: bool = False) -> Snapshot:
        with self._lock:
            by_key: dict[str, list] = {}
            for e in getattr(self.impl, "intended", ()):
                by_key.setdefault(e.key, []).append(e)
            return Snapshot(
                observable_=self.impl.observable().copy(),
                position=dict(self.position),
                arrivals={k: tuple(v) for k, v in self.arrivals.items()},
                taken_at=at,
                concrete_=copy.deepcopy(self.impl.concrete()) if concrete else None,
                effects={k: tuple(v) for k, v in by_key.items()},
            )

    # Live views, for comparators that read the implementation directly.
    def observable(self) -> Observable:
        return self.impl.observable()

    def concrete(self) -> Any:
        return self.impl.concrete()


@dataclass
class MigrationContract:
    """What the two implementations have agreed to agree on.

    ``convergence_bound`` is how long a key may have unapplied commands on the
    candidate side before that is reported as lagging. It decides only between
    the two abstaining verdicts; it never turns a difference into a
    divergence, which is decided by position alignment alone.

    ``nondeterministic_fields`` names what the specification lets the two
    differ on, such as generated identifiers.

    ``tolerances`` are per-field allowances in minor units for the state
    comparison, and ``aggregate_bounds`` their counterpart on the summed
    signed difference across keys (see
    :func:`shadowmig.shadow.aggregate_drift`).

    ``candidate_may_emit`` says whether the candidate may reach a real sink.
    In a shadow deployment it may not, and any recorded sink call is a defect
    whatever the state comparison says.

    ``effect_order_matters`` makes the order of emissions on one key part of
    the contract. By default it is not, and emissions are compared as a bag.
    """

    name: str
    convergence_bound: Millis = 5_000
    nondeterministic_fields: frozenset[str] = frozenset()
    tolerances: dict[str, int] = field(default_factory=dict)
    candidate_may_emit: bool = False
    aggregate_bounds: dict[str, int] = field(default_factory=dict)
    effect_order_matters: bool = False

    def comparable(self, field_name: str) -> bool:
        return field_name not in self.nondeterministic_fields

    def within_tolerance(self, field_name: str, a: Any, b: Any) -> bool:
        tol = self.tolerances.get(field_name, 0)
        if tol and isinstance(a, int) and isinstance(b, int):
            return abs(a - b) <= tol
        return a == b

    def differing_fields(self, a: dict | None, b: dict | None) -> list[str] | None:
        """Fields on which two observable rows disagree under this contract.

        ``None`` means they agree. A row present on one side only is a
        difference, reported as ``["<missing>"]``.
        """
        if a is None and b is None:
            return None
        if a is None or b is None:
            return ["<missing>"]
        real = [f for f in sorted(set(a) | set(b))
                if self.comparable(f)
                and not self.within_tolerance(f, a.get(f), b.get(f))]
        return real or None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "convergence_bound": self.convergence_bound,
            "nondeterministic_fields": sorted(self.nondeterministic_fields),
            "tolerances": dict(self.tolerances),
            "candidate_may_emit": self.candidate_may_emit,
            "aggregate_bounds": dict(self.aggregate_bounds),
            "effect_order_matters": self.effect_order_matters,
        }
