"""Gate the paper, its arXiv package and its metadata on the built artefacts.

Fails when:

* the main build log (paper/shadowmig.log) has an overfull box, an undefined
  citation or reference, a missing file, a balance warning, any LaTeX or
  package warning, or an error;
* the standalone arXiv build (scripts/make_arxiv.py, compiled from the
  extracted archive) reported any of the same, or a different page count;
* the page, figure or table count in the metadata's COMMENTS differs from the
  final PDF and the source;
* the abstract file is not what the paper's abstract generates, is not ASCII,
  or is longer than arXiv's 1,920 characters;
* the metadata names an External DOI, a report number or a journal reference,
  a primary category other than cs.SE, or any requested cross-list;
* any of the paper, metadata, README or CITATION.cff carries a placeholder or
  forthcoming-style language, or disagrees about the release version;
* anything claims the release before it exists: the paper or COMMENTS saying
  "release v<VERSION>", or CITATION.cff carrying a ``date-released``, while
  the ``v<VERSION>`` tag is missing or HEAD is not the release; or, in the
  documentation, "release v<VERSION>" without "prepared" in front of it. HEAD
  is the release when the tag points at it, or when every later commit is a
  DOI-only follow-up (scripts/release.py) and CITATION.cff carries the DOI.
  Once released, the paper, COMMENTS and CITATION.cff must say so, README and
  CHANGELOG must carry the same date, and no pre-release wording may remain;
* the title or author differs between the TeX, the PDFs' metadata, the arXiv
  metadata, the README and CITATION.cff.

Each was a defect in v1.0.0 or in a sibling paper's release, and none shows in
a passing test suite.

Usage:  python scripts/check_paper.py
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import release

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "paper"
VERSION = release.VERSION
PRIMARY = "cs.SE"
#: No cross-list is requested; moderators may add one independently.
NO_CROSS = ("", "(none)", "(blank)")
#: Documentation that must not call the prepared version released.
RELEASE_DOCS = ("README.md", "REVIEW.md", "BLOCKERS.md", "EXPERIMENTS.md", "NOVELTY.md",
                "ASSUMPTIONS.md", "CHANGELOG.md", "CITATION.cff")
ABSTRACT_LIMIT = 1800
STALE = re.compile(r"PLACEHOLDER|forthcoming|in preparation|under review|"
                   r"to be minted|once minted|zenodo\.X+|\bTODO\b|\bTBD\b|\bXXX\b", re.I)
#: No DOI has been minted for the prepared release, so nothing may claim one or
#: say the artifact is archived.
NO_DOI = re.compile(r"10\.5281/zenodo|\barchived\b|\bZenodo\b", re.I)


def _arxiv_module():
    spec = importlib.util.spec_from_file_location("make_arxiv", ROOT / "scripts" / "make_arxiv.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pdf_pages(pdf: Path) -> int:
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    return int(next(l.split()[-1] for l in out.splitlines() if l.startswith("Pages")))


def expanded_source() -> str:
    tex = (PAPER / "shadowmig.tex").read_text()
    return re.sub(r"\\input\{([^}]+)\}",
                  lambda m: (PAPER / f"{m.group(1)}.tex").read_text(), tex)


def metadata() -> dict[str, str]:
    text = (PAPER / "arxiv_metadata.txt").read_text()
    fields, key = {}, None
    for line in text.splitlines():
        if line.isupper() and line.strip():
            key = line.strip()
            fields[key] = ""
        elif key:
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields


#: Wording that is true only before the release; stale once the tag exists.
PREPARED_ONLY = re.compile(r"prepared release|not yet tagged|local and untagged|"
                           r"tag and GitHub release not created", re.I)


def release_problems(tex: str, comments: str, cff: str) -> list[str]:
    """A release may be claimed only when its tag exists and HEAD is the release.

    HEAD is the release when the tag points at it, or when every commit after
    the tag is a DOI-only follow-up (release.DOI_FOLLOWUP_PATHS) and
    CITATION.cff carries the DOI.
    """
    out = []
    tagged, head = release.tag_state(ROOT)
    minted = re.search(r'^doi:\s*"?(10\.[^"\s]+)"?\s*$', cff, re.M)
    released, where = False, "does not exist"
    if tagged is not None and tagged == head:
        released = True
    elif tagged is not None:
        where = f"points to {tagged[:12]}, not HEAD {(head or '?')[:12]}"
        if head and release.is_ancestor(ROOT, tagged, head):
            beyond = release.outside_doi_followup(release.changed_since(ROOT, tagged, head))
            if beyond:
                out.append(f"HEAD is past tag v{VERSION} with changes beyond a DOI "
                           f"follow-up: {', '.join(beyond[:6])}")
            elif not minted:
                out.append(f"HEAD is past tag v{VERSION}, but CITATION.cff has no DOI: "
                           f"only a DOI-only follow-up may follow the tag")
            else:
                released = True
    says = re.compile(rf"release\s+v{re.escape(VERSION)}\b", re.I)
    claims = {"the paper": bool(says.search(tex)), "arXiv COMMENTS": bool(says.search(comments)),
              "CITATION.cff date-released": bool(re.search(r"^date-released:", cff, re.M))}
    if not released:
        for name, claimed in claims.items():
            if claimed:
                out.append(f"{name} claims release v{VERSION}, but tag v{VERSION} {where}")
        doc = re.compile(rf"(\w+\s+)?release\s+\**v{re.escape(VERSION)}\b|"
                         rf"v{re.escape(VERSION)}\**\s+(is|was|has been)\s+"
                         rf"(released|published|tagged)", re.I)
        for rel in RELEASE_DOCS:
            path = ROOT / rel
            if not path.exists():
                continue
            for i, line in enumerate(path.read_text().splitlines(), 1):
                for m in doc.finditer(line):
                    if (m.group(1) or "").strip().lower() != "prepared":
                        out.append(f"{rel}:{i}: calls v{VERSION} released before the tag "
                                   f"exists: {line.strip()[:80]}")
        if not re.search(rf"prepared release \**v{re.escape(VERSION)}",
                         (ROOT / "README.md").read_text(), re.I):
            out.append(f"README does not describe v{VERSION} as the prepared release")
        return out

    for name, claimed in claims.items():
        if not claimed:
            out.append(f"tag v{VERSION} is the release but {name} does not record it: "
                       f"run scripts/finalize_release.py")
    for rel in RELEASE_DOCS + ("PEER_REVIEW.md",):
        path = ROOT / rel
        if path.exists():
            for i, line in enumerate(path.read_text().splitlines(), 1):
                if PREPARED_ONLY.search(line):
                    out.append(f"{rel}:{i}: pre-release wording after the release: "
                               f"{line.strip()[:80]}")
    dated = re.search(r"^date-released:\s*\"?(\d{4}-\d{2}-\d{2})", cff, re.M)
    date = dated.group(1) if dated else "?"
    readme = (ROOT / "README.md").read_text()
    if f"Release **v{VERSION}** ({date})" not in readme:
        out.append(f"README does not state release v{VERSION} with the date {date}")
    changelog = ROOT / "CHANGELOG.md"
    if changelog.exists() and f"## {VERSION} ({date})" not in changelog.read_text():
        out.append(f"CHANGELOG.md has no '## {VERSION} ({date})' entry")
    return out


def identity_problems(md: dict[str, str], pdfs: list[Path]) -> list[str]:
    """Title and author agree across TeX, PDF metadata, arXiv metadata, README, CITATION."""
    out = []
    title, author = md.get("TITLE", ""), md.get("AUTHORS", "")
    for pdf in pdfs:
        if not pdf.exists():
            continue
        info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
        fields = dict(l.split(":", 1) for l in info.splitlines() if ":" in l)
        for key, want in (("Title", title), ("Author", author)):
            got = fields.get(key, "").strip()
            if got != want:
                out.append(f"{pdf.name} PDF {key} is {got!r}, metadata says {want!r}")
    if title not in re.sub(r"\s+", " ", (ROOT / "README.md").read_text()):
        out.append("README does not give the paper's title")
    cff = (ROOT / "CITATION.cff").read_text()
    m = re.search(r'^title:\s*"([^"]+)"', cff, re.M)
    subtitle = title.split(": ", 1)[-1]
    if not m or not m.group(1).endswith(subtitle):
        out.append(f"CITATION.cff title does not carry the paper's subtitle {subtitle!r}")
    if (f"family-names: {author.split()[-1]}" not in cff
            or f"given-names: {' '.join(author.split()[:-1])}" not in cff):
        out.append(f"CITATION.cff author is not {author!r}")
    return out


def main() -> int:
    mk = _arxiv_module()
    problems: list[str] = []

    log_path = PAPER / "shadowmig.log"
    if not log_path.exists():
        print("paper/shadowmig.log missing: build the paper first")
        return 1
    main_counts = mk.count(log_path.read_text(errors="replace"))
    problems += [f"main build: {f}" for f in mk.failing(main_counts)]

    rep_path = PAPER / "arxiv_build_report.json"
    if not rep_path.exists():
        problems.append("no arXiv build report: run scripts/make_arxiv.py")
        report = {}
    else:
        report = json.loads(rep_path.read_text())
        problems += [f"arXiv build: {f}" for f in report["failures"]]

    pdf = PAPER / "shadowmig.pdf"
    pages = pdf_pages(pdf)
    if report and report["pages"] != pages:
        problems.append(f"arXiv build has {report['pages']} pages, main PDF {pages}")
    src = expanded_source()
    figures = len(re.findall(r"\\begin\{figure\*?\}", src))
    tables = len(re.findall(r"\\begin\{table\*?\}", src))

    md = metadata()
    m = re.search(r"(\d+) pages, (\d+) figures, (\d+) tables", md.get("COMMENTS", ""))
    if not m:
        problems.append("COMMENTS states no 'N pages, N figures, N tables'")
    else:
        stated = tuple(int(x) for x in m.groups())
        if stated != (pages, figures, tables):
            problems.append(f"COMMENTS says {stated} pages/figures/tables; "
                            f"the PDF and source give {(pages, figures, tables)}")
    if md.get("PRIMARY CLASS") != PRIMARY:
        problems.append(f"primary class {md.get('PRIMARY CLASS')!r} != {PRIMARY}")
    if md.get("CROSS-LIST", "") not in NO_CROSS:
        problems.append(f"a cross-list is requested ({md.get('CROSS-LIST')!r}); "
                        f"submit under {PRIMARY} only")
    for blank in ("EXTERNAL DOI", "REPORT NUMBER", "JOURNAL REFERENCE"):
        if blank not in md:
            problems.append(f"metadata has no {blank} field")
        elif md[blank] not in ("(blank)", ""):
            problems.append(f"{blank} must be blank; it says {md[blank]!r}")

    abstract = (PAPER / "arxiv_abstract.txt").read_text().strip()
    if abstract != mk._abstract("shadowmig"):
        problems.append("arxiv_abstract.txt is stale: regenerate with scripts/make_arxiv.py")
    if not abstract.isascii():
        problems.append("abstract is not ASCII")
    if re.search(r"[\\{}]", abstract):
        problems.append("abstract still contains LaTeX markup: "
                        + ", ".join(sorted(set(re.findall(r"\\\w+|[{}]", abstract)))))
    if len(abstract) > ABSTRACT_LIMIT:
        problems.append(f"abstract is {len(abstract)} characters, over {ABSTRACT_LIMIT}")

    tex = (PAPER / "shadowmig.tex").read_text()
    tm = re.search(r"\\title\{(.*?)\}\s*\n\s*\\author", tex, re.S)
    tex_title = re.sub(r"\s+", " ", tm.group(1).replace("\\\\", " ")).strip() if tm else ""
    if tex_title != md.get("TITLE", ""):
        problems.append(f"title differs: TeX {tex_title!r} vs metadata {md.get('TITLE')!r}")
    for word in ("deterministic dual-write", ):
        if word not in tex_title.lower():
            problems.append(f"title does not say {word!r}")

    cff_text = (ROOT / "CITATION.cff").read_text()
    minted = re.search(r'^doi:\s*"?(10\.[^"\s]+)"?\s*$', cff_text, re.M)
    for rel in ("paper/shadowmig.tex", "paper/arxiv_metadata.txt", "README.md",
                "CITATION.cff", "paper/arxiv_abstract.txt"):
        for i, line in enumerate((ROOT / rel).read_text().splitlines(), 1):
            if STALE.search(line):
                problems.append(f"{rel}:{i}: stale or placeholder text: {line.strip()[:80]}")
            if not minted and rel != "paper/arxiv_metadata.txt" and NO_DOI.search(line):
                problems.append(f"{rel}:{i}: claims a DOI or archive that does not exist: "
                                f"{line.strip()[:80]}")
    if minted:
        # After scripts/insert_doi.py: the DOI must be in the artifact
        # statement and in COMMENTS, and still never in External DOI.
        doi = minted.group(1)
        if doi.replace("_", r"\_") not in (PAPER / "shadowmig.tex").read_text():
            problems.append(f"CITATION.cff has DOI {doi} but the paper does not")
        if doi not in md.get("COMMENTS", ""):
            problems.append(f"CITATION.cff has DOI {doi} but COMMENTS does not")
    elif NO_DOI.search(md.get("COMMENTS", "")):
        problems.append("COMMENTS mentions a DOI or archive that does not exist")

    cff = (ROOT / "CITATION.cff").read_text()
    if not re.search(rf"^version:\s*\"?{re.escape(VERSION)}\"?\s*$", cff, re.M):
        problems.append(f"CITATION.cff version is not {VERSION}")
    if f"v{VERSION}" not in (ROOT / "README.md").read_text():
        problems.append(f"README does not name v{VERSION}")
    problems += release_problems(tex, md.get("COMMENTS", ""), cff)
    problems += identity_problems(md, [pdf, PAPER / "shadowmig-arxiv-verified.pdf"])

    print(f"paper: {pages} pages, {figures} figures, {tables} tables; "
          f"abstract {len(abstract)} chars, {'ASCII' if abstract.isascii() else 'not ASCII'}")
    print("main log: " + ", ".join(f"{v} {k}" for k, v in main_counts.items()))
    if report:
        print("arXiv log: " + ", ".join(f"{v} {k}" for k, v in report["log_counts"].items()))
        print(f"arXiv archive: {len(report['members'])} members")
    for p in problems:
        print(f"  FAIL {p}")
    if problems:
        return 1
    print("paper, package and metadata consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
