"""Command sequences, built so that defects need a sequence to show.

A migration defect that shows on the first command is not the interesting
case; a test suite finds those. The sequences here are the ones that take a
particular history before anything differs: a second partial capture before an
overwriting implementation is caught, a refund after a chargeback before a
missing clamp matters, an expiry after a capture before a dropped guard does.

Each order's inter-command gaps are multiplied by a factor drawn from
``GAP_SCALES``. With gaps of tens of ticks only, every gap would be shorter
than the candidate's lag, the candidate would never be level with the legacy
on an order between two of its commands, and a live comparison could only
ever decide at an order's last command. Longer gaps give the comparison
intermediate prefixes at which both sides are level.

Amounts are drawn to include values that land on a rounding boundary. At a fee
of 290 basis points an amount is a boundary case when ``amount * 290 / 10000``
has a fractional part near a half, and those are mixed in deliberately: a
workload of round hundreds would never separate truncation from rounding.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

from .model import Command
from .service import AUTHORIZE, CAPTURE, CHARGEBACK, EXPIRE, FEE_BP, REFUND

#: Sequences that exercise one awkward rule each, named for what they probe.
PATTERNS = (
    "simple_capture",
    "split_capture",
    "capture_then_expire",
    "capture_then_chargeback_then_refund",
    "over_refund_attempt",
    "duplicate_commands",
    "partial_refund",
    "authorize_then_expire",
    "chargeback_then_capture",
    "refund_then_refund",
)


#: Per-order multipliers on the gaps between an order's commands.
GAP_SCALES = (1, 2, 4, 8)


def boundary_amounts(n: int, rng: random.Random) -> list[int]:
    """Amounts whose fee lands near a half cent, plus ordinary ones.

    Half the draws are boundary cases. Without them, truncation and rounding
    agree on every input in the workload and the numeric-semantics defect is
    invisible -- which is the same reason it survives a real test suite.
    """
    out: list[int] = []
    while len(out) < n:
        if rng.random() < 0.5:
            base = rng.randrange(500, 250_000)
            frac = (base * FEE_BP / 10_000) % 1.0
            if 0.40 <= frac <= 0.60:
                out.append(base)
        else:
            out.append(rng.choice([1999, 4900, 9900, 24900, 49900, 99900, 149900]))
    return out


@dataclass
class Workload:
    commands: list[Command]
    horizon: int
    seed: int
    patterns: dict[str, int] = field(default_factory=dict)
    #: Orders that existed before the cutover, with their state. A migration
    #: that does not carry these over is wrong about them and right about
    #: everything after, which no comparison of new traffic alone reveals.
    preexisting: dict[str, dict] = field(default_factory=dict)
    gap_scales: dict[int, int] = field(default_factory=dict)

    def fingerprint(self) -> str:
        h = hashlib.sha256()
        for c in self.commands:
            h.update(f"{c.seq}|{c.at}|{c.kind}|{c.key}|{c.payload}\n".encode())
        return h.hexdigest()[:16]

    def stats(self) -> dict:
        kinds: dict[str, int] = {}
        for c in self.commands:
            kinds[c.kind] = kinds.get(c.kind, 0) + 1
        return {
            "commands": len(self.commands),
            "orders": len({c.key for c in self.commands}),
            "horizon": self.horizon,
            "kinds": kinds,
            "patterns": dict(self.patterns),
            "preexisting": len(self.preexisting),
            "gap_scales": {str(k): v for k, v in self.gap_scales.items()},
            "fingerprint": self.fingerprint(),
        }


def _emit(pattern: str, order: str, amount: int, t: int, scale: int = 1) -> list[Command]:
    def c(kind: str, amt: int, dt: int, ref: str = "") -> Command:
        return Command(seq=0, at=t + dt * scale, kind=kind, key=order,
                       payload={"amount": amt, "ref": ref or f"{kind.lower()}-1"})

    half = max(1, amount // 2)
    rest = amount - half

    if pattern == "simple_capture":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, amount, 40)]
    if pattern == "split_capture":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, half, 30, "cap-1"),
                c(CAPTURE, rest, 70, "cap-2")]
    if pattern == "capture_then_expire":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, half, 30), c(EXPIRE, 0, 90)]
    if pattern == "capture_then_chargeback_then_refund":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, amount, 30),
                c(CHARGEBACK, half, 70), c(REFUND, amount, 110)]
    if pattern == "over_refund_attempt":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, half, 30),
                c(REFUND, amount, 70)]
    if pattern == "duplicate_commands":
        # The repeat has to have room to take effect. Repeating a capture that
        # already took the whole authorisation changes nothing even in an
        # implementation with no idempotency at all, so the first version of
        # this pattern could not tell the two apart.
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, half, 30, "cap-1"),
                c(CAPTURE, half, 60, "cap-1")]
    if pattern == "partial_refund":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, amount, 30),
                c(REFUND, half, 80)]
    if pattern == "authorize_then_expire":
        return [c(AUTHORIZE, amount, 0), c(EXPIRE, 0, 60)]
    if pattern == "chargeback_then_capture":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, half, 30),
                c(CHARGEBACK, half, 60), c(CAPTURE, rest, 100, "cap-2")]
    if pattern == "refund_then_refund":
        return [c(AUTHORIZE, amount, 0), c(CAPTURE, amount, 30),
                c(REFUND, half, 70, "ref-1"), c(REFUND, rest, 110, "ref-2")]
    raise ValueError(f"unknown pattern: {pattern}")


def build_workload(*, n_orders: int = 200, seed: int = 0,
                   preexisting_orders: int = 12, spacing: int = 60) -> Workload:
    """Interleave ``n_orders`` orders, one pattern each, across a timeline."""
    rng = random.Random(seed)
    amounts = boundary_amounts(n_orders, rng)
    commands: list[Command] = []
    counts: dict[str, int] = {}
    scales: dict[int, int] = {}

    for i in range(n_orders):
        pattern = PATTERNS[i % len(PATTERNS)]
        counts[pattern] = counts.get(pattern, 0) + 1
        start = rng.randrange(0, max(1, n_orders * spacing))
        scale = rng.choice(GAP_SCALES)
        scales[scale] = scales.get(scale, 0) + 1
        commands.extend(_emit(pattern, f"ord-{seed}-{i:04d}", amounts[i], start, scale))

    commands.sort(key=lambda c: (c.at, c.key, c.kind))
    last: dict[str, int] = {}
    numbered = []
    for i, c in enumerate(commands):
        numbered.append(Command(seq=i, at=c.at, kind=c.kind, key=c.key,
                                payload=c.payload, prev=last.get(c.key, -1)))
        last[c.key] = i
    commands = numbered

    # Orders already in the ledger at cutover, with a settled history.
    pre: dict[str, dict] = {}
    for j in range(preexisting_orders):
        amt = amounts[j % len(amounts)]
        pre[f"pre-{seed}-{j:03d}"] = {
            "authorized": amt, "captured": amt, "refunded": 0,
            "charged_back": 0, "fees": int(amt * FEE_BP / 10_000 + 0.5),
            "status": "captured",
        }

    horizon = (max((c.at for c in commands), default=0)) + 10 * spacing
    return Workload(commands=commands, horizon=horizon, seed=seed,
                    patterns=counts, preexisting=pre,
                    gap_scales=dict(sorted(scales.items())))
