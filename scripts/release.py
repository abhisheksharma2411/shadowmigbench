"""The prospective release, in one place, and whether it exists yet.

``VERSION`` is the version this tree prepares. Until ``scripts/finalize_release.py``
has run and the ``v<VERSION>`` tag points at the commit being checked, nothing
may describe the version as released: documentation calls it the "prepared
release", and the paper and arXiv COMMENTS name only the repository.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.1.0"
TAG = f"v{VERSION}"
REPO = "https://github.com/abhisheksharma2411/shadowmigbench"


def _rev(root: Path, ref: str) -> str | None:
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet",
                        f"{ref}^{{commit}}"], capture_output=True, text=True)
    return r.stdout.strip() or None if r.returncode == 0 else None


def tag_state(root: Path = ROOT) -> tuple[str | None, str | None]:
    """(commit the release tag points to, HEAD commit); None where absent."""
    return _rev(root, TAG), _rev(root, "HEAD")
