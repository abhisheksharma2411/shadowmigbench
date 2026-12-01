"""Check the paper's text and tables against the results, and the results against themselves.

Four layers, each catching a failure the others cannot:

1. **Invariants** recomputed from per-item data in ``results/`` -- totals equal
   the sum of their parts, the contract has no false positive, the atomic
   read protocols have none anywhere, SQL and Python agree. These are the
   claims the paper rests on, checked without reference to how the paper
   phrases them. Timings (E7) are measurements, not invariants: they must
   all exist and be finite and positive, and every printed timing must be
   recomputed from the samples, but no ordering or growth between them is
   required, because contention on a shared host can reverse either.
2. **Printed values.** ``paper/numbers.tex`` is parsed and every value the
   paper prints for a checked quantity is recomputed here, independently of
   ``scripts/emit_results.py``, and compared as rendered text. Each checked
   macro must actually be used in ``paper/shadowmig.tex``.
3. **Printed tables.** The comparator, read-protocol, corpus and overhead tables the
   paper inputs are parsed cell by cell and compared with the results; every
   generated file must match what the results generate now; the paper may not
   carry a hand-typed ``tabular``.
4. **Wording.** Phrases this revision removed because they overstated the
   evidence, and placeholders, may not come back.

Usage:  python scripts/verify_claims.py
"""

from __future__ import annotations

import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
PAPER = ROOT / "paper"
TEX = PAPER / "shadowmig.tex"

#: Phrases that overstated the evidence in v1.0.0, or name things the paper no
#: longer depends on. Checked in the paper and in the documentation.
FORBIDDEN = [
    (r"real effects?\b", "the emissions are simulated; say 'simulated outward emissions'"),
    (r"double[- ]?charg", "nothing was charged; say 'would have produced duplicate provider calls'"),
    (r"charg\w* (every )?customers? (a second time|twice)", "nothing was charged"),
    (r"real dual stores", "two schemas in one PostgreSQL instance"),
    (r"\bT8\b|provider-aware formal contract", "unpublished dependency removed"),
    (r"manuscript in preparation|under review|\bforthcoming\b", "stale bibliographic status"),
    (r"\bAPI key\b", "no LLM experiment; model-generated migrations are future work"),
    (r"(suites?|tests?) (cannot|can't|will never) find", "categorical claim about test suites"),
    (r"errs only by waiting|test is conservative", "the v1.0.0 read-order argument, refuted by E3"),
    (r"No number in the text is entered by hand", "over-claim; the gate checks what it checks"),
    (r"100\s*\\?%\s*ready", "readiness is a judgement, not a command's exit code"),
    (r"\bten defective\b", "the corpus is eleven defective and three benign"),
]
DOCS = ["paper/shadowmig.tex", "README.md", "ASSUMPTIONS.md", "BLOCKERS.md",
        "EXPERIMENTS.md", "NOVELTY.md", "REVIEW.md", "CITATION.cff", "CHANGELOG.md",
        "paper/arxiv_metadata.txt"]


def load(name: str) -> dict:
    return json.loads((RESULTS / f"{name}.json").read_text())


def n(x: int) -> str:
    return f"{int(x):,}".replace(",", "{,}")


def pct(x: float) -> str:
    return f"{100 * x:.1f}"


# --- 1. invariants -----------------------------------------------------------

