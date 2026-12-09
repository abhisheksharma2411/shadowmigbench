"""The prospective release, in one place, and whether it exists yet.

``VERSION`` is the version this tree prepares. Until ``scripts/finalize_release.py``
has run and the ``v<VERSION>`` tag points at the commit being checked, nothing
may describe the version as released: documentation calls it the "prepared
release", and the paper and arXiv COMMENTS name only the repository.

After the release, one kind of commit may follow the tag without moving it: a
DOI-only follow-up written by ``scripts/insert_doi.py``. ``DOI_FOLLOWUP_PATHS``
lists what such a commit may touch.
"""

from __future__ import annotations

import fnmatch
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.1.0"
TAG = f"v{VERSION}"
REPO = "https://github.com/abhisheksharma2411/shadowmigbench"
#: Fixed build date (2026-12-09T00:00:00Z) for figures, PDFs and the arXiv
#: archive, so a rebuild from one commit is byte-identical and leaves the tree
#: clean. The Makefile exports it as SOURCE_DATE_EPOCH; an explicit
#: SOURCE_DATE_EPOCH in the environment wins.
BUILD_EPOCH = 1796774400

#: Files a post-release DOI commit may change: the four files insert_doi.py
#: edits, the release notes, and what rebuilding the paper and archive writes.
DOI_FOLLOWUP_PATHS = (
    "CITATION.cff", "README.md", "BLOCKERS.md",
    "paper/shadowmig.tex", "paper/arxiv_metadata.txt", "paper/arxiv_abstract.txt",
    "paper/arxiv_build_report.json", "paper/shadowmig.pdf",
    "paper/shadowmig-arxiv-verified.pdf", "paper/shadowmig-arxiv.tar.gz",
    "paper/arxiv/shadowmig.tex",
)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _rev(root: Path, ref: str) -> str | None:
    r = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def tag_state(root: Path = ROOT) -> tuple[str | None, str | None]:
    """(commit the release tag points to, HEAD commit); None where absent."""
    return _rev(root, TAG), _rev(root, "HEAD")


def is_ancestor(root: Path, older: str, newer: str) -> bool:
    return _git(root, "merge-base", "--is-ancestor", older, newer).returncode == 0


def changed_since(root: Path, older: str, newer: str) -> list[str]:
    r = _git(root, "diff", "--name-only", older, newer)
    return [p for p in r.stdout.splitlines() if p]


def outside_doi_followup(paths: list[str]) -> list[str]:
    return [p for p in paths if not any(fnmatch.fnmatch(p, g) for g in DOI_FOLLOWUP_PATHS)]
