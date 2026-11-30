"""The reference implementation means what the paper says it means."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from shadowmig.model import Command
from shadowmig.service import LegacyLedger, fee_on


def apply(ledger, *pairs, key="o1"):
    for i, (kind, amount) in enumerate(pairs):
        ledger.apply(Command(seq=i, at=i * 10, kind=kind, key=key,
                             payload={"amount": amount, "ref": f"r{i}"}))
    return ledger.observable().values.get(key, {})


def test_captures_accumulate_and_clamp():
    v = apply(LegacyLedger(), ("AUTHORIZE", 10_000), ("CAPTURE", 4_000), ("CAPTURE", 9_000))
    assert v["captured"] == 10_000


def test_refund_cannot_exceed_what_is_held():
    v = apply(LegacyLedger(), ("AUTHORIZE", 10_000), ("CAPTURE", 5_000), ("REFUND", 9_000))
    assert v["refunded"] == 5_000


def test_a_captured_authorisation_does_not_expire():
    v = apply(LegacyLedger(), ("AUTHORIZE", 10_000), ("CAPTURE", 3_000), ("EXPIRE", 0))
    assert v["status"] == "part_captured"


def test_an_uncaptured_authorisation_does_expire():
    v = apply(LegacyLedger(), ("AUTHORIZE", 10_000), ("EXPIRE", 0))
    assert v["status"] == "expired"


def test_a_repeated_command_changes_nothing():
    led = LegacyLedger()
    led.apply(Command(0, 0, "AUTHORIZE", "o1", {"amount": 10_000, "ref": "a"}))
    for _ in range(3):
        led.apply(Command(1, 10, "CAPTURE", "o1", {"amount": 4_000, "ref": "cap-1"}))
    assert led.observable().values["o1"]["captured"] == 4_000


@pytest.mark.parametrize("amount", [100, 101, 172, 173, 345, 1999, 49_900])
def test_fee_rounds_half_away_from_zero(amount):
    exact = amount * 290 / 10_000
    assert fee_on(amount) == int(exact + 0.5)


def test_rounding_and_truncation_actually_differ_somewhere():
    """Otherwise the numeric-semantics defect is untestable by construction."""
    differing = [a for a in range(100, 5_000)
                 if fee_on(a) != int(a * 290 / 10_000)]
    assert differing, "no amount separates rounding from truncation"


def test_shadow_mode_stubs_the_sink_but_records_the_intent():
    live = LegacyLedger()
    shadow = LegacyLedger(shadow=True)
    for led in (live, shadow):
        apply(led, ("AUTHORIZE", 10_000), ("CAPTURE", 10_000))
    assert live.sink_calls and not shadow.sink_calls
    assert [e.identity for e in shadow.intended] == [e.identity for e in live.intended]


def test_a_retry_with_the_same_reference_is_one_operation():
    """Identity is (type, key, reference); the amount does not make a new one."""
    led = LegacyLedger()
    led.apply(Command(0, 0, "AUTHORIZE", "o1", {"amount": 10_000, "ref": "a"}))
    led.apply(Command(1, 10, "CAPTURE", "o1", {"amount": 3_000, "ref": "cap-1"}))
    led.apply(Command(2, 20, "CAPTURE", "o1", {"amount": 3_000, "ref": "cap-1"}))
    led.apply(Command(3, 30, "CAPTURE", "o1", {"amount": 3_000, "ref": "cap-2"}))
    assert led.observable().values["o1"]["captured"] == 6_000
    assert [e.ref for e in led.intended] == ["cap-1", "cap-2"]