def invariants() -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []

    def check(desc, ok, detail=""):
        out.append((desc, bool(ok), str(detail)))

    e1 = load("e1_comparators")
    t, per = e1["totals"], e1["per_candidate"]
    for comp in ("naive", "abstraction", "contract"):
        for k in ("tp", "fp", "fn", "reported", "truth_keys", "truth_keys_detected"):
            s = sum(v["metrics"][comp][k] for v in per.values())
            check(f"E1 {comp}.{k} equals the sum over candidates", s == t[comp][k],
                  f"{s} vs {t[comp][k]}")
        x = t[comp]
        check(f"E1 {comp} precision is TP/(TP+FP)",
              abs(x["precision"] - x["tp"] / max(1, x["tp"] + x["fp"])) < 1e-12)
    c = t["contract"]
    check("E1 contract has no false positive", c["fp"] == 0, c["fp"])
    check("E1 contract has no false positive at an aligned observation", c["fp_aligned"] == 0)
    check("E1 at aligned observations the contract equals the oracle",
          c["aligned_detected"] == c["aligned_truth"] and c["fp"] == 0)
    check("E1 every contract FN is an abstention", c["fn"] == c["abstained_on_truth"])
    check("E1 the candidate is never ahead", c["candidate_ahead"] == 0, c["candidate_ahead"])
    check("E1 declared observable has no FP at aligned observations",
          t["abstraction"]["fp_aligned"] == 0, t["abstraction"]["fp_aligned"])
    check("E1 raw diff is less precise than the declared observable",
          t["naive"]["precision"] < t["abstraction"]["precision"] < c["precision"])
    check("E1 corpus is 11 defective and 3 benign",
          e1["config"]["corpus"] == {"reference": 1, "defective": 11, "benign": 3})
    check("E1 corpus runs are reference + 14, 3 seeds each",
          len(per) == 15 and all(v["runs"] == 3 for v in per.values()))
    i = e1["identity_check"]
    check("E1 identity: contract reports nothing", i["contract_false_alarms"] == 0)
    check("E1 identity: raw diff reports something", i["naive_false_alarms"] > 0)
    check("E1 identity numbers are the reference's FPs",
          i["naive_false_alarms"] == per["legacy"]["metrics"]["naive"]["fp"])
    oc = e1["oracle_comparison"]
    check("E1 final-state truth is a subset count of prefix truth",
          oc["truth_keys_final_state"] <= oc["truth_keys_prefix"])
    check("E1 exactly one corpus candidate has transient truth keys",
          len(oc["candidates_with_transient_truth_keys"]) == 1,
          oc["candidates_with_transient_truth_keys"])
    check("E1 undetected truth keys are all the transient candidate's",
          c["truth_keys"] - c["truth_keys_detected"] ==
          sum(v["metrics"]["contract"]["truth_keys"] - v["metrics"]["contract"]["truth_keys_detected"]
              for k, v in per.items() if k in oc["candidates_with_transient_truth_keys"]))
    probe = next(iter(e1["oracle_probe"].values()))
    pc, pf = probe["prefix_oracle"]["contract"], probe["final_state_oracle"]
    check("E1 probe: no final-state truth", pf["truth_keys"] == 0)
    check("E1 probe: every contract report is false under the final-state oracle",
          pf["reported_keys_not_in_truth"] == pf["keys_reported"] == pc["keys_reported"] > 0)
    check("E1 probe: every contract report is true under the prefix oracle", pc["fp"] == 0)

    e2 = load("e2_bound")["headline"]
    check("E2 divergent observations identical at every bound",
          e2["divergent_observations_identical_at_every_bound"])
    check("E2 no false positive at any bound", e2["false_positives_at_any_bound"] == 0)
    check("E2 newest-command clock never reports more lagging", e2["newest_clock_never_reports_more"])
    check("E2 newest-command clock reports fewer somewhere",
          bool(e2["bounds_where_newest_clock_reports_fewer"]))

    e3 = load("e3_read_order")
    rows = {(r["protocol"], r["delta"]): r for r in e3["rows"]}
    deltas = e3["config"]["deltas"]
    for d in deltas:
        for proto in ("atomic_legacy_first", "atomic_candidate_first"):
            r = rows[(proto, d)]
            check(f"E3 {proto} at delta {d}: no false divergence",
                  r["false_divergent_correct"] == r["false_divergent_defective"] == 0)
            check(f"E3 {proto} at delta {d}: still detects", r["true_divergent_defective"] > 0)
        for proto in ("progress_then_state", "state_then_progress"):
            check(f"E3 {proto} at delta {d}: false divergences appear",
                  rows[(proto, d)]["false_divergent_correct"] > 0)
    check("E3 v1.0.0 set-up reproduces v1.0.0's zero at the small gap",
          rows[("progress_then_state_candidate_only", min(deltas))]["false_divergent_correct"] == 0)
    check("E3 v1.0.0 set-up fails at the large gap",
          rows[("progress_then_state_candidate_only", max(deltas))]["false_divergent_correct"] > 0)
    nseeds = len(e3["config"]["seeds"])
    check("E3 each candidate runs once per seed",
          all(pc["runs"] == nseeds for r in e3["rows"] for pc in r["per_candidate"].values()))
    check("E3 atomic protocols produce no false equivalence",
          e3["headline"]["atomic_false_equivalent_anywhere"] == 0)
    check("E3 separate reads can also hide divergences (false equivalence)",
          any(r["false_equivalent_defective"] > 0 for r in e3["rows"]
              if not r["protocol"].startswith("atomic")))

    e4 = load("e4_effects")["headline"]
    check("E4 every defect caught by some check", e4["caught_by_any"] == e4["defects"] == 11)
    check("E4 no finding on correct candidates", e4["false_alarms_on_correct_candidates"] == 0)
    check("E4 only the emission check catches emits_in_shadow",
          e4["only_emission"] == ["emits_in_shadow"] == e4["invisible_to_state"])
    check("E4 emits_in_shadow is state-equivalent", e4["emits_in_shadow_state_keys"] == 0)
    check("E4 live and end-of-log effect checks report the same defects",
          e4["live_and_final_effect_checks_agree_on_defects"] is True
          and e4["caught_by_effect_live"] == e4["caught_by_effect"])
    check("E4 sink calls per run times runs equals total",
          e4["sink_calls_per_run"] * e4["sink_call_runs"] == e4["sink_calls_emits_in_shadow"])

    e5 = load("e5_sql")
    check("E5 ran against PostgreSQL", e5.get("status") == "ok", e5.get("reason", ""))
    if e5.get("status") == "ok":
        cp = e5["contract_parity"]
        check("E5 SQL and Python agree on every verdict",
              cp["agreed"] == cp["compared"] > 0 and e5["n_mismatches"] == 0)
        check("E5 parity covers all three non-equivalent verdicts",
              all(cp["agreed_by_verdict"].get(v, 0) > 0
                  for v in ("divergent", "lagging", "undetermined")))
        ap = e5["abstraction_parity"]
        check("E5 abstraction parity", ap["agreed"] == ap["compared"] > 0)

    e6 = load("e6_manifest")
    check("E6 eleven defects measured", e6["headline"]["defects"] == 11)

    e7 = load("e7_overhead")
    rows7, cfg7 = e7["comparison_cost"], e7["config"]
    check("E7 every expected size measured",
          [r["orders"] for r in rows7] == cfg7["sizes"] == list(E7_SIZES),
          [r["orders"] for r in rows7])
    for r in rows7:
        for q in E7_QUANTITIES:
            xs = r.get(f"{q}_ms_samples") or []
            check(f"E7 {q} at {r['orders']} orders: {cfg7['repeats']} finite positive "
                  f"samples, median recorded",
                  len(xs) == cfg7["repeats"] and all(_positive(x) for x in xs)
                  and r.get(f"{q}_ms") == statistics.median(xs))
    rp = e7["replay_cost"]
    check("E7 replay: finite positive samples, medians recorded",
          all(len(rp.get(f"{q}_ms_samples") or []) == cfg7["repeats"]
              and all(_positive(x) for x in rp[f"{q}_ms_samples"])
              and rp[f"{q}_ms"] == statistics.median(rp[f"{q}_ms_samples"])
              for q in ("legacy_only", "both")))
    sq = e7.get("sql_cost") or {}
    check("E7 SQL query timed: finite positive samples",
          all(len(sq.get(f"{q}_ms_samples") or []) == sq.get("repeats", -1)
              and all(_positive(x) for x in sq[f"{q}_ms_samples"])
              for q in ("contract_sql", "abstraction_sql")), sq.get("repeats"))
    big = rows7[-1]
    check("E7 headline ratios are the medians of the paired ratios",
          e7["headline"]["contract_vs_naive_at_20k"] == _paired(big, ("contract",), "naive")
          and e7["headline"]["contract_with_snapshots_vs_naive_at_20k"]
          == _paired(big, ("contract", "snapshot"), "naive"))

    e8 = load("e8_tolerance")["headline"]
    for k in ("aggregate_catches_every_shave", "aggregate_never_fires_on_honest_rounding",
              "aggregate_misses_a_short_period", "aggregate_spares_rounding_at_every_size",
              "aggregate_catches_both_directions_above_the_threshold"):
        check(f"E8 {k}", e8[k])
    check("E8 shave and rounding have equal absolute deviation",
          e8["absolute_deviation_shave"] == e8["absolute_deviation_noise"])
    check("E8 nothing reported at the blinding tolerance", e8["keys_reported_there"] == 0)

    e9 = load("e9_worked_instance")
    check("E9 reference fee 1448 and candidate fee 724",
          (e9["reference"]["fees"], e9["overwriting_capture"]["fees"]) == (1448, 724))
    return out


