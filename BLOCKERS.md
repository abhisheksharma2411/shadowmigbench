# Blockers

## No LLM-generated candidates

The research question names LLM-assisted migration. The candidates here are
hand-written mutations whose defect classes are taken from the published
taxonomy of modernization drift, and the harness is indifferent to where a
migration came from — but no model-generated migration has been run through it,
and the paper does not claim otherwise.

**To finish:** an API key. The adapter belongs in `src/shadowmig/` and the
experiment is: ask a model to port `service.py`, run the result through
`run_shadow`, and report the divergence classes found. That would turn a cited
drift rate into a measured one.

## Zenodo DOI not minted

No Zenodo token on this machine, and the GitHub–Zenodo webhook fires only for
releases published after the repository is enabled there. The paper carries
`ZENODO\_DOI\_PLACEHOLDER`.

**To finish:** enable `shadowmigbench` in Zenodo's GitHub settings *before*
cutting the release, then publish it and run `scripts/insert_doi.py`.

## arXiv submission

No submission API. Package builds; primary cs.SE, cross-list cs.DB. Needs the
author's login.

## Concurrency not exercised

Replay is deterministic and single-threaded. A real dual-write deployment has
the two sides running concurrently, and a migration whose defect is a race
would need a harness that does too. Not attempted.
