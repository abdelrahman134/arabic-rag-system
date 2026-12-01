# Troubleshooting (server)

The 20 most likely problems on the production server, each with its symptom, how to confirm
it and the fix. Start every investigation with:

```bash
cd /opt/rag && make doctor
```

```bash
docker compose -f docker-compose.prod.yml ps -a
```

If you need help from outside, run `make support-bundle` and send the file it writes
(`data/support/support_<time>.txt`). The file holds versions, service states, the doctor
report, the settings with **every secret removed**, the certificate expiry date and recent
warnings and errors. Logs never contain document text, questions or answers
(`backend/tests/test_log_privacy.py` proves it). Read the file before you send it anyway.

In the commands below, `dc` stands for `docker compose -f docker-compose.prod.yml`. To
define it:

```bash
alias dc='docker compose -f docker-compose.prod.yml'
```

| # | Problem | Area |
|---|---|---|
| 1 | [`nvidia-smi` fails on the host](#1-nvidia-smi-fails-on-the-host) | GPU |
| 2 | [Driver too old for the CUDA version](#2-driver-too-old-for-the-cuda-version) | GPU |
| 3 | [GPU not visible inside Docker](#3-gpu-not-visible-inside-docker) | GPU |
| 4 | [GPU disappears from running containers](#4-gpu-disappears-from-running-containers-nvml-unknown-error) | GPU |
| 5 | [LLM server runs out of GPU memory at start](#5-llm-server-runs-out-of-gpu-memory-at-start) | Memory |
| 6 | [GPU out of memory while answering](#6-gpu-out-of-memory-while-answering) | Memory |
| 7 | [Host RAM exhausted (containers killed, exit 137)](#7-host-ram-exhausted-containers-killed-exit-137) | Memory |
| 8 | [Port 443 or 80 already in use](#8-port-443-or-80-already-in-use) | Network |
| 9 | [Site not reachable from users' PCs](#9-site-not-reachable-from-users-pcs) | Network |
| 10 | [Model download fails](#10-model-download-fails) | Install |
| 11 | [Offline install: checksum or `docker load` fails](#11-offline-install-checksum-or-docker-load-fails) | Install |
| 12 | [The LLM container never becomes healthy](#12-the-llm-container-never-becomes-healthy) | Start-up |
| 13 | [API refuses to start in production](#13-api-refuses-to-start-in-production) | Start-up |
| 14 | [Slow answers](#14-slow-answers) | Performance |
| 15 | [Answers stop half-way or time out behind another proxy](#15-answers-stop-half-way-or-time-out-behind-another-proxy) | nginx |
| 16 | [Login loops back to the sign-in page, or "CSRF" errors](#16-login-loops-back-to-the-sign-in-page-or-csrf-errors) | Login |
| 17 | [Users signed out too often, or account locked](#17-users-signed-out-too-often-or-account-locked) | Login |
| 18 | [Certificate warning in the browser, or nginx will not start](#18-certificate-warning-in-the-browser-or-nginx-will-not-start) | TLS |
| 19 | [Uploads fail (413) or documents stay "processing"](#19-uploads-fail-413-or-documents-stay-processing) | Ingestion |
| 20 | [Disk full](#20-disk-full) | Storage |

---

### 1. `nvidia-smi` fails on the host

**Symptom:** `NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver`.
It often appears after a kernel update.

**Confirm:**

```bash
lsmod | grep nvidia
```

```bash
dkms status
```

**Fix:**
- Install the driver package for the running kernel (`sudo ubuntu-drivers install`, or your
  organisation's driver package), then reboot.
- If Secure Boot is on, the module must be signed: enrol the MOK key at the next boot, or
  use the signed driver from the Ubuntu archive.
- Datacenter GPUs (for example the A10 or L4) also need `nvidia-persistenced` running.

### 2. Driver too old for the CUDA version

**Symptom:**
- `make doctor` → `gpu: FAIL … needs driver >= 580`;
- vLLM logs `CUDA driver version is insufficient` or `forward compatibility was attempted
  on non supported HW`;
- the backend reports `torch.cuda.is_available() == False`.

**Confirm:** check the first line of `nvidia-smi`, and the matrix in
[INSTALL.md §1.1](INSTALL.md#11-cuda-compatibility).

**Fix:** choose one.
1. Upgrade the driver to **580 or newer**. This is the recommended fix: it supports
   everything in the default images.
2. If the driver cannot be changed (it is 570–579), use the CUDA 12 path:
   - `make images CUDA12=1` gives the backend with CUDA 12.6;
   - in `.env`, set `RAG_BACKEND_IMAGE=rag-backend:<version>-cu12`;
   - set `LLM_RUNTIME=llamacpp` and `COMPOSE_PROFILES=llamacpp`, because llama.cpp's
     CUDA 12.8 image needs driver ≥ 570. vLLM v0.34 needs ≥ 580.
   - Then run `make benchmark-models` to confirm the llama.cpp candidates still pass #19.
3. Driver 560–569: the CUDA 12 backend works, but no bundled LLM image does. Upgrade the
   driver.

### 3. GPU not visible inside Docker

**Symptom:** one of these:
- `could not select device driver "" with capabilities: [[gpu]]`;
- the vLLM or llama.cpp container exits at once;
- `make doctor` → `gpu: FAIL no NVIDIA driver visible`.

**Confirm:**

```bash
docker info | grep -i runtimes
```

```bash
docker run --rm --gpus all nvidia/cuda:13.0.1-base-ubuntu24.04 nvidia-smi
```

The second command needs that image. On an air-gapped server, use
`docker run --rm --gpus all --entrypoint nvidia-smi <vllm image from configs/images.txt>`
instead.

**Fix:** install the NVIDIA Container Toolkit, then:

```bash
sudo nvidia-ctk runtime configure --runtime=docker
```

```bash
sudo systemctl restart docker
```

Rootless Docker needs `nvidia-ctk runtime configure --runtime=docker --config=$HOME/.config/docker/daemon.json`
and `no-cgroups = true` in `/etc/nvidia-container-runtime/config.toml`.

### 4. GPU disappears from running containers ("NVML: Unknown Error")

**Symptom:** everything worked, then hours later `Failed to initialize NVML: Unknown Error`
appears inside a container. Answers fail, and the reranker falls back to errors. This
happens on cgroup v2 hosts after `systemctl daemon-reload` (or a package update).

**Fix:**
- Short term:

  ```bash
  dc restart vllm api worker
  ```

  Use `llamacpp` instead of `vllm` if that is your runtime.
- Permanently: update the NVIDIA Container Toolkit to 1.17 or newer and follow its
  "systemd cgroup driver" note: set `"exec-opts": ["native.cgroupdriver=cgroupfs"]` in
  `/etc/docker/daemon.json` and restart Docker.

### 5. LLM server runs out of GPU memory at start

**Symptom:**
- vLLM: `CUDA out of memory` or `No available memory for the cache blocks`;
- llama.cpp: `cudaMalloc failed` or `failed to allocate`;
- the container restarts in a loop.

**Confirm:**

```bash
dc logs --tail 100 vllm
```

```bash
nvidia-smi
```

`nvidia-smi` shows what else holds GPU memory. The API's reranker shares the GPU with
the LLM.

**Fix:**
- For a model that should fit: lower `VLLM_MAX_MODEL_LEN` (8192 is enough for this
  system's prompts), then `VLLM_MAX_NUM_SEQS`.
- Leave `VLLM_GPU_MEMORY_UTILIZATION` at 0.85 on 12 GB. Raising it starves the reranker.
- For llama.cpp: raise `LLAMACPP_N_CPU_MOE` (moves expert layers to the CPU), or lower
  `LLAMACPP_CTX_TOTAL`.
- If nothing fits: the model is too large for this GPU. Use the model that
  `make benchmark-models` recommended (its R3 column).

### 6. GPU out of memory while answering

**Symptom:** answers fail under load. The API logs `torch.OutOfMemoryError` from the
reranker, or vLLM logs preemption warnings.

**Fix:**
- Put the reranker on the CPU (`RERANKER_DEVICE=cpu`). It is slower, so measure with
  `make load-test`.
- Or lower `RETRIEVAL_CANDIDATES` from 20 to 12.
- Lower `CONCURRENCY_CHAT_MAX_INFLIGHT` to the `Maximum concurrency` that vLLM printed at
  start. The benchmark report suggests this value.

### 7. Host RAM exhausted (containers killed, exit 137)

**Symptom:**
- `dc ps -a` shows `Exited (137)` for `worker` or `api`;
- `dmesg | grep -i "killed process"` lists `python` or `soffice`.

This mostly happens during bulk ingestion (OCR, layout models, LibreOffice), or when
llama.cpp offloads experts to the CPU.

**Fix:**
- Ingest in smaller batches.
- Give the host the planned 64–100 GB.
- With llama.cpp offload, count about 16 GB of RAM for a 26B MoE model.
- Check that no other service on the host uses large amounts of memory.

### 8. Port 443 or 80 already in use

**Symptom:** `dc up` fails with `Bind for 0.0.0.0:443 failed: port is already allocated`
or `address already in use`.

**Confirm:**

```bash
sudo ss -ltnp 'sport = :443'
```

**Fix:**
- Stop or disable the other web server (`sudo systemctl disable --now apache2 nginx`).
- Or publish on a different address: set `HTTPS_BIND` and `HTTP_BIND` to a dedicated IP.

Changing the port numbers breaks the HTTP→HTTPS redirect and the HSTS header, so do not
change the ports.

### 9. Site not reachable from users' PCs

**Symptom:** `curl -k https://localhost` works on the server, but browsers time out.

**Check, in order:**
1. `HTTPS_BIND` is the address users reach, or `0.0.0.0`.
2. `sudo ufw status`: TCP 443 is allowed from the users' network (see
   `scripts/firewall_ufw.sh`).
3. The network firewall and VLAN rules.
4. The DNS name resolves to this server (`nslookup <SERVER_NAME>` on a user's PC).

### 10. Model download fails

**Symptom:** `scripts/download_models.sh` stops with one of these:
- `401` or `403` on a gated repository (for example `google/gemma-3-12b-it-qat-q4_0-gguf`);
- a TLS error;
- `No space left on device`.

**Fix:**
- **Gated repositories:** accept the licence on the model page with a Hugging Face account,
  then export `HF_TOKEN` in the shell that runs the download. Never put the token in a
  file. `--benchmark` skips a gated model it cannot fetch and says so; the benchmark then
  reports that candidate as skipped.
- **Behind a TLS-inspecting proxy:** set `HTTPS_PROXY` and point `REQUESTS_CA_BUNDLE` and
  `SSL_CERT_FILE` at the organisation's CA.
- **Interrupted downloads:** run the same command again. It resumes and skips files that
  are already complete.
- **After copying models to the server**, check them against the manifest. `make doctor`
  shows `models: FAIL … model file(s) differ from MANIFEST.json` until the files match.
  Use `dc exec api python -m app.cli doctor --deep` to compare SHA-256 hashes, not only
  sizes.

### 11. Offline install: checksum or `docker load` fails

**Symptom:** `install_offline.sh` reports `SHA256SUMS: FAILED`, or `docker load` reports
`unexpected EOF`.

**Fix:** the copy is incomplete.
1. Find the files that differ:

   ```bash
   sha256sum -c SHA256SUMS | grep -v OK
   ```

2. Copy those files again (prefer `rsync --checksum`).
3. Re-run the installer, which is idempotent.

### 12. The LLM container never becomes healthy

**Symptom:** `api` waits forever, or `vllm` / `llamacpp` stays `health: starting` or
`unhealthy`.

**Check:**
1. **First start:** loading a model takes 2–10 minutes. Follow the progress with
   `dc logs -f vllm`.
2. **Path errors:** the log shows `/models/llm/UNSET`, or `No such file` for a GGUF. In
   that case `LLM_DIR` or `LLM_GGUF` is empty or wrong. Compare with `ls models/llm
   models/gguf`.
3. **No LLM container at all:** `COMPOSE_PROFILES` must equal `LLM_RUNTIME` (`vllm` or
   `llamacpp`). Otherwise no LLM container starts, and doctor says so.
4. **`served model name … not found`:** `LLM_MODEL` must equal the name the server
   publishes. `make doctor` lists the names it found.
5. **Errors 1–5 above:** GPU and memory problems also show up here.

### 13. API refuses to start in production

**Symptom:** `api` and `worker` keep restarting, and `dc logs api` ends with
`RuntimeError: unsafe production settings: …`.

**Fix:** the message names the setting. These checks are deliberate:
- `ALLOW_REMOTE_MODELS=true` is not allowed;
- the JWT secret or the database password is weak or a placeholder (`__GENERATE__`).
  Generate a value with `openssl rand -base64 48 | tr -d '/+=\n'` and put it in `.env`.
  Change `POSTGRES_PASSWORD` this way **only before the first start**: once the database
  exists, it keeps the old password;
- `AUTH_COOKIE_SECURE=false` is not allowed.

### 14. Slow answers

**Symptom:** users wait more than about 30 s, or `make load-test` reports FAIL on p95.

**Confirm:**
- In the load-test report, compare the **queue wait** with the answer time.
- Run `make doctor`. Its `gpu` line must show the reranker on `cuda`.
- Check the LLM log for `Maximum concurrency` and for preemption warnings.

**Fix, by cause:**
| Cause | Fix |
|---|---|
| Queue wait dominates | The GPU is saturated: use a smaller or faster model (benchmark report), or a 24 GB GPU (GPU_REMEASURE #19). |
| Reranker on CPU | Set `RERANKER_DEVICE=cuda` (problem 6 is the reverse trade-off). |
| llama.cpp with CPU offload | Expected to be slower. Compare its p95 in the benchmark report and prefer the full-GPU candidate if it fits. |
| Slow only right after a restart | Model warm-up. The first questions after start are slower. |
| Only some questions are slow | Long tables or documents. Check timings per stage in the admin evaluation report. |

### 15. Answers stop half-way or time out behind another proxy

**Symptom:** answers appear all at once at the end, stop after 60 s, or end with `504`.
This happens only when users go through an extra proxy or load balancer in front of this
server.

**Fix:** the chat endpoint streams (server-sent events). On the outer proxy, for
`/api/chat`:
- turn off response buffering (`proxy_buffering off`, or the equivalent);
- set the read timeout to at least 600 s;
- allow request bodies up to `NGINX_CLIENT_MAX_BODY_SIZE` for uploads.

The bundled nginx already does all of this.

### 16. Login loops back to the sign-in page, or "CSRF" errors

**Symptom:** the user signs in and is sent back to the sign-in page, or actions fail with
`403` (`csrf_failed`).

**Causes and fixes:**
- **Plain HTTP.** The cookies are `Secure`, so browsers drop them on `http://`. Always use
  `https://<SERVER_NAME>`.
- **An outer proxy terminates TLS and forwards to port 80.** The bundled nginx redirects
  every port-80 request to HTTPS, which loops. Forward to port **443** (TLS
  pass-through, or re-encrypt).
- **The app is served under a sub-path** (for example `https://portal/rag/`). This is not
  supported: the cookies are scoped to `/` and `/api/auth`. Give it its own host name.
- **The host name changed** (IP address vs. DNS name). Cookies are per host, so sign in
  again on the name in `SERVER_NAME`.
- **Browser blocks cookies** for the site, by group policy or an extension. Allow the site.

### 17. Users signed out too often, or account locked

**Symptom:** a user is signed out after 30 minutes of inactivity, or sees "account locked".

**Fix:**
- **Idle sign-out** is by design: `AUTH_IDLE_TIMEOUT_MINUTES=30`. Raise it if the policy
  allows; 0 disables it.
- **Signed out within seconds:** the server clock is wrong, so tokens are born expired.
  Check with `timedatectl` and set up NTP to an internal time server.
- **Locked accounts:** an account locks for `AUTH_LOCKOUT_MINUTES` (15) after
  `AUTH_LOCKOUT_THRESHOLD` (5) wrong passwords. An administrator can unlock it at
  **Admin → Users → Unlock**.
- **The only administrator is locked out:** wait 15 minutes, or create a second
  administrator:

  ```bash
  dc exec api python -m app.cli create-user admin2 --roles super_admin
  ```

### 18. Certificate warning in the browser, or nginx will not start

**Symptom:**
- Browsers warn "not secure", or `NET::ERR_CERT_AUTHORITY_INVALID` or
  `ERR_CERT_COMMON_NAME_INVALID`.
- Or `frontend` keeps restarting, and `dc logs frontend` shows
  `cannot load certificate`, `key values mismatch`, or `PEM_read_bio`.

**Confirm:**

```bash
openssl x509 -in data/tls/cert.pem -noout -subject -issuer -enddate -ext subjectAltName
```

```bash
diff <(openssl x509 -in data/tls/cert.pem -noout -pubkey) <(openssl pkey -in data/tls/key.pem -pubout)
```

The first command shows the certificate's subject, issuer, expiry and host names. The
second checks that the key matches the certificate: no output means they match.

**Fix:**
- The self-signed certificate made by the installer always warns. Replace it with one from
  your organisation's CA.
- The certificate's **subjectAltName** must contain `SERVER_NAME`. The CN alone is ignored
  by browsers.
- `cert.pem` must hold the server certificate **first, then the intermediate
  certificates**. A missing intermediate gives warnings on some PCs only.
- `key.pem` must be unencrypted, PEM, and match the certificate.
- After you replace the files:

  ```bash
  dc restart frontend
  ```

- **Expired certificate:** the support bundle and the `openssl … -enddate` command above
  show the expiry date. Put a reminder in the calendar 30 days before it.

### 19. Uploads fail (413) or documents stay "processing"

**Symptom:** uploads fail with `413 Request Entity Too Large`, or documents never leave
"processing".

**Fix:**
- **413:** raise both `UPLOAD_MAX_MB` and `NGINX_CLIENT_MAX_BODY_SIZE`. Keep the nginx
  value larger. Then:

  ```bash
  dc up -d
  ```

- **Stuck documents:**
  - Check that `worker` is running (`dc ps worker`), and read `dc logs --tail 100 worker`.
  - The queue lives in Valkey (`redis`), so check that it is healthy too.
  - A document whose processing failed shows its error in **Admin → Documents**.
    Reprocess it from there, or with:

    ```bash
    dc exec worker python -m app.cli reprocess
    ```

### 20. Disk full

**Symptom:** uploads fail, PostgreSQL logs `could not extend file`, Qdrant logs
`No space left on device`, and `make doctor` shows `disk: FAIL`.

**Fix:**
1. Find what fills the disk:

   ```bash
   du -sh data/* | sort -h
   ```

2. Common causes:
   - old backups (`data/backups`): move them off the server;
   - unused images: `docker image prune` removes dangling images, and old versions after
     an upgrade can be removed with `docker rmi rag-backend:<old>`;
   - the trash, in `DOCUMENT_DELETE_MODE=trash`: run
     `dc exec worker python -m app.cli purge-trash`.
3. Plan about 3× the size of the uploaded documents.
4. Keep `make doctor` in a daily check. It warns when less than 10 % of the disk is free.
