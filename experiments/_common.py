"""Shared setup: paths, provenance, result writing."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
RESULTS = ROOT / "results"
FIGURES = ROOT / "figures"

sys.path.insert(0, str(SRC))


#: Paths that are outputs of a run rather than inputs to it. A run writes its
#: own results, and on the second experiment of a batch the first one's output
#: would otherwise make the tree look dirty and mark every later result as
#: irreproducible. What has to be clean is the code and the data that went in.
GENERATED = ("results/", "figures/", "paper/")


def _dirty_inputs(root) -> str:
    """Uncommitted changes outside the generated directories."""
    out = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    changed = []
    for line in out:
        path = line[3:].strip().strip('"')
        if path.startswith("R ") or " -> " in path:
            path = path.split(" -> ")[-1]
        if not any(path.startswith(g) for g in GENERATED):
            changed.append(path)
    return "; ".join(sorted(changed))

def git_rev() -> str:
    try:
        rev = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                             capture_output=True, text=True, check=True).stdout.strip()
        dirty = _dirty_inputs(ROOT)
        return rev + ("-dirty" if dirty else "")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unversioned"


def provenance() -> dict:
    return {"git": git_rev(), "python": platform.python_version(),
            "platform": platform.platform(),
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def write(name: str, payload: dict) -> Path:
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / name
    path.write_text(json.dumps({"provenance": provenance(), **payload},
                               indent=2, sort_keys=True) + "\n")
    print(f"wrote {path.relative_to(ROOT)}")
    return path


def load(name: str) -> dict:
    return json.loads((RESULTS / name).read_text())


def ledger_contract(bound: int = 400, **overrides):
    """The migration contract every experiment uses unless it varies a field.

    Shadow semantics: the candidate may not reach a sink. ``internal_id`` is
    the one field the specification lets the two sides differ on.
    """
    from shadowmig.model import MigrationContract

    kw = dict(name="ledger-v2", convergence_bound=bound,
              nondeterministic_fields=frozenset({"internal_id"}),
              candidate_may_emit=False)
    kw.update(overrides)
    return MigrationContract(**kw)


def ratio(a: int, b: int) -> float:
    return a / b if b else 1.0
