"""The three verdicts, and what each one actually depends on."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from shadowmig.candidates import ALL, BENIGN, DEFECT_CLASS, DEFECTIVE
from shadowmig.model import MigrationContract, Verdict
from shadowmig.runner import outstanding_snapshot, run_shadow
from shadowmig.service import LegacyLedger
from shadowmig.shadow import abstraction_only, contract_check, naive_diff
from shadowmig.workload import build_workload


def contract(bound: int = 400) -> MigrationContract:
    return MigrationContract("test", convergence_bound=bound,
                             nondeterministic_fields=frozenset({"internal_id"}),
                             candidate_may_emit=True)


@pytest.fixture(scope="module")
def workload():
    return build_workload(n_orders=80, seed=9)


@pytest.mark.parametrize("cls", DEFECTIVE, ids=lambda c: c.name)
def test_every_defect_is_caught_by_some_check(cls, workload):
    r = run_shadow(workload, cls, contract())
    assert (r.contract.keys_reported or r.effects.n_divergent
            or r.emitted.n_divergent), f"{cls.name} slipped through every check"


@pytest.mark.parametrize("cls", (LegacyLedger,) + BENIGN, ids=lambda c: c.name)
def test_correct_candidates_raise_no_divergence(cls, workload):
    r = run_shadow(workload, cls, contract())
    assert not r.contract.keys_reported
    assert not r.effects.n_divergent
    assert not r.emitted.n_divergent


def test_the_naive_diff_reports_the_reference_against_itself(workload):
    """The baseline's problem, pinned down: it cannot even recognise identity."""
    r = run_shadow(workload, LegacyLedger, contract())
    assert {d.key for d in r.naive.divergences}, "expected the naive diff to fire"
    assert not r.contract.keys_reported


def test_slow_but_correct_is_lagging_not_divergent(workload):
    r = run_shadow(workload, next(c for c in BENIGN if c.name == "slow_but_correct"),
                   contract())
    assert r.contract.keys_lagging
    assert not r.contract.keys_reported


@pytest.mark.parametrize("bound", [0, 1, 400, 100_000])
def test_correctness_does_not_depend_on_the_bound(bound, workload):
    """The finding that restated the contract.

    Sweeping the bound leaves precision and recall untouched, because what
    makes the check sound is the catch-up test rather than the bound.
    """
    for cls in (LegacyLedger,) + ALL:
        r = run_shadow(workload, cls, contract(bound))
        truth = r.truly_divergent
        assert not (r.contract.keys_reported - truth), f"{cls.name} at bound {bound}"
        assert not (truth - r.contract.keys_reported), f"{cls.name} at bound {bound}"


def test_outstanding_snapshot_is_about_catching_up():
    assert outstanding_snapshot({"a": 10}, {"a": 10}) == {}
    assert outstanding_snapshot({"a": 10}, {"a": 9}) == {"a": 10}
    assert outstanding_snapshot({"a": 10}, {}) == {"a": 10}


def test_a_difference_on_a_key_still_in_flight_is_undetermined():
    from shadowmig.service import Account

    legacy, candidate = LegacyLedger(), LegacyLedger()
    legacy.accounts["o1"] = Account(order="o1", authorized=100, captured=100)
    candidate.accounts["o1"] = Account(order="o1", authorized=100, captured=0)
    ct = contract(bound=500)
    inflight = contract_check(legacy, candidate, ct, at=100, outstanding={"o1": 0})
    assert [d.verdict for d in inflight] == [Verdict.UNDETERMINED]
    behind = contract_check(legacy, candidate, ct, at=5_000, outstanding={"o1": 0})
    assert [d.verdict for d in behind] == [Verdict.LAGGING]
    caught_up = contract_check(legacy, candidate, ct, at=5_000, outstanding={})
    assert [d.verdict for d in caught_up] == [Verdict.DIVERGENT]


def test_declared_nondeterministic_fields_are_not_differences():
    from shadowmig.service import Account

    legacy, candidate = LegacyLedger(), LegacyLedger()
    legacy.accounts["o1"] = Account(order="o1", authorized=100)
    candidate.accounts["o1"] = Account(order="o1", authorized=100)
    ct = contract()
    # Same state, but the candidate stamps an identifier the contract permits.
    obs = candidate.observable()
    obs.values["o1"]["internal_id"] = "cand-1"
    candidate.observable = lambda: obs            # type: ignore[assignment]
    assert not contract_check(legacy, candidate, ct, at=1_000, outstanding={})
    assert abstraction_only(legacy, candidate, ct, at=1_000) == []
