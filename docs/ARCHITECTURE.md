# Architecture

Living document; updated at the end of each phase. The full requirements are in `CLAUDE.md`.

## Status by phase

| Phase | Status |
|---|---|
| 1. Skeleton + evaluation foundation | done, awaiting approval |
| 2–7 | not started |

## Runtime services (Docker Compose)

| Service | Image | Purpose | Phase |
|---|---|---|---|
| postgres | `postgres:16.16-bookworm` | app database | 1 |
| redis | `valkey/valkey:9.2.1-trixie` | job queue + cache (see D-004) | 1 |
| qdrant | `qdrant/qdrant:v1.20.2` | dense + sparse vectors, payload filtering | 1 |
| api, worker | built from `backend/` | FastAPI and ingestion workers | 2/5 |
| vllm | vLLM | LLM serving on the GPU | 4 |
| frontend | nginx + React build | web UI | 6 |

All ports bind to `127.0.0.1`. Every service has a health check; `make up` waits for them.

## Configuration

- `backend/app/core/settings.py` defines grouped Pydantic Settings. Each group reads
  env vars with its own prefix (`LLM_`, `EMBEDDING_`, `RERANKER_`, `OCR_`, `VLM_`,
  `POSTGRES_`, `QDRANT_`, `CHUNK_`, `RETRIEVAL_`, `CONCURRENCY_`, `AUTH_`).
- `.env.example` documents every variable.
- `configs/profile_*.env` hold hardware profiles.

## Model access

Every model endpoint is either `local` or `remote` (D-002).
`app/core/model_access.py` enforces `ALLOW_REMOTE_MODELS` at startup and before every
call. The LLM is reached only through `app/generation/llm_client.py`
(OpenAI-compatible).

## Language detection

`app/core/language.py`: script majority by words (D-008). Used for questions, answers
(language post-check) and dataset validation.

## Evaluation foundation

- Test-set schema: `app/evaluation/dataset.py` (D-007).
- Synthetic corpus, ground truth and test set: see `eval/README.md` (D-009).
