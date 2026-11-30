"""The verdict rules, the oracle, and the cases the correctness argument rests on."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

import pytest

from shadowmig.candidates import (ALL, BENIGN, DEFECT_CLASS, DEFECTIVE,
                                  ORACLE_PROBES, DeferredPartialFee)
from shadowmig.model import Command, MigrationContract, Replica, Verdict
from shadowmig.runner import position_oracle, run_shadow, score
from shadowmig.service import Account, LegacyLedger
from shadowmig.shadow import classify, contract_check
from shadowmig.workload import build_workload


def contract(bound: int = 400, **kw) -> MigrationContract:
    return MigrationContract("test", convergence_bound=bound,
                             nondeterministic_fields=frozenset({"internal_id"}), **kw)


def cmd(seq, at, kind="CAPTURE", key="o1", amount=100, ref=None):
    return Command(seq=seq, at=at, kind=kind, key=key,
                   payload={"amount": amount, "ref": ref or f"r{seq}"})


@pytest.fixture(scope="module")
def workload():
    return build_workload(n_orders=80, seed=9)


@pytest.fixture(scope="module")
def runs(workload):
    ct = contract()
    return {cls.name: run_shadow(workload, cls, ct)
            for cls in (LegacyLedger,) + ALL + ORACLE_PROBES}


# --- the corpus -------------------------------------------------------------

def test_corpus_is_one_reference_and_fourteen_candidates():
    assert len(DEFECTIVE) == 11 and len(BENIGN) == 3 and len(ALL) == 14
    assert set(DEFECT_CLASS) == {c.name for c in DEFECTIVE}
    assert DeferredPartialFee not in ALL


@pytest.mark.parametrize("cls", DEFECTIVE, ids=lambda c: c.name)
def test_every_defect_is_caught_by_some_check(cls, runs):
    r = runs[cls.name]
    assert (r.contract.keys_reported or r.effects.n_divergent
            or r.emitted.n_divergent), f"{cls.name} slipped through every check"


@pytest.mark.parametrize("cls", (LegacyLedger,) + BENIGN, ids=lambda c: c.name)
def test_correct_candidates_raise_nothing(cls, runs):
    r = runs[cls.name]
    assert not r.contract.keys_reported
    assert not r.effects.n_divergent
    assert not r.emitted.n_divergent


def test_emits_in_shadow_is_state_equivalent_and_caught_only_by_emission(runs):
    r = runs["emits_in_shadow"]
    assert not r.contract.keys_reported and not r.effects.n_divergent
    assert r.emitted.n_divergent == len(r.final_candidate.intended) > 0


def test_the_raw_diff_reports_the_reference_against_itself(runs):
    r = runs["legacy"]
    assert r.naive.divergences, "expected the raw diff to fire on identity"
    assert not r.contract.keys_reported


def test_slow_but_correct_is_lagging_not_divergent(runs):
    r = runs["slow_but_correct"]
    assert r.contract.keys_lagging
    assert not r.contract.keys_reported


# --- the proposition, checked on every run ---------------------------------

@pytest.mark.parametrize("name", [c.name for c in (LegacyLedger,) + ALL + ORACLE_PROBES])
def test_at_aligned_positions_the_verdict_is_the_oracle(name, runs):
    """DIVERGENT exactly when the prefix oracle says so, at every aligned observation.

    This is the proposition in shadow.py, and it holds only because the
    ledger's rows are key-local (A3). It is checked rather than assumed.
    """
    r = runs[name]
    aligned = [o for o in r.observations if o.aligned]
    assert aligned
    for o in aligned:
        assert (o.verdict is Verdict.DIVERGENT) == o.truth, (name, o)


@pytest.mark.parametrize("name", [c.name for c in (LegacyLedger,) + ALL + ORACLE_PROBES])
def test_the_contract_never_reports_a_false_divergence(name, runs):
    assert score(runs[name])["contract"]["fp"] == 0


@pytest.mark.parametrize("bound", [0, 1, 400, 100_000])
def test_the_bound_never_changes_a_divergent_verdict(bound, workload, runs):
    for cls in (LegacyLedger,) + ALL:
        r = run_shadow(workload, cls, contract(bound))
        got = {(o.at, o.key) for o in r.observations if o.verdict is Verdict.DIVERGENT}
        want = {(o.at, o.key) for o in runs[cls.name].observations
                if o.verdict is Verdict.DIVERGENT}
        assert got == want, (cls.name, bound)


# --- the verdict rules on hand-built snapshots ------------------------------

def _pair(legacy_cmds, candidate_cls=LegacyLedger, candidate_cmds=None):
    legacy, candidate = Replica(LegacyLedger()), Replica(candidate_cls())
    for c in legacy_cmds:
        legacy.apply(c)
    for c in (legacy_cmds if candidate_cmds is None else candidate_cmds):
        candidate.apply(c)
    return legacy, candidate


def test_aligned_and_equal_is_equivalent():
    log = [cmd(0, 0, "AUTHORIZE", amount=1000), cmd(1, 10, amount=400)]
    legacy, candidate = _pair(log)
    v = classify(legacy.snapshot(20), candidate.snapshot(20), contract(), 20)
    assert v["o1"][0] is Verdict.EQUIVALENT


def test_aligned_and_different_is_divergent():
    from shadowmig.candidates import TruncatedFee
    log = [cmd(0, 0, "AUTHORIZE", amount=10_000), cmd(1, 10, amount=1_020)]
    legacy, candidate = _pair(log, TruncatedFee)
    lo, co = legacy.observable().values["o1"], candidate.observable().values["o1"]
    assert lo["fees"] != co["fees"], "amount must sit on a rounding boundary"
    v = classify(legacy.snapshot(20), candidate.snapshot(20), contract(), 20)
    assert v["o1"][0] is Verdict.DIVERGENT


def test_candidate_behind_is_undetermined_then_lagging():
    log = [cmd(0, 0, "AUTHORIZE", amount=1000), cmd(1, 10, amount=400)]
    legacy, candidate = _pair(log, candidate_cmds=log[:1])
    sl, sc = legacy.snapshot(0), candidate.snapshot(0)
    assert classify(sl, sc, contract(500), 100)["o1"][0] is Verdict.UNDETERMINED
    assert classify(sl, sc, contract(500), 5_000)["o1"][0] is Verdict.LAGGING


def test_candidate_ahead_is_not_comparable():
    """Progress greater than the legacy reading is not a licence to compare."""
    log = [cmd(0, 0, "AUTHORIZE", amount=1000), cmd(1, 10, amount=400)]
    legacy, candidate = _pair(log[:1], candidate_cmds=log)
    v = classify(legacy.snapshot(20), candidate.snapshot(20), contract(), 20)
    assert v["o1"][0] is Verdict.UNDETERMINED
    assert v["o1"][1]["candidate_ahead"]


def test_lag_age_does_not_reset_on_newer_commands():
    """A continuously active key with a stalled candidate is lagging.

    The legacy receives a command on the key every 50 ticks; the candidate
    applied only the first. Measured from the newest unapplied command the
    key would never look behind for more than 50 ticks.
    """
    log = [cmd(0, 0, "AUTHORIZE", amount=10**9)]
    log += [cmd(i, 50 * i, amount=1, ref=f"c{i}") for i in range(1, 41)]
    legacy, candidate = _pair(log, candidate_cmds=log[:1])
    now = 50 * 40
    verdict, detail = classify(legacy.snapshot(now), candidate.snapshot(now),
                               contract(400), now)["o1"]
    assert verdict is Verdict.LAGGING
    assert detail["behind_for"] == now - 50          # oldest unapplied: seq 1
    assert detail["since_newest"] == 0               # the clock v1.0.0 used


def test_declared_nondeterministic_fields_are_not_differences():
    from shadowmig.candidates import GeneratesOwnIds
    log = [cmd(0, 0, "AUTHORIZE", amount=1000)]
    legacy, candidate = _pair(log, GeneratesOwnIds)
    assert "internal_id" in candidate.observable().values["o1"]
    assert not contract_check(legacy.snapshot(5), candidate.snapshot(5), contract(), 5)


def test_replica_refuses_a_log_out_of_order():
    r = Replica(LegacyLedger())
    r.apply(cmd(5, 0, "AUTHORIZE"))
    with pytest.raises(ValueError):
        r.apply(cmd(3, 10))


# --- reading progress and state separately ---------------------------------

def _scenario():
    """Key aligned at seq 1; the legacy then applies seq 2, the candidate not yet."""
    log = [cmd(0, 0, "AUTHORIZE", amount=1000), cmd(1, 10, amount=300, ref="cap-1"),
           cmd(2, 300, amount=300, ref="cap-2")]
    legacy, candidate = _pair(log[:2])
    return log, legacy, candidate


def test_progress_then_state_fails_when_both_sides_advance():
    """The v1.0.0 rule, broken by the legacy advancing between the reads."""
    from e3_read_order import _pair as pair_reads

    log, legacy, candidate = _scenario()
    progress_l, progress_c = legacy.snapshot(200), candidate.snapshot(200)
    legacy.apply(log[2])                               # advances between reads
    state_l, state_c = legacy.snapshot(310), candidate.snapshot(310)
    v = classify(pair_reads(state_l, progress_l), pair_reads(state_c, progress_c),
                 contract(), 310)
    assert v["o1"][0] is Verdict.DIVERGENT, "the hazard should reproduce"
    assert not position_oracle_for(log)[("o1", 1)], "and it is a false divergence"


def test_atomic_snapshots_read_at_different_times_do_not_falsely_diverge():
    log, legacy, candidate = _scenario()
    snap_l = legacy.snapshot(200)
    legacy.apply(log[2])
    snap_c = candidate.snapshot(310)
    assert classify(snap_l, snap_c, contract(), 310)["o1"][0] is Verdict.EQUIVALENT
    snap_l2 = legacy.snapshot(320)
    assert classify(snap_l2, snap_c, contract(), 320)["o1"][0] is Verdict.UNDETERMINED


def position_oracle_for(log):
    from shadowmig.workload import Workload
    w = Workload(commands=log, horizon=log[-1].at, seed=0)
    return position_oracle(w, LegacyLedger, contract())


# --- the oracle -------------------------------------------------------------

def test_reconverging_candidate_is_invisible_to_a_final_state_oracle():
    w = build_workload(n_orders=200, seed=1)
    r = run_shadow(w, DeferredPartialFee, contract())
    assert r.final_state_divergent == set()
    assert r.truth_keys, "the prefix oracle should see the transient divergence"
    assert r.contract.keys_reported, "and the contract should catch some at aligned prefixes"
    assert r.contract.keys_reported <= r.truth_keys


def test_the_oracle_does_not_use_the_shadow_run(workload):
    """Changing the lag changes what the checker sees, never the oracle."""
    from shadowmig.candidates import TruncatedFee
    a = run_shadow(workload, TruncatedFee, contract(), lag=60)
    b = run_shadow(workload, TruncatedFee, contract(), lag=600)
    assert [(o.at, o.key, o.truth) for o in a.observations if o.truth] == \
           [(o.at, o.key, o.truth) for o in b.observations if o.truth]


# --- tolerances --------------------------------------------------------------

def _final_exact(r):
    exact = MigrationContract("exact", nondeterministic_fields=frozenset({"internal_id"}))
    ol, oc = r.final_legacy.observable(), r.final_candidate.observable()
    return {k for k in ol.keys() | oc.keys()
            if exact.differing_fields(ol.values.get(k), oc.values.get(k))}


def test_a_per_record_tolerance_hides_a_systematic_shave():
    from shadowmig.candidates import ShavesWithinTolerance
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = contract(tolerances={"fees": 5, "net": 5})
    r = run_shadow(build_workload(seed=1, n_orders=200), ShavesWithinTolerance, ct)
    assert r.contract.keys_reported == set()
    assert len(_final_exact(r)) > 100
    assert aggregate_drift(r.final_legacy, r.final_candidate, ct)["signed"]["fees"] > 0


def test_the_aggregate_bound_catches_it_and_spares_honest_rounding():
    from shadowmig.candidates import RoundsBothWays, ShavesWithinTolerance
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = contract(tolerances={"fees": 5, "net": 5},
                  aggregate_bounds={"fees": 100, "net": 100})
    w = build_workload(seed=1, n_orders=200)
    shave = run_shadow(w, ShavesWithinTolerance, ct)
    noise = run_shadow(w, RoundsBothWays, ct)
    assert aggregate_drift(shave.final_legacy, shave.final_candidate, ct)["breached"]
    d = aggregate_drift(noise.final_legacy, noise.final_candidate, ct)
    assert not d["breached"] and d["absolute"]["fees"] > 100


def test_the_aggregate_bound_is_symmetric():
    from shadowmig.candidates import OverchargesWithinTolerance, ShavesWithinTolerance
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = contract(tolerances={"fees": 5}, aggregate_bounds={"fees": 100})
    w = build_workload(seed=1, n_orders=200)
    drifts = []
    for cls in (ShavesWithinTolerance, OverchargesWithinTolerance):
        r = run_shadow(w, cls, ct)
        d = aggregate_drift(r.final_legacy, r.final_candidate, ct)
        assert d["breached"], cls.name
        drifts.append(d["signed"]["fees"])
    assert drifts[0] == -drifts[1]


def test_a_short_enough_period_escapes_a_fixed_aggregate_bound():
    from shadowmig.candidates import ShavesWithinTolerance
    from shadowmig.shadow import aggregate_drift

    ShavesWithinTolerance.shave = 1
    ct = contract(tolerances={"fees": 5}, aggregate_bounds={"fees": 100})
    short = run_shadow(build_workload(seed=1, n_orders=50), ShavesWithinTolerance, ct)
    long = run_shadow(build_workload(seed=1, n_orders=200), ShavesWithinTolerance, ct)
    assert not aggregate_drift(short.final_legacy, short.final_candidate, ct)["breached"]
    assert aggregate_drift(long.final_legacy, long.final_candidate, ct)["breached"]


def test_the_bidirectional_control_is_stable_across_processes():
    """Python salts string hashing, so the direction must not come from hash()."""
    import os
    import subprocess

    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys; sys.path.insert(0, %r)\n"
        "from shadowmig.candidates import RoundsBothWays\n"
        "from shadowmig.model import MigrationContract\n"
        "from shadowmig.runner import run_shadow\n"
        "from shadowmig.shadow import aggregate_drift\n"
        "from shadowmig.workload import build_workload\n"
        "ct = MigrationContract(name='t', convergence_bound=400,\n"
        "                       tolerances={'fees': 5}, aggregate_bounds={'fees': 100})\n"
        "r = run_shadow(build_workload(seed=1, n_orders=200), RoundsBothWays, ct)\n"
        "print(aggregate_drift(r.final_legacy, r.final_candidate, ct)['signed']['fees'])\n"
    ) % str(root / "src")
    runs = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           check=True, env={**os.environ, "PYTHONHASHSEED": str(s)}
                           ).stdout.strip()
            for s in (1, 2)}
    assert len(runs) == 1, runs


def test_the_probes_stay_out_of_the_main_catalogue():
    from shadowmig.candidates import ORACLE_PROBE_CLASS, TOLERANCE_PROBE_CLASS, TOLERANCE_PROBES

    names = {c.name for c in ALL}
    assert names.isdisjoint({c.name for c in TOLERANCE_PROBES + ORACLE_PROBES})
    assert set(TOLERANCE_PROBE_CLASS) == {c.name for c in TOLERANCE_PROBES}
    assert set(ORACLE_PROBE_CLASS) == {c.name for c in ORACLE_PROBES}


# --- the worked instance -----------------------------------------------------

def test_the_worked_instance_is_what_the_paper_says_it_is():
    """290 bp per capture of $249.50 is $7.2355, rounded half away to $7.24, twice."""
    from e9_worked_instance import run

    from shadowmig.candidates import OverwritingCapture

    reference, _ = run(LegacyLedger)
    candidate, _ = run(OverwritingCapture)
    assert (reference["captured"], reference["fees"], reference["status"]) == \
           (49900, 1448, "captured")
    assert (candidate["captured"], candidate["fees"], candidate["status"]) == \
           (24950, 724, "part_captured")
    assert round(49900 * 290 / 10_000) == 1447


def test_nothing_distinguishes_them_until_the_second_capture():
    from e9_worked_instance import run

    from shadowmig.candidates import OverwritingCapture

    _, ref_trace = run(LegacyLedger)
    _, cand_trace = run(OverwritingCapture)
    assert ref_trace[:2] == cand_trace[:2]
    assert ref_trace[2] != cand_trace[2]


# --- SQL ---------------------------------------------------------------------

def test_sql_and_python_agree_on_a_small_case():
    """Skipped without PostgreSQL; E5 is the full parity run."""
    from shadowmig.stores import DualStore

    store = DualStore()
    if not store.available():
        pytest.skip("no PostgreSQL reachable")
    from shadowmig.candidates import TruncatedFee
    log = [cmd(0, 0, "AUTHORIZE", amount=10_000, key="a"),
           cmd(1, 10, amount=1_020, key="a"),                 # aligned, divergent
           cmd(2, 20, "AUTHORIZE", amount=500, key="b"),       # candidate behind
           cmd(3, 30, "AUTHORIZE", amount=500, key="c"),
           cmd(4, 40, amount=100, key="c", ref="x"),           # behind, newer cmds
           cmd(5, 2_000, amount=100, key="c", ref="y"),
           cmd(6, 2_010, "AUTHORIZE", amount=900, key="d"),
           cmd(7, 2_020, amount=900, key="d")]                # candidate ahead
    legacy, candidate = Replica(LegacyLedger()), Replica(TruncatedFee())
    for c in log[:7]:
        legacy.apply(c)
    for c in log[:2] + log[3:4] + log[6:8]:
        candidate.apply(c)
    sl, sc = legacy.snapshot(2_100), candidate.snapshot(2_100)
    ct = contract(1_000)
    py = {d.key: d.verdict.value for d in contract_check(sl, sc, ct, 2_100)}
    store.reset()
    store.load(sl, sc)
    assert store.contract(now=2_100, bound=1_000) == py
    assert py == {"a": "divergent", "b": "lagging", "c": "lagging",
                  "d": "undetermined"}


# --- review findings, as tests -------------------------------------------------

def test_a_side_that_would_skip_a_command_is_refused():
    """Without the gap check, a candidate missing seq 1 looks aligned at seq 2."""
    log = [Command(seq=0, at=0, kind="AUTHORIZE", key="o1",
                   payload={"amount": 1000, "ref": "a"}, prev=-1),
           Command(seq=1, at=10, kind="CAPTURE", key="o1",
                   payload={"amount": 300, "ref": "c1"}, prev=0),
           Command(seq=2, at=20, kind="CAPTURE", key="o1",
                   payload={"amount": 300, "ref": "c2"}, prev=1)]
    r = Replica(LegacyLedger())
    r.apply(log[0])
    with pytest.raises(ValueError, match="gap"):
        r.apply(log[2])


def test_the_workload_chains_each_key():
    w = build_workload(n_orders=30, seed=4)
    last = {}
    for c in w.commands:
        assert c.prev == last.get(c.key, -1)
        last[c.key] = c.seq


def test_generates_own_ids_differs_in_concrete_state_too(runs):
    """Otherwise the raw diff never sees the identifier and the candidate tests nothing."""
    r = runs["generates_own_ids"]
    identity = runs["legacy"]
    assert len(r.naive.divergences) > len(identity.naive.divergences)
    assert not r.contract.keys_reported


def test_effects_are_checked_live_at_aligned_positions(runs):
    """Intended-emission differences are found during the run, not only at the end."""
    from shadowmig.candidates import NotIdempotent  # noqa: F401
    r = runs["not_idempotent"]
    live = {o.key for o in r.observations if o.effect}
    assert live and live <= {d.key for d in r.effects.divergences}
    for name in ("legacy", "representational_rewrite", "generates_own_ids",
                 "slow_but_correct", "emits_in_shadow"):
        assert not any(o.effect for o in runs[name].observations), name


def test_live_effect_findings_only_at_aligned_observations(runs):
    for r in runs.values():
        assert all(o.aligned for o in r.observations if o.effect)
