"""Positive controls for the release gates: each must fail on the defect it exists for.

A gate that has never been seen to fail is not known to work. Each test copies
what a gate reads into a scratch directory, introduces one defect, and asserts
the gate exits non-zero and names it. They need generated paper files and
results, so they are skipped on a checkout that has not built them yet.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NEEDED = [ROOT / "paper" / "numbers.tex", ROOT / "paper" / "tab_comparators.tex",
          ROOT / "results" / "e1_comparators.json"]
pytestmark = pytest.mark.skipif(not all(p.exists() for p in NEEDED),
                                reason="results and generated paper files not built yet")

DOCS = ["README.md", "ASSUMPTIONS.md", "BLOCKERS.md", "EXPERIMENTS.md", "NOVELTY.md",
        "REVIEW.md", "CITATION.cff", "CHANGELOG.md", "PEER_REVIEW.md"]


def _scripts():
    import importlib
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        return (importlib.import_module("finalize_release"),
                importlib.import_module("insert_doi"))
    finally:
        sys.path.pop(0)


def _to_prepared(tmp: Path) -> None:
    """Undo insert_doi.py and finalize_release.py in a copy, exactly.

    These controls exercise the pre-release gate, so after the release they run
    on the prepared state the release was made from. Each reversed edit must
    match exactly once, which also proves the release edits invert cleanly.
    """
    import re
    finalize, insert_doi = _scripts()
    cff = (tmp / "CITATION.cff").read_text()
    steps = []
    doi = re.search(r'^doi:\s*"?(10\.[^"\s]+)"?\s*$', cff, re.M)
    if doi:
        steps += [(p, old, new) for p, (old, new) in insert_doi.edits(doi.group(1)).items()]
    date = re.search(r"^date-released:\s*(\d{4}-\d{2}-\d{2})", cff, re.M)
    if date:
        steps += list(reversed(finalize.edits(date.group(1))))
    for path, old, new in steps:
        target = tmp / path.relative_to(ROOT)
        text = target.read_text()
        assert text.count(new) == 1, f"cannot reverse release edit in {target.name}: {new[:60]!r}"
        target.write_text(text.replace(new, old))


def _copy(tmp: Path) -> Path:
    for d in ("src", "scripts", "results"):
        shutil.copytree(ROOT / d, tmp / d, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp / "paper").mkdir()
    for f in (ROOT / "paper").glob("*.tex"):
        shutil.copy2(f, tmp / "paper" / f.name)
    for name in ("arxiv_metadata.txt", "prose_numbers_allowed.json"):
        shutil.copy2(ROOT / "paper" / name, tmp / "paper" / name)
    for d in DOCS:
        shutil.copy2(ROOT / d, tmp / d)
    _to_prepared(tmp)
    return tmp


def _verify(tmp: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(tmp / "scripts" / "verify_claims.py")],
                          capture_output=True, text=True)


def test_verify_passes_on_the_untouched_copy(tmp_path):
    r = _verify(_copy(tmp_path))
    assert r.returncode == 0, r.stdout


def test_verify_catches_a_printed_value_that_drifted(tmp_path):
    tmp = _copy(tmp_path)
    p = tmp / "paper" / "numbers.tex"
    text = p.read_text()
    old = next(line for line in text.splitlines() if line.startswith("\\newcommand{\\NaivePrecision}"))
    p.write_text(text.replace(old, "\\newcommand{\\NaivePrecision}{13.2}"))
    r = _verify(tmp)
    assert r.returncode == 1 and "NaivePrecision" in r.stdout


def test_verify_catches_an_edited_table_cell(tmp_path):
    tmp = _copy(tmp_path)
    p = tmp / "paper" / "tab_comparators.tex"
    lines = p.read_text().splitlines()
    i = next(k for k, line in enumerate(lines) if line.startswith("+ aligned positions"))
    cells = lines[i].split("&")
    cells[3] = " 7 "                                   # the contract's FP column
    lines[i] = "&".join(cells)
    p.write_text("\n".join(lines) + "\n")
    r = _verify(tmp)
    assert r.returncode == 1 and "Table comparators" in r.stdout


def test_verify_catches_a_hand_typed_table(tmp_path):
    tmp = _copy(tmp_path)
    p = tmp / "paper" / "shadowmig.tex"
    p.write_text(p.read_text().replace("\\section{Related work}",
                                       "\\begin{tabular}{l}1\\end{tabular}\n\\section{Related work}"))
    r = _verify(tmp)
    assert r.returncode == 1 and "hand-typed tabular" in r.stdout


@pytest.mark.parametrize("phrase", ["the shadow sent 340 real effects",
                                    "customers were double-charged",
                                    "an implementation against real dual stores",
                                    "the identity of T8",
                                    "fixed test suites cannot find these"])
def test_verify_catches_overstated_wording(tmp_path, phrase):
    tmp = _copy(tmp_path)
    p = tmp / "README.md"
    p.write_text(p.read_text() + f"\n{phrase}\n")
    r = _verify(tmp)
    assert r.returncode == 1 and "forbidden wording" in r.stdout


def test_verify_catches_a_result_that_contradicts_the_contract(tmp_path):
    import json
    tmp = _copy(tmp_path)
    p = tmp / "results" / "e3_read_order.json"
    d = json.loads(p.read_text())
    next(r for r in d["rows"] if r["protocol"] == "atomic_legacy_first")["false_divergent_correct"] = 1
    p.write_text(json.dumps(d))
    r = _verify(tmp)
    assert r.returncode == 1 and "atomic_legacy_first" in r.stdout


def test_preflight_names_a_missing_tool(tmp_path):
    # A PATH holding only python and git: docker and TeX are "missing".
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("git",):
        found = shutil.which(tool)
        if found:
            (bindir / tool).symlink_to(found)
    env = {**os.environ, "PATH": str(bindir)}
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "preflight.py")],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 1
    assert "pdflatex not found" in r.stdout and "docker not found" in r.stdout


def _copy_for_paper_gate(tmp: Path) -> Path:
    tmp = _copy(tmp)
    for name in ("shadowmig.pdf", "shadowmig.log", "arxiv_build_report.json",
                 "arxiv_abstract.txt"):
        src = ROOT / "paper" / name
        if not src.exists():
            pytest.skip(f"paper/{name} not built")
        shutil.copy2(src, tmp / "paper" / name)
    return tmp


def _check_paper(tmp: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(tmp / "scripts" / "check_paper.py")],
                          capture_output=True, text=True)


def test_paper_gate_passes_on_the_untouched_copy(tmp_path):
    r = _check_paper(_copy_for_paper_gate(tmp_path))
    assert r.returncode == 0, r.stdout


def test_paper_gate_catches_a_title_that_differs_from_the_metadata(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "paper" / "arxiv_metadata.txt"
    p.write_text(p.read_text().replace("Deterministic Dual-Write Migrations",
                                       "Stateful Migrations"))
    r = _check_paper(tmp)
    assert r.returncode == 1 and "title differs" in r.stdout


def test_paper_gate_catches_a_doi_that_does_not_exist(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "README.md"
    p.write_text(p.read_text() + "\nArchived at 10.5281/zenodo.1234567.\n")
    r = _check_paper(tmp)
    assert r.returncode == 1 and "DOI or archive" in r.stdout


def test_paper_gate_catches_wrong_page_counts_in_the_metadata(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "paper" / "arxiv_metadata.txt"
    p.write_text(p.read_text().replace(" pages, 4 figures", "1 pages, 4 figures", 1))
    r = _check_paper(tmp)
    assert r.returncode == 1 and "COMMENTS says" in r.stdout


# --- E7: timings are measurements, not invariants ------------------------------

def _emit(tmp: Path) -> None:
    r = subprocess.run([sys.executable, str(tmp / "scripts" / "emit_results.py")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def _e7(tmp: Path):
    import json
    p = tmp / "results" / "e7_overhead.json"
    return p, json.loads(p.read_text())


def test_verify_tolerates_timings_reordered_by_contention(tmp_path):
    # A loaded host can make the contract slower than the raw diff at one size
    # and break monotonic growth. Both are measurements; neither may fail the gate.
    import json
    tmp = _copy(tmp_path)
    p, d = _e7(tmp)
    row = next(r for r in d["comparison_cost"] if r["orders"] == 1_000)
    big = d["comparison_cost"][-1]
    row["contract_ms_samples"] = [x * 1_000 for x in big["contract_ms_samples"]]
    row["contract_ms"] = sorted(row["contract_ms_samples"])[len(row["contract_ms_samples"]) // 2]
    p.write_text(json.dumps(d))
    _emit(tmp)
    r = _verify(tmp)
    assert r.returncode == 0, r.stdout


def test_verify_catches_a_missing_timing_size(tmp_path):
    import json
    tmp = _copy(tmp_path)
    p, d = _e7(tmp)
    d["comparison_cost"] = [r for r in d["comparison_cost"] if r["orders"] != 5_000]
    p.write_text(json.dumps(d))
    r = _verify(tmp)
    assert r.returncode == 1 and "every expected size" in r.stdout


def test_verify_catches_a_non_positive_timing(tmp_path):
    import json
    tmp = _copy(tmp_path)
    p, d = _e7(tmp)
    d["comparison_cost"][0]["snapshot_ms_samples"][0] = 0.0
    p.write_text(json.dumps(d))
    r = _verify(tmp)
    assert r.returncode == 1 and "snapshot at 200 orders" in r.stdout


# --- release claims need the tag -----------------------------------------------

def _git(tmp: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(tmp), "-c", "user.name=gate-test",
                    "-c", "user.email=gate-test@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                   check=True, capture_output=True, text=True)


def test_paper_gate_catches_a_release_claimed_before_the_tag(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "paper" / "shadowmig.tex"
    url = "\\url{https://github.com/abhisheksharma2411/shadowmigbench}."
    assert p.read_text().count(url) == 1
    p.write_text(p.read_text().replace(url, url[:-1] + ", release v1.1.0."))
    r = _check_paper(tmp)
    assert r.returncode == 1 and "the paper claims release v1.1.0" in r.stdout


def test_paper_gate_catches_a_release_date_before_the_tag(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "CITATION.cff"
    p.write_text(p.read_text().replace('version: "1.1.0"\n',
                                       'version: "1.1.0"\ndate-released: 2026-12-01\n'))
    r = _check_paper(tmp)
    assert r.returncode == 1 and "date-released claims release" in r.stdout


def test_paper_gate_catches_docs_calling_the_prepared_version_released(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "REVIEW.md"
    p.write_text(p.read_text() + "\nThe release v1.1.0 is on GitHub.\n")
    r = _check_paper(tmp)
    assert r.returncode == 1 and "calls v1.1.0 released before the tag" in r.stdout


def test_paper_gate_catches_a_requested_cross_list(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "paper" / "arxiv_metadata.txt"
    p.write_text(p.read_text().replace("CROSS-LIST\n(none)\n", "CROSS-LIST\ncs.DB\n"))
    r = _check_paper(tmp)
    assert r.returncode == 1 and "cross-list is requested" in r.stdout


def test_finalized_release_passes_only_while_its_tag_is_at_head(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    fin = subprocess.run([sys.executable, str(tmp / "scripts" / "finalize_release.py"),
                          "2026-12-01"], capture_output=True, text=True)
    assert fin.returncode == 0, fin.stdout
    assert "date-released: 2026-12-01" in (tmp / "CITATION.cff").read_text()

    r = _check_paper(tmp)                       # finalized, not yet tagged
    assert r.returncode == 1 and "tag v1.1.0 does not exist" in r.stdout

    _git(tmp, "init", "-q")
    _git(tmp, "add", "-A")
    _git(tmp, "commit", "-q", "-m", "release")
    _git(tmp, "tag", "-a", "v1.1.0", "-m", "v1.1.0")
    r = _check_paper(tmp)                       # tagged at HEAD
    assert r.returncode == 0, r.stdout

    again = subprocess.run([sys.executable, str(tmp / "scripts" / "finalize_release.py"),
                            "2026-12-02"], capture_output=True, text=True)
    assert again.returncode == 1 and "nothing written" in again.stdout

    _git(tmp, "commit", "-q", "--allow-empty", "-m", "after the tag")
    r = _check_paper(tmp)                       # HEAD moved past the tag, no DOI
    assert r.returncode == 1 and "not HEAD" in r.stdout and "has no DOI" in r.stdout


def test_doi_follow_up_after_the_tag_passes_and_nothing_else_does(tmp_path):
    # Release day as BLOCKERS.md describes it, then a DOI-only commit on top of
    # the unmoved tag. This also proves insert_doi.py's anchors match what
    # finalize_release.py writes.
    tmp = _copy_for_paper_gate(tmp_path)
    for script, arg in (("finalize_release.py", "2026-12-09"),):
        r = subprocess.run([sys.executable, str(tmp / "scripts" / script), arg],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout
    _git(tmp, "init", "-q")
    _git(tmp, "add", "-A")
    _git(tmp, "commit", "-q", "-m", "release")
    _git(tmp, "tag", "-a", "v1.1.0", "-m", "v1.1.0")

    doi = "10.5281/zenodo.1234567"
    r = subprocess.run([sys.executable, str(tmp / "scripts" / "insert_doi.py"), doi],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    assert doi in (tmp / "paper" / "arxiv_metadata.txt").read_text()
    assert "EXTERNAL DOI\n(blank)" in (tmp / "paper" / "arxiv_metadata.txt").read_text()
    _git(tmp, "commit", "-q", "-am", "Add the v1.1.0 DOI")
    r = _check_paper(tmp)                       # DOI-only follow-up: accepted
    assert r.returncode == 0, r.stdout

    p = tmp / "results" / "e1_comparators.json"
    p.write_text(p.read_text() + "\n")
    _git(tmp, "commit", "-q", "-am", "touch a result after the release")
    r = _check_paper(tmp)                       # more than a DOI: refused
    assert r.returncode == 1 and "beyond a DOI follow-up" in r.stdout


def test_paper_gate_catches_an_underfull_box(tmp_path):
    tmp = _copy_for_paper_gate(tmp_path)
    p = tmp / "paper" / "shadowmig.log"
    p.write_text(p.read_text() + "\nUnderfull \\vbox (badness 1490) has occurred while \\output is active []\n")
    r = _check_paper(tmp)
    assert r.returncode == 1 and "underfull vbox" in r.stdout


def test_release_edits_round_trip(tmp_path):
    # Reversing the release edits and applying them again reproduces the
    # repository's own text byte for byte, released or not.
    import re
    tmp = _copy(tmp_path)
    cff = (ROOT / "CITATION.cff").read_text()
    date = re.search(r"^date-released:\s*(\d{4}-\d{2}-\d{2})", cff, re.M)
    if date:
        r = subprocess.run([sys.executable, str(tmp / "scripts" / "finalize_release.py"),
                            date.group(1)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout
    doi = re.search(r'^doi:\s*"?(10\.[^"\s]+)"?\s*$', cff, re.M)
    if doi:
        r = subprocess.run([sys.executable, str(tmp / "scripts" / "insert_doi.py"),
                            doi.group(1)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout
    for rel in DOCS + ["paper/shadowmig.tex", "paper/arxiv_metadata.txt"]:
        assert (tmp / rel).read_text() == (ROOT / rel).read_text(), rel
