# Blockers

Everything below needs the author's accounts or decision. None of it can be done
from this checkout, and none of it has been done.

## Prepared release v1.1.0 (tag and GitHub release not created)

The repository holds the prepared release v1.1.0 locally. The existing
`v1.0.0` tag is unchanged. Nothing calls v1.1.0 released: `CITATION.cff` has
no `date-released`, and the paper and arXiv COMMENTS name only the repository.
`scripts/check_paper.py` fails if any of them claims the release before the
`v1.1.0` tag exists and points at HEAD.

On release day, with the author's approval:

    python scripts/finalize_release.py YYYY-MM-DD   # date, paper, COMMENTS, README
    make arxiv
    git commit -s -am "Finalize v1.1.0"
    git tag -a v1.1.0 -m "v1.1.0"
    make check-paper                                # passes only once tagged
    git push origin main v1.1.0                     # then publish the GitHub release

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
