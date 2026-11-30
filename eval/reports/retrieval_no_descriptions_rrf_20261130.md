# Retrieval evaluation: no_descriptions_rrf

Generated 2026-11-30T21:16:07.985709+00:00. Index: `chunks`. Embeddings bge-m3 (local, CPU), reranker bge-reranker-v2-m3 (local, CPU), BM25 on §6-normalised tokens, RRF fusion, 30 candidates. Query translation: `generativelanguage.googleapis.com:gemma-4-26b-a4b-it`. Follow-ups use their standalone question. **Reranker off: ranks are the RRF fusion order (first stage only); the threshold below is not meaningful.**

## Summary

* Questions with expected sources: 102; hit@5 95.1%, file-level hit@5 99.0%, MRR@10 0.892
* **Permission leaks: 0** (every candidate of 117 queries checked against PostgreSQL)
* Rerank threshold (calibrated): **0.000** — answerable kept 102/102, correct refusals 0/15

## Per category

| category | questions | hit@5 | hit@5 (file) | MRR@10 | source recall@6 |
|---|---:|---:|---:|---:|---:|
| compare | 6 | 83.3% | 100.0% | 0.750 | 0.75 |
| conflicting_sources | 6 | 100.0% | 100.0% | 1.000 | 0.92 |
| cross_lingual | 13 | 92.3% | 92.3% | 0.846 | 1.00 |
| fact | 22 | 100.0% | 100.0% | 0.909 | 1.00 |
| follow_up | 8 | 100.0% | 100.0% | 0.906 | 1.00 |
| metadata | 4 | 100.0% | 100.0% | 1.000 | 0.88 |
| ocr_image | 11 | 100.0% | 100.0% | 0.955 | 1.00 |
| summary | 5 | 100.0% | 100.0% | 1.000 | 1.00 |
| table_calc | 10 | 70.0% | 100.0% | 0.700 | 0.70 |
| table_fact | 12 | 100.0% | 100.0% | 0.896 | 1.00 |
| version | 5 | 100.0% | 100.0% | 1.000 | 1.00 |

## Misses (no expected source in the top 5)

| id | category | question | first rank | top 3 retrieved |
|---|---|---|---:|---|
| q081 | table_calc | كم عدد الموردين المعتمدين في مدينة الرياض؟ | - | finance/vendors.csv input (0.00); finance/vendors.csv input (0.00); finance/budget_2026.xlsx Notes (0.00) |
| q083 | table_calc | ما المورد صاحب أعلى تقييم؟ | - | finance/vendors.csv input (0.00); pdf/internal_audit_summary_2025.pdf 1 (0.00); finance/vendors.csv input (0.00) |
| q085 | table_calc | Which vehicle has the highest odometer reading, and what is it? | - | ops/fleet_maintenance.tsv input (0.00); ops/fleet_maintenance.tsv input (0.00); it/information_security_policy.docx 1 (0.00) |
| q122 | cross_lingual | What was the revenue in Q1 2026 according to the quarterly review? | 6 | pdf/finance_flash_report_q1_2026.pdf 1 (0.00); presentations/it_roadmap_2026.pptx 4 (0.00); presentations/strategy_2026.pptx 6 (0.00) |
| q132 | compare | قارن بين مستهدف الإيرادات لعام 2026 والإيرادات الفعلية لعام 2025 حسب ا | - | presentations/strategy_2026.pptx 6 (0.00); pdf/finance_flash_report_q1_2026.pdf 1 (0.00); pdf/annual_report_2025.pdf 1 (0.00) |

## Threshold calibration

Top rerank score per question: answerable (min 0.000, median 0.000) vs must-refuse (max 0.000, median 0.000).

| must-refuse question | category | top score | top hit |
|---|---|---:|---|
| q170 ما الحد الأعلى لراتب المرتبة B؟ | permission | 0.000 | finance/business_travel_policy.docx |
| q171 ما الإدارات التي سيتم دمجها في عام 2027؟ | permission | 0.000 | presentations/it_roadmap_2026.pptx |
| q172 كم عدد المستويات الإدارية المستهدفة بعد إعادة الهيكلة؟ | permission | 0.000 | it/information_security_policy.docx |
| q173 What is the salary range for grade A? | permission | 0.000 | finance/business_travel_policy.docx |
| q174 ما تفاصيل خطة إعادة الهيكلة لعام 2027؟ | permission | 0.000 | pdf/internal_audit_summary_2025.pdf |
| q175 Summarize the 2027 restructuring plan. | permission | 0.000 | projects/projects_register.xlsx |
| q180 ما نسبة خصم الموظفين لدى نادي اللياقة؟ | unanswerable | 0.000 | text/no_smoking_notice_iso8859-6.txt |
| q181 كم مقدار الأرباح الموزعة للسهم عن العام المالي 2025؟ | unanswerable | 0.000 | pdf/annual_report_2025.pdf |
| q182 ما سعر سهم الشركة في السوق المالية؟ | unanswerable | 0.000 | it/information_security_policy.docx |
| q183 How many days of paternity leave do employees get? | unanswerable | 0.000 | hr/leave_policy_v2.docx |
| q184 من هو رئيس مجلس إدارة الشركة؟ | unanswerable | 0.000 | images/org_chart.png |
| q185 What is the guest Wi-Fi password? | unanswerable | 0.000 | presentations/it_roadmap_2026.pptx |
| q186 كم عدد موظفي فرع جدة؟ | unanswerable | 0.000 | admin/jeddah_branch_announcement.docx |
| q187 What was the company's revenue in 2022? | unanswerable | 0.000 | pdf/annual_report_2025.pdf |
| q188 ما الحد الأقصى لطول كلمة المرور؟ | unanswerable | 0.000 | it/information_security_policy.docx |

## Latency per stage (ms)

| stage | p50 | p95 | max |
|---|---:|---:|---:|
| translate | 2 | 4 | 101306 |
| embed | 111 | 165 | 2090 |
| qdrant | 6 | 9 | 11 |
| rerank | 0 | 0 | 0 |
| expand | 4 | 5 | 306 |
| total | 124 | 211 | 101489 |

Dev CPU (4 cores), uncontended unless noted. Translation latency comes from the hosted free-tier model (reasoning always on) and is cached on re-runs; production translates with the local LLM.

## LLM usage

```
{
 "llm_cache_hits": 114,
 "llm_calls": 3,
 "llm_retries": 6,
 "llm_failures": 3,
 "llm_empty_after_reasoning": 3
}
```

