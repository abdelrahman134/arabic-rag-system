# Answer evaluation: smoke_gemma4-26b

Generated 2026-11-30T22:01:31.165859+00:00. Model **generativelanguage.googleapis.com:gemma-4-26b-a4b-it** (provider: gemini-api-free-tier; precision: provider-default (full precision)). Faithfulness judge: generativelanguage.googleapis.com:gemma-4-31b-it. Retrieval: bge-m3 + BM25 + RRF + bge-reranker-v2-m3 (local CPU).

## Summary

| metric | value |
|---|---:|
| accuracy (all questions) | 100.0% |
| accuracy (answerable) | 100.0% |
| correct "not found" | 100.0% |
| false refusals (answerable answered "not found") | 0 |
| language match (target ≥ 98%) | 100.0% |
| faithfulness (judge: supported claims) | 100.0% |
| numbers in answers found in sources | 100.0% |
| citation correct (file) | 100.0% |
| citation correct (file + location) | 100.0% |
| invalid citation markers | 0 |
| conflicting sources: both values + both cited | 100.0% |
| **permission leaks** | **0** |
| latency p50 (s, free-tier API) | 33.8 |

## Per category

| category | n | correct | language match | citation (file) | route as expected |
|---|---:|---:|---:|---:|---:|
| chitchat | 1 | 100.0% (1/1) | 100.0% (1/1) | n/a | 1/1 |
| compare | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| conflicting_sources | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| cross_lingual | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| fact | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| follow_up | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| metadata | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| ocr_image | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| permission | 1 | 100.0% (1/1) | 100.0% (1/1) | n/a | 0/1 |
| summary | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| table_calc | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| table_fact | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |
| unanswerable | 1 | 100.0% (1/1) | 100.0% (1/1) | n/a | 1/1 |
| version | 1 | 100.0% (1/1) | 100.0% (1/1) | 100.0% (1/1) | 1/1 |

## Incorrect answers


## LLM usage

```
{
 "llm_cache_hits": 2,
 "llm_calls": 2,
 "llm_retries": 3,
 "llm_prompt_tokens": 3944,
 "llm_completion_tokens": 198
}
```

