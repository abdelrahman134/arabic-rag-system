# Troubleshooting (server)

The 10 most likely problems on the production server, each with its
symptom, how to confirm it and the fix. Start every investigation with:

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

| # | Problem |
|---|---|
| 1 | [NVIDIA driver missing or too old (CUDA mismatch)](#1-nvidia-driver-missing-or-too-old-cuda-mismatch) |
| 2 | [GPU not visible inside Docker](#2-gpu-not-visible-inside-docker) |
| 3 | [LLM server runs out of GPU memory at start](#3-llm-server-runs-out-of-gpu-memory-at-start) |
| 4 | [GPU out of memory while answering](#4-gpu-out-of-memory-while-answering) |
| 5 | [Host RAM exhausted (containers killed, exit 137)](#5-host-ram-exhausted-containers-killed-exit-137) |
| 6 | [The LLM container never becomes healthy](#6-the-llm-container-never-becomes-healthy) |
| 7 | [Model download fails](#7-model-download-fails) |
| 8 | [Slow answers](#8-slow-answers) |
| 9 | [Login problems behind nginx or another proxy](#9-login-problems-behind-nginx-or-another-proxy) |
| 10 | [Certificate warning in the browser, or nginx will not start](#10-certificate-warning-in-the-browser-or-nginx-will-not-start) |

---

### 1. NVIDIA driver missing or too old (CUDA mismatch)

**Minimum driver: 580** for the CUDA 13.2 backend image and the vLLM v0.34.0 image (CUDA
13.0). Supported GPUs: Turing (compute capability 7.5) and newer, so Turing, Ampere, Ada,
Hopper and Blackwell. CUDA 13 dropped Maxwell, Pascal and Volta.

**Symptom:** one of these:
- `nvidia-smi` on the host fails with `couldn't communicate with the NVIDIA driver`
  (often after a kernel update);
- `make doctor` shows `gpu: FAIL … needs driver >= 580 (…)`;
- vLLM logs `CUDA driver version is insufficient`.

**Confirm:**
- `make doctor` prints the driver version, the backend's CUDA version and whether they are
  compatible, for example:
  `gpu: OK driver 580.65.06, backend CUDA 13.2, LLM runtime vllm …: compatible`.
- `nvidia-smi` shows the same in its first line.

**Fix:**
- **Driver not loaded:** run `lsmod | grep nvidia` and `dkms status`. Install the driver
  for the running kernel (`sudo ubuntu-drivers install`, or your organisation's package),
  then reboot.
- **Secure Boot is on:** enrol the MOK key at the next boot, or use the signed driver from
  the Ubuntu archive.
- **Datacenter GPUs:** also enable `nvidia-persistenced`.
- **Driver older than 580:** upgrade it. If it cannot be upgraded, a CUDA 12 image variant
  is listed in GPU_REMEASURE.md under "only if needed on the server".

### 2. GPU not visible inside Docker

**Symptom:** one of these:
- `could not select device driver "" with capabilities: [[gpu]]`;
- the vLLM container exits at once;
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

**Variant: the GPU disappears later** (`Failed to initialize NVML: Unknown Error` inside a
container hours after start, on cgroup v2 hosts after `systemctl daemon-reload`).

**Fix:**
- Short term:

  ```bash
  dc restart vllm api worker
  ```

- Permanently: update the NVIDIA Container Toolkit to 1.17 or newer and follow its
  "systemd cgroup driver" note: set `"exec-opts": ["native.cgroupdriver=cgroupfs"]` in
  `/etc/docker/daemon.json` and restart Docker.

### 3. LLM server runs out of GPU memory at start

**Symptom:**
- vLLM: `CUDA out of memory` or `No available memory for the cache blocks`;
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
- If nothing fits: the model is too large for this GPU. Use a model whose R3 column
  shows ✓ in `eval/reports/server_models.md` (`make benchmark-one`).

### 4. GPU out of memory while answering

**Symptom:** answers fail under load. The API logs `torch.OutOfMemoryError` from the
reranker, or vLLM logs preemption warnings.

**Fix:**
- Put the reranker on the CPU (`RERANKER_DEVICE=cpu`). It is slower, so measure with
  `make load-test`.
- Or lower `RETRIEVAL_CANDIDATES` from 20 to 12.
- Lower `CONCURRENCY_CHAT_MAX_INFLIGHT` to the `Maximum concurrency` that vLLM printed at
  start (`dc logs vllm | grep -i concurrency`).

### 5. Host RAM exhausted (containers killed, exit 137)

**Symptom:**
- `dc ps -a` shows `Exited (137)` for `worker` or `api`;
- `dmesg | grep -i "killed process"` lists `python` or `soffice`.

This mostly happens during bulk ingestion (OCR, layout models, LibreOffice).

**Fix:**
- Ingest in smaller batches.
- Give the host the planned 64–100 GB.
- Check that no other service on the host uses large amounts of memory.

### 6. The LLM container never becomes healthy

**Symptom:** `api` waits forever, or `vllm` stays `health: starting` or
`unhealthy`.

**Check:**
1. **First start:** loading a model takes 2–10 minutes. Follow the progress with
   `dc logs -f vllm`.
2. **Path errors:** the log shows `/models/llm/UNSET` or `No such file`. In that case
   `LLM_DIR` is empty or wrong. Compare it with `ls models/llm`.
3. **No LLM container at all:** `.env` must keep `COMPOSE_PROFILES=vllm` (and
   `LLM_RUNTIME=vllm`). Otherwise no LLM container starts, and doctor says so.
4. **`served model name … not found`:** `LLM_MODEL` must equal the name the server
   publishes. `make doctor` lists the names it found.
5. **Problems 1–5 above:** GPU and memory problems also show up here.

### 7. Model download fails

**Symptom:** `scripts/download_models.sh` stops with one of these:
- `401` or `403` on a gated repository;
- a TLS error;
- `No space left on device`.

**Fix:**
- **Gated repositories:** accept the licence on the model page with a Hugging Face account,
  then export `HF_TOKEN` in the shell that runs the download. Never put the token in a
  file.
- **Behind a TLS-inspecting proxy:** set `HTTPS_PROXY` and point `REQUESTS_CA_BUNDLE` and
  `SSL_CERT_FILE` at the organisation's CA.
- **Interrupted downloads:** run the same command again. It resumes and skips files that
  are already complete.
- **After copying models to the server**, check them against the manifest. `make doctor`
  shows `models: FAIL … model file(s) differ from MANIFEST.json` until the files match.
  Use `dc exec api python -m app.cli doctor --deep` to compare SHA-256 hashes, not only
  sizes.

### 8. Slow answers

**Symptom:** users wait more than about 30 s, or `make load-test` reports FAIL on p95.

**Confirm:**
- In the load-test report, compare the **queue wait** with the answer time.
- Run `make doctor`. Its `gpu` line must show the reranker on `cuda`.
- Check the LLM log for `Maximum concurrency` and for preemption warnings.

**Fix, by cause:**
| Cause | Fix |
|---|---|
| Queue wait dominates | The GPU is saturated: use a smaller or faster model that passed R1 in `eval/reports/server_models.md`, or a 24 GB GPU (GPU_REMEASURE #19). |
| Reranker on CPU | Set `RERANKER_DEVICE=cuda` (problem 4 is the reverse trade-off). |
| Slow only right after a restart | Model warm-up. The first questions after start are slower. |
| Only some questions are slow | Long tables or documents. Check timings per stage in the admin evaluation report. |

### 9. Login problems behind nginx or another proxy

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

**Signed out after 30 minutes, signed out within seconds, or "account locked":**
- Idle sign-out after `AUTH_IDLE_TIMEOUT_MINUTES` (30) is by design.
- Signed out within seconds means the server clock is wrong: check `timedatectl` and set
  up NTP.
- After `AUTH_LOCKOUT_THRESHOLD` (5) wrong passwords, an account locks for 15 minutes.
  Unlock it at **Admin → Users → Unlock**.

**Answers stop half-way, arrive all at once, or end in `504`** behind an extra proxy. The
chat endpoint streams (server-sent events). On the outer proxy, for
`/api/chat`:
- turn off response buffering (`proxy_buffering off`, or the equivalent);
- set the read timeout to at least 600 s;
- allow request bodies up to `NGINX_CLIENT_MAX_BODY_SIZE` for uploads.

The bundled nginx already does all of this.

### 10. Certificate warning in the browser, or nginx will not start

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

---

Only if needed on the server (not part of the standard install; see GPU_REMEASURE.md):
- a CUDA 12 image for drivers older than 580;
- the llama.cpp runtime for MoE models with CPU offload.
