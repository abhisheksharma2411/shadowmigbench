# Blockers

Everything below needs the author's accounts or decision.

## Release v1.1.0 (2026-12-09)

Release v1.1.0 is the commit tagged `v1.1.0`; the `v1.0.0` tag is unchanged.
`CITATION.cff` carries its date, and the paper's artifact statement and arXiv
COMMENTS name it. `scripts/check_paper.py` accepts those claims only while the
tag points at HEAD, or at the parent of a DOI-only follow-up commit. The tag is
published with `main` (`git push origin main v1.1.0`, never forced), and the
GitHub release is created from it.

## Archival DOI (not minted)

No DOI exists for v1.1.0, and the paper, README and `CITATION.cff` claim none.
If the repository is enabled in Zenodo before the release is published, the
release will mint one. It then goes into the paper's artifact statement and
into the arXiv COMMENTS field, never into arXiv's External DOI field, and the
paper and archive are rebuilt (`scripts/insert_doi.py`, after
`scripts/finalize_release.py`).

## arXiv submission (not uploaded)

Upload `paper/shadowmig-arxiv.tar.gz`; paste `paper/arxiv_abstract.txt`; fields
in `paper/arxiv_metadata.txt` (cs.SE only; no cross-list is requested, and
moderators may add one). Needs the
author's login.

## Out of scope for this release

**Concurrency.** Replay is single-threaded and deterministic. A defect that is
a race between the two sides needs a different harness.

**Independent stores.** The SQL formulation is atomic because both schemas share
one PostgreSQL instance. Checking two independent stores needs coordinated
checkpoints, versioned state or another common-prefix mechanism, none of which is
implemented.

**Model-generated migrations.** Future work; not attempted.
