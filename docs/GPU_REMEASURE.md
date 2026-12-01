# Re-measure on the GPU server

Development runs on a CPU-only machine (4 cores, 15 GB RAM). Everything below was either
measured on CPU only or could not be measured at all, and **must be re-measured on the
production 12 GB GPU server** (and again after any GPU upgrade). Keep this list current:
add an item whenever a number in a report comes from CPU or from a remote endpoint.

| # | Item | Phase | Measured in dev? | What to re-measure on GPU |
|---|---|---|---|---|
| 1 | Nuqta-Arabic-OCR-0.8B speed | 2 | CPU only: 30 s/image fp32 (CUDA kernels causal_conv1d / flash-linear-attention unavailable on CPU) | s/page on GPU (bf16 + kernels), VRAM, throughput while vLLM is loaded; CER must stay ≤ CPU result (0.054) |
| 2 | Nuqta-Arabic-OCR-4B accuracy + speed | 2 | **Not measured** (too large for dev CPU) | CER vs 0.8B on the same pages; 8-bit vs 4-bit quantisation |
| 3 | QARI-OCR (2B/4B) accuracy + speed | 2 | CPU / subset only (if at all) | CER and s/page; compare with Nuqta |
| 4 | Vision model Qwen3-VL-4B (bf16) | 2 | CPU only: 43-130 s/image | whether it can share the GPU with vLLM (~9 GB bf16: likely not on 12 GB) -> CPU on the server or a multimodal Phase-4 LLM; latency per image |
| 5 | Docling layout/table models | 2 | CPU only | pages/minute on GPU vs CPU (only if a GPU share is available for ingestion) |
| 6 | bge-m3 embedding throughput | 2 | CPU only | chunks/s on CPU of the server (default device is CPU) and on GPU if spare VRAM |
| 7 | End-to-end ingestion time per page, per path | 2 | CPU only | p50/p95 per extraction path with chat load running; include the Office render stage (D-036: dev CPU 17 small files in 14 s) |
| 9 | Tesseract vs Nuqta trade-off for bulk scans | 2 | CPU only | pages/hour for each on the server; decide OCR_BACKEND for night-mode bulk ingestion |
| 8 | Enrichment LLM (summaries, chunk descriptions) | 2 | **Not measured**: HF Inference (Qwen3.5-9B, D-023) returned 402 (no credits), so no descriptions were generated | local vLLM throughput; description quality on the corpus; ingestion time with enrichment on |
| 10 | Stage timings in the Phase 2 reports (`eval/reports/phase2_ingestion_*.md` §7, `real_world_extraction_*.md`) | 2 | CPU only | same reports on the server; OCR/vision dominate on CPU |
| 11 | Page OCR of multi-column pages (D-028 #1) | 2 | CPU: Nuqta 0.8B recovered 67 % of words on a two-column page | Nuqta 4B and per-region OCR on GPU; content-word recall on `make quality-damage-check` scenario B |
| 12 | pdfium fallback losing table cells (D-028 #2) | 2 | measured once (contract page, recall 0.82) | re-run the damage test after any fallback change; check pages with tables |
| 13 | Quality-score thresholds (D-028 #3) | 2 | synthetic corpus + first real-world reports only | re-calibrate on the full real-world corpus and production-like documents (signal distributions per unit) |
| 14 | Vision cost per image (D-028 #5, D-029 #6) | 2 | CPU, synthetic: 43-130 s/image. CPU, real reports (20 images, partly contended): mean 237 s, median 298 s, max 763 s. Real-world run done with vision OFF | s/image on GPU (bf16), and whether vision can share the GPU with vLLM; how many images are decorative/repeated; re-run `make real-world RW_VISION=true` and compare |
| 15 | Real-world quality false positives (D-029 #1-3) | 2 | CPU run, counted by `eval/repair_signals.py` | after fixing: re-run on the real-world corpus; count repair matches by kind and flagged pages |
| 16 | Rerank threshold `RETRIEVAL_RERANK_MIN_SCORE=0.22` (D-030 #1) | 3 | synthetic set, bge-reranker-v2-m3 fp32 on CPU | re-calibrate with the same model on GPU (fp16) / ONNX int8 and on real-document questions; check cross-lingual questions (D-030 #3) |
| 17 | Rerank latency (30 candidates) | 3 | CPU only: p50 21.2 s, p95 24.4 s per query | ms/query on GPU (fp16) and on server CPU with ONNX int8; pick `RETRIEVAL_CANDIDATES` for the latency budget and re-run `retrieval_eval` |
| 18 | Query translation and chunk descriptions | 3 | **remote, full precision**: Gemma 4 26B-A4B (free-tier Gemini API), translation p50 13.9 s | the production quantized local LLM: translation quality (re-run `retrieval_eval` both variants) and ms/query; description quality and ingestion time |
| 19 | **Generation LLM: model sizing decision** (D-031 #8, D-032) | 4 | remote full precision only (Gemma 4 26B-A4B 96.6 %); ALLaM 2 7B 60.7 % on a 28-question subset with a 4K context | fill in the **decision guide below** for every candidate; it decides between 12 GB and a 24 GB GPU |
| 20 | Answer latency | 4 | free-tier API: p50 29.4 s end to end, which includes ~15-21 s of CPU rerank and the hosted model's forced reasoning | p50/p95 time to first token and full answer on the GPU with concurrent users; also condense + route + SQL calls |
| 21 | Text-to-SQL on the local model (D-031 #3) | 4 | Gemma 4 26B-A4B with sql v2 | SQL validity and correctness on the table_calc / table_fact questions with the quantized model; fallback-to-fact rate |
| 22 | VRAM budget on the 12 GB GPU (profile_12gb) | 5 | **not measured**; estimate only: LLM weights (8B AWQ ≈ 5.5 GB, 14B AWQ ≈ 9 GB, 12B QAT ≈ 7 GB) + KV cache (vLLM fills `VLLM_GPU_MEMORY_UTILIZATION`=0.85 × 12 GB minus weights) + reranker bge-reranker-v2-m3 fp16 (≈1.1 GB weights + ≈0.3-0.6 GB activations at batch 16 × 512 tokens + ≈0.3-0.5 GB CUDA context) | `nvidia-smi` with vLLM loaded and the reranker warm: weights, KV-cache size and resulting max concurrent sequences at `VLLM_MAX_MODEL_LEN`; reranker peak at batch 16; confirm no OOM under 50 concurrent questions; if 14B leaves < 30 sequences of KV cache, prefer 8B or move the reranker to CPU ONNX int8 |
| 23 | `RETRIEVAL_CANDIDATES=20` (was 30 in Phase 3) | 5 | **not measured** (default changed for rerank latency) | re-run `retrieval_eval` (both variants) and the answer eval at 20 vs 30 on the GPU; rerank ms/query at each; keep 20 only if hit@5 / accuracy drop is negligible |


## #19 Model sizing decision guide (12 GB vs 24 GB)

Run every candidate on the server and fill in one row each. The decision rules below turn
the rows into a recommendation. Nothing in the "measured" columns is filled in yet. The
VRAM column holds estimates until `nvidia-smi` and vLLM's startup log replace them.

### How to measure: `make benchmark-models` (automatic)

On the server, after the install and before go-live:

```bash
make benchmark-models
```

`scripts/benchmark_models.py` (standard library only) does every step below for each
candidate in `configs/benchmark_models.json`, then writes **one report**:
`eval/reports/benchmark_models_<date>.md` (+ `.json`). It contains the table of this
section filled in, the R1/R2/R3 verdicts, the recommendation (model, and "12 GB is enough"
or "a 24 GB GPU is needed") and the `.env` lines to apply. It takes about 1 hour per
candidate. Results are saved after each one, so a stopped run resumes where it stopped.

1. **Isolation.** It uses a separate Compose project, `rag-bench`, with its own database,
   index and storage, and its own API on `127.0.0.1:18000`. Production data and
   containers are not touched, but the GPU is shared, so stop the production stack first
   (`docker compose -f docker-compose.prod.yml stop`) or run it before go-live.
2. **Corpus.** It ingests the synthetic evaluation corpus once.
   - LLM chunk descriptions are off, so every candidate gets identical retrieval. After
     the reranker, descriptions make no difference to retrieval (D-030 #2: 97.1 % either
     way).
   - Retrieval uses the production profile (`RETRIEVAL_CANDIDATES=20`, reranker on the
     GPU).
3. **Serve the candidate.** It switches the configuration by itself:
   - vLLM (`LLM_DIR`, `VLLM_*`) or llama.cpp (`LLM_GGUF`, `LLAMACPP_*`, including
     `LLAMACPP_N_CPU_MOE` for MoE expert offload), through `COMPOSE_PROFILES`;
   - it then waits for health. An out-of-memory at start is recorded as an R3 failure.
4. **Accuracy.** `eval.answer_eval` runs the full 119 questions with the same rule-based
   grader as development (accuracy does not use the judge, so `--no-judge` is used). It
   records accuracy, language match, correct "not found", citation (file) and leaks.
5. **Latency under load.** Locust runs 50 users for 10 minutes (think time 20–60 s). It
   records p50/p95 time to the complete answer, and the error rate.
6. **VRAM and KV cache.** It samples the peak of `nvidia-smi` every 2 s during steps 4–5,
   and reads vLLM's "GPU KV cache size" and "Maximum concurrency" from the server log (for
   llama.cpp: the allocated context).

Options:
- `ARGS="--candidates a,b"` runs only some candidates.
- `--force` repeats candidates that were already measured.
- `--report-only` rebuilds the report from saved results.
- `--clean` removes the `rag-bench` volumes at the end.
- `--quick` is a 10-minute rehearsal (1 question per category, 3 users). It is not a basis
  for a decision.

Models must be downloaded first: `scripts/download_models.sh --benchmark`. The offline
bundle already contains them. A candidate whose files are missing is reported as
"skipped". Gemma 3 12B QAT is gated, so request access on Hugging Face before building the
bundle.

Manual equivalent, for one candidate:
- set `LLM_RUNTIME`, `COMPOSE_PROFILES`, `LLM_DIR` / `LLM_GGUF` and `LLM_MODEL` in `.env`;
- run `python -m eval.answer_eval --label <name> --collection chunks --no-judge`;
- run `make load-test USERS=50 DURATION=15m`;
- watch `nvidia-smi`.

### Decision rules

| Gate | Pass when | Why |
|---|---|---|
| R1 quality | accuracy ≥ **93.6 %** (within 3 points of the Gemma 4 26B-A4B reference, 96.6 %), language match ≥ 98 %, correct "not found" ≥ 93 %, citation (file) ≥ 95 %, **leaks = 0** | the reference is what the pipeline can do with a strong model |
| R2 latency | p95 < **30 s** at 50 concurrent users, < 1 % errors | CLAUDE.md §2 target |
| R3 fit | no OOM at peak; KV cache holds ≥ 16 × 3K-token requests at once (≈ 48K tokens) | a typical answer prompt is 2.5–3.5K tokens |

- **12 GB is enough** if at least one candidate on the 12 GB card passes R1 + R2 + R3. Pick
  the passing candidate with the best accuracy, then the best p95.
- **Get a 24 GB GPU** if no 12 GB candidate passes R1, or if the only candidates that pass
  R1 fail R2 or R3 on 12 GB (e.g. 14B with little KV room, or 26B-A4B with CPU offload).
  On 24 GB, re-run the same rows with `profile_24gb_plus`. The model swap is a config
  change.
- **Early warning:** ALLaM 2 7B (Groq, 4K context) scored **60.7 %** on 28 questions where
  Gemma 4 26B-A4B scored 100 % (D-032 #5). Do not assume a 7–8B model passes R1, and never
  run below an 8K context (sources are cut to fit, D-032 #3).

### Candidates

| Candidate (licence) | Quant | Runtime | Weights (est.) | KV per token, fp16 (est.) | KV room on 12 GB at 0.85 (est.) | Accuracy | Lang. | Not found | Cit. | Leaks | p50 / p95 @ 50 users | VRAM peak (measured) | R1 / R2 / R3 | Verdict |
|---|---|---|---:|---:|---|---|---|---|---|---|---|---|---|---|
| Qwen3-8B (Apache-2.0) | AWQ int4 | vLLM | ≈ 5.7 GB | ≈ 144 KB (36 layers × 8 KV heads × 128 × 2 × 2 B) | ≈ 3–3.5 GB ≈ 22K tokens (≈ 7 requests of 3K; ×2 with fp8 KV) | — | — | — | — | — | — | — | — | |
| Qwen3-14B (Apache-2.0) | AWQ int4 | vLLM | ≈ 9.5 GB | ≈ 160 KB (40 layers) | **< 1 GB, ≈ 5K tokens**: likely fails R3 on 12 GB unless the reranker moves to CPU and KV is fp8 | — | — | — | — | — | — | — | — | |
| Gemma 3 12B (Gemma Terms of Use, gated) | QAT Q4_0 GGUF | llama.cpp, all on GPU | ≈ 7–8 GB | large per layer (head dim 256), but 5 of 6 layers use a 1K sliding window; the saving depends on vLLM's sliding-window support | ≈ 2–3 GB | — | — | — | — | — | — | — | — | |
| Gemma 4 26B-A4B (Apache-2.0) | Q4_K_M GGUF | llama.cpp, MoE experts offloaded to CPU (`gemma-4-26b-a4b-offload`) | ≈ 17 GB total; attention and shared weights on the GPU, experts in RAM | — | depends on the offload split | — (reference at full precision: **96.6 %**) | — (99.2 %) | — (100 %) | — (99.0 %) | — (0) | — | — | — | |
| Gemma 4 26B-A4B all on GPU (`gemma-4-26b-a4b-gpu`; fits only on 24 GB) | Q4_K_M GGUF | llama.cpp, all on GPU | ≈ 17 GB | — | ≈ 3–4 GB at 0.9 of 24 GB | — | — | — | — | — | — | — | — | |
| *ALLaM 2 7B (Apache-2.0)* | *provider (Groq)* | *remote, 4K context* | — | — | — | *60.7 % (28-question subset)* | *100 %* | *100 %* | *47.6 %* | *0* | — | — | *fails R1* | *early warning only* |

The KV estimates use the full-attention formula 2 × layers × KV heads × head dim × 2 bytes,
with the 12 GB card at 0.85 utilisation minus weights and about 1 GB of activations / CUDA
graphs. Replace them with vLLM's reported KV size.

**Recommendation to record after the run:**
- the chosen model;
- 12 GB or 24 GB;
- the rule that decided it;
- the settings to put in `profile_12gb.env` or `profile_24gb_plus.env` (`LLM_MODEL`,
  `VLLM_MAX_NUM_SEQS` = vLLM's maximum concurrency at 8K, `CONCURRENCY_CHAT_MAX_INFLIGHT`
  ≤ that).


Notes
- GPU memory is reserved for vLLM in production (CLAUDE.md §12). OCR/VLM on the GPU is only
  possible if VRAM remains after vLLM's KV cache - measure, don't assume.
- Accuracy numbers (CER/WER) from CPU runs are valid for the same model weights and
  precision; speed numbers are not.
