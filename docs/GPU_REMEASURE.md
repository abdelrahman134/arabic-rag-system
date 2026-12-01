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

### How to measure: `make benchmark-one` (one model at a time)

Follow [SERVER_DAY.md](SERVER_DAY.md) step 4. For each candidate:
1. put its lines in `.env`;
2. stop the production stack;
3. run `make benchmark-one` (about 1 hour).

`scripts/benchmark_one.py` measures the model configured in `.env`:
- **Isolation.** A separate Compose project, `rag-bench`, has its own database, index and
  storage, and the synthetic evaluation corpus (`make corpus`) is ingested into it once.
  Production data is not touched.
- **Same retrieval for every model.** LLM chunk descriptions are off. After the reranker,
  they make no difference to retrieval (D-030 #2: 97.1 % either way). Retrieval uses the
  12 GB profile: 20 candidates, reranker on the GPU.
- **Accuracy.** The full 119 questions are graded by `eval.answer_eval`, with the same
  rule-based grader as development. Accuracy does not use the LLM judge, so it is run with
  `--no-judge`. It records accuracy, language match, correct "not found", citation (file)
  and leaks.
- **Latency.** Locust runs 50 users for 10 minutes, with 20–60 s think time. It records
  p50/p95 time to the complete answer, and errors.
- **VRAM.** It records the peak of `nvidia-smi`, sampled every 2 s during both runs, and
  vLLM's "GPU KV cache size" from its log. An out-of-memory at start counts as an R3
  failure.
- **Result.** It appends one row to `eval/reports/server_models.md`: model, GPU, accuracy,
  language match, not found, citations, leaks, p50/p95, errors, VRAM peak, KV tokens, and
  R1/R2/R3 ✓/✗. The reason for each failed gate is written under the row.

Manual equivalent:
- `python -m eval.answer_eval --label <name> --collection chunks --no-judge` on a stack
  that holds the synthetic corpus;
- `make load-test USERS=50`;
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
| Gemma 3 12B (Gemma Terms of Use, gated), *only if needed* | QAT Q4_0 GGUF | llama.cpp, all on GPU | ≈ 7–8 GB | large per layer (head dim 256), but 5 of 6 layers use a 1K sliding window; the saving depends on vLLM's sliding-window support | ≈ 2–3 GB | — | — | — | — | — | — | — | — | |
| Gemma 4 26B-A4B (Apache-2.0), *only if needed* | Q4_K_M GGUF | llama.cpp, MoE experts offloaded to CPU | ≈ 17 GB total; attention and shared weights on the GPU, experts in RAM | — | depends on the offload split | — (reference at full precision: **96.6 %**) | — (99.2 %) | — (100 %) | — (99.0 %) | — (0) | — | — | — | |
| Gemma 4 26B-A4B all on GPU (fits only on 24 GB), *only if needed* | Q4_K_M GGUF | llama.cpp, all on GPU | ≈ 17 GB | — | ≈ 3–4 GB at 0.9 of 24 GB | — | — | — | — | — | — | — | — | |
| *ALLaM 2 7B (Apache-2.0)* | *provider (Groq)* | *remote, 4K context* | — | — | — | *60.7 % (28-question subset)* | *100 %* | *100 %* | *47.6 %* | *0* | — | — | *fails R1* | *early warning only* |

The KV estimates use the full-attention formula 2 × layers × KV heads × head dim × 2 bytes,
with the 12 GB card at 0.85 utilisation minus weights and about 1 GB of activations / CUDA
graphs. Replace them with vLLM's reported KV size.

### Only if needed on the server

These are prepared but **not part of the standard install**, and **not verified end to
end**. Use one only when the standard path (CUDA 13.2 image, vLLM, `make benchmark-one`)
is blocked.

| Option | When | State |
|---|---|---|
| **llama.cpp runtime** (`LLM_RUNTIME=llamacpp`, `COMPOSE_PROFILES=llamacpp`, `LLM_GGUF`, `LLAMACPP_*`; image `ghcr.io/ggml-org/llama.cpp:server-cuda12-b12429`; GGUFs via `download_models.py --gguf repo:file`) | Only if no vLLM candidate passes R1 on 12 GB and Gemma 4 26B-A4B with MoE experts offloaded to the CPU (`LLAMACPP_N_CPU_MOE`) is worth trying before buying 24 GB. | The compose profile and the doctor checks exist. A config test covers them. Never started on a GPU. |
| **CUDA 12 backend image** (`make images CUDA12=1` → `rag-backend:<version>-cu12`, PyTorch 2.14.1+cu126; set `RAG_BACKEND_IMAGE`) | Only if the driver cannot be upgraded to 580 (needs ≥ 560; vLLM v0.34 still needs 580, so it would go with llama.cpp, which needs ≥ 570). | Dockerfile branch written. The image build was not completed or verified here. |
| **`make benchmark-models`** (all candidates in `configs/benchmark_models.json` in one unattended run, switching vLLM / llama.cpp by itself) | Only if testing many candidates one by one becomes tedious. | Pass rules and report have unit tests. Not rehearsed against a running stack. |
| **INSTALL.md rehearsal from a clean machine** | Before handing the install to someone else. | Not done. |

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
