"""Candidate migrations: the legacy ledger with one thing changed.

Two groups, and keeping them apart is the point of the benchmark.

**Defective** candidates are wrong for a shadow deployment. Ten change one
ledger rule, so that given the right sequence of commands they differ in the
observable state or in the simulated emissions: rounding, clamping,
accumulation, status transitions, sign, idempotency and initial state. The
eleventh, ``EmitsInShadow``, is state-equivalent to the reference and
defective only as a shadow deployment, because its sink is not stubbed.

**Benign** candidates are correct and still produce differences a naive
comparison reports. One stores money as a string and names its fields
differently. One generates its own internal identifiers. One is simply slower.
A shadow deployment sees all of these as "the new system disagrees", and a
checker that cannot dismiss them produces a stream nobody reads.

The defects are not subtle in the code; they are subtle in the traffic. Most of
them need a particular sequence -- a partial capture then another, a refund
after a chargeback, an expiry after a capture -- before any difference appears,
so an ordinary fixed example-based suite may miss them unless those histories
are represented in it.

A candidate is assumed to run with its outward calls stubbed, which is what a
shadow deployment does; ``shadow_safe = False`` marks the one that does not.
All outward calls go to an in-process recording sink; nothing is connected to
a payment provider.

Two further groups sit outside the corpus and its counts:
``TOLERANCE_PROBES`` (E8) and ``ORACLE_PROBES``, a candidate whose divergence
is transient and which a final-state comparison cannot see.
"""

from __future__ import annotations

import hashlib

from typing import Any

from .model import Command, Observable
from .service import (
    AUTHORIZE,
    CAPTURE,
    CHARGEBACK,
    EXPIRE,
    REFUND,
    Account,
    LegacyLedger,
    fee_on,
)

# --- defective ------------------------------------------------------------


class TruncatedFee(LegacyLedger):
    """Fee truncated instead of rounded half away from zero.

    The numeric-semantics drift. Agrees with the reference on most amounts and
    disagrees on a thin set, so a suite of round numbers never sees it.
    """

    name = "truncated_fee"

    def apply(self, c: Command) -> None:
        if c.kind != CAPTURE:
            return super().apply(c)
        a = self._account(c.key)
        cid = self._command_id(c)
        if cid in a.applied:
            return
        a.applied.add(cid)
        if a.status in ("expired", "charged_back"):
            return
        amount = int(c.payload.get("amount", 0))
        taken = min(amount, max(0, a.authorized - a.captured))
        if taken <= 0:
            return
        a.captured += taken
        a.fees += int(taken * 290 / 10_000)          # truncation, not rounding
        a.status = "captured" if a.captured >= a.authorized else "part_captured"
        self._emit(c, "settle", taken)


class UnclampedRefund(LegacyLedger):
    """Refunds are not clamped to what is still held.

    Refunding more than was captured is refused by the reference and allowed
    here, which only shows once a refund follows a chargeback or a second
    refund.
    """

    name = "unclamped_refund"

    def apply(self, c: Command) -> None:
        if c.kind != REFUND:
            return super().apply(c)
        a = self._account(c.key)
        cid = self._command_id(c)
        if cid in a.applied:
            return
        a.applied.add(cid)
        given = int(c.payload.get("amount", 0))
        if given <= 0:
            return
        a.refunded += given                          # no clamp
        a.status = "refunded" if a.refunded >= a.captured else a.status
        self._emit(c, "refund", given)


class OverwritingCapture(LegacyLedger):
    """Captures replace rather than accumulate.

    Invisible until a second partial capture arrives on the same order.
    """

    name = "overwriting_capture"

    def apply(self, c: Command) -> None:
        if c.kind != CAPTURE:
            return super().apply(c)
        a = self._account(c.key)
        cid = self._command_id(c)
        if cid in a.applied:
            return
        a.applied.add(cid)
        if a.status in ("expired", "charged_back"):
            return
        amount = int(c.payload.get("amount", 0))
        taken = min(amount, a.authorized)
        if taken <= 0:
            return
        a.captured = taken                           # assignment, not +=
        a.fees = fee_on(taken)
        a.status = "captured" if a.captured >= a.authorized else "part_captured"
        self._emit(c, "settle", taken)


