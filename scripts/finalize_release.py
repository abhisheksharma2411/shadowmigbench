"""Turn the prepared release into the actual release text, on the day it happens.

Run once, on the release day, before committing and tagging. It writes the
release date into CITATION.cff, names the release in the paper's artifact
statement, the arXiv COMMENTS and the README, dates the CHANGELOG entry, and
replaces the "prepared release" wording in the other documents. Each target has
one exact anchor; if any anchor is missing (for example because the script
already ran) nothing is written and the script fails, rather than updating some
files.

Afterwards ``scripts/check_paper.py`` fails until the ``v<VERSION>`` tag exists
and points at HEAD, so the order is:

    python scripts/finalize_release.py YYYY-MM-DD
    make arxiv                       # rebuild the paper and archive
    git commit -s -am "Finalize vX.Y.Z"
    git tag -a vX.Y.Z -m "vX.Y.Z"
    make check-paper                 # passes only now

Usage:  python scripts/finalize_release.py YYYY-MM-DD
"""

from __future__ import annotations

import datetime as dt
import sys

from release import REPO, ROOT, TAG, VERSION


def edits(date: str) -> list[tuple]:
    """(path, old, new) triples; a path may appear more than once."""
    return [
        (ROOT / "CITATION.cff",
         f'version: "{VERSION}"\n',
         f'version: "{VERSION}"\ndate-released: {date}\n'),
        (ROOT / "paper" / "shadowmig.tex",
         f"\\url{{{REPO}}}.",
         f"\\url{{{REPO}}}, release {TAG}."),
        (ROOT / "paper" / "arxiv_metadata.txt",
         f"schemas and results: {REPO}\n",
         f"schemas and results: {REPO} (release {TAG})\n"),
        (ROOT / "README.md",
         f"Prepared release **{TAG}** (local and untagged; see `BLOCKERS.md`).",
         f"Release **{TAG}** ({date})."),
        (ROOT / "CHANGELOG.md",
         f"## {VERSION} (prepared, not yet tagged or published)",
         f"## {VERSION} ({date})"),
        (ROOT / "REVIEW.md",
         f"readiness (prepared release {TAG})",
         f"readiness ({TAG})"),
        (ROOT / "REVIEW.md",
         f"The prepared release {TAG} is local: its tag, the GitHub release, a DOI and\n"
         f"the arXiv upload are not done and need the author's approval (`BLOCKERS.md`).",
         f"Release {TAG} is the commit tagged `{TAG}` ({date}). An archival DOI and the\n"
         f"arXiv upload are tracked in `BLOCKERS.md`."),
        (ROOT / "EXPERIMENTS.md",
         f"## Iterations for the prepared release {TAG} that changed the design",
         f"## Iterations in {TAG} that changed the design"),
        (ROOT / "PEER_REVIEW.md",
         f"The prepared\nrelease {TAG} supersedes",
         f"Release\n{TAG} supersedes"),
        (ROOT / "BLOCKERS.md",
         "Everything below needs the author's accounts or decision. None of it can be done\n"
         "from this checkout, and none of it has been done.\n\n"
         f"## Prepared release {TAG} (tag and GitHub release not created)\n\n"
         f"The repository holds the prepared release {TAG} locally. The existing\n"
         f"`v1.0.0` tag is unchanged. Nothing calls {TAG} released: `CITATION.cff` has\n"
         "no `date-released`, and the paper and arXiv COMMENTS name only the repository.\n"
         "`scripts/check_paper.py` fails if any of them claims the release before the\n"
         f"`{TAG}` tag exists and points at HEAD.\n\n"
         "On release day, with the author's approval:\n\n"
         "    python scripts/finalize_release.py YYYY-MM-DD   # date, paper, COMMENTS, README\n"
         "    make arxiv\n"
         f'    git commit -s -am "Finalize {TAG}"\n'
         f'    git tag -a {TAG} -m "{TAG}"\n'
         "    make check-paper                                # passes only once tagged\n"
         f"    git push origin main {TAG}                     # then publish the GitHub release\n",
         "Everything below needs the author's accounts or decision.\n\n"
         f"## Release {TAG} ({date})\n\n"
         f"Release {TAG} is the commit tagged `{TAG}`; the `v1.0.0` tag is unchanged.\n"
         "`CITATION.cff` carries its date, and the paper's artifact statement and arXiv\n"
         "COMMENTS name it. `scripts/check_paper.py` accepts those claims only while the\n"
         "tag points at HEAD, or at the parent of a DOI-only follow-up commit. The tag is\n"
         f"published with `main` (`git push origin main {TAG}`, never forced), and the\n"
         "GitHub release is created from it.\n"),
    ]


def main(date: str) -> int:
    try:
        dt.date.fromisoformat(date)
    except ValueError:
        print(f"refusing {date!r}: not a YYYY-MM-DD date")
        return 2
    plan = edits(date)
    texts = {p: p.read_text() for p, _, _ in plan}
    missing = []
    for path, old, _ in plan:
        if texts[path].count(old) != 1:
            missing.append(f"{path.relative_to(ROOT)}: {old.splitlines()[0][:60]!r}")
    if "date-released:" in texts[ROOT / "CITATION.cff"]:
        missing.append("CITATION.cff (already has date-released)")
    if missing:
        print("nothing written; anchor missing or not unique in:\n  " + "\n  ".join(missing))
        return 1
    for path, old, new in plan:
        texts[path] = texts[path].replace(old, new)
    for path, text in texts.items():
        path.write_text(text)
        print(f"updated {path.relative_to(ROOT)}")
    print(f"now: make arxiv; commit; git tag -a {TAG}; make check-paper")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
