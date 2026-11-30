# Phase 3 summary: retrieval

Date: 2026-11-30. Synthetic corpus (50 documents) and evaluation set `eval/datasets/synthetic_v1.jsonl`:
117 retrieval questions, 102 of them with expected sources and 15 that must be refused
(6 permission, 9 unanswerable). Chit-chat questions are not retrieval questions.

**Setup**
- Embeddings: bge-m3 (dense, CLS).
- Sparse: BM25 on §6-normalised tokens.
- Fusion: RRF over 30 candidates.
- Reranker: bge-reranker-v2-m3 (Apache-2.0), top 6 kept.
- Permission and `is_latest` filters run inside Qdrant.
- Hardware: everything local on the 4-core dev CPU.
- Query translation (cross-lingual BM25): `generativelanguage.googleapis.com:gemma-4-26b-a4b-it` (free tier, full precision).
- Enrichment (chunk descriptions): same model.

Reports:
- `retrieval_no_descriptions_20261130`
- `retrieval_with_descriptions_20261130`
- `retrieval_no_descriptions_rrf_20261130`
- `retrieval_with_descriptions_rrf_20261130`

## Acceptance

| Check | Result |
|---|---|
| hit@5 and MRR per category, with and without descriptions | done (tables below) |
| Permission leaks | **0** in all four runs. Every candidate that left Qdrant (30 per query × 117 queries × 4 runs) was checked against PostgreSQL roles, `is_latest` and the question's forbidden sources. The Qdrant-backed unit test (`test_retrieval.py`) covers roles, superseded versions and "no roles → nothing". |
| Not-found threshold | calibrated: `RETRIEVAL_RERANK_MIN_SCORE=0.22` (was a 0.0 placeholder) |

## Results (with reranker, as in production)

| Variant | hit@5 | file-level hit@5 | MRR@10 |
|---|---:|---:|---:|
| without descriptions | 97.1 % | 100 % | 0.946 |
| with descriptions | 97.1 % | 100 % | 0.946 |

The two variants are identical except for one tiny score change. The reranker only sees
header + chunk text (not the description), so it orders the final list the same way. In
this small corpus the right chunk is already in the 30 candidates either way.

**First stage alone** (reranker off, RRF order), which shows what the descriptions change:

| Variant | hit@5 | file-level hit@5 | MRR@10 |
|---|---:|---:|---:|
| without descriptions | 95.1 % | 99.0 % | 0.892 |
| with descriptions | 97.1 % | 100 % | 0.903 |

Where descriptions helped most in the first stage:
- compare: 83 → 100 %
- cross_lingual: 92 → 100 %
- ocr_image: MRR 0.955 → 1.0

Where they hurt:
- summary: MRR 1.0 → 0.867

**Decision:** keep descriptions on (they make candidate recall more robust as the corpus
grows), but don't count on them for final ranking. The gain should be re-measured on a larger,
real corpus.

### Per category (with reranker, with descriptions)

| category | questions | hit@5 | hit@5 (file) | MRR@10 | source recall@6 |
|---|---:|---:|---:|---:|---:|
| compare | 6 | 100 % | 100 % | 0.917 | 1.00 |
| conflicting_sources | 6 | 100 % | 100 % | 1.000 | 1.00 |
| cross_lingual | 13 | 100 % | 100 % | 0.962 | 1.00 |
| fact | 22 | 100 % | 100 % | 1.000 | 1.00 |
| follow_up | 8 | 100 % | 100 % | 0.938 | 1.00 |
| metadata | 4 | 100 % | 100 % | 1.000 | 1.00 |
| ocr_image | 11 | 100 % | 100 % | 0.955 | 1.00 |
| summary | 5 | 100 % | 100 % | 1.000 | 1.00 |
| table_calc | 10 | 70 % | 100 % | 0.700 | 0.70 |
| table_fact | 12 | 100 % | 100 % | 0.958 | 1.00 |
| version | 5 | 100 % | 100 % | 1.000 | 1.00 |

The same table without descriptions is identical. By language: Arabic 70 questions, hit@5
97.1 %, MRR 0.943; English 32 questions, hit@5 96.9 %, MRR 0.953.

**The 3 misses** (q081, q083, q085) are all `table_calc`. The right file is ranked 1–2, but as
the whole-table input chunk rather than the expected row range. These questions are answered
by the SQL route (Phase 4), which queries the whole table, so this miss does not affect the
answer.

## Threshold calibration

Top rerank score for answerable questions: min 0.021, median 0.971. For must-refuse
questions: max 0.575, median 0.033. The threshold 0.22 keeps 99 of 102 answerable questions
and drops 12 of 15 must-refuse ones.

The 3 must-refuse questions above the threshold are all unanswerable, not permission
questions:

| question | top score |
|---|---:|
| q181 dividend per share | 0.291 |
| q187 2022 revenue | 0.423 |
| q188 max password length | 0.575 |

Their top chunks are on-topic, so the generator has to decline them ("not found" check in
Phase 4).

The 3 answerable questions below the threshold are all cross-lingual: the question and
the source are in different languages, and the right chunk is still ranked first.

| question | top score |
|---|---:|
| q111 (Arabic question, English source) | 0.060 |
| q113 (Arabic question, English source) | 0.021 |
| q128 (English question, Arabic source) | 0.054 |

The reranker scores pairs in different languages low. With the threshold, the pipeline
would answer "not found" for these 3, which costs 3/13 cross-lingual answers.

Lowering the threshold to keep them would also keep most must-refuse questions, so 0.22
stays. A candidate fix for later is to rerank against the translated query as well and
take the max of the two scores; this is recorded in D-030.

## Latency (dev CPU, 4 cores, uncontended)

| Stage | p50 | p95 |
|---|---:|---:|
| rerank (30 candidates, CPU) | 21.2 s | 24.4 s |
| embed | 0.11 s | — |
| Qdrant | 7 ms | — |
| total, translation cached | 21.4 s | 25.7 s |
| translation, free-tier hosted model, uncached | 13.9 s | 118.7 s |

Translation latency is dominated by the hosted model's forced reasoning and by rate limits.
The CPU rerank time alone exceeds the chat latency budget, so the reranker must run on
the GPU, or with ONNX int8 / fewer candidates on the server CPU. This is in
`docs/GPU_REMEASURE.md` #16–#18.

## Known limitations (recorded, not fixed)

1. **Empty translations.** Gemma 4 on the free tier sometimes returns only reasoning and no
   answer. Three English questions (q032, q033, q061) never got a translation, even after a
   retry; they searched with the original text only and were still hits.
2. **Synthetic set only.** The real-world corpus has no ground-truth questions yet, so its
   retrieval is not measured.
3. **Descriptions don't reach the reranker.** They only enter the dense vector, not the
   reranker passage.
4. **Small-corpus caveat.** With 50 documents, 30 candidates nearly saturate recall. Expect
   larger differences (and a threshold shift) on a production-size corpus.