class ExpiresAfterCapture(LegacyLedger):
    """Expiry is applied even when the authorisation has been captured."""

    name = "expires_after_capture"

    def apply(self, c: Command) -> None:
        if c.kind != EXPIRE:
            return super().apply(c)
        a = self._account(c.key)
        cid = self._command_id(c)
        if cid in a.applied:
            return
        a.applied.add(cid)
        a.status = "expired"                         # no captured > 0 guard


class ChargebackSign(LegacyLedger):
    """A chargeback adds to the balance instead of removing from it."""

    name = "chargeback_sign"

    def apply(self, c: Command) -> None:
        if c.kind != CHARGEBACK:
            return super().apply(c)
        a = self._account(c.key)
        cid = self._command_id(c)
        if cid in a.applied:
            return
        a.applied.add(cid)
        taken = min(int(c.payload.get("amount", 0)),
                    max(0, a.captured - a.refunded - a.charged_back))
        if taken <= 0:
            return
        a.charged_back -= taken                      # sign error
        a.status = "charged_back"
        self._emit(c, "reverse", taken)


class NotIdempotent(LegacyLedger):
    """A repeated command is applied again.

    The candidate diverges in state and intends a second emission for the
    same operation reference.
    """

    name = "not_idempotent"

    def apply(self, c: Command) -> None:
        a = self._account(c.key)
        a.applied.discard(self._command_id(c))       # forget we saw it
        super().apply(c)


class StatusOnPartialRefund(LegacyLedger):
    """Marks an order refunded on any refund, not only a full one."""

    name = "status_on_partial_refund"

    def apply(self, c: Command) -> None:
        if c.kind != REFUND:
            return super().apply(c)
        before = self._account(c.key).refunded
        super().apply(c)
        a = self._account(c.key)
        if a.refunded > before:
            a.status = "refunded"


class CaptureAfterChargeback(LegacyLedger):
    """Allows a capture once the order has been charged back."""

    name = "capture_after_chargeback"

    def apply(self, c: Command) -> None:
        if c.kind == CAPTURE:
            a = self._account(c.key)
            if a.status == "charged_back":
                a.status = "part_captured"           # drop the guard
        super().apply(c)


class MissingInitialState(LegacyLedger):
    """Starts empty for orders that existed before the migration.

    The candidate is correct from the cutover onwards and wrong about
    everything before it, which a comparison of new traffic alone never shows.
    """

    name = "missing_initial_state"

    def seed(self, accounts: dict[str, Account]) -> None:
        return                                        # deliberately ignores it


class FeeOnGross(LegacyLedger):
    """Charges the fee again on a refund instead of leaving it alone."""

    name = "fee_on_gross"

    def apply(self, c: Command) -> None:
        before = self._account(c.key).refunded
        super().apply(c)
        a = self._account(c.key)
        if c.kind == REFUND and a.refunded > before:
            a.fees += fee_on(a.refunded - before)


class EmitsInShadow(LegacyLedger):
    """State-equivalent to the reference, with its sink not stubbed.

    A shadow candidate is supposed to have its outward calls stubbed. This one
    takes its sink from the same configuration as the legacy, so every
    emission it intends is recorded as a sink call. Connected to a real
    provider it would have produced duplicate provider calls for the length
    of the rollout while its state stayed equivalent. State comparison cannot
    find it; the emission check does.
    """

    name = "emits_in_shadow"
    shadow_safe = False


# --- benign ---------------------------------------------------------------


