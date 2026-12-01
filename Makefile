# Developer commands. Run from the repository root.
SHELL := /bin/bash
PY := backend/.venv/bin/python
UV_RUN := cd backend && uv run --frozen
CORPUS_DIR ?= eval/corpus
SEED ?= 20261129

.PHONY: help install hooks secret-scan db-upgrade api openapi worker load-test doctor backup benchmark-one benchmark-models support-bundle images bundle frontend-install frontend-dev frontend-check models parse-check ocr-benchmark tables-check lint format typecheck test license-check check up down ps logs \
        corpus verify-corpus dataset validate-dataset real-world-download real-world extraction-report cer-breakdown quality-damage-check subset full-eval

help:  ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-18s %s\n", $$1, $$2}'

install:  ## Create backend/.venv with pinned dependencies (Python 3.12)
	cd backend && uv sync --frozen --python 3.12

lint:  ## Ruff lint + no invisible characters in source
	$(UV_RUN) ruff check app tests ../eval ../scripts
	$(PY) scripts/check_source_chars.py

format:  ## Ruff format + autofix (+ escape invisible characters)
	$(PY) scripts/check_source_chars.py --fix
	cd backend && uv run --frozen ruff format app tests ../eval ../scripts && uv run --frozen ruff check --fix app tests ../eval ../scripts

typecheck:  ## mypy (strict) on backend code
	$(UV_RUN) mypy app

test:  ## Run all tests (backend + eval)
	PARSING_DOCLING_ARTIFACTS_PATH=$(CURDIR)/models/docling $(UV_RUN) pytest

license-check:  ## Fail on GPL/AGPL/NC/SSPL/unknown licences in shipped backend deps
	$(PY) scripts/check_licenses.py

secret-scan:  ## Scan tracked files and full git history for credentials
	$(PY) scripts/secret_scan.py --all && $(PY) scripts/secret_scan.py --history

hooks:  ## Install the pre-commit secret scan for this clone
	git config core.hooksPath .githooks

