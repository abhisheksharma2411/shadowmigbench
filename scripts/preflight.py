"""Check the tools a reproduction needs, before spending minutes finding out.

Each missing tool is reported with what it is for and how to get it, and the
script exits non-zero if anything required is absent. Run by ``make preflight``
and as the first step of ``make reproduce``.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys

PORT = 55433
CONTAINER = "shadowmig-stores"


def run(cmd: list[str]) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def main() -> int:
    problems: list[str] = []
    notes: list[str] = []

    if sys.version_info < (3, 11, 4):
        problems.append(f"Python {sys.version.split()[0]} is too old: 3.11.4 or later is "
                        "needed (tarfile extraction filters).")
    for tool, why, how in (
        ("git", "provenance of every result", "install git"),
        ("docker", "the PostgreSQL 16.4 container for E5 and E7",
         "install Docker Desktop or the docker engine"),
        ("pdflatex", "building the paper", "install TeX Live (IEEEtran, balance, microtype)"),
        ("latexmk", "building the paper", "install latexmk (part of TeX Live)"),
        ("kpsewhich", "locating LaTeX packages", "part of TeX Live"),
        ("pdfinfo", "page counts for the paper gate", "install poppler (poppler-utils)"),
    ):
        if shutil.which(tool) is None:
            problems.append(f"{tool} not found: needed for {why}; {how}.")

    if shutil.which("docker"):
        rc, _ = run(["docker", "info", "--format", "{{.ServerVersion}}"])
        if rc != 0:
            problems.append("the Docker daemon is not reachable: start Docker and retry.")
        rc, _ = run(["docker", "compose", "version"])
        if rc != 0:
            problems.append("`docker compose` is unavailable: install the compose plugin.")
        rc, running = run(["docker", "ps", "--format", "{{.Names}}"])
        ours = rc == 0 and CONTAINER in running.split()
        with socket.socket() as s:
            busy = s.connect_ex(("127.0.0.1", PORT)) == 0
        if busy and not ours:
            problems.append(f"port {PORT} is in use by something other than {CONTAINER}: "
                            "free it, or set SHADOWMIG_DSN and change docker-compose.yml.")

    if shutil.which("kpsewhich"):
        for sty in ("IEEEtran.cls", "balance.sty", "microtype.sty", "booktabs.sty"):
            rc, out = run(["kpsewhich", sty])
            if rc != 0 or not out:
                problems.append(f"LaTeX file {sty} not found: install it with tlmgr or your "
                                "TeX distribution.")

    try:
        import matplotlib  # noqa: F401
        import psycopg  # noqa: F401
        import pytest  # noqa: F401
    except ImportError as exc:
        notes.append(f"Python package {exc.name!r} is not in this interpreter; "
                     "`make setup` installs requirements.txt into .venv.")

    for note in notes:
        print(f"  note: {note}")
    for p in problems:
        print(f"  MISSING {p}")
    if problems:
        print(f"preflight: {len(problems)} problem(s); nothing has been run")
        return 1
    print("preflight: python, git, docker (daemon, compose, port), TeX and poppler present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
