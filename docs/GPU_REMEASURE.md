# Re-measure on the GPU server

Development runs on a CPU-only machine (4 cores, 15 GB RAM). Everything below was either
measured on CPU only or could not be measured at all, and **must be re-measured on the
production 12 GB GPU server** (and again after any GPU upgrade). Keep this list current:
add an item whenever a number in a report comes from CPU or from a remote endpoint.

| # | Item | Phase | Measured in dev? | What to re-measure on GPU |
|---|---|---|---|---|
| 1 | Nuqta-Arabic-OCR-0.8B speed | 2 | CPU only | s/page on GPU, VRAM, throughput while vLLM is loaded |
| 2 | Nuqta-Arabic-OCR-4B accuracy + speed | 2 | **Not measured** (too large for dev CPU) | CER vs 0.8B on the same pages; 8-bit vs 4-bit quantisation |
| 3 | QARI-OCR (2B/4B) accuracy + speed | 2 | CPU / subset only (if at all) | CER and s/page; compare with Nuqta |
| 4 | Vision model for charts/diagrams (Qwen3-VL-2B; 4B option) | 2 | CPU only | latency, description quality, VRAM coexistence with vLLM |
| 5 | Docling layout/table models | 2 | CPU only | pages/minute on GPU vs CPU (only if a GPU share is available for ingestion) |
| 6 | bge-m3 embedding throughput | 2 | CPU only | chunks/s on CPU of the server (default device is CPU) and on GPU if spare VRAM |
| 7 | End-to-end ingestion time per page, per path | 2 | CPU only | p50/p95 per extraction path with chat load running |
| 8 | Enrichment LLM (summaries, chunk descriptions) | 2 | Remote (HF Inference, Qwen3-8B) | local vLLM throughput and cost-free re-run; output parity vs remote (spot-check) |

Notes
- GPU memory is reserved for vLLM in production (CLAUDE.md §12). OCR/VLM on the GPU is only
  possible if VRAM remains after vLLM's KV cache - measure, don't assume.
- Accuracy numbers (CER/WER) from CPU runs are valid for the same model weights and
  precision; speed numbers are not.