E7_SIZES = (200, 1_000, 5_000, 20_000)
E7_QUANTITIES = ("naive", "abstraction", "contract", "snapshot")


def _positive(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x) and x > 0


def _paired(row: dict, num: tuple[str, ...], den: str) -> float:
    """Median over repetitions of sum(num samples) / den sample, recomputed here."""
    nums = [sum(vals) for vals in zip(*(row[f"{q}_ms_samples"] for q in num))]
    return statistics.median(a / b for a, b in zip(nums, row[f"{den}_ms_samples"]))


# --- 2. printed values ---------------------------------------------------------

def printed() -> dict[str, str]:
    text = (PAPER / "numbers.tex").read_text()
    return dict(re.findall(r"\\newcommand\{\\(\w+)\}\{((?:[^{}]|\{[^{}]*\})*)\}", text))


def expected() -> dict[str, str]:
    """Independent recomputation of the values the paper's argument uses."""
    e1, e3, e4 = load("e1_comparators"), load("e3_read_order"), load("e4_effects")
    t = e1["totals"]
    probe = next(iter(e1["oracle_probe"].values()))
    d0 = min(e3["config"]["deltas"])
    pts = next(r for r in e3["rows"] if r["protocol"] == "progress_then_state" and r["delta"] == d0)
    stp = next(r for r in e3["rows"] if r["protocol"] == "state_then_progress" and r["delta"] == d0)
    atomic_false = sum(r["false_divergent_correct"] + r["false_divergent_defective"]
                       for r in e3["rows"] if r["protocol"].startswith("atomic"))
    sink = e4["per_candidate"]["emits_in_shadow"]
    defective = [v for v in e4["per_candidate"].values() if v["is_defective"]]
    e8 = load("e8_tolerance")["headline"]
    e7 = load("e7_overhead")
    big, rp = e7["comparison_cost"][-1], e7["replay_cost"]
    replay = statistics.median(a / b for a, b in zip(rp["both_ms_samples"],
                                                     rp["legacy_only_ms_samples"]))
    return {
        "OverheadRepeats": str(e7["config"]["repeats"]),
        "ConMsBig": f"{statistics.median(big['contract_ms_samples']):.0f}",
        "NaiveMsBig": f"{statistics.median(big['naive_ms_samples']):.0f}",
        "SnapMsBig": f"{statistics.median(big['snapshot_ms_samples']):.0f}",
        "ConVsNaive": f"{_paired(big, ('contract',), 'naive'):.2f}",
        "ConSnapVsNaive": f"{_paired(big, ('contract', 'snapshot'), 'naive'):.2f}",
        "ReplayRatio": f"{replay:.1f}",
        "SqlConMs": f"{statistics.median(e7['sql_cost']['contract_sql_ms_samples']):.0f}",
        "NaivePrecision": pct(t["naive"]["tp"] / (t["naive"]["tp"] + t["naive"]["fp"])),
        "AbsPrecision": pct(t["abstraction"]["tp"] / (t["abstraction"]["tp"] + t["abstraction"]["fp"])),
        "ConPrecision": pct(t["contract"]["tp"] / max(1, t["contract"]["tp"] + t["contract"]["fp"])),
        "ConRecall": pct(t["contract"]["tp"] / (t["contract"]["tp"] + t["contract"]["fn"])),
        "ConAbstainedOnTruth": n(t["contract"]["abstained_on_truth"]),
        "TruthObs": n(t["contract"]["tp"] + t["contract"]["fn"]),
        "ConKeysDetected": n(t["contract"]["truth_keys_detected"]),
        "TruthKeys": n(t["contract"]["truth_keys"]),
        "IdNaive": n(e1["identity_check"]["naive_false_alarms"]),
        "ProbeKeysReported": n(probe["prefix_oracle"]["contract"]["keys_reported"]),
        "TruthKeysFinal": n(e1["oracle_comparison"]["truth_keys_final_state"]),
        "TruthKeysPrefix": n(e1["oracle_comparison"]["truth_keys_prefix"]),
        "ROProgressFirst": n(pts["false_divergent_correct"]),
        "ROStateFirst": n(stp["false_divergent_correct"]),
        "ROAtomicFalse": n(atomic_false),
        "CovState": str(sum(1 for v in defective if v["state_keys"])),
        "CovEffect": str(sum(1 for v in defective if v["effect_findings"])),
        "CovEmission": str(sum(1 for v in defective if v["sink_calls"])),
        "SinkCalls": n(sink["sink_calls"]),
        "NDefective": str(len(defective)),
        "NCandidates": str(len(e4["per_candidate"]) - 1),
        "TolWrong": n(e8["orders_wrong_while_nothing_is_reported"]),
        "ShaveSigned": n(e8["signed_drift_there"]),
        "NoiseSigned": n(e8["signed_drift_noise"]),
    }


