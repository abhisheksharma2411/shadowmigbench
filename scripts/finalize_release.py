"""Turn the prepared release into the actual release text, on the day it happens.

Run once, on the release day, before committing and tagging. It writes the
release date into CITATION.cff and names the release in the paper's artifact
statement, the arXiv COMMENTS and the README. Each target has one exact anchor;
if any anchor is missing (for example because the script already ran) nothing
is written and the script fails, rather than updating some files.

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


def edits(date: str) -> dict:
    return {
        ROOT / "CITATION.cff": (
            f'version: "{VERSION}"\n',
            f'version: "{VERSION}"\ndate-released: {date}\n',
        ),
        ROOT / "paper" / "shadowmig.tex": (
            f"\\url{{{REPO}}}.",
            f"\\url{{{REPO}}}, release {TAG}.",
        ),
        ROOT / "paper" / "arxiv_metadata.txt": (
            f"schemas and results: {REPO}\n",
            f"schemas and results: {REPO} (release {TAG})\n",
        ),
        ROOT / "README.md": (
            f"Prepared release **{TAG}** (local and untagged; see `BLOCKERS.md`).",
            f"Release **{TAG}** ({date}).",
        ),
    }


def main(date: str) -> int:
    try:
        dt.date.fromisoformat(date)
    except ValueError:
        print(f"refusing {date!r}: not a YYYY-MM-DD date")
        return 2
    plan = edits(date)
    missing = [str(p.relative_to(ROOT)) for p, (old, _) in plan.items()
               if p.read_text().count(old) != 1]
    if "date-released:" in (ROOT / "CITATION.cff").read_text():
        missing.append("CITATION.cff (already has date-released)")
    if missing:
        print("nothing written; anchor missing or not unique in: " + ", ".join(missing))
        return 1
    for path, (old, new) in plan.items():
        path.write_text(path.read_text().replace(old, new))
        print(f"updated {path.relative_to(ROOT)}")
    print(f"now: make arxiv; commit; git tag -a {TAG}; make check-paper")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
