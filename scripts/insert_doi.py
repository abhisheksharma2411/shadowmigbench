"""Write a minted archival DOI into the paper, README, CITATION.cff and arXiv metadata.

Run only after scripts/finalize_release.py, once the release has been
published and the DOI exists (its anchors are the finalized text). Each target
has one exact anchor; if any anchor is missing (for example because the script
already ran) nothing is written and the script fails, rather than updating some
files and reporting success.

The DOI goes in the paper's artifact statement and in the arXiv COMMENTS field.
It never goes in arXiv's External DOI field, which is for the paper itself.
Use the version DOI that Zenodo mints for this release, not the concept DOI
that resolves to whichever version is newest.

Commit the result on top of the release tag without moving the tag:
scripts/check_paper.py accepts a HEAD past the tag only when the commits in
between touch nothing outside release.DOI_FOLLOWUP_PATHS and CITATION.cff
carries the DOI.

Usage:  python scripts/insert_doi.py 10.5281/zenodo.NNNNNNN
"""

from __future__ import annotations

import re
import sys

from release import REPO, ROOT, TAG, VERSION


def edits(doi: str) -> dict:
    tex_doi = doi.replace("_", r"\_")
    return {
        ROOT / "paper" / "shadowmig.tex": (
            f"\\url{{{REPO}}}, release v{VERSION}.",
            f"\\url{{{REPO}}}, release v{VERSION}, archived at DOI \\texttt{{{tex_doi}}}.",
        ),
        ROOT / "README.md": (
            "No archival DOI has been minted.",
            f"DOI [{doi}](https://doi.org/{doi}).",
        ),
        ROOT / "CITATION.cff": (
            "license: MIT\n",
            f'doi: "{doi}"\nlicense: MIT\n',
        ),
        ROOT / "paper" / "arxiv_metadata.txt": (
            f"(release {TAG})\n",
            f"(release {TAG}; software archived at https://doi.org/{doi})\n",
        ),
        ROOT / "BLOCKERS.md": (
            "## Archival DOI (not minted)\n\n"
            f"No DOI exists for {TAG}, and the paper, README and `CITATION.cff` claim none.\n"
            "If the repository is enabled in Zenodo before the release is published, the\n"
            "release will mint one. It then goes into the paper's artifact statement and\n"
            "into the arXiv COMMENTS field, never into arXiv's External DOI field, and the\n"
            "paper and archive are rebuilt (`scripts/insert_doi.py`, after\n"
            "`scripts/finalize_release.py`).\n",
            "## Archival DOI\n\n"
            f"{TAG} is archived at version DOI {doi}, named in `CITATION.cff`, the README,\n"
            "the paper's artifact statement and the arXiv COMMENTS field (never in arXiv's\n"
            "External DOI field).\n",
        ),
    }


def main(doi: str) -> int:
    if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        print(f"refusing {doi!r}: not a DOI")
        return 2
    plan = edits(doi)
    missing = [p.relative_to(ROOT) for p, (old, _) in plan.items()
               if p.read_text().count(old) != 1]
    if "doi:" in (ROOT / "CITATION.cff").read_text().split("references:")[0]:
        missing.append("CITATION.cff (already has a doi)")
    if missing:
        print("nothing written; anchor missing or not unique in: "
              + ", ".join(str(m) for m in missing))
        return 1
    for path, (old, new) in plan.items():
        path.write_text(path.read_text().replace(old, new))
        print(f"updated {path.relative_to(ROOT)}")
    print("now rebuild: make arxiv check-paper")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
