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


def test_a_per_record_tolerance_hides_a_systematic_shave():
    """The paper's negative result, as an executable claim."""
    from shadowmig.candidates import ShavesWithinTolerance
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = MigrationContract(name="t", convergence_bound=400,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           tolerances={"fees": 5, "net": 5},
                           candidate_may_emit=True)
    w = build_workload(seed=1, n_orders=200)
    r = run_shadow(w, ShavesWithinTolerance, ct)
    assert r.contract.keys_reported == set()
    assert len(r.truly_divergent) > 100
    assert aggregate_drift(r.final_legacy, r.final_candidate, ct)["signed"]["fees"] > 0


def test_the_aggregate_bound_catches_it():
    from shadowmig.candidates import ShavesWithinTolerance
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = MigrationContract(name="t", convergence_bound=400,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           tolerances={"fees": 5, "net": 5},
                           aggregate_bounds={"fees": 100, "net": 100},
                           candidate_may_emit=True)
    w = build_workload(seed=1, n_orders=200)
    r = run_shadow(w, ShavesWithinTolerance, ct)
    assert aggregate_drift(r.final_legacy, r.final_candidate, ct)["breached"]


def test_the_aggregate_bound_leaves_honest_rounding_alone():
    """Without this the bound would be a check that fails every migration."""
    from shadowmig.candidates import RoundsBothWays
    from shadowmig.shadow import aggregate_drift

    ct = MigrationContract(name="t", convergence_bound=400,
                           nondeterministic_fields=frozenset({"internal_id"}),
                           tolerances={"fees": 5, "net": 5},
                           aggregate_bounds={"fees": 100, "net": 100},
                           candidate_may_emit=True)
    w = build_workload(seed=1, n_orders=200)
    r = run_shadow(w, RoundsBothWays, ct)
    drift = aggregate_drift(r.final_legacy, r.final_candidate, ct)
    assert not drift["breached"]
    # And the absolute deviation is comparable to the shave's, which is why
    # the bound has to be on the signed sum rather than on total deviation.
    assert drift["absolute"]["fees"] > 100


def test_the_bidirectional_control_is_stable_across_processes():
    """Python salts string hashing, so the direction must not come from hash()."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys; sys.path.insert(0, %r)\n"
        "from shadowmig.candidates import RoundsBothWays\n"
        "from shadowmig.model import MigrationContract\n"
        "from shadowmig.runner import run_shadow\n"
        "from shadowmig.shadow import aggregate_drift\n"
        "from shadowmig.workload import build_workload\n"
        "ct = MigrationContract(name='t', convergence_bound=400,\n"
        "                       tolerances={'fees': 5},\n"
        "                       aggregate_bounds={'fees': 100},\n"
        "                       candidate_may_emit=True)\n"
        "r = run_shadow(build_workload(seed=1, n_orders=200), RoundsBothWays, ct)\n"
        "print(aggregate_drift(r.final_legacy, r.final_candidate, ct)['signed']['fees'])\n"
    ) % str(root / "src")
    runs = {subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, check=True).stdout.strip()
            for _ in range(2)}
    assert len(runs) == 1, runs


def test_the_tolerance_probes_stay_out_of_the_main_catalogue():
    """E1's recall is about defects the contract claims to catch.

    A defect it declares itself unable to catch would drag that number down
    while saying nothing about it, so the two probes are kept separate and
    this asserts the separation rather than leaving it to file order.
    """
    from shadowmig.candidates import ALL, TOLERANCE_PROBES, TOLERANCE_PROBE_CLASS

    names = {c.name for c in ALL}
    assert names.isdisjoint({c.name for c in TOLERANCE_PROBES})
    assert set(TOLERANCE_PROBE_CLASS) == {c.name for c in TOLERANCE_PROBES}
    assert set(DEFECT_CLASS).isdisjoint(TOLERANCE_PROBE_CLASS)


def test_the_worked_instance_is_what_the_paper_says_it_is():
    """The paragraph's fee was typed and was a cent wrong.

    290 basis points on the $499.00 total is $14.47; the reference charges
    each capture separately and $249.50 attracts $7.2355, which rounds half
    away from zero to $7.24, twice. The difference is one cent from applying
    the rounding rule at a different granularity, which is the exact class of
    drift this paper is about.
    """
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
    from e9_worked_instance import KEY, run

    from shadowmig.candidates import OverwritingCapture
    from shadowmig.service import LegacyLedger

    reference, _ = run(LegacyLedger)
    candidate, _ = run(OverwritingCapture)

    assert reference["captured"] == 49900
    assert reference["fees"] == 1448
    assert reference["status"] == "captured"
    assert candidate["captured"] == 24950
    assert candidate["fees"] == 724
    assert candidate["status"] == "part_captured"
    # Charging on the total would give a different answer, which is the point.
    assert round(49900 * 290 / 10_000) == 1447


def test_nothing_distinguishes_them_until_the_second_capture():
    """The claim the contract's design rests on."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
    from e9_worked_instance import run

    from shadowmig.candidates import OverwritingCapture
    from shadowmig.service import LegacyLedger

    _, ref_trace = run(LegacyLedger)
    _, cand_trace = run(OverwritingCapture)
    assert ref_trace[0] == cand_trace[0]
    assert ref_trace[1] == cand_trace[1]
    assert ref_trace[2] != cand_trace[2]


def test_the_aggregate_bound_is_symmetric():
    """It has to catch the issuer taking money as well as the one losing it."""
    from shadowmig.candidates import (OverchargesWithinTolerance,
                                      ShavesWithinTolerance)
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = MigrationContract(name="t", convergence_bound=400,
                           tolerances={"fees": 5},
                           aggregate_bounds={"fees": 100},
                           candidate_may_emit=True)
    w = build_workload(seed=1, n_orders=200)
    drifts = {}
    for cls in (ShavesWithinTolerance, OverchargesWithinTolerance):
        r = run_shadow(w, cls, ct)
        d = aggregate_drift(r.final_legacy, r.final_candidate, ct)
        assert d["breached"], cls.name
        drifts[cls.name] = d["signed"]["fees"]
    a, b = drifts.values()
    assert a == -b, drifts


def test_a_short_enough_period_escapes_a_fixed_aggregate_bound():
    """The limitation the paper states, as a test.

    The bound is a threshold, so the drift has to accumulate past it. If a
    future change made this pass at any period length, the paragraph about a
    minimum detectable period would need removing.
    """
    from shadowmig.candidates import ShavesWithinTolerance
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = MigrationContract(name="t", convergence_bound=400,
                           tolerances={"fees": 5},
                           aggregate_bounds={"fees": 100},
                           candidate_may_emit=True)
    short = run_shadow(build_workload(seed=1, n_orders=50),
                       ShavesWithinTolerance, ct)
    long = run_shadow(build_workload(seed=1, n_orders=200),
                      ShavesWithinTolerance, ct)
    assert not aggregate_drift(short.final_legacy, short.final_candidate, ct)["breached"]
    assert aggregate_drift(long.final_legacy, long.final_candidate, ct)["breached"]
