"""Write a minted archival DOI into the paper, README, CITATION.cff and arXiv metadata.

Run only after the release has been published and the DOI exists. Each target
has one exact anchor; if any anchor is missing (for example because the script
already ran) nothing is written and the script fails, rather than updating some
files and reporting success.

The DOI goes in the paper's artifact statement and in the arXiv COMMENTS field.
It never goes in arXiv's External DOI field, which is for the paper itself.

Usage:  python scripts/insert_doi.py 10.5281/zenodo.NNNNNNN
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.1"
REPO = "https://github.com/abhisheksharma2411/shadowmigbench"


def edits(doi: str) -> dict[Path, tuple[str, str]]:
    tex_doi = doi.replace("_", r"\_")
    return {
        ROOT / "paper" / "shadowmig.tex": (
            f"\\url{{{REPO}}}, release v{VERSION}.",
            f"\\url{{{REPO}}}, release v{VERSION}, archived at DOI \\texttt{{{tex_doi}}}.",
        ),
        ROOT / "README.md": (
            "No archival DOI has been minted for this release.",
            f"DOI [{doi}](https://doi.org/{doi}).",
        ),
        ROOT / "CITATION.cff": (
            "license: MIT\n",
            f'doi: "{doi}"\nlicense: MIT\n',
        ),
        ROOT / "paper" / "arxiv_metadata.txt": (
            f"(release v{VERSION}).",
            f"(release v{VERSION}); software archived at https://doi.org/{doi}.",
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
