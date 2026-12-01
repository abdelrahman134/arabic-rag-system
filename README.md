# Arabic/English RAG knowledge assistant

An on-premise question-answering system over an organisation's own documents.
- **Input:** documents in any format (Word, PDF, scans, PowerPoint, Excel, images, text).
- **Questions:** in Arabic or English.
- **Answers:** in the question's language, with clickable citations that open the source
  page and highlight the passage.
- **Access:** role-based.
- **Network:** everything, including the language model, runs on one server with **no
  internet access**.

| Read | For |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | installing on the server (online or air-gapped), TLS, firewall, first administrator, checks |
| [docs/SERVER_DAY.md](docs/SERVER_DAY.md) | one-page checklist for the server: clone, models, `make benchmark-one` per model, #19 decision, load test, first admin login |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | the 10 most likely server problems with symptoms and fixes; `make support-bundle` |
| [docs/ADMIN_GUIDE.en.md](docs/ADMIN_GUIDE.en.md) · [docs/ADMIN_GUIDE.ar.md](docs/ADMIN_GUIDE.ar.md) | running it: users, roles, documents, evaluation, backups, troubleshooting |
| [docs/UPGRADE.md](docs/UPGRADE.md) | new versions, bigger GPU, changing the LLM / embedding model, rollback |
| [docs/GPU_REMEASURE.md](docs/GPU_REMEASURE.md) | what must be measured on the GPU server, and the model sizing decision guide |
| [docs/DECISIONS.md](docs/DECISIONS.md) | every design decision with its evidence |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/PHASE5_API.md](docs/PHASE5_API.md), [docs/PHASE6_FRONTEND.md](docs/PHASE6_FRONTEND.md) | internals, API, UI |

## Components

- **Containers** (`docker-compose.prod.yml`): nginx (TLS, UI) → FastAPI (`api`), RQ
  (`worker`, ingestion) → PostgreSQL, Valkey, Qdrant, and vLLM (GPU).
- **Models** are mounted read-only from `models/`.
- **Network:** all containers share one internal Docker network with no route out; only
  nginx is published.

## Development

```bash
make install            # backend venv (Python 3.12, pinned)
make frontend-install   # frontend packages (pinned)
make up                 # PostgreSQL, Valkey, Qdrant (dev compose)
make db-upgrade
make api                # http://127.0.0.1:8000/api/docs
make frontend-dev       # http://localhost:5173 (proxies /api)
make check              # lint, types, licences, secret scan, all tests, frontend checks
```

Operations: `make doctor`, `make backup`, `make load-test`, `make images`, `make bundle`.
Run `make help` to see every target.
