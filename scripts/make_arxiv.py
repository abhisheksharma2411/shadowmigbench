"""Build the arXiv package from the paper, rather than beside it.

The submission tree is flat: no ``../figures`` and no subdirectories. Copying
by hand is how a package ends up one figure behind the paper it claims to be,
which is exactly what happened here once. So derive it, and check afterwards
that every file the tex asks for is present.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "paper"
OUT = PAPER / "arxiv"
sys.path.insert(0, str(ROOT / "scripts"))
from release import BUILD_EPOCH  # noqa: E402

#: One date for the archive's entries, its gzip header and the standalone PDF,
#: so the same commit always produces the same bytes.
EPOCH = int(os.environ.get("SOURCE_DATE_EPOCH", BUILD_EPOCH))
BUILD_ENV = {**os.environ, "SOURCE_DATE_EPOCH": str(EPOCH), "FORCE_SOURCE_DATE": "1"}


#: Log lines that fail the standalone build. arXiv compiles the archive with
#: nothing else on the path; a warning there is a warning in the submission.
FAIL_PATTERNS = (
    (r"Overfull \\hbox", "overfull hbox"),
    (r"Overfull \\vbox", "overfull vbox"),
    (r"Citation .* undefined", "undefined citation"),
    (r"Reference .* undefined", "undefined reference"),
    (r"There were undefined references", "undefined references"),
    (r"File .* not found", "missing file"),
    (r"LaTeX Error", "LaTeX error"),
    (r"^! ", "TeX error"),
    (r"Package balance Warning", "balance warning"),
    (r"Rerun to get", "rerun needed"),
    (r"(?:LaTeX|Package \w+|Class \w+) Warning", "LaTeX warning"),
    (r"Underfull \\hbox", "underfull hbox"),
    (r"Underfull \\vbox", "underfull vbox"),
)
#: This paper's own limit, tighter than arXiv's 1,920 characters.
ABSTRACT_LIMIT = 1800

#: Counted but not failed. Empty: an underfull box is a visible stretched line
#: or page, so it fails like an overfull one.
REPORT_PATTERNS: tuple = ()


def count(log: str) -> dict[str, int]:
    out = {}
    for pattern, label in FAIL_PATTERNS + REPORT_PATTERNS:
        out[label] = len(re.findall(pattern, log, re.M))
    return out


def failing(counts: dict[str, int]) -> list[str]:
    return [f"{counts[label]} {label}" for _, label in FAIL_PATTERNS if counts[label]]


def main() -> int:
    tex = (PAPER / "shadowmig.tex").read_text()
    flat = tex.replace("{../figures/", "{")

    OUT.mkdir(exist_ok=True)
    for stale in OUT.glob("*"):
        stale.unlink()
    (OUT / "shadowmig.tex").write_text(flat)

    wanted = set(re.findall(r"\\includegraphics\[[^\]]*\]\{([^}]+)\}", flat))
    wanted |= {f"{n}.tex" for n in re.findall(r"\\input\{([^}]+)\}", flat)}

    missing = []
    for name in sorted(wanted):
        src = (ROOT / "figures" / name)
        if not src.exists():
            src = PAPER / name
        if src.exists():
            shutil.copy2(src, OUT / name)
        else:
            missing.append(name)
    if missing:
        print(f"MISSING from the package: {missing}")
        return 1

    tarball = PAPER / "shadowmig-arxiv.tar.gz"
    with open(tarball, "wb") as raw, \
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=EPOCH) as gz, \
            tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for f in sorted(OUT.iterdir()):
            info = tar.gettarinfo(f, arcname=f.name)
            # Normalise ownership, permissions and time so the archive carries
            # no local account names and the same commit gives the same bytes.
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o644
            info.mtime = EPOCH
            with open(f, "rb") as fh:
                tar.addfile(info, fh)

    report = _verify(tarball, "shadowmig")
    abstract = _abstract("shadowmig")
    (PAPER / "arxiv_abstract.txt").write_text(abstract + "\n")
    report["abstract_chars"] = len(abstract)
    report["abstract_ascii"] = abstract.isascii()
    (PAPER / "arxiv_build_report.json").write_text(json.dumps(report, indent=2) + "\n")

    print(f"arxiv package: {len(report['members'])} members")
    for m in report["members"]:
        print(f"  {m}")
    print(f"  tarball     {tarball.relative_to(ROOT)} ({tarball.stat().st_size/1024:.0f} KB)")
    print(f"  standalone  {report['pages']} pages; "
          + ", ".join(f"{v} {k}" for k, v in report["log_counts"].items()))
    print(f"  abstract    {len(abstract)} chars (limit {ABSTRACT_LIMIT}), "
          f"{'ASCII' if abstract.isascii() else 'NOT ASCII'}")
    problems = list(report["failures"])
    allowed = {"shadowmig.tex"} | set(wanted)
    extra = sorted(set(report["members"]) - allowed)
    if extra:
        problems.append(f"archive holds files the paper does not use: {extra}")
    if len(abstract) > ABSTRACT_LIMIT:
        problems.append(f"abstract exceeds {ABSTRACT_LIMIT} characters")
    if not abstract.isascii():
        problems.append("abstract is not ASCII: " + "".join(
            sorted({c for c in abstract if not c.isascii()})))
    for p in problems:
        print(f"  FAIL {p}")
    return 1 if problems else 0


def _verify(tarball: Path, main: str) -> dict:
    """Extract the archive into an empty directory and compile only that.

    arXiv unpacks the tarball into one directory and builds there. Building
    from the extracted archive, not from paper/arxiv, is what tests the archive
    itself: a file that is in the directory but not in the tarball fails here.
    """
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "sub"
        scratch.mkdir()
        with tarfile.open(tarball) as tar:
            members = sorted(m.name for m in tar.getmembers())
            tar.extractall(scratch, filter="data")
        for _ in range(3):
            subprocess.run(["pdflatex", "-interaction=nonstopmode", f"{main}.tex"],
                           cwd=scratch, capture_output=True, text=True, env=BUILD_ENV)
        log = (scratch / f"{main}.log").read_text(errors="replace") \
            if (scratch / f"{main}.log").exists() else ""
        (PAPER / "arxiv-build.log").write_text(log)
        pdf = scratch / f"{main}.pdf"
        counts = count(log)
        fails = failing(counts)
        pages = 0
        if pdf.exists():
            info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True)
            pages = int(next((l.split()[-1] for l in info.stdout.splitlines()
                              if l.startswith("Pages")), "0"))
            shutil.copy2(pdf, PAPER / f"{main}-arxiv-verified.pdf")
        else:
            fails.append("no PDF produced")
        return {"members": members, "pages": pages, "log_counts": counts,
                "failures": fails}


def _abstract(main: str) -> str:
    """The abstract with macros resolved, for pasting into the submission form.

    Kept generated rather than hand-copied: a stale abstract file is the one
    thing here that gets pasted somewhere permanent.
    """
    tex = (PAPER / f"{main}.tex").read_text()
    numbers = PAPER / "numbers.tex"
    macros = dict(re.findall(r"\\newcommand\{\\(\w+)\}\{((?:[^{}]|\{[^{}]*\})*)\}",
                             numbers.read_text())) if numbers.exists() else {}
    match = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", tex, re.S)
    body = match.group(1) if match else ""
    # Longest first, so \IdNaive cannot eat the front of \IdNaiveKeys.
    for name, value in sorted(macros.items(), key=lambda kv: -len(kv[0])):
        body = body.replace(f"\\{name}{{}}", value).replace(f"\\{name}", value)
    for cmd in ("textbf", "emph", "texttt", "textit"):
        body = re.sub(r"\\" + cmd + r"\{([^}]*)\}", r"\1", body)
    body = body.replace("\\%", "%").replace("\\$", "$").replace("\\&", "&")
    body = body.replace("\\ ", " ").replace("~", " ")
    body = body.replace("---", "--").replace("``", '"').replace("\'\'", '"')
    body = body.replace("{,}", ",").replace("\\_", "_")
    body = re.sub(r"\s+", " ", body).strip()
    return body


if __name__ == "__main__":
    sys.exit(main())
