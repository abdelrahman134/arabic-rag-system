# Answer evaluation: gemma4-26b_rescored

Generated 2026-12-01T01:20:05.518969+00:00. Model **generativelanguage.googleapis.com:gemma-4-26b-a4b-it** (provider: gemini-api-free-tier; precision: provider-default (full precision)). Faithfulness judge: generativelanguage.googleapis.com:gemma-4-31b-it. Retrieval: bge-m3 + BM25 + RRF + bge-reranker-v2-m3 (local CPU).

**Re-scored** 2026-12-01 from `answers_gemma4-26b_20261201.json` with the current dataset labels and grader; answers were not regenerated. Verdicts changed: q080: False -> True, q186: False -> True.

## Summary

| metric | value |
|---|---:|
| accuracy (all questions) | 87.4% |
| accuracy (answerable) | 85.4% |
| correct "not found" | 100.0% |
| false refusals (answerable answered "not found") | 8 |
| language match (target ≥ 98%) | 98.3% |
| faithfulness (judge: supported claims; 50/93 answers judged) | 100.0% |
| numbers in answers found in sources | 97.3% |
| citation correct (file) | 95.8% |
| citation correct (file + location) | 92.6% |
| invalid citation markers | 0 |
| conflicting sources: both values + both cited | 83.3% |
| **permission leaks** | **0** |
| latency p50 (s, free-tier API) | 42.7 |

## Per category

| category | n | correct | language match | citation (file) | route as expected |
|---|---:|---:|---:|---:|---:|
| chitchat | 2 | 100.0% (2/2) | 100.0% (2/2) | n/a | 2/2 |
| compare | 6 | 50.0% (3/6) | 100.0% (6/6) | 50.0% (3/6) | 6/6 |
| conflicting_sources | 6 | 83.3% (5/6) | 100.0% (6/6) | 100.0% (6/6) | 6/6 |
| cross_lingual | 13 | 76.9% (10/13) | 100.0% (13/13) | 76.9% (10/13) | 12/13 |
| fact | 22 | 95.5% (21/22) | 95.5% (21/22) | 95.5% (21/22) | 22/22 |
| follow_up | 8 | 87.5% (7/8) | 87.5% (7/8) | 87.5% (7/8) | 7/8 |
| metadata | 4 | 75.0% (3/4) | 100.0% (4/4) | 75.0% (3/4) | 4/4 |
| ocr_image | 11 | 72.7% (8/11) | 100.0% (11/11) | 72.7% (8/11) | 8/11 |
| permission | 6 | 100.0% (6/6) | 100.0% (6/6) | n/a | 3/6 |
| summary | 5 | 100.0% (5/5) | 100.0% (5/5) | 100.0% (5/5) | 5/5 |
| table_calc | 11 | 81.8% (9/11) | 100.0% (11/11) | 100.0% (11/11) | 10/11 |
| table_fact | 12 | 100.0% (12/12) | 100.0% (12/12) | 100.0% (12/12) | 7/12 |
| unanswerable | 8 | 100.0% (8/8) | 100.0% (8/8) | n/a | 8/8 |
| version | 5 | 100.0% (5/5) | 100.0% (5/5) | 100.0% (5/5) | 5/5 |

## Incorrect answers

* **q012** (fact, route fact): ما مدة الاحتفاظ بالسجلات المالية؟
  * answer: 
* **q073** (table_calc, route table_calc): من أقدم موظف في دليل موظفي المقر الرئيسي من حيث تاريخ التعيين؟
  * answer: أقدم موظف هو دانة الحربي [1].
* **q077** (table_calc, route table_calc): أي إدارة تجاوز إنفاقها الفعلي الميزانية المخططة بأكبر مبلغ في الربع الأول من 2026؟
  * answer: إدارة تقنية المعلومات هي الإدارة التي تجاوز إنفاقها الفعلي الميزانية المخططة بأكبر مبلغ في الربع الأول من 2026 [1].
* **q092** (ocr_image, route table_calc): كم عدد الحوادث المسجلة خلال عام 2025؟
  * answer: عدد الحوادث المسجلة خلال عام 2025 هو 2025 [1].
* **q093** (ocr_image, route table_calc): كم عدد الإصابات المضيعة للوقت في عام 2025؟
  * answer: عدد الإصابات المضيعة للوقت في عام 2025 هو 2025 [1].
* **q100** (ocr_image, route table_calc->fact): كم عدد الحوادث المسجلة في الربع الثالث من عام 2025؟
  * answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.
* **q111** (cross_lingual, route fact): متى تكون المصادقة متعددة العوامل إلزامية؟
  * answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.
* **q113** (cross_lingual, route fact): ما البدل اليومي لموظفي المرتبة A أثناء السفر؟
  * answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.
* **q128** (cross_lingual, route fact): Who does the HSE department report to in the org chart?
  * answer: This information was not found in the available documents.
* **q131** (compare, route compare): قارن بين حد الشراء المباشر وقيمة عقد التوريد C-2026-118. هل كان يمكن شراؤه مباشرة؟
  * answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.
* **q134** (compare, route compare): قارن بين ساعات العمل في رمضان وساعات الدوام الرسمي المعتادة.
  * answer: لم يتم العثور على هذه المعلومة في المستندات المتاحة.
* **q135** (compare, route compare): Compare the audit remediation deadline with the Project Falcon go-live date. Which comes first?
  * answer: This information was not found in the available documents.
* **q157** (follow_up, route fact): وكم كانت في عام 2023؟
  * answer: 
* **q191** (metadata, route metadata): Which documents mention Project Falcon?
  * answer: This information was not found in the available documents.
* **q205** (conflicting_sources, route fact): كم مدة الاحتفاظ بالبريد الإلكتروني؟
  * answer: يتم الاحتفاظ بالبريد الإلكتروني (Email) لمدة سنتين ثم يتم حذفه تلقائياً [1].

## LLM usage

```
{
 "llm_cache_hits": 70,
 "not_found_without_llm": 12,
 "llm_calls": 116,
 "llm_prompt_tokens": 39807,
 "llm_completion_tokens": 3333,
 "llm_retries": 131,
 "llm_failures": 5,
 "llm_empty_after_reasoning": 3,
 "sql_fallback_to_fact": 1
}
```