class RepresentationalRewrite(LegacyLedger):
    """Correct, and stores everything differently.

    Money as decimal strings, fields under new names, accounts in a nested
    structure. A diff of concrete state reports every order as different; the
    abstraction maps it back and the contract reports nothing.
    """

    name = "representational_rewrite"

    def concrete(self) -> dict[str, Any]:
        return {
            "ledger_v2": [
                {
                    "order_ref": o,
                    "auth_amount_str": f"{a.authorized / 100:.2f}",
                    "settled_amount_str": f"{a.captured / 100:.2f}",
                    "returned_amount_str": f"{a.refunded / 100:.2f}",
                    "reversed_amount_str": f"{a.charged_back / 100:.2f}",
                    "commission_str": f"{a.fees / 100:.2f}",
                    "state_code": {
                        "none": 0, "authorized": 1, "part_captured": 2,
                        "captured": 3, "refunded": 4, "charged_back": 5,
                        "expired": 6,
                    }[a.status],
                }
                for o, a in sorted(self.accounts.items())
            ]
        }


class GeneratesOwnIds(LegacyLedger):
    """Correct, and stamps each account with an identifier of its own."""

    name = "generates_own_ids"

    @staticmethod
    def _id(order: str) -> str:
        digest = hashlib.blake2b(order.encode(), digest_size=4).hexdigest()
        return f"cand-{digest}"

    def observable(self) -> Observable:
        obs = super().observable()
        for order, values in obs.values.items():
            values["internal_id"] = self._id(order)
        return obs

    def concrete(self) -> dict[str, Any]:
        out = super().concrete()
        return {o: {**v, "internal_id": self._id(o)} for o, v in out.items()}


class SlowButCorrect(LegacyLedger):
    """Correct, and behind. The lag is applied by the harness, not here."""

    name = "slow_but_correct"


DEFECTIVE = (
    TruncatedFee, UnclampedRefund, OverwritingCapture, ExpiresAfterCapture,
    ChargebackSign, NotIdempotent, StatusOnPartialRefund,
    CaptureAfterChargeback, MissingInitialState, FeeOnGross, EmitsInShadow,
)
BENIGN = (RepresentationalRewrite, GeneratesOwnIds, SlowButCorrect)
ALL = DEFECTIVE + BENIGN

#: What each defective candidate breaks. Ground truth for the evaluation,
#: recorded independently of anything the checker looks for.
DEFECT_CLASS = {
    "truncated_fee": "numeric_semantics",
    "unclamped_refund": "missing_guard",
    "overwriting_capture": "accumulation",
    "expires_after_capture": "state_transition",
    "chargeback_sign": "sign",
    "not_idempotent": "idempotency",
    "status_on_partial_refund": "state_transition",
    "capture_after_chargeback": "missing_guard",
    "missing_initial_state": "initial_state",
    "fee_on_gross": "numeric_semantics",
    "emits_in_shadow": "unstubbed_sink",
}
BENIGN_CLASS = {
    "representational_rewrite": "representation",
    "generates_own_ids": "nondeterminism",
    "slow_but_correct": "lag",
}


class ShavesWithinTolerance(LegacyLedger):
    """Short by a fixed amount on every applied capture, and small enough to be allowed.

    A migration contract lets a field be compared with a tolerance. The
    declaration is sensible on its face -- two implementations may round a fee
    differently, and failing a migration over a cent is not useful -- and it is
    a per-comparison allowance with no aggregate counterpart. A candidate that
    is short by exactly the tolerance on every order is inside the allowance on
    every comparison and short by the tolerance times the order count in total.

    This is the defect the contract is not merely poor at detecting but
    declared unable to detect, which is a different thing and worth exhibiting
    rather than describing. Its size is set by the harness to match whatever
    tolerance is under test.
    """

    name = "shaves_within_tolerance"
    #: Minor units removed from each capture's fee. Set by the experiment.
    shave = 1

    def apply(self, c: Command) -> None:
        before = self._account(c.key).captured
        super().apply(c)
        a = self._account(c.key)
        if c.kind != CAPTURE or a.captured == before:
            return                      # only captures that took effect
        if a.fees >= self.shave:
            a.fees -= self.shave