def tex_macros_used(tex: str) -> set[str]:
    return set(re.findall(r"\\([A-Z][A-Za-z]+)\b", tex))


# --- 3. printed tables ---------------------------------------------------------

def _rows(path: Path) -> list[list[str]]:
    body = path.read_text().split("\\midrule", 1)[1].split("\\bottomrule")[0]
    out = []
    for line in body.splitlines():
        line = line.strip()
        if not line.endswith("\\\\"):
            continue
        out.append([c.strip() for c in line[:-2].split("&")])
    return out


def _num(cell: str) -> float:
    return float(cell.replace("{,}", "").replace("$", ""))


def table_checks() -> list[tuple[str, bool, str]]:
    out = []
    e1, e3, e4, e6 = (load("e1_comparators"), load("e3_read_order"),
                      load("e4_effects"), load("e6_manifest"))
    t, i = e1["totals"], e1["identity_check"]
    rows = _rows(PAPER / "tab_comparators.tex")
    for row, key, idk in zip(rows, ("naive", "abstraction", "contract"),
                             ("naive_false_alarms", "abstraction_false_alarms",
                              "contract_false_alarms")):
        x = t[key]
        want = [x["reported"], x["tp"], x["fp"], x["fn"], round(100 * x["precision"], 1),
                round(100 * x["recall"], 1), x["keys_reported"],
                x["keys_with_false_report"], i[idk]]
        got = [_num(c) for c in row[1:]]
        out.append((f"Table comparators row {row[0]!r}", got == want, f"{got} vs {want}"))
    out.append(("Table comparators has three rows", len(rows) == 3, len(rows)))

    rows = _rows(PAPER / "tab_readorder.tex")
    by = {(r["protocol"], r["delta"]): r for r in e3["rows"]}
    for row, proto in zip(rows, e3["config"]["protocols"]):
        want = []
        for d in e3["config"]["deltas"]:
            want += [by[(proto, d)]["false_divergent_correct"],
                     by[(proto, d)]["false_divergent_defective"]]
        got = [_num(c) for c in row[1:]]
        out.append((f"Table read-order row {proto}", got == want, f"{got} vs {want}"))

    rows = [r for r in _rows(PAPER / "tab_corpus.tex") if len(r) == 7]
    for row in rows:
        name = row[0].replace("\\texttt{", "").replace("}", "").replace("\\_", "_")
        pc = e4["per_candidate"].get(name)
        if pc is None:
            out.append((f"Table corpus row {name}", False, "not in results"))
            continue
        want = [pc["state_keys"], pc["effect_findings"], pc["sink_calls"]]
        got = [_num(c) for c in row[2:5]]
        ok = got == want
        if name in e6["per_defect"]:
            d = e6["per_defect"][name]
            ok = ok and _num(row[5]) == d["min_commands_on_key_before_visible"] \
                and _num(row[6]) == round(100 * d["share_of_orders_affected"], 1)
        out.append((f"Table corpus row {name}", ok, f"{row}"))
    out.append(("Table corpus lists 14 candidates", len(rows) == 14, len(rows)))

    e7 = load("e7_overhead")
    rows = _rows(PAPER / "tab_overhead.tex")
    for row, r in zip(rows, e7["comparison_cost"]):
        want = [r["orders"]] + [round(statistics.median(r[f"{q}_ms_samples"]), 1)
                                for q in E7_QUANTITIES]
        got = [_num(c) for c in row]
        out.append((f"Table overhead row {r['orders']}", got == want, f"{got} vs {want}"))
    out.append(("Table overhead has one row per size", len(rows) == len(E7_SIZES), len(rows)))
    return out


