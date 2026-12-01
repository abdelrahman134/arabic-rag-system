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
| 19 | Generation LLM choice + answer quality (D-031 #8; model chosen on the server) | 4 | **remote, full precision**: Gemma 4 26B-A4B (does not fit 12 GB), judge Gemma 4 31B; quick 30-question Groq check (D-032) | (a) 2-3 quantized models that fit 12 GB with KV cache (e.g. Qwen3-8B / Qwen3-14B AWQ, Gemma 3 12B QAT) on vLLM: full `eval.answer_eval` (same dataset, judge fixed), compare accuracy, language match (≥98 %), not-found, citations, conflicting sources, leaks, latency. (b) gemma-4-26b-a4b-it GGUF with partial CPU offload (llama.cpp `--n-gpu-layers` / MoE expert offload): accuracy (same eval), tokens/s, time to first token, and behaviour at 10 / 30 / 50 concurrent requests (llama.cpp `--parallel`); decide whether the accuracy gain (94.1 % here) justifies the speed/concurrency cost vs (a) |
| 20 | Answer latency | 4 | free-tier API: p50 29.4 s end to end, which includes ~15-21 s of CPU rerank and the hosted model's forced reasoning | p50/p95 time to first token and full answer on the GPU with concurrent users; also condense + route + SQL calls |
| 21 | Text-to-SQL on the local model (D-031 #3) | 4 | Gemma 4 26B-A4B with sql v2 | SQL validity and correctness on the table_calc / table_fact questions with the quantized model; fallback-to-fact rate |
| 22 | VRAM budget on the 12 GB GPU (profile_12gb) | 5 | **not measured**; estimate only: LLM weights (8B AWQ ≈ 5.5 GB, 14B AWQ ≈ 9 GB, 12B QAT ≈ 7 GB) + KV cache (vLLM fills `VLLM_GPU_MEMORY_UTILIZATION`=0.85 × 12 GB minus weights) + reranker bge-reranker-v2-m3 fp16 (≈1.1 GB weights + ≈0.3-0.6 GB activations at batch 16 × 512 tokens + ≈0.3-0.5 GB CUDA context) | `nvidia-smi` with vLLM loaded and the reranker warm: weights, KV-cache size and resulting max concurrent sequences at `VLLM_MAX_MODEL_LEN`; reranker peak at batch 16; confirm no OOM under 50 concurrent questions; if 14B leaves < 30 sequences of KV cache, prefer 8B or move the reranker to CPU ONNX int8 |
| 23 | `RETRIEVAL_CANDIDATES=20` (was 30 in Phase 3) | 5 | **not measured** (default changed for rerank latency) | re-run `retrieval_eval` (both variants) and the answer eval at 20 vs 30 on the GPU; rerank ms/query at each; keep 20 only if hit@5 / accuracy drop is negligible |

Notes
- GPU memory is reserved for vLLM in production (CLAUDE.md §12). OCR/VLM on the GPU is only
  possible if VRAM remains after vLLM's KV cache - measure, don't assume.
- Accuracy numbers (CER/WER) from CPU runs are valid for the same model weights and
  precision; speed numbers are not.
