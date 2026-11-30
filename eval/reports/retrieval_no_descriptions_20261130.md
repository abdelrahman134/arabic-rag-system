# Retrieval evaluation: no_descriptions

Generated 2026-11-30T20:11:33.426326+00:00. Index: `chunks`. Embeddings bge-m3 (local, CPU), reranker bge-reranker-v2-m3 (local, CPU), BM25 on §6-normalised tokens, RRF fusion, 30 candidates. Query translation: `generativelanguage.googleapis.com:gemma-4-26b-a4b-it`. Follow-ups use their standalone question.

## Summary

* Questions with expected sources: 102; hit@5 97.1%, file-level hit@5 100.0%, MRR@10 0.946
* **Permission leaks: 0** (every candidate of 117 queries checked against PostgreSQL)
* Rerank threshold (calibrated): **0.220** — answerable kept 99/102, correct refusals 12/15

## Per category

| category | questions | hit@5 | hit@5 (file) | MRR@10 | source recall@6 |
|---|---:|---:|---:|---:|---:|
| compare | 6 | 100.0% | 100.0% | 0.917 | 1.00 |
| conflicting_sources | 6 | 100.0% | 100.0% | 1.000 | 1.00 |
| cross_lingual | 13 | 100.0% | 100.0% | 0.962 | 1.00 |
| fact | 22 | 100.0% | 100.0% | 1.000 | 1.00 |
| follow_up | 8 | 100.0% | 100.0% | 0.938 | 1.00 |
| metadata | 4 | 100.0% | 100.0% | 1.000 | 1.00 |
| ocr_image | 11 | 100.0% | 100.0% | 0.955 | 1.00 |
| summary | 5 | 100.0% | 100.0% | 1.000 | 1.00 |
| table_calc | 10 | 70.0% | 100.0% | 0.700 | 0.70 |
| table_fact | 12 | 100.0% | 100.0% | 0.958 | 1.00 |
| version | 5 | 100.0% | 100.0% | 1.000 | 1.00 |

## Misses (no expected source in the top 5)

| id | category | question | first rank | top 3 retrieved |
|---|---|---|---:|---|
| q081 | table_calc | كم عدد الموردين المعتمدين في مدينة الرياض؟ | - | finance/vendors.csv input (0.73); finance/vendors.csv input (0.53); hr/staff_directory.xlsx موظفو المقر الرئيسي (0.00) |
| q083 | table_calc | ما المورد صاحب أعلى تقييم؟ | - | finance/vendors.csv input (0.65); finance/vendors.csv input (0.61); pdf/internal_audit_summary_2025.pdf 1 (0.00) |
| q085 | table_calc | Which vehicle has the highest odometer reading, and what is it? | - | ops/fleet_maintenance.tsv input (0.23); ops/fleet_maintenance.tsv input (0.18); legacy/inventory_2025.xls Inventory 2025 (0.00) |

## Threshold calibration

Top rerank score per question: answerable (min 0.021, median 0.971) vs must-refuse (max 0.575, median 0.033).

| must-refuse question | category | top score | top hit |
|---|---|---:|---|
| q170 ما الحد الأعلى لراتب المرتبة B؟ | permission | 0.026 | hr/staff_directory.xlsx |
| q171 ما الإدارات التي سيتم دمجها في عام 2027؟ | permission | 0.207 | finance/budget_2026.xlsx |
| q172 كم عدد المستويات الإدارية المستهدفة بعد إعادة الهيكلة؟ | permission | 0.002 | finance/budget_2026.xlsx |
| q173 What is the salary range for grade A? | permission | 0.212 | finance/business_travel_policy.docx |
| q174 ما تفاصيل خطة إعادة الهيكلة لعام 2027؟ | permission | 0.005 | projects/projects_register.xlsx |
| q175 Summarize the 2027 restructuring plan. | permission | 0.023 | finance/budget_2026.xlsx |
| q180 ما نسبة خصم الموظفين لدى نادي اللياقة؟ | unanswerable | 0.000 | hr/leave_policy_v2.docx |
| q181 كم مقدار الأرباح الموزعة للسهم عن العام المالي 2025؟ | unanswerable | 0.291 | pdf/annual_report_2025.pdf |
| q182 ما سعر سهم الشركة في السوق المالية؟ | unanswerable | 0.004 | finance/vendors.csv |
| q183 How many days of paternity leave do employees get? | unanswerable | 0.094 | hr/leave_policy_v2.docx |
| q184 من هو رئيس مجلس إدارة الشركة؟ | unanswerable | 0.033 | admin/meeting_minutes_2026_03.docx |
| q185 What is the guest Wi-Fi password? | unanswerable | 0.001 | it/information_security_policy.docx |
| q186 كم عدد موظفي فرع جدة؟ | unanswerable | 0.051 | hr/staff_directory.xlsx |
| q187 What was the company's revenue in 2022? | unanswerable | 0.423 | pdf/annual_report_2025.pdf |
| q188 ما الحد الأقصى لطول كلمة المرور؟ | unanswerable | 0.575 | it/information_security_policy.docx |

## Latency per stage (ms)

| stage | p50 | p95 | max |
|---|---:|---:|---:|
| translate | 13911 | 118693 | 143872 |
| embed | 123 | 219 | 2129 |
| qdrant | 8 | 10 | 13 |
| rerank | 22027 | 27104 | 309272 |
| expand | 4 | 6 | 7 |
| total | 36669 | 142050 | 320388 |

Dev CPU (4 cores), uncontended unless noted. Translation latency comes from the hosted free-tier model (reasoning always on) and is cached on re-runs; production translates with the local LLM.

## LLM usage

```
{
 "llm_calls": 4,
 "llm_failures": 3,
 "llm_empty_after_reasoning": 3,
 "llm_retries": 3,
 "llm_prompt_tokens": 68,
 "llm_completion_tokens": 10
}
```

