# ShadowMigBench -- live state and effect equivalence for stateful migrations.

PY  ?= ./.venv/bin/python
PIP ?= ./.venv/bin/pip

.PHONY: help setup up down fast experiments figures paper test verify reproduce clean distclean

help:
	@grep -E '^[a-z-]+:.*?##' $(MAKEFILE_LIST) | sed 's/:.*##/\t/' | column -t -s "$$(printf '\t')"

.venv:
	python3 -m venv .venv
	$(PIP) install -q --upgrade pip
	$(PIP) install -q -r requirements.txt

setup: .venv ## create the virtualenv

up: ## start the dual PostgreSQL stores
	docker compose up -d
	@for i in $$(seq 1 40); do \
	  docker exec shadowmig-stores pg_isready -U shadowmig -d shadowmig >/dev/null 2>&1 && break; \
	  sleep 1; \
	done
	@echo "stores ready on localhost:55433"

down: ## stop the stores
	docker compose down

fast: setup ## everything that does not need PostgreSQL
	$(PY) experiments/e1_comparators.py
	$(PY) experiments/e2_bound.py
	$(PY) experiments/e3_read_order.py
	$(PY) experiments/e4_effects.py
	$(PY) experiments/e6_manifest.py

experiments: fast up ## every experiment
	$(PY) experiments/e5_sql.py
	$(PY) experiments/e7_overhead.py
	$(PY) experiments/e8_tolerance.py
	$(PY) experiments/e9_worked_instance.py

figures: ## regenerate every figure from results/
	$(PY) figures/make_figures.py

arxiv: paper ## rebuild the arXiv submission package
	$(PY) scripts/make_arxiv.py

paper: figures ## build the PDF
	cd paper && latexmk -pdf -interaction=nonstopmode shadowmig.tex

test: setup ## unit tests and sanity checks
	$(PY) -m pytest tests/

verify: ## check every number in the paper against results/
	$(PY) scripts/verify_claims.py

reproduce: distclean setup up experiments figures paper test verify ## clean-room end to end
	@echo
	@echo "reproduction complete -- results/ figures/ paper/shadowmig.pdf"

clean:
	rm -rf paper/*.aux paper/*.log paper/*.out paper/*.fls paper/*.fdb_latexmk
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

distclean: clean
	rm -f results/*.json figures/*.pdf paper/shadowmig.pdf