class RoundsBothWays(LegacyLedger):
    """Off by a cent either way per applied capture: what a tolerance is for.

    The control for :class:`ShavesWithinTolerance`. Two implementations that
    compute a fee in a different but equivalent order disagree by a cent on
    some orders and by a cent the other way on others, and a migration that
    failed over that would be useless. The per-record tolerance permits both
    this and the shave; the aggregate bound has to permit this one and not the
    other, or it is not worth adding.

    The direction is a function of the business key, so a run is reproducible
    and the split is close to even without being random. It is a digest rather
    than ``hash``: Python salts string hashing per process, which would make
    this candidate's drift differ between runs and quietly turn the control
    into noise.
    """

    name = "rounds_both_ways"

    def apply(self, c: Command) -> None:
        before = self._account(c.key).captured
        super().apply(c)
        a = self._account(c.key)
        if c.kind != CAPTURE or a.captured == before:
            return                      # only captures that took effect
        digest = hashlib.blake2b(c.key.encode(), digest_size=8).digest()
        step = 1 if digest[0] % 2 == 0 else -1
        if a.fees + step >= 0:
            a.fees += step


class OverchargesWithinTolerance(ShavesWithinTolerance):
    """The shave in the other direction.

    A tolerance is symmetric and the aggregate bound has to be too, or it
    catches issuers who lose money and not issuers who take it. Same magnitude,
    opposite sign, and the signed sum should have the opposite sign with the
    same size.
    """

    name = "overcharges_within_tolerance"

    def apply(self, c: Command) -> None:
        before = self._account(c.key).captured
        LegacyLedger.apply(self, c)
        a = self._account(c.key)
        if c.kind != CAPTURE or a.captured == before:
            return                      # only captures that took effect
        a.fees += self.shave

#: The three candidates E8 uses, kept out of ``DEFECTIVE`` on purpose.
#:
#: They belong to a different question. The eleven in ``DEFECTIVE`` are defects
#: the contract is meant to catch, and adding a defect it declares itself
#: unable to catch to that catalogue would lower a recall figure that is about
#: something else. These three are a matched set: two systematic drifts in
#: opposite directions and one honest bidirectional rounding, and they are only
#: meaningful together.
TOLERANCE_PROBES = (ShavesWithinTolerance, OverchargesWithinTolerance,
                    RoundsBothWays)

TOLERANCE_PROBE_CLASS = {
    "shaves_within_tolerance": "inside_the_declared_tolerance",
    "overcharges_within_tolerance": "inside_the_declared_tolerance",
    "rounds_both_ways": "inside_the_declared_tolerance",
}


# --- oracle probe -----------------------------------------------------------


class DeferredPartialFee(LegacyLedger):
    """Books the fee on a partial capture only when the next command arrives.

    After a partial capture the reference holds the fee and this candidate
    does not, so the two disagree on ``fees`` and ``net`` at that prefix. The
    deferred fee is booked, exactly, when the next command on the order is
    applied, after which they agree again. In this workload every partial
    capture is followed by another command, so after the whole log the two
    agree on every key. A comparison of final states finds nothing; a
    comparison at an aligned prefix inside the window finds the difference,
    and is right to.
    """

    name = "deferred_partial_fee"

    def __init__(self, *, shadow: bool = False) -> None:
        super().__init__(shadow=shadow)
        self._deferred: dict[str, int] = {}

    def apply(self, c: Command) -> None:
        a = self._account(c.key)
        a.fees += self._deferred.pop(c.key, 0)
        before = a.fees
        super().apply(c)
        if c.kind == CAPTURE and a.status == "part_captured" and a.fees > before:
            self._deferred[c.key] = a.fees - before
            a.fees = before


#: Outside the corpus: exercises the ground truth rather than the contract.
ORACLE_PROBES = (DeferredPartialFee,)
ORACLE_PROBE_CLASS = {"deferred_partial_fee": "transient_divergence"}

