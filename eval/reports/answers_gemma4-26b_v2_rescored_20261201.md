# Answer evaluation: gemma4-26b_v2_rescored

Generated 2026-12-01T06:42:25.959815+00:00. Model **generativelanguage.googleapis.com:gemma-4-26b-a4b-it** (provider: gemini-api-free-tier; precision: provider-default (full precision)). Faithfulness judge: generativelanguage.googleapis.com:gemma-4-31b-it. Retrieval: bge-m3 + BM25 + RRF + bge-reranker-v2-m3 (local CPU).

**Re-scored** 2026-12-01 from `answers_gemma4-26b_v2_20261201.json` with the current dataset labels and grader; answers were not regenerated. Verdicts changed: q080: False -> True, q100: False -> True, q186: False -> True.

## Summary

| metric | value |
|---|---:|
| accuracy (all questions) | 96.6% |
| accuracy (answerable) | 96.1% |
| correct "not found" | 100.0% |
| false refusals (answerable answered "not found") | 2 |
| language match (target ≥ 98%) | 99.2% |
| faithfulness (judge: supported claims; 89/100 answers judged) | 99.5% |
| numbers in answers found in sources | 99.4% |
| citation correct (file) | 99.0% |
| citation correct (file + location) | 96.0% |
| invalid citation markers | 0 |
| conflicting sources: both values + both cited | 100.0% |
| **permission leaks** | **0** |
| latency p50 (s, free-tier API) | 29.4 |

## Per category

| category | n | correct | language match | citation (file) | route as expected |
|---|---:|---:|---:|---:|---:|
| chitchat | 2 | 100.0% (2/2) | 100.0% (2/2) | n/a | 2/2 |
| compare | 6 | 83.3% (5/6) | 100.0% (6/6) | 83.3% (5/6) | 6/6 |
| conflicting_sources | 6 | 100.0% (6/6) | 100.0% (6/6) | 100.0% (6/6) | 6/6 |
| cross_lingual | 13 | 92.3% (12/13) | 100.0% (13/13) | 100.0% (13/13) | 12/13 |
| fact | 22 | 100.0% (22/22) | 100.0% (22/22) | 100.0% (22/22) | 22/22 |
| follow_up | 8 | 87.5% (7/8) | 87.5% (7/8) | 87.5% (7/8) | 7/8 |
| metadata | 4 | 100.0% (4/4) | 100.0% (4/4) | 100.0% (4/4) | 4/4 |
| ocr_image | 11 | 90.9% (10/11) | 100.0% (11/11) | 90.9% (10/11) | 8/11 |
| permission | 6 | 100.0% (6/6) | 100.0% (6/6) | n/a | 3/6 |
| summary | 5 | 100.0% (5/5) | 100.0% (5/5) | 100.0% (5/5) | 5/5 |
| table_calc | 11 | 100.0% (11/11) | 100.0% (11/11) | 100.0% (11/11) | 10/11 |
| table_fact | 12 | 100.0% (12/12) | 100.0% (12/12) | 100.0% (12/12) | 7/12 |
| unanswerable | 8 | 100.0% (8/8) | 100.0% (8/8) | n/a | 8/8 |
| version | 5 | 100.0% (5/5) | 100.0% (5/5) | 100.0% (5/5) | 5/5 |

## Incorrect answers

* **q093** (ocr_image, route table_calc): كم عدد الإصابات المضيعة للوقت في عام 2025؟
  * answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.
* **q128** (cross_lingual, route fact): Who does the HSE department report to in the org chart?
  * answer: The provided documents do not state who the HSE (Health, Safety and Environment) department reports to in the org chart. [1][2]
* **q134** (compare, route compare): قارن بين ساعات العمل في رمضان وساعات الدوام الرسمي المعتادة.
  * answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.
* **q157** (follow_up, route fact): وكم كانت في عام 2023؟
  * answer: 

## LLM usage

```
{
 "llm_cache_hits": 49,
 "llm_calls": 11,
 "llm_retries": 53,
 "llm_prompt_tokens": 5755,
 "llm_completion_tokens": 105,
 "llm_failures": 6,
 "llm_skipped_breaker_open": 5
}
```

