# Server day: one-page checklist

What to do on the GPU server, in order, from `git clone` to the first admin login. The
details behind each step are in [INSTALL.md](INSTALL.md). If a step fails, see
[TROUBLESHOOTING.md](TROUBLESHOOTING.md) and run `make support-bundle`.

Time needed: about 2 hours of work, plus 5–6 hours of unattended benchmark and the
downloads.

Replace `rag.example.local` with your DNS name, and `10.20.0.0/16` and `10.20.5.0/24` with
your users' and administrators' networks.

## 1. Check the machine (10 min)

```bash
nvidia-smi
```

Read the **Driver Version** on the first line.
- **580 or newer:** go on.
- **570–579:** use the CUDA 12 path (INSTALL §1.1). In step 3 run `make images CUDA12=1`,
  and in step 5 benchmark only the llama.cpp candidates. Upgrading the driver is better.
- **Older than 570:** upgrade the driver first.

```bash
docker run --rm --gpus all nvidia/cuda:13.0.1-base-ubuntu24.04 nvidia-smi
```

It must print the same GPU. If it does not, see TROUBLESHOOTING #3.

```bash
docker compose version && git --version && uv --version && python3 -m venv --help >/dev/null && echo tools-ok
```

## 2. Get the code and the models (internet needed; 1–2 h of downloads)

```bash
sudo mkdir -p /opt/rag && sudo chown "$USER" /opt/rag && git clone <repository-url> /opt/rag && cd /opt/rag
```

```bash
make install && make models
```

```bash
scripts/download_models.sh --only none --benchmark
```

The last command downloads every candidate LLM (about 40 GB). Gemma 3 12B is gated: accept
its licence on Hugging Face and `export HF_TOKEN=…` in this shell first. Without the token
that one candidate is skipped and the report says so.

## 3. Build the images (30–60 min)

```bash
make images
```

## 4. Configure (10 min)

```bash
scripts/setup_server.sh --profile 12gb --server-name rag.example.local
```

Copy your organisation's certificate and key over `data/tls/cert.pem` and
`data/tls/key.pem` (certificate first, then the intermediates). Otherwise browsers warn
about the self-signed certificate.

## 5. Choose the model: `make benchmark-models` (unattended, about 1 h per candidate)

```bash
make benchmark-models 2>&1 | tee data/benchmark.log
```

Leave it running; `tmux` or `screen` is a good idea. If it stops, run the same command
again: finished candidates are kept. Then open
`eval/reports/benchmark_models_<date>.md` and read **Recommendation**.

| The report says | Do this |
|---|---|
| "Use **X** … 12 GB is enough" | Copy the `.env` lines from the report into `.env`, replacing the existing ones. Go on to step 6. |
| "**A 24 GB GPU is needed**" | Do not go live on this card. Order the 24 GB GPU. On it, run `scripts/setup_server.sh` with `--profile 24gb_plus` (move `.env` aside first) and repeat this step. |
| "No candidate meets the quality gate (R1)" | Do not go live. Send the report (it holds no secrets) and decide on a larger model / 24 GB. |
| A candidate shows "skipped" | Its model files are missing. Download them (step 2) and run `make benchmark-models` again: only the missing ones run. |

When it is done, free the disk and the GPU:

```bash
python3 scripts/benchmark_models.py --report-only --clean
```

## 6. Start and check (15 min)

```bash
docker compose -f docker-compose.prod.yml up -d && make doctor
```

Every line must be `OK`; the `egress` line becomes OK after step 9. The `gpu` line shows
the driver and whether it is compatible. Fix any `FAIL` with TROUBLESHOOTING before going
on.

## 7. First administrator and first login (10 min)

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli create-user admin --roles super_admin
```

Open `https://rag.example.local`, sign in as `admin` and set a new password. Then:
1. upload 10–20 real documents;
2. ask a question about one of them;
3. open the citation.

## 8. Load test on the real stack: `make load-test` (20 min)

The benchmark already measured p95 at 50 users on the synthetic corpus. This run confirms
it end to end, through nginx and TLS, on your documents. Write about 20 questions about
the uploaded documents into `loadtest/my_questions.jsonl`, one
`{"question": "…"}` per line. With the default synthetic questions, most answers would be
"not found" and the timing would look too good.

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli create-user loadtest --roles chat_user
```

Give `loadtest` access to the uploaded documents' roles if they are restricted.

```bash
LOADTEST_USERNAME=loadtest LOADTEST_PASSWORD='<the password>' LOADTEST_INSECURE=1 LOADTEST_QUESTIONS=loadtest/my_questions.jsonl make load-test HOST=https://rag.example.local
```

| Result | Do this |
|---|---|
| **PASS** (p95 < 30 s at 50 users, errors ≤ 1 %) | Write p50/p95 into GPU_REMEASURE.md #20, and deactivate the `loadtest` user (Admin → Users). |
| **FAIL**, and the queue wait is most of the time | The GPU is saturated: take the next passing model in the benchmark report, or move to 24 GB (TROUBLESHOOTING #14). |
| **FAIL** with errors | Run `make doctor`, then `docker compose -f docker-compose.prod.yml logs --tail 200 api`, then TROUBLESHOOTING #5, #6 and #12. |

## 9. Close the network (10 min)

```bash
sudo scripts/firewall_ufw.sh --users 10.20.0.0/16 --admins 10.20.5.0/24
```

```bash
make doctor
```

The `egress` line must now be OK, and this command must fail:

```bash
curl -m 5 https://pypi.org
```

## Afterwards

- Add the nightly backup cron job (INSTALL §8).
- Keep `eval/reports/benchmark_models_<date>.md` and the load-test summary with the
  acceptance papers.
