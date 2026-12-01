# Phase 7: hardening and delivery

Guides: [INSTALL.md](INSTALL.md), [ADMIN_GUIDE.en.md](ADMIN_GUIDE.en.md) /
[ADMIN_GUIDE.ar.md](ADMIN_GUIDE.ar.md), [UPGRADE.md](UPGRADE.md). Decisions: D-038.

## Deliverables

| Item | Where |
|---|---|
| Server setup (prerequisites, folders, `.env` with random secrets, TLS) | `scripts/setup_server.sh` |
| Model download (+ LLM, + `MANIFEST.json` with sizes / SHA-256) | `scripts/download_models.py`, `make models` |
| Health check | `make doctor` (`python -m app.cli doctor`): settings, database + migrations, Valkey, Qdrant alias, models against the manifest, LLM, LibreOffice / Tesseract, GPU, disk, **outbound network** |
| Production profile, remote calls blocked | `configs/production.env`; with `APP_ENV=production` the API **refuses to start** with `ALLOW_REMOTE_MODELS=true`, weak or placeholder secrets, or insecure cookies; the compose network is `internal: true` (no egress) |
| Firewall rules | INSTALL §6, `scripts/firewall_ufw.sh` |
| Images | `backend/Dockerfile` (API, worker and CLI; CUDA PyTorch or `--cpu`; LibreOffice, Tesseract, OFL Arabic fonts; non-root), `frontend/Dockerfile` (nginx: TLS, CSP and security headers, SSE proxy), `scripts/build_images.sh` |
| Production stack | `docker-compose.prod.yml` (project `rag-prod`): postgres, valkey, qdrant, vllm, migrate, api, worker, frontend; only nginx is published |
| Backup / restore | `scripts/backup.sh`, `scripts/restore.sh`, `make backup` |
| Offline bundle | `scripts/build_offline_bundle.sh` (`make bundle`), `scripts/install_offline.sh` |
| Load test | `loadtest/locustfile.py`, `loadtest/report.py`, `make load-test` |
| Re-embedding (§11) | `python -m app.cli reembed-all <new-collection>` (atomic alias switch) |

## Verified here (dev machine: 4-core CPU, no GPU)

| Check | Result |
|---|---|
| Images build | `rag-frontend` 93 MB; `rag-backend` (CPU flavour) 6.4 GB. CUDA flavour: every layer builds; a verify stage inside the built image reports `torch 2.15.0+cu132`, CUDA 13.2, `torchvision 0.29.1+cu132`. Its exported size was not measured (the dev disk ran out) |
| Production stack on the internal (no-egress) network | the real images plus a **stub LLM** standing in for vLLM (no GPU here), with GPU reservations removed. All services healthy 32 s after `up` |
| `doctor` inside the api container | 10/10 OK, including **egress: no outbound internet** and models matching `MANIFEST.json` (86 files) |
| End to end through nginx (HTTPS) | security headers present (HSTS, CSP, nosniff, DENY); HTTP → HTTPS redirect; login cookies `Secure` (refresh cookie on `/api/auth`); a Word file was processed by the worker in 30 s, including the LibreOffice page render; SSE answer cites `leave_policy_v2.docx` p.1; the citation resolves to the rendered page (8 lines highlighted) and the PNG is served |
| Browser through nginx | sign-in survives a reload (cookie refresh), the citation viewer shows the page image with 8 boxes, **no CSP violations, no console errors** |
| Backup → loss → restore | backup 1.4 MB with SHA256SUMS. After hard-deleting the document (0 documents, 0 points), `restore.sh` took 13 s: document, original, rendered page, conversation and 6 points back; `doctor` 10/10 |
| Load test plumbing | `make load-test` against the stack: 3 users, 1 minute, 14 questions, 0 failures, p95 19 s. **Not a performance result:** stub LLM, CPU retrieval, 3 users |
| Offline install, network disabled | `install_offline.sh` run inside `unshare -n` (no network interface; the internet check failed as expected) on a small bundle: checksums verified, `docker load` restored the removed image, files copied, models matched the manifest, `.env` and TLS created. A changed model byte makes the checksum step fail |

## Acceptance status

| Criterion | Status |
|---|---|
| p95 < 30 s at 50 concurrent users (or a report on what limits it) | **Not measurable here** (no GPU, no local LLM). What limits it: CPU rerank alone takes 15–21 s per question (Phase 3), so the reranker must run on the GPU (`profile_12gb`) and the LLM's KV-cache capacity decides concurrency (GPU_REMEASURE #19 / #22). The test is ready to run: `make load-test HOST=… USERS=50 DURATION=15m`, with the PASS / FAIL rule in `loadtest/report.py`. If it fails: reranker on GPU or ONNX int8 (#17), fewer candidates (#23), a smaller model or a 24 GB GPU (#19 rules), `CONCURRENCY_*` limits |
| Offline install verified with network disabled | **Verified for the install procedure** (above). **Not done here:** the full bundle (CUDA backend image, the 10.8 GB vLLM image, ≈ 20 GB+ of models and the LLM) does not fit this machine's disk, and nothing GPU-related can run. Repeat INSTALL §6 "offline install test" on the server at acceptance |
