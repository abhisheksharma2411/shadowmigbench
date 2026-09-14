"""The service being migrated: a settlement ledger for card payments.

Chosen because it is small enough to read in one sitting and still has the
properties that make stateful migrations go wrong. Captures accumulate rather
than replace. Refunds are clamped to what was actually captured. A fee is a
percentage of a whole number of cents, so somebody has to decide which way it
rounds. Authorisations expire, but not once they have been captured. None of
that is exotic; all of it is the kind of rule that survives in the legacy
implementation as a line of code nobody can point at the requirement for.

Money is integer minor units throughout. A migration benchmark whose headline
is a divergence in a monetary field cannot afford representation error in its
own reference implementation.

``LegacyLedger`` is the reference. Candidates live in :mod:`candidates` and are
this class with one rule changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .model import Command, Effect, Millis, Observable

#: Percentage fee retained on a capture, in basis points. 290 bp is an
#: ordinary card rate; the exact value matters only through how it rounds.
FEE_BP = 290

AUTHORIZE = "AUTHORIZE"
CAPTURE = "CAPTURE"
REFUND = "REFUND"
CHARGEBACK = "CHARGEBACK"
EXPIRE = "EXPIRE"

KINDS = (AUTHORIZE, CAPTURE, REFUND, CHARGEBACK, EXPIRE)


def fee_on(amount: int) -> int:
    """Fee in cents, rounded half away from zero.

    The rounding rule is stated here once because it is the single most
    common place a reimplementation drifts: banker's rounding, truncation and
    half-up all agree on most inputs and disagree on a thin set, which is
    exactly the set a test suite of round numbers misses.
    """
    scaled = amount * FEE_BP / 10_000
    return int(scaled + (0.5 if scaled >= 0 else -0.5))


@dataclass
class Account:
    """What the ledger knows about one order."""

    order: str
    authorized: int = 0
    captured: int = 0
    refunded: int = 0
    charged_back: int = 0
    fees: int = 0
    status: str = "none"
    #: Commands already applied, by their identity. Replaying one is a no-op.
    applied: set[str] = field(default_factory=set)

    @property
    def net(self) -> int:
        """What the merchant is owed after everything that has happened."""
        return self.captured - self.refunded - self.charged_back - self.fees


class LegacyLedger:
    """The reference implementation. Its behaviour is the specification."""

    name = "legacy"
    #: Whether this implementation's outward calls are stubbed when it runs in
    #: shadow. True for everything except the candidate whose sink was wired to
    #: production by mistake.
    shadow_safe = True

    def __init__(self, *, shadow: bool = False) -> None:
        self.accounts: dict[str, Account] = {}
        self.effects: list[Effect] = []
        #: Effects this implementation *would* have emitted. Recorded even when
        #: the sink is stubbed, so the two sides' outward behaviour can be
        #: compared without either of them acting.
        self.intended: list[Effect] = []
        self.shadow = shadow

    # -- helpers ----------------------------------------------------------
    def _account(self, order: str) -> Account:
        if order not in self.accounts:
            self.accounts[order] = Account(order=order)
        return self.accounts[order]

    def _command_id(self, c: Command) -> str:
        """What makes two commands the same command, in the sense of T8."""
        return f"{c.kind}:{c.key}:{c.payload.get('amount', 0)}:{c.payload.get('ref', c.seq)}"

    def _emit(self, at: Millis, kind: str, key: str, amount: int) -> None:
        e = Effect(at=at, kind=kind, key=key, amount=amount,
                   idempotency_key=f"{kind}:{key}:{amount}")
        self.intended.append(e)
        if self.shadow and self.shadow_safe:
            return                              # sink stubbed: recorded, not sent
        self.effects.append(e)

    # -- the rules --------------------------------------------------------
    def apply(self, c: Command) -> None:
        a = self._account(c.key)
        cid = self._command_id(c)
        if cid in a.applied:
            return                              # a repeat changes nothing
        a.applied.add(cid)
        amount = int(c.payload.get("amount", 0))

        if c.kind == AUTHORIZE:
            a.authorized += amount
            if a.status == "none":
                a.status = "authorized"

        elif c.kind == CAPTURE:
            if a.status in ("expired", "charged_back"):
                return                          # nothing left to capture
            # Captures accumulate and are clamped to what was authorised.
            room = max(0, a.authorized - a.captured)
            taken = min(amount, room)
            if taken <= 0:
                return
            a.captured += taken
            a.fees += fee_on(taken)
            a.status = "captured" if a.captured >= a.authorized else "part_captured"
            self._emit(c.at, "settle", c.key, taken)

        elif c.kind == REFUND:
            # A refund cannot exceed what is still held.
            room = max(0, a.captured - a.refunded - a.charged_back)
            given = min(amount, room)
            if given <= 0:
                return
            a.refunded += given
            a.status = "refunded" if a.refunded >= a.captured else a.status
            self._emit(c.at, "refund", c.key, given)

        elif c.kind == CHARGEBACK:
            room = max(0, a.captured - a.refunded - a.charged_back)
            taken = min(amount, room)
            if taken <= 0:
                return
            a.charged_back += taken
            a.status = "charged_back"
            self._emit(c.at, "reverse", c.key, taken)

        elif c.kind == EXPIRE:
            # An authorisation that has been captured, even partly, does not
            # expire. This is the rule reimplementations most often drop.
            if a.captured > 0:
                return
            a.status = "expired"

        else:
            raise ValueError(f"unknown command: {c.kind}")

    # -- what the migration contract compares -----------------------------
    def observable(self) -> Observable:
        """The projection the candidate has to agree with.

        Deliberately not the concrete state: ``applied`` is bookkeeping and
        the candidate is free to do it differently, or not at all if it
        deduplicates another way.
        """
        return Observable({
            order: {
                "authorized": a.authorized,
                "captured": a.captured,
                "refunded": a.refunded,
                "charged_back": a.charged_back,
                "fees": a.fees,
                "net": a.net,
                "status": a.status,
            }
            for order, a in self.accounts.items()
        })

    def concrete(self) -> dict[str, Any]:
        return {o: vars(a) for o, a in self.accounts.items()}
