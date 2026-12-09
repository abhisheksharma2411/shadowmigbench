# ShadowMigBench -- live state and effect equivalence for deterministic
# dual-write migrations.

PY  ?= ./.venv/bin/python
PIP ?= ./.venv/bin/pip
MAKEFLAGS += --no-print-directory

# A fixed build date makes figures, PDFs and the arXiv archive byte-reproducible
# from a given commit (scripts/release.py: BUILD_EPOCH), so rebuilding them
# leaves the tree clean.
export SOURCE_DATE_EPOCH ?= 1796774400
export FORCE_SOURCE_DATE ?= 1

.PHONY: help preflight setup up down experiments figures tables paper arxiv test \
        verify check-paper check reproduce release-gate clean distclean

help:
	@grep -E '^[a-z-]+:.*?##' $(MAKEFILE_LIST) | sed 's/:.*##/\t/' | column -t -s "$$(printf '\t')"

preflight: ## check python, git, docker, TeX and poppler before running anything
	@python3 scripts/preflight.py

.venv:
	python3 -m venv .venv
	$(PIP) install -q --upgrade pip
	$(PIP) install -q -r requirements.txt

setup: .venv ## create the virtualenv

up: ## start PostgreSQL 16.4 (two schemas in one instance) and wait for it
	docker compose up -d
	@for i in $$(seq 1 60); do \
	  docker exec shadowmig-stores pg_isready -U shadowmig -d shadowmig >/dev/null 2>&1 && \
	  { echo "PostgreSQL ready on localhost:55433"; exit 0; }; \
	  sleep 1; \
	done; echo "PostgreSQL did not become ready within 60 s"; exit 1

down: ## stop and remove the PostgreSQL container
	docker compose down

experiments: setup ## run E1-E9 (E5 and E7 need `make up`)
	$(PY) experiments/e1_comparators.py
	$(PY) experiments/e2_bound.py
	$(PY) experiments/e3_read_order.py
	$(PY) experiments/e4_effects.py
	$(PY) experiments/e5_sql.py
	$(PY) experiments/e6_manifest.py
	$(PY) experiments/e7_overhead.py
	$(PY) experiments/e8_tolerance.py
	$(PY) experiments/e9_worked_instance.py

figures: ## regenerate every figure from results/
	$(PY) figures/make_figures.py

tables: ## regenerate paper/numbers.tex and every results table from results/
	$(PY) scripts/emit_results.py

# -g forces a full rebuild: a stale .aux can hide an undefined reference.
paper: figures tables ## build the PDF
	cd paper && latexmk -pdf -g -halt-on-error -interaction=nonstopmode shadowmig.tex

arxiv: paper ## build the arXiv archive and compile it from a fresh extraction
	$(PY) scripts/make_arxiv.py

test: setup ## unit tests (the SQL test is skipped without PostgreSQL)
	$(PY) -m pytest tests/

verify: ## claims, printed values and tables, provenance, prose numbers
	$(PY) scripts/verify_claims.py
	$(PY) scripts/check_provenance.py
	$(PY) scripts/check_prose_numbers.py

check-paper: ## LaTeX logs, standalone arXiv build, metadata, abstract, title, DOI scan
	$(PY) scripts/check_paper.py

check: test verify arxiv check-paper ## every gate on the current results, without re-running experiments

# The container is stopped whether or not the run succeeds.
reproduce: ## clean room end to end: preflight, E1-E9 on PostgreSQL, paper, archive, every gate
	@status=0; \
	$(MAKE) preflight distclean setup up experiments arxiv test verify check-paper || status=$$?; \
	$(MAKE) down >/dev/null 2>&1 || docker compose down; \
	if [ $$status -eq 0 ]; then echo; echo "reproduction complete; PostgreSQL stopped"; \
	else echo; echo "reproduction FAILED (exit $$status); PostgreSQL stopped"; fi; \
	exit $$status

release-gate: reproduce ## alias: what must pass before a release is authorised

clean:
	rm -f paper/*.aux paper/*.log paper/*.out paper/*.fls paper/*.fdb_latexmk paper/arxiv-build.log
	find . -name __pycache__ -type d -prune -exec rm -r {} +

distclean: clean
	rm -f results/*.json figures/*.pdf paper/shadowmig.pdf paper/shadowmig-arxiv-verified.pdf \
	      paper/numbers.tex paper/tab_*.tex paper/shadowmig-arxiv.tar.gz \
	      paper/arxiv_build_report.json paper/arxiv_abstract.txt
	rm -f paper/arxiv/*