def structure_checks(tex: str) -> list[tuple[str, bool, str]]:
    out = []
    inputs = set(re.findall(r"\\input\{([^}]+)\}", tex))
    tables = {p.stem for p in PAPER.glob("tab_*.tex")}
    out.append(("every generated table is in the paper", tables <= inputs, sorted(tables - inputs)))
    out.append(("every input exists", all((PAPER / f"{x}.tex").exists() for x in inputs),
                sorted(x for x in inputs if not (PAPER / f"{x}.tex").exists())))
    out.append(("no hand-typed tabular in the paper", "\\begin{tabular}" not in tex, ""))
    defined = set(printed())
    latex_names = {"IEEEauthorblockN", "IEEEauthorblockA", "IEEEkeywords", "IEEEproof",
                   "B", "L", "C"}
    used = {m for m in tex_macros_used(tex) if m not in latex_names}
    undefined = sorted(m for m in used if m not in defined
                       and not re.match(r"(IEEE|LaTeX|TeX)", m))
    out.append(("every result macro the paper uses is generated", not undefined, undefined))
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "emit_results.py"), "--check"],
                       capture_output=True, text=True)
    out.append(("generated numbers and tables match results/", r.returncode == 0,
                r.stdout.strip()))
    return out


def wording_checks() -> list[tuple[str, bool, str]]:
    out = []
    for rel in DOCS:
        text = (ROOT / rel).read_text()
        for pattern, why in FORBIDDEN:
            for m in re.finditer(pattern, text, re.I):
                line = text[:m.start()].count("\n") + 1
                out.append((f"{rel}:{line} forbidden wording {m.group(0)!r}", False, why))
        for m in re.finditer(r"[A-Z\\_]*PLACEHOLDER[A-Z\\_]*|\bTBD\b|\bTODO\b", text):
            line = text[:m.start()].count("\n") + 1
            out.append((f"{rel}:{line} placeholder {m.group(0)!r}", False, ""))
    return out


def build_claims() -> list[tuple[str, object, object]]:
    """(description, printed, computed) pairs, for scripts/check_prose_numbers.py."""
    shown, want = printed(), expected()
    out = []
    for k, v in want.items():
        try:
            out.append((k, _num(shown.get(k, "nan")), _num(v)))
        except ValueError:
            continue
    return out


def main() -> int:
    tex = TEX.read_text()
    results: list[tuple[str, bool, str]] = []
    results += invariants()

    shown, want = printed(), expected()
    used = tex_macros_used(tex)
    for k, v in want.items():
        results.append((f"printed {k} = {shown.get(k)!r}", shown.get(k) == v, f"expected {v!r}"))
        results.append((f"{k} appears in the paper", k in used, ""))
    results += table_checks()
    results += structure_checks(tex)
    results += wording_checks()

    bad = [r for r in results if not r[1]]
    print(f"checked {len(results)} claims: {len(invariants())} invariants, "
          f"{2 * len(want)} printed values, tables, structure and wording")
    for desc, _, detail in bad:
        print(f"  FAIL {desc}" + (f"  ({detail})" if detail else ""))
    if bad:
        return 1
    print("all claims verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