HOST ?= https://localhost
USERS ?= 50
SPAWN ?= 5
DURATION ?= 15m
load-test:  ## Locust: USERS concurrent users for DURATION against HOST; p50/p95 vs the 30 s target
	@test -d loadtest/.venv || (python3 -m venv loadtest/.venv && loadtest/.venv/bin/pip install -q $${WHEELS:+--no-index --find-links $$WHEELS} -r loadtest/requirements.txt)
	mkdir -p loadtest/results
	loadtest/.venv/bin/locust -f loadtest/locustfile.py --headless -H $(HOST) -u $(USERS) -r $(SPAWN) -t $(DURATION) --csv loadtest/results/run_$$(date +%Y%m%d_%H%M) --only-summary
	loadtest/.venv/bin/python loadtest/report.py $$(ls -t loadtest/results/*_stats.csv | head -1 | sed 's/_stats.csv//')

benchmark-models:  ## Choose the LLM on the server: every candidate's accuracy, p95 at 50 users, VRAM -> one report (hours)
	python3 scripts/benchmark_models.py $(ARGS)

benchmark-one:  ## Measure the LLM configured in .env: full evaluation + 50-user load test + VRAM -> row in eval/reports/server_models.md (~1 h)
	python3 scripts/benchmark_one.py $(ARGS)

support-bundle:  ## One shareable file for support: doctor, versions, config without secrets, recent errors
	python3 scripts/support_bundle.py

doctor:  ## Health check: configuration, services, models, LLM, network (in the api container when it runs)
	@if docker compose -f docker-compose.prod.yml ps --services --status running 2>/dev/null | grep -qx api; then \
	  docker compose -f docker-compose.prod.yml exec api python -m app.cli doctor; \
	else cd backend && uv run --frozen python -m app.cli doctor; fi

backup:  ## Backup database, vectors, documents and settings to data/backups/<timestamp>
	scripts/backup.sh

images:  ## Build backend (CUDA 13.2) + frontend images; CUDA12=1 for the CUDA 12.6 fallback, CPU=1 for CPU-only
	scripts/build_images.sh $(if $(CPU),--cpu) $(if $(CUDA12),--cuda12)

bundle:  ## Offline bundle for an air-gapped server: images + models + deploy files (LLM_REPO=...)
	scripts/build_offline_bundle.sh $(if $(LLM_REPO),--llm $(LLM_REPO))

frontend-install:  ## Install the frontend's pinned npm packages
	cd frontend && npm ci

frontend-dev:  ## Vite dev server on :5173 (proxies /api to :8000)
	cd frontend && npx vite

frontend-check:  ## Frontend: types, tests, i18n completeness, licences, production build
	cd frontend && npx tsc -b && npx vitest run && node scripts/check-i18n.mjs && node scripts/check-licenses.mjs > /dev/null && npx vite build --logLevel warn

check: lint typecheck license-check secret-scan test frontend-check  ## Everything CI would run

up:  ## Start data services and wait until healthy
	docker compose up -d --wait

down:  ## Stop services (keeps volumes)
	docker compose down

ps:  ## Service status
	docker compose ps

logs:  ## Follow service logs
	docker compose logs -f --tail=100

db-upgrade:  ## Apply database migrations
	cd backend && uv run --frozen python -m app.cli db-upgrade

api:  ## Serve the HTTP API on 127.0.0.1:8000 (docs at /api/docs)
	cd backend && uv run --frozen python -m app.cli api

openapi:  ## Write the OpenAPI schema to docs/api/openapi.json
	cd backend && AUTH_JWT_SECRET=schema-only uv run --frozen python -c "import json; from app.api.main import create_app; from app.api.services import Services, ChatLimiter; print(json.dumps(create_app(services=Services(None, None, None, None, ChatLimiter(1, 1))).openapi(), ensure_ascii=False, indent=1))" > ../docs/api/openapi.json

worker:  ## Run an ingestion worker (RQ, queue 'ingest')
	cd backend && uv run --frozen python -m app.cli worker

models:  ## Download all model weights into ./models (needs internet; dev / offline bundle)
	$(PY) scripts/download_models.py

parse-check:  ## Parse the corpus with production parsers; every text fact must be extracted
	PYTHONPATH=backend:. PARSING_DOCLING_ARTIFACTS_PATH=$(CURDIR)/models/docling $(PY) -m eval.parse_check --corpus $(CORPUS_DIR)

ocr-benchmark:  ## Compare OCR engines on pixel-only corpus units (slow on CPU: ~10 min)
	PYTHONPATH=backend:. OCR_LOCAL_PATH=$(CURDIR)/models/ocr/nuqta-arabic-ocr-0.8b $(PY) -m eval.ocr_benchmark --corpus $(CORPUS_DIR)

tables-check:  ## Recompute table-calculation answers with SQL over the extracted DuckDB tables
	PYTHONPATH=backend:. $(PY) -m eval.tables_check --corpus $(CORPUS_DIR)

# Real-world corpus: a separate database, Qdrant collection and storage, so these public
# files never mix with the synthetic evaluation corpus.
RW_ENV := POSTGRES_DB=rag_realworld QDRANT_COLLECTION=rw_chunks_bge-m3_v1 \
	QDRANT_COLLECTION_ALIAS=rw_chunks STORAGE_ROOT=./data/real_world/storage \
	DUCKDB_PATH=./data/real_world/tables.duckdb VLM_ENABLED=$(RW_VISION)
RW_VISION ?= false  # CPU vision costs minutes per image (GPU_REMEASURE #14); true on GPU

real-world-download:  ## Download the real-world public files (URLs in eval/real_world/sources.yaml)
	PYTHONPATH=backend:. $(PY) -m eval.real_world.download

real-world: real-world-download  ## Ingest the real-world files into a separate DB and write the qualitative report
	docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d postgres -tAc "select 1 from pg_database where datname='"'"'rag_realworld'"'"'" | grep -q 1 || createdb -U "$$POSTGRES_USER" rag_realworld'
	cd backend && $(RW_ENV) uv run --frozen python -m app.cli db-upgrade
	cd backend && $(RW_ENV) uv run --frozen python -m app.cli ingest ../eval/real_world/files --sync --create-roles
	cd backend && $(RW_ENV) PYTHONPATH=.:.. uv run --frozen python -m eval.real_world.report

SUBSET_SYN = $(shell $(PY) -m eval.subset synthetic 2>/dev/null)
SUBSET_RW = $(shell $(PY) -m eval.subset real_world 2>/dev/null)

subset:  ## Fast iteration: ingest/reprocess only eval/subset.yaml files (stale stages only) + reports
	cd backend && uv run --frozen python -m app.cli db-upgrade
	cd backend && uv run --frozen python -m app.cli ingest ../$(CORPUS_DIR) --metadata ../$(CORPUS_DIR)/ingest.json --sync --create-roles --only $(SUBSET_SYN)
	cd backend && PYTHONPATH=.:.. uv run --frozen python -m eval.extraction_report --corpus ../$(CORPUS_DIR) --only $(SUBSET_SYN)
	cd backend && PYTHONPATH=.:.. uv run --frozen python -m eval.accuracy_breakdown --corpus ../$(CORPUS_DIR) --only $(SUBSET_SYN)
	cd backend && $(RW_ENV) uv run --frozen python -m app.cli db-upgrade
	cd backend && $(RW_ENV) uv run --frozen python -m app.cli ingest ../eval/real_world/files --sync --create-roles --only $(SUBSET_RW)

full-eval: real-world-download  ## End of phase only: whole synthetic + real-world corpus (incremental) + every report
	cd backend && uv run --frozen python -m app.cli db-upgrade
	cd backend && uv run --frozen python -m app.cli ingest ../$(CORPUS_DIR) --metadata ../$(CORPUS_DIR)/ingest.json --sync --create-roles
	$(MAKE) extraction-report cer-breakdown tables-check quality-damage-check real-world

cer-breakdown:  ## Attribute CER to whitespace, punctuation, orthography, order, real errors (+ OCR per model)
	cd backend && PYTHONPATH=.:.. uv run --frozen python -m eval.accuracy_breakdown --corpus ../$(CORPUS_DIR)

quality-damage-check:  ## Damage real pages; quality checks must reject them and fall back or flag needs_review
	cd backend && PYTHONPATH=.:.. uv run --frozen python -m eval.quality_damage_check --corpus ../$(CORPUS_DIR)

extraction-report:  ## CER/WER per page, type and path for the ingested synthetic corpus
	cd backend && PYTHONPATH=.:.. uv run --frozen python -m eval.extraction_report --corpus ../$(CORPUS_DIR)

corpus:  ## Generate the synthetic evaluation corpus (deterministic for a given SEED)
	PYTHONPATH=backend:. $(PY) -m eval.generate_corpus --out $(CORPUS_DIR) --seed $(SEED) --force

verify-corpus:  ## Re-extract every generated file and check each fact is where the manifest says
	PYTHONPATH=backend:. $(PY) -m eval.generate_corpus.verify --corpus $(CORPUS_DIR)

dataset:  ## Build eval/datasets/synthetic_v1.jsonl from question sources + corpus manifest
	PYTHONPATH=backend:. $(PY) -m eval.datasets.build --corpus $(CORPUS_DIR)

validate-dataset:  ## Validate the test set against its schema and the corpus manifest
	PYTHONPATH=backend:. $(PY) -m eval.datasets.validate --corpus $(CORPUS_DIR)
