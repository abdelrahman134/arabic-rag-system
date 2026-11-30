# Retrieval evaluation: smoke

Generated 2026-11-30T18:17:32.356444+00:00. Index: `chunks`. Embeddings bge-m3 (local, CPU), reranker bge-reranker-v2-m3 (local, CPU), BM25 on §6-normalised tokens, RRF fusion, 30 candidates. Query translation: `generativelanguage.googleapis.com:gemma-4-26b-a4b-it`. Follow-ups use their standalone question.

## Summary

* Questions with expected sources: 11; hit@5 100.0%, file-level hit@5 100.0%, MRR@10 1.000
* **Permission leaks: 0** (every candidate of 13 queries checked against PostgreSQL)
* Rerank threshold (calibrated): **0.030** — answerable kept 11/11, correct refusals 2/2

## Per category

| category | questions | hit@5 | hit@5 (file) | MRR@10 | source recall@6 |
|---|---:|---:|---:|---:|---:|
| compare | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| conflicting_sources | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| cross_lingual | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| fact | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| follow_up | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| metadata | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| ocr_image | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| summary | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| table_calc | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| table_fact | 1 | 100.0% | 100.0% | 1.000 | 1.00 |
| version | 1 | 100.0% | 100.0% | 1.000 | 1.00 |

## Misses (no expected source in the top 5)

| id | category | question | first rank | top 3 retrieved |
|---|---|---|---:|---|

## Threshold calibration

Top rerank score per question: answerable (min 0.562, median 0.913) vs must-refuse (max 0.026, median 0.013).

| must-refuse question | category | top score | top hit |
|---|---|---:|---|
| q170 ما الحد الأعلى لراتب المرتبة B؟ | permission | 0.026 | hr/staff_directory.xlsx |
| q180 ما نسبة خصم الموظفين لدى نادي اللياقة؟ | unanswerable | 0.000 | hr/leave_policy_v2.docx |

## Latency per stage (ms)

| stage | p50 | p95 | max |
|---|---:|---:|---:|
| translate | 14487 | 58026 | 99571 |
| embed | 107 | 149 | 2095 |
| qdrant | 8 | 10 | 10 |
| rerank | 14387 | 21150 | 21626 |
| expand | 4 | 5 | 10 |
| total | 29580 | 73363 | 119416 |

Dev CPU (4 cores), uncontended unless noted. Translation latency comes from the hosted free-tier model (reasoning always on) and is cached on re-runs; production translates with the local LLM.

## LLM usage

```
{
 "llm_calls": 12,
 "llm_retries": 15,
 "llm_prompt_tokens": 824,
 "llm_completion_tokens": 143,
 "llm_cache_hits": 1
}
```

