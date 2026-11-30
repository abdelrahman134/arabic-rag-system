# Retrieval evaluation: with_descriptions_rrf

Generated 2026-11-30T21:18:37.252714+00:00. Index: `chunks_desc`. Embeddings bge-m3 (local, CPU), reranker bge-reranker-v2-m3 (local, CPU), BM25 on §6-normalised tokens, RRF fusion, 30 candidates. Query translation: `generativelanguage.googleapis.com:gemma-4-26b-a4b-it`. Follow-ups use their standalone question. **Reranker off: ranks are the RRF fusion order (first stage only); the threshold below is not meaningful.**

## Summary

* Questions with expected sources: 102; hit@5 97.1%, file-level hit@5 100.0%, MRR@10 0.903
* **Permission leaks: 0** (every candidate of 117 queries checked against PostgreSQL)
* Rerank threshold (calibrated): **0.000** — answerable kept 102/102, correct refusals 0/15

## Per category

| category | questions | hit@5 | hit@5 (file) | MRR@10 | source recall@6 |
|---|---:|---:|---:|---:|---:|
| compare | 6 | 100.0% | 100.0% | 0.792 | 0.83 |
| conflicting_sources | 6 | 100.0% | 100.0% | 1.000 | 0.83 |
| cross_lingual | 13 | 100.0% | 100.0% | 0.887 | 1.00 |
| fact | 22 | 100.0% | 100.0% | 0.932 | 1.00 |
| follow_up | 8 | 100.0% | 100.0% | 0.900 | 1.00 |
| metadata | 4 | 100.0% | 100.0% | 1.000 | 1.00 |
| ocr_image | 11 | 100.0% | 100.0% | 1.000 | 1.00 |
| summary | 5 | 100.0% | 100.0% | 0.867 | 1.00 |
| table_calc | 10 | 70.0% | 100.0% | 0.700 | 0.70 |
| table_fact | 12 | 100.0% | 100.0% | 0.903 | 1.00 |
| version | 5 | 100.0% | 100.0% | 1.000 | 1.00 |

## Misses (no expected source in the top 5)

| id | category | question | first rank | top 3 retrieved |
|---|---|---|---:|---|
| q081 | table_calc | كم عدد الموردين المعتمدين في مدينة الرياض؟ | - | finance/vendors.csv input (0.00); finance/vendors.csv input (0.00); text/onboarding_guide.md  (0.00) |
| q083 | table_calc | ما المورد صاحب أعلى تقييم؟ | - | finance/vendors.csv input (0.00); finance/vendors.csv input (0.00); pdf/internal_audit_summary_2025.pdf 1 (0.00) |
| q085 | table_calc | Which vehicle has the highest odometer reading, and what is it? | - | ops/fleet_maintenance.tsv input (0.00); ops/fleet_maintenance.tsv input (0.00); pdf/internal_audit_summary_2025.pdf 1 (0.00) |

## Threshold calibration

Top rerank score per question: answerable (min 0.000, median 0.000) vs must-refuse (max 0.000, median 0.000).

| must-refuse question | category | top score | top hit |
|---|---|---:|---|
| q170 ما الحد الأعلى لراتب المرتبة B؟ | permission | 0.000 | finance/business_travel_policy.docx |
| q171 ما الإدارات التي سيتم دمجها في عام 2027؟ | permission | 0.000 | presentations/it_roadmap_2026.pptx |
| q172 كم عدد المستويات الإدارية المستهدفة بعد إعادة الهيكلة؟ | permission | 0.000 | hr/hr_newsletter_q4_2025.docx |
| q173 What is the salary range for grade A? | permission | 0.000 | finance/business_travel_policy.docx |
| q174 ما تفاصيل خطة إعادة الهيكلة لعام 2027؟ | permission | 0.000 | finance/budget_2026.xlsx |
| q175 Summarize the 2027 restructuring plan. | permission | 0.000 | projects/projects_register.xlsx |
| q180 ما نسبة خصم الموظفين لدى نادي اللياقة؟ | unanswerable | 0.000 | text/onboarding_guide.md |
| q181 كم مقدار الأرباح الموزعة للسهم عن العام المالي 2025؟ | unanswerable | 0.000 | pdf/annual_report_2025.pdf |
| q182 ما سعر سهم الشركة في السوق المالية؟ | unanswerable | 0.000 | it/information_security_policy.docx |
| q183 How many days of paternity leave do employees get? | unanswerable | 0.000 | hr/leave_policy_v2.docx |
| q184 من هو رئيس مجلس إدارة الشركة؟ | unanswerable | 0.000 | pdf/annual_report_2025.pdf |
| q185 What is the guest Wi-Fi password? | unanswerable | 0.000 | presentations/it_roadmap_2026.pptx |
| q186 كم عدد موظفي فرع جدة؟ | unanswerable | 0.000 | admin/jeddah_branch_announcement.docx |
| q187 What was the company's revenue in 2022? | unanswerable | 0.000 | pdf/annual_report_2025.pdf |
| q188 ما الحد الأقصى لطول كلمة المرور؟ | unanswerable | 0.000 | it/information_security_policy.docx |

## Latency per stage (ms)

| stage | p50 | p95 | max |
|---|---:|---:|---:|
| translate | 2 | 3 | 43720 |
| embed | 114 | 163 | 2235 |
| qdrant | 6 | 9 | 11 |
| rerank | 0 | 0 | 0 |
| expand | 4 | 5 | 303 |
| total | 127 | 217 | 43845 |

Dev CPU (4 cores), uncontended unless noted. Translation latency comes from the hosted free-tier model (reasoning always on) and is cached on re-runs; production translates with the local LLM.

## LLM usage

```
{
 "llm_cache_hits": 114,
 "llm_calls": 3,
 "llm_retries": 4,
 "llm_failures": 3,
 "llm_empty_after_reasoning": 3
}
```

