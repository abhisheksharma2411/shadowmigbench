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
        "REVIEW.md", "CITATION.cff"]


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
