# Blockers

Everything below needs the author's accounts or decision. None of it can be done
from this checkout, and none of it has been done.

## Release v1.0.1 (not created)

The repository is prepared for v1.0.1 locally. The existing `v1.0.0` tag is
unchanged. Creating the `v1.0.1` tag, pushing, and publishing a GitHub release
await the author's approval. If the release date differs from the one in
`CITATION.cff`, update `date-released` first.

## Archival DOI (not minted)

No DOI exists for v1.0.1, and the paper, README and `CITATION.cff` claim none.
If the repository is enabled in Zenodo before the release is published, the
release will mint one. It then goes into the paper's artifact statement and
into the arXiv COMMENTS field, never into arXiv's External DOI field, and the
paper and archive are rebuilt.

## arXiv submission (not uploaded)

Upload `paper/shadowmig-arxiv.tar.gz`; paste `paper/arxiv_abstract.txt`; fields
in `paper/arxiv_metadata.txt` (primary cs.SE, cross-list cs.DB). Needs the
author's login.

## Out of scope for this release

**Concurrency.** Replay is single-threaded and deterministic. A defect that is
a race between the two sides needs a different harness.

**Independent stores.** The SQL formulation is atomic because both schemas share
one PostgreSQL instance. Checking two independent stores needs coordinated
checkpoints, versioned state or another common-prefix mechanism, none of which is
implemented.

**Model-generated migrations.** Future work; not attempted.
