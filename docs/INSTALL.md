# Installation guide

This guide covers a production install on one server. There are two routes:
- **A. Air-gapped:** the normal case. Everything comes from the offline bundle.
- **B. Online:** for a staging server that may reach the internet.

After installing, follow [ADMIN_GUIDE.en.md](ADMIN_GUIDE.en.md) /
[ADMIN_GUIDE.ar.md](ADMIN_GUIDE.ar.md). The day-of-install checklist is
[SERVER_DAY.md](SERVER_DAY.md); when something fails, see
[TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## 1. Prerequisites

| Item | Requirement |
|---|---|
| OS | Ubuntu Server 22.04 / 24.04 LTS (any Linux with Docker works) |
| CPU / RAM | 16+ cores recommended; **≥ 64 GB RAM** (100 GB planned): ingestion OCR, layout models, embeddings and LibreOffice run on the CPU |
| GPU | NVIDIA, **12 GB minimum** (`profile_12gb`), 24 GB+ for larger models (`profile_24gb_plus`). Which one is needed is decided with [GPU_REMEASURE.md #19](GPU_REMEASURE.md) |
| NVIDIA driver | **580 or newer** for the default images (CUDA 13); see [§1.1](#11-cuda-compatibility) for older drivers and GPUs |
| Docker | Engine 27+ with the Compose v2 plugin, and the **NVIDIA Container Toolkit** (`docker info` lists the `nvidia` runtime) |
| Disk | 200 GB+ free for the installation folder: images ≈ 25 GB, models ≈ 20–40 GB, plus documents, page images, indexes and backups (plan about 3× the size of the uploaded documents) |
| Network | a DNS name for users (e.g. `rag.example.local`), a TLS certificate for it from your organisation's CA (a self-signed one is created otherwise), and no internet access (see §6) |
| Tools | `git`, `make`, `openssl`, `curl`, `python3` (3.10+) with `python3-venv` (load test, benchmark, support bundle). Route B and building the bundle also need [uv](https://docs.astral.sh/uv/) (`make install` uses it to create `backend/.venv` with Python 3.12) |

Check the GPU path before going further:

```bash
nvidia-smi
```

```bash
docker run --rm --gpus all nvidia/cuda:13.0.1-base-ubuntu24.04 nvidia-smi
```

On an air-gapped server, skip the second command; the `gpu` check of `make doctor` confirms
the same thing later. It reports the driver version and whether it is compatible with the
images in use.

### 1.1 CUDA compatibility

| Component | CUDA | Minimum NVIDIA driver (Linux) | GPU generations (compute capability) |
|---|---|---|---|
| Backend image, default (`make images`) | 13.2 (PyTorch 2.15.0+cu132) | **580** | Turing (7.5), Ampere (8.x), Ada (8.9), Hopper (9.0), Blackwell (10.x/12.x). CUDA 13 dropped Maxwell, Pascal and Volta |
| Backend image, fallback (`make images CUDA12=1`, tag `-cu12`) | 12.6 (PyTorch 2.14.1+cu126) | **560** (525 works through CUDA minor-version compatibility, not tested here) | Maxwell (5.0) to Hopper (9.0). **No Blackwell**: use the default image there |
| vLLM `v0.34.0` (`LLM_RUNTIME=vllm`) | 13.0 | **580** (datacenter GPUs with the `cuda-compat` package can use 535/550/570/575; not tested here) | Turing (7.5) and newer |
| llama.cpp `server-cuda12-b12429` (`LLM_RUNTIME=llamacpp`) | 12.8 | **570** | Turing and newer tested by upstream; older cards: check the llama.cpp release notes |

What to run, by driver:
- **580 or newer:** the defaults; every `make benchmark-models` candidate can run.
- **570–579:** `make images CUDA12=1`, `RAG_BACKEND_IMAGE=rag-backend:<version>-cu12` in
  `.env`, and only llama.cpp candidates (`LLM_RUNTIME=llamacpp`,
  `COMPOSE_PROFILES=llamacpp`; run `make benchmark-models ARGS="--candidates
  gemma-3-12b-qat,gemma-4-26b-a4b-offload,gemma-4-26b-a4b-gpu"`). Upgrading the driver is
  simpler and keeps all options.
- **Older than 570:** upgrade the driver (no bundled LLM server runs on it).

`nvidia-smi` prints the driver version in its first line (`Driver Version: 580.xx`) and
the highest CUDA version the driver supports (`CUDA Version: 13.x`). Build the bundle for
the fallback with `scripts/build_offline_bundle.sh --cuda12 …` only if the server's
driver cannot be upgraded.

## 2. A. Air-gapped install (offline bundle)

**On a machine with internet** (same CPU architecture, x86-64), from the source checkout:

```bash
make install
```

```bash
scripts/build_offline_bundle.sh --llm <hf-repo-of-chosen-model> --version 1.0.0
```

This builds the images (backend with CUDA PyTorch, and frontend), pulls the third-party
images (`configs/images.txt`), downloads every model plus the LLM, and writes
`bundle/rag-1.0.0/` with `SHA256SUMS`. If you build behind a TLS-inspecting proxy, set
`HTTPS_PROXY=…` and `CA_BUNDLE=/path/ca.pem` (the CA is used only during the build and
never stored in an image). Copy the folder to the server through your approved
transfer channel.

**On the server**, from inside the bundle folder:

```bash
scripts/install_offline.sh --target /opt/rag --profile 12gb --server-name rag.example.local
```

It verifies every checksum, runs `docker load` on all images, copies the deploy files and
models to `/opt/rag`, verifies the models against `models/MANIFEST.json`, and runs
`scripts/setup_server.sh`. The setup script writes `.env` with random secrets (mode 600),
creates the data folders and makes a self-signed TLS certificate if none exists. **No
network is used.**

## 3. B. Online install (staging)

```bash
git clone <repository> /opt/rag
```

```bash
cd /opt/rag && make install && make models
```

```bash
backend/.venv/bin/python scripts/download_models.py --only none --llm <hf-repo>
```

```bash
make images
```

```bash
scripts/setup_server.sh --profile 12gb --server-name rag.example.local
```

## 4. Configure

Edit `/opt/rag/.env`. Everything else already has production values; never commit or
email this file.

| Setting | Value |
|---|---|
| `LLM_RUNTIME`, `COMPOSE_PROFILES` | `vllm` (default) or `llamacpp`; both must be the same value. Copy them from the `make benchmark-models` report |
| `LLM_DIR` | (vLLM) folder under `models/llm/` holding the chosen model |
| `LLM_GGUF` | (llama.cpp) file under `models/gguf/`; tune with `LLAMACPP_*` (context, parallel slots, `LLAMACPP_N_CPU_MOE` for CPU offload of MoE experts) |
| `LLM_MODEL`, `ENRICH_MODEL` | the name the LLM server publishes it under (usually the same for both) |
| `LLM_QUANTIZATION_LABEL` | e.g. `AWQ-int4` (shown in evaluation reports) |
| `VLLM_GPU_MEMORY_UTILIZATION`, `VLLM_MAX_MODEL_LEN`, `VLLM_MAX_NUM_SEQS` | from the profile; tune with the decision guide |
| `SERVER_NAME` | the DNS name users type |
| `HTTPS_BIND` / `HTTP_BIND` | the server's LAN address (rather than 0.0.0.0) to publish only there |
| `DOCUMENT_DELETE_MODE` | `hard` (default) or `trash` (restorable for `TRASH_RETENTION_DAYS`) |
| `ADMIN_CAN_VIEW_DELETED_HISTORY` | client policy: may admins read conversations users deleted |

TLS: put your certificate and key in `data/tls/cert.pem` and `data/tls/key.pem`, replacing
the self-signed pair.

`APP_ENV=production` makes the API **refuse to start** in any of these cases:
- `ALLOW_REMOTE_MODELS=true`;
- the JWT secret or database password is weak or a placeholder;
- cookies are not `Secure`.

## 5. Start, create the first administrator, check

```bash
cd /opt/rag && docker compose -f docker-compose.prod.yml up -d
```

The first start takes several minutes while the LLM server loads the model. The `migrate` service
applies the database schema and creates the roles.

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli create-user admin --roles super_admin
```

It prompts for an initial password (policy: 12+ characters, 3 character classes, not
containing the username). The user must change it at first sign-in.

```bash
make doctor
```

`make doctor` checks:
- the settings;
- PostgreSQL and the migrations;
- Valkey and Qdrant;
- the models against the manifest;
- the LLM endpoint;
- LibreOffice / Tesseract;
- the GPU;
- disk space;
- that **no outbound internet** is reachable.

Everything must be OK (warnings are explained in the output).

Then sign in at `https://<SERVER_NAME>`, upload a few documents, ask a question, and open
a citation. Run the evaluation on your own questions from **Admin → Evaluation** (admin
guide §6).

## 6. Firewall (no internet, users only)

The system needs **no outbound connection at all**. Two layers enforce that:

1. **Containers.** Every service is on the Docker network `internal` (`internal: true`),
   which has no route outside the host. Only nginx is also on `edge`, and it publishes
   443 and 80 (80 only redirects to 443). PostgreSQL, Valkey, Qdrant, vLLM and the API
   publish no ports.
2. **Host.** `scripts/firewall_ufw.sh` (review it first) sets:

| Direction | Rule |
|---|---|
| in | TCP 443 and 80 from the users' network only |
| in | TCP 22 (SSH) from the administrators' network only |
| in | everything else: deny |
| out | **deny by default**; optionally allow internal DNS / NTP / backup targets (`--allow-out CIDR`) |

```bash
sudo scripts/firewall_ufw.sh --users 10.20.0.0/16 --admins 10.20.5.0/24 --allow-out 10.20.1.10/32
```

Docker's published ports bypass ufw, so bind them to the LAN address (`HTTPS_BIND`,
`HTTP_BIND`) and restrict the users' network on the network firewall too. To verify, run
`make doctor` (the `egress` check must be OK) and `curl -m 5 https://pypi.org` from the
host (it must fail).

**Offline install test** (done once at acceptance): disconnect the server's uplink, or
apply the deny-outgoing rule, then repeat §2 and §5. No step may try to download
anything: models are mounted (`HF_HUB_OFFLINE=1`) and images come from `docker load`.

## 7. Load test (acceptance: p95 < 30 s at 50 concurrent users)

```bash
LOADTEST_USERNAME=loadtest LOADTEST_PASSWORD='…' LOADTEST_INSECURE=1 make load-test HOST=https://rag.example.local USERS=50 DURATION=15m
```

- Create the `loadtest` user first, with the `chat_user` role.
- Without internet, set `WHEELS=/opt/rag/wheels` so Locust installs from the bundle's
  wheels.
- `LOADTEST_QUESTIONS=<file.jsonl>` uses your own questions.

The report prints the answer-time p50/p95, failures and the queue wait, plus PASS or FAIL.
Record the result in [GPU_REMEASURE.md](GPU_REMEASURE.md) #19 / #20.

## 8. Backups

Add a nightly cron job (as the installation's user):

```text
30 2 * * * cd /opt/rag && scripts/backup.sh >> data/backups/backup.log 2>&1
```

Copy `data/backups/<timestamp>` to separate, encrypted storage. A backup contains `.env`
(secrets). Restoring is covered in the admin guide §8.
