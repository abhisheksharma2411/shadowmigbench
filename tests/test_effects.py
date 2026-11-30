"""Effect equivalence on operation identity, with amount as payload."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from shadowmig.model import Effect, MigrationContract
from shadowmig.shadow import effect_check, emission_check

CT = MigrationContract("effects")


def settle(ref, amount, key="o1", at=0):
    return Effect(at=at, kind="settle", key=key, ref=ref, amount=amount)


def kinds(found):
    return sorted(d.kind for d in found)


def test_two_legitimate_equal_amount_operations_are_two_operations():
    legacy = [settle("cap-1", 500), settle("cap-2", 500)]
    assert effect_check(legacy, list(legacy), CT, 0) == []
    # Losing one is a missing emission even though an equal amount remains.
    assert kinds(effect_check(legacy, legacy[:1], CT, 0)) == ["missing_effect"]


def test_one_missing_and_another_duplicated_at_equal_amounts_is_caught():
    """The case an amount-based identity cancels out."""
    legacy = [settle("cap-1", 500), settle("cap-2", 500)]
    candidate = [settle("cap-1", 500), settle("cap-1", 500)]
    found = effect_check(legacy, candidate, CT, 0)
    assert kinds(found) == ["duplicate_effect", "missing_effect"]
    by_amount = lambda es: sorted((e.kind, e.key, e.amount) for e in es)  # noqa: E731
    assert by_amount(legacy) == by_amount(candidate), "an amount identity would see nothing"


def test_reordered_emissions_are_equivalent_when_order_is_outside_the_contract():
    legacy = [settle("cap-1", 300, at=1), settle("cap-2", 700, at=2)]
    candidate = [settle("cap-2", 700, at=1), settle("cap-1", 300, at=2)]
    assert effect_check(legacy, candidate, CT, 0) == []
    ordered = MigrationContract("ordered", effect_order_matters=True)
    assert kinds(effect_check(legacy, candidate, ordered, 0)) == ["reordered_effect"]


def test_a_duplicate_of_the_same_operation_is_detected():
    legacy = [settle("cap-1", 300)]
    candidate = [settle("cap-1", 300), settle("cap-1", 300)]
    assert kinds(effect_check(legacy, candidate, CT, 0)) == ["duplicate_effect"]


def test_the_same_operation_with_a_different_amount_is_a_payload_mismatch():
    assert kinds(effect_check([settle("cap-1", 300)], [settle("cap-1", 301)], CT, 0)) \
        == ["amount_mismatch"]


def test_identity_includes_the_key_and_the_type():
    a = [settle("cap-1", 300, key="o1")]
    b = [settle("cap-1", 300, key="o2")]
    assert kinds(effect_check(a, b, CT, 0)) == ["extra_effect", "missing_effect"]
    refund = [Effect(at=0, kind="refund", key="o1", ref="cap-1", amount=300)]
    assert kinds(effect_check(a, refund, CT, 0)) == ["extra_effect", "missing_effect"]


def test_an_emission_the_legacy_never_made_is_extra_not_duplicate():
    assert kinds(effect_check([], [settle("cap-2", 300)], CT, 0)) == ["extra_effect"]


def test_order_is_still_checked_on_keys_without_other_findings():
    ordered = MigrationContract("ordered", effect_order_matters=True)
    legacy = [settle("a", 1, key="o1"), settle("b", 2, key="o1"), settle("x", 5, key="o2")]
    candidate = [settle("b", 2, key="o1"), settle("a", 1, key="o1")]      # o2 missing
    found = effect_check(legacy, candidate, ordered, 0)
    assert sorted((d.kind, d.key) for d in found) == [("missing_effect", "o2"),
                                                     ("reordered_effect", "o1")]


def test_recorded_sink_calls_are_findings_only_when_emission_is_forbidden():
    calls = [settle("cap-1", 300)]
    assert len(emission_check(calls, MigrationContract("shadow"), 0)) == 1
    assert emission_check(calls, MigrationContract("live", candidate_may_emit=True), 0) == []


def test_not_idempotent_intends_a_second_emission_for_one_reference():
    from shadowmig.candidates import NotIdempotent
    from shadowmig.model import Command
    from shadowmig.service import LegacyLedger

    log = [Command(0, 0, "AUTHORIZE", "o1", {"amount": 1000, "ref": "a"}),
           Command(1, 10, "CAPTURE", "o1", {"amount": 400, "ref": "cap-1"}),
           Command(2, 20, "CAPTURE", "o1", {"amount": 400, "ref": "cap-1"})]
    ref, cand = LegacyLedger(shadow=True), NotIdempotent(shadow=True)
    for c in log:
        ref.apply(c)
        cand.apply(c)
    assert kinds(effect_check(ref.intended, cand.intended, CT, 0)) == ["duplicate_effect"]
