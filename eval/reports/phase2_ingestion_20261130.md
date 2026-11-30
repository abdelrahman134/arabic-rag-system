# Phase 2 ingestion report (synthetic corpus)

Generated 2026-11-30T12:26:53.668261+00:00. Hardware: dev CPU (4 cores, 15 GB RAM); see docs/GPU_REMEASURE.md.

## 1. Status per file

50 files: ready 47, failed 3
Matches expectation (needs_review counts only when justified below): 50/50

| file | expected | actual | units | review units | chunks | tables | reason |
|---|---|---|---:|---:|---:|---:|---|
| admin/jeddah_branch_announcement.docx | ready | **ready** | 1 | 0 | 1 | 0 |  |
| admin/meeting_minutes_2026_03.docx | ready | **ready** | 1 | 0 | 1 | 0 |  |
| admin/memo_it_relocation_bilingual.docx | ready | **ready** | 1 | 0 | 1 | 0 |  |
| finance/budget_2026.xlsx | ready | **ready** | 3 | 0 | 6 | 2 |  |
| finance/business_travel_policy.docx | ready | **ready** | 4 | 0 | 5 | 1 |  |
| finance/vendors.csv | ready | **ready** | 1 | 0 | 2 | 1 |  |
| hr/hr_newsletter_q4_2025.docx | ready | **ready** | 1 | 0 | 1 | 0 |  |
| hr/leave_policy_v1.docx | ready | **ready** | 5 | 0 | 5 | 1 |  |
| hr/leave_policy_v2.docx | ready | **ready** | 6 | 0 | 6 | 1 |  |
| hr/salary_scale_confidential.xlsx | ready | **ready** | 1 | 0 | 1 | 1 |  |
| hr/staff_directory.xlsx | ready | **ready** | 1 | 0 | 9 | 1 |  |
| hr/training_program_2026.docx | ready | **ready** | 3 | 0 | 3 | 0 |  |
| images/email_maintenance_notice.png | ready | **ready** | 1 | 0 | 1 | 0 |  |
| images/incidents_by_quarter_2025.png | ready | **ready** | 1 | 0 | 1 | 0 |  |
| images/org_chart.png | ready | **ready** | 1 | 0 | 1 | 0 |  |
| images/receipt_88123.jpg | ready | **ready** | 1 | 0 | 1 | 0 |  |
| images/whiteboard_sprint14.tiff | ready | **ready** | 1 | 0 | 1 | 0 |  |
| it/information_security_policy.docx | ready | **ready** | 6 | 0 | 6 | 0 |  |
| legacy/archive_policy.doc | ready | **ready** | 2 | 0 | 2 | 0 |  |
| legacy/inventory_2025.xls | ready | **ready** | 1 | 0 | 2 | 1 |  |
| legacy/q1_2026_review.ppt | ready | **ready** | 2 | 0 | 2 | 0 |  |
| legacy/ramadan_hours_announcement.rtf | ready | **ready** | 1 | 0 | 1 | 0 |  |
| legacy/vehicle_policy.odt | ready | **ready** | 2 | 0 | 2 | 0 |  |
| misc/firmware_dump.bin | failed | **failed** | 0 | 0 | 0 | 0 | unsupported format .bin: not text, and LibreOffice could not convert it |
| misc/offsite_planning.yaml | ready | **ready** | 1 | 0 | 1 | 0 |  |
| ops/fleet_maintenance.tsv | ready | **ready** | 1 | 0 | 2 | 1 |  |
| pdf/annual_report_2025.pdf | ready | **ready** | 4 | 0 | 5 | 1 |  |
| pdf/board_resolution_protected.pdf | failed | **failed** | 0 | 0 | 0 | 0 | password-protected PDF (no password provided) |
| pdf/corrupted_report.pdf | failed | **failed** | 0 | 0 | 0 | 0 | corrupted or not a PDF |
| pdf/finance_flash_report_q1_2026.pdf | ready | **ready** | 1 | 0 | 1 | 0 |  |
| pdf/internal_audit_summary_2025.pdf | ready | **ready** | 2 | 0 | 2 | 0 |  |
| pdf/legacy_encoded_circular_2019.pdf | ready | **ready** | 1 | 0 | 1 | 0 |  |
| pdf/research_brief_two_column.pdf | ready | **ready** | 2 | 0 | 3 | 0 |  |
| pdf/restricted/restructuring_plan_2027.pdf | ready | **ready** | 2 | 0 | 2 | 0 |  |
| pdf/safety_report_2025_scanned.pdf | ready | **ready** | 2 | 0 | 2 | 0 |  |
| pdf/supply_contract_C-2026-118.pdf | ready | **ready** | 1 | 0 | 1 | 0 |  |
| presentations/it_roadmap_2026.pptx | ready | **ready** | 4 | 0 | 4 | 0 |  |
| presentations/projects_status_q1_2026.pptx | ready | **ready** | 3 | 0 | 3 | 1 |  |
| presentations/strategy_2026.pptx | ready | **ready** | 7 | 0 | 7 | 2 |  |
| procurement/procurement_procedure.docx | ready | **ready** | 5 | 0 | 7 | 1 |  |
| projects/projects_register.xlsx | ready | **ready** | 2 | 0 | 5 | 2 |  |
| text/backup_service.log | ready | **ready** | 1 | 0 | 1 | 0 |  |
| text/departments.json | ready | **ready** | 1 | 0 | 2 | 1 |  |
| text/evacuation_notes_utf16.txt | ready | **ready** | 1 | 0 | 1 | 0 |  |
| text/intranet_news.html | ready | **ready** | 3 | 0 | 3 | 0 |  |
| text/it_helpdesk_faq.txt | ready | **ready** | 1 | 0 | 1 | 0 |  |
| text/mail_system_config.xml | ready | **ready** | 1 | 0 | 1 | 0 |  |
| text/no_smoking_notice_iso8859-6.txt | ready | **ready** | 1 | 0 | 1 | 0 |  |
| text/onboarding_guide.md | ready | **ready** | 4 | 0 | 4 | 1 |  |
| text/parking_circular_2019_cp1256.txt | ready | **ready** | 1 | 0 | 1 | 0 |  |

## 2. Extraction accuracy (CER/WER against ground truth)

Strict CER keeps diacritics, digits and punctuation; normalised CER applies the §6 search normalisation. Vision descriptions are excluded from CER (free text). CER is weighted by reference characters; WER and recall are per-unit means. CER/WER are order-sensitive: for charts, org charts and tables drawn as images there is no single correct reading order, so the order-insensitive word recall is the better signal there. JSON/XML are compared on leaf values (ingestion flattens them to `path: value` lines by design).

### By file type

| type | units | CER | CER norm | WER | word recall |
|---|---:|---:|---:|---:|---:|
| doc | 2 | 0.000 | 0.000 | 0.000 | 1.000 |
| docx | 29 | 0.025 | 0.024 | 0.026 | 0.996 |
| html | 1 | 0.127 | 0.128 | 0.108 | 0.892 |
| jpg | 1 | 0.089 | 0.089 | 0.091 | 0.909 |
| json | 1 | 0.123 | 0.123 | 0.100 | 1.000 |
| log | 1 | 0.000 | 0.000 | 0.000 | 1.000 |
| md | 1 | 0.000 | 0.000 | 0.000 | 1.000 |
| odt | 2 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf | 15 | 0.166 | 0.162 | 0.107 | 0.988 |
| png | 3 | 0.061 | 0.059 | 0.185 | 0.981 |
| ppt | 2 | 0.000 | 0.000 | 0.000 | 1.000 |
| pptx | 14 | 0.055 | 0.056 | 0.121 | 0.995 |
| rtf | 1 | 0.000 | 0.000 | 0.000 | 1.000 |
| tiff | 1 | 0.064 | 0.064 | 0.200 | 1.000 |
| txt | 4 | 0.000 | 0.000 | 0.000 | 1.000 |
| xml | 1 | 0.000 | 0.000 | 0.000 | 1.000 |
| yaml | 1 | 0.000 | 0.000 | 0.000 | 1.000 |

### By extraction path actually used

| path | units | CER | CER norm | WER | word recall |
|---|---:|---:|---:|---:|---:|
| direct | 71 | 0.063 | 0.062 | 0.052 | 0.994 |
| ocr | 9 | 0.065 | 0.065 | 0.158 | 0.976 |

### Every attempt on the same units (path comparison)

All attempts are stored, chosen or not, so each extractor is scored on the same units. CER is shown only where the attempt covers the same text as the truth (whole-unit attempts, or OCR of an image that *is* the unit). OCR of one image inside a larger unit is scored by word precision (share of OCR words that are in the unit truth: misreads and hallucinations lower it). Vision output is a description, scored only by recall of truth words.

| attempt | engine | scope | units | CER | CER norm | word recall | word precision | mean s | chosen |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| direct | direct+repair | unit | 3 | 0.326 | 0.320 | 0.906 | 0.937 | 0.0 | 3 |
| direct | docling+pypdfium2 | unit | 13 | 0.205 | 0.201 | 0.964 | 0.961 | 0.0 | 13 |
| direct | json | unit | 1 | 0.123 | 0.123 | 1.000 | 0.909 | 0.0 | 1 |
| direct | ooxml-docx | unit | 33 | 0.012 | 0.011 | 0.988 | 1.000 | 0.0 | 33 |
| direct | python-pptx | unit | 14 | 0.032 | 0.032 | 1.000 | 1.000 | 0.0 | 14 |
| direct | text | unit | 6 | 0.000 | 0.000 | 1.000 | 1.000 | 0.0 | 6 |
| direct | xml | unit | 1 | 0.000 | 0.000 | 1.000 | 1.000 | 0.0 | 1 |
| ocr | nuqta:Nuqta-Arabic-OCR-0.8B | unit | 11 | 0.274 | 0.275 | 0.851 | 0.974 | 26.9 | 2 |
| vision | vlm:Qwen3-VL-4B-Instruct | unit | 8 | n/a | n/a | 0.373 | 0.247 | 57.2 | 0 |

## 3. Worst 10 pages/units by CER

**presentations/it_roadmap_2026.pptx slide 3** (pptx, path `ocr`) CER 0.438, normalised 0.438, word recall 0.929

```
TRUTH:     Item Target ⏎ Data centre tier Tier III ⏎ Uptime target 99.95% ⏎ Backup RPO 15 minutes
EXTRACTED: Item Tier III Data centre tier 99.95% Uptime target 15 minutes Backup RPO
```

**hr/training_program_2026.docx § برنامج التدريب والتطوير 2026 > الساعات التدريبية** (docx, path `direct`) CER 0.430, normalised 0.414, word recall 1.000

```
TRUTH:     الساعات التدريبية ⏎ توضح الصورة التالية متطلبات الساعات التدريبية المعتمدة: ⏎  ⏎ يتابع المدير المباشر استكمال الساعات التدريبية ضمن تقييم الأداء السنوي. ⏎ متطلبات التدريب الإلزامي ⏎ عدد ساعات التدريب الإلزامية 
EXTRACTED: الساعات التدريبية ⏎ توضح الصورة التالية متطلبات الساعات التدريبية المعتمدة: ⏎ متطلبات التدريب الإلزامي عدد ساعات التدريب الإلزامية لكل موظف: 40 ساعة سنوياً ⏎ يتابع المدير المباشر استكمال الساعات التدريبية ض
```

**presentations/strategy_2026.pptx slide 7** (pptx, path `direct`) CER 0.425, normalised 0.435, word recall 1.000

```
TRUTH:     قيمنا: النزاهة، التميز، السلامة أولاً ⏎ ESES 2026
EXTRACTED: ESES 2026 ⏎ قيمنا: النزاهة، التميز، السلامة أولاً
```

**pdf/research_brief_two_column.pdf p.1** (pdf, path `direct`) CER 0.405, normalised 0.398, word recall 0.987

```
TRUTH:     موجز بحثي: كفاءة الطاقة في محطات التحلية ⏎ وتعمل الشركة على تطوير منظومة متكاملة لإدارة الأصول الهندسية بما يضمن رفع كفاءة التشغيل وخفض تكاليف الصيانة على المدى الطويل. ⏎ كما تواصل الشركة الاستثمار في تأه
EXTRACTED: وتعمل الشركة على تطوير منظومة متكاملة لإدارة الأصول الهندسية بما يضمن رفع كفاءة التشغيل وخفض تكاليف الصيانة على المدى الطويل. كما تواصل الشركة الاستثمار في تأهيل الكوادر الوطنية وتوفير بيئة عمل آمنة و
```

**presentations/strategy_2026.pptx slide 6** (pptx, path `direct`) CER 0.373, normalised 0.373, word recall 1.000

```
TRUTH:     الإيرادات السنوية (مليون ريال) ⏎ 2023 ⏎ 2024 ⏎ 2025 ⏎ الإيرادات ⏎ 150 ⏎ 168 ⏎ 185
EXTRACTED: الإيرادات السنوية (مليون ريال) ⏎ الإيرادات ⏎ 2023 150 ⏎ 2024 168 ⏎ 2025 185
```

**pdf/annual_report_2025.pdf p.3** (pdf, path `direct`) CER 0.266, normalised 0.266, word recall 1.000

```
TRUTH:     الموارد البشرية والمشاريع ⏎ يلخص الجدول التالي أبرز المؤشرات: ⏎ المؤشر 2024 2025 ⏎ عدد الموظفين 1,050 1,140 ⏎ المشاريع المنجزة 31 37
EXTRACTED: الموارد البشرية والمشاريع ⏎ يلخص الجدول التالي أبرز المؤشرات: ⏎ 2025 2024 المؤشر ⏎ 1,140 1,050 عدد الموظفين ⏎ 37 31 المشاريع المنجزة
```

**images/incidents_by_quarter_2025.png** (png, path `ocr`) CER 0.264, normalised 0.253, word recall 0.944

```
TRUTH:     الحوادث المسجلة حسب الربع - 2025 ⏎ الربع الأول 5 ⏎ الربع الثاني 3 ⏎ الربع الثالث 4 ⏎ الربع الرابع 2
EXTRACTED: المحوادث المسجلة حسب الربع - 2025 الربع الرابع الربع الثالث الربع الثاني الربع الأول 2 4 3 5
```

**text/intranet_news.html** (html, path `direct`) CER 0.127, normalised 0.128, word recall 0.892

```
TRUTH:      ⏎   ⏎   ⏎   ⏎  أخبار الشركة  ⏎   ⏎   ⏎   ⏎   ⏎  الرئيسية  |  الأخبار  ⏎  أخبار الشركة  ⏎  جائزة التميز  ⏎  فازت شركة رمال الشرق للحلول الهندسية بجائزة التميز الهندسي لعام 2025 ⏎ عن مشروع تحديث محطة التحلية.  ⏎  فعاليات قادمة  ⏎  
EXTRACTED: أخبار الشركة ⏎ جائزة التميز ⏎ فازت شركة رمال الشرق للحلول الهندسية بجائزة التميز الهندسي لعام 2025 ⏎ عن مشروع تحديث محطة التحلية. ⏎ فعاليات قادمة ⏎ يقام اليوم المفتوح للموظفين في شهر أبريل، وسيعلن عن التفاصيل ل
```

**text/departments.json** (json, path `direct`) CER 0.123, normalised 0.123, word recall 1.000

```
TRUTH:     ESES ⏎ HR ⏎ الموارد البشرية ⏎ Human Resources ⏎ نورة عبدالله القحطاني ⏎ 2 ⏎ 2210 ⏎ FIN ⏎ المالية ⏎ Finance ⏎ فهد ناصر الدوسري ⏎ 3 ⏎ 2310 ⏎ IT ⏎ تقنية المعلومات ⏎ Information Technology ⏎ ريم أحمد الشهري ⏎ 4 ⏎ 2410 ⏎ PRC ⏎ المشتريات ⏎ Procurem
EXTRACTED: ESES ⏎ departments ⏎ code name_ar name_en head floor extension ⏎ HR الموارد البشرية Human Resources نورة عبدالله القحطاني 2 2210 ⏎ FIN المالية Finance فهد ناصر الدوسري 3 2310 ⏎ IT تقنية المعلومات Information Te
```

**procurement/procurement_procedure.docx** (docx, path `direct`) CER 0.095, normalised 0.095, word recall 0.889

```
TRUTH:     إجراءات الشراء والتعاقد ⏎ 1. نطاق التطبيق ⏎ تطبق هذه الإجراءات على جميع عمليات شراء السلع والخدمات والأعمال في الشركة وفروعها، ويلتزم بها جميع الموظفين المعنيين بطلب الشراء أو اعتماده أو تنفيذه. ⏎ 2. حدود ا
EXTRACTED: إجراءات الشراء والتعاقد ⏎ 1. نطاق التطبيق ⏎ تطبق هذه الإجراءات على جميع عمليات شراء السلع والخدمات والأعمال في الشركة وفروعها، ويلتزم بها جميع الموظفين المعنيين بطلب الشراء أو اعتماده أو تنفيذه. ⏎ 2. حدود ا
```

## 4. Fact recovery in final unit text

| fact placement | found in its unit | found anywhere in file |
|---|---:|---:|
| ocr_only | 12/12 | 12/12 |
| text | 104/104 | 104/104 |

## 5. Quality score per unit

| file | unit | path | score | review | repairs | reasons |
|---|---|---|---:|---|---:|---|
| admin/memo_it_relocation_bilingual.docx | p.1 | direct | 1.00 |  |  |  |
| admin/meeting_minutes_2026_03.docx | p.1 | direct | 1.00 |  |  |  |
| admin/jeddah_branch_announcement.docx | p.1 | direct | 1.00 |  |  |  |
| finance/budget_2026.xlsx | sheet ملخص | direct | 1.00 |  |  |  |
| finance/budget_2026.xlsx | sheet تفصيل الإدارات | direct | 1.00 |  |  |  |
| finance/budget_2026.xlsx | sheet Notes | direct | 1.00 |  |  |  |
| finance/vendors.csv | sheet input | direct | 1.00 |  |  |  |
| legacy/ramadan_hours_announcement.rtf | p.1 | direct | 1.00 |  |  |  |
| finance/business_travel_policy.docx | p.1 | direct | 1.00 |  |  |  |
| finance/business_travel_policy.docx | p.1 | direct | 1.00 |  |  |  |
| finance/business_travel_policy.docx | p.1 | direct | 1.00 |  |  |  |
| finance/business_travel_policy.docx | p.1 | direct | 1.00 |  |  |  |
| it/information_security_policy.docx | p.1 | direct | 1.00 |  |  |  |
| it/information_security_policy.docx | p.1 | direct | 1.00 |  |  |  |
| it/information_security_policy.docx | p.1 | direct | 1.00 |  |  |  |
| it/information_security_policy.docx | p.1 | direct | 1.00 |  |  |  |
| it/information_security_policy.docx | p.1 | direct | 1.00 |  |  |  |
| it/information_security_policy.docx | p.1 | direct | 1.00 |  |  |  |
| legacy/archive_policy.doc | p.1 | direct | 1.00 |  |  |  |
| legacy/archive_policy.doc | p.1 | direct | 1.00 |  |  |  |
| legacy/inventory_2025.xls | sheet Inventory 2025 | direct | 1.00 |  |  |  |
| legacy/q1_2026_review.ppt | slide 1 | direct | 1.00 |  |  |  |
| legacy/q1_2026_review.ppt | slide 2 | direct | 1.00 |  |  |  |
| legacy/vehicle_policy.odt | p.1 | direct | 1.00 |  |  |  |
| legacy/vehicle_policy.odt | p.1 | direct | 1.00 |  |  |  |
| hr/hr_newsletter_q4_2025.docx | p.1 | direct | 1.00 |  |  |  |
| hr/training_program_2026.docx | p.1 | direct | 1.00 |  |  |  |
| hr/training_program_2026.docx | p.1 | direct | 1.00 |  |  |  |
| hr/training_program_2026.docx | p.1 | direct | 1.00 |  |  |  |
| hr/salary_scale_confidential.xlsx | sheet سلم الرواتب | direct | 1.00 |  |  |  |
| images/email_maintenance_notice.png | - | ocr | 1.00 |  |  |  |
| images/org_chart.png | - | ocr | 1.00 |  |  |  |
| images/receipt_88123.jpg | - | ocr | 0.99 |  |  |  |
| hr/staff_directory.xlsx | sheet موظفو المقر الرئيسي | direct | 1.00 |  |  |  |
| images/incidents_by_quarter_2025.png | - | ocr | 1.00 |  |  |  |
| images/whiteboard_sprint14.tiff | - | ocr | 1.00 |  |  |  |
| hr/leave_policy_v1.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v1.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v1.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v1.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v1.docx | p.2 | direct | 1.00 |  |  |  |
| misc/offsite_planning.yaml | - | direct | 1.00 |  |  |  |
| pdf/legacy_encoded_circular_2019.pdf | p.1 | direct | 1.00 |  |  |  |
| pdf/annual_report_2025.pdf | p.1 | direct | 1.00 |  |  |  |
| pdf/annual_report_2025.pdf | p.2 | direct | 1.00 |  | 2 |  |
| pdf/annual_report_2025.pdf | p.3 | direct | 1.00 |  |  |  |
| pdf/annual_report_2025.pdf | p.4 | direct | 1.00 |  |  |  |
| ops/fleet_maintenance.tsv | sheet input | direct | 1.00 |  |  |  |
| pdf/finance_flash_report_q1_2026.pdf | p.1 | direct | 1.00 |  |  |  |
| pdf/internal_audit_summary_2025.pdf | p.1 | direct | 1.00 |  |  |  |
| pdf/internal_audit_summary_2025.pdf | p.2 | direct | 1.00 |  |  |  |
| pdf/research_brief_two_column.pdf | p.1 | direct | 0.96 |  | 1 |  |
| pdf/research_brief_two_column.pdf | p.2 | direct | 0.94 |  |  |  |
| pdf/restricted/restructuring_plan_2027.pdf | p.1 | direct | 0.87 |  |  | reversed Arabic words |
| pdf/restricted/restructuring_plan_2027.pdf | p.2 | direct | 1.00 |  |  |  |
| pdf/safety_report_2025_scanned.pdf | p.1 | ocr | 1.00 |  |  |  |
| pdf/safety_report_2025_scanned.pdf | p.2 | ocr | 1.00 |  |  |  |
| presentations/projects_status_q1_2026.pptx | slide 1 | direct | 1.00 |  |  |  |
| presentations/projects_status_q1_2026.pptx | slide 2 | direct | 1.00 |  |  |  |
| presentations/projects_status_q1_2026.pptx | slide 3 | direct | 1.00 |  |  |  |
| presentations/it_roadmap_2026.pptx | slide 1 | direct | 1.00 |  |  |  |
| presentations/it_roadmap_2026.pptx | slide 2 | direct | 1.00 |  |  |  |
| presentations/it_roadmap_2026.pptx | slide 3 | ocr | 1.00 |  |  |  |
| presentations/it_roadmap_2026.pptx | slide 4 | direct | 1.00 |  |  |  |
| presentations/strategy_2026.pptx | slide 1 | direct | 1.00 |  |  |  |
| presentations/strategy_2026.pptx | slide 2 | direct | 1.00 |  |  |  |
| presentations/strategy_2026.pptx | slide 3 | direct | 1.00 |  |  |  |
| presentations/strategy_2026.pptx | slide 4 | direct | 1.00 |  |  |  |
| presentations/strategy_2026.pptx | slide 5 | ocr | 1.00 |  |  |  |
| presentations/strategy_2026.pptx | slide 6 | direct | 1.00 |  |  |  |
| presentations/strategy_2026.pptx | slide 7 | direct | 1.00 |  |  |  |
| pdf/supply_contract_C-2026-118.pdf | p.1 | direct | 1.00 |  | 2 |  |
| procurement/procurement_procedure.docx | p.1 | direct | 1.00 |  |  |  |
| procurement/procurement_procedure.docx | p.1 | direct | 1.00 |  |  |  |
| procurement/procurement_procedure.docx | p.1 | direct | 1.00 |  |  |  |
| procurement/procurement_procedure.docx | p.1 | direct | 1.00 |  |  |  |
| procurement/procurement_procedure.docx | p.1 | direct | 1.00 |  |  |  |
| text/backup_service.log | - | direct | 1.00 |  |  |  |
| text/departments.json | - | direct | 1.00 |  |  |  |
| projects/projects_register.xlsx | sheet 2025 | direct | 1.00 |  |  |  |
| projects/projects_register.xlsx | sheet 2026 | direct | 1.00 |  |  |  |
| text/evacuation_notes_utf16.txt | - | direct | 1.00 |  |  |  |
| text/mail_system_config.xml | - | direct | 1.00 |  |  |  |
| text/it_helpdesk_faq.txt | - | direct | 1.00 |  |  |  |
| text/no_smoking_notice_iso8859-6.txt | - | direct | 1.00 |  |  |  |
| text/intranet_news.html | أخبار الشركة | direct | 1.00 |  |  |  |
| text/intranet_news.html | أخبار الشركة > جائزة التميز | direct | 1.00 |  |  |  |
| text/intranet_news.html | أخبار الشركة > فعاليات قادمة | direct | 1.00 |  |  |  |
| text/onboarding_guide.md | Onboarding Guide / دليل الموظف الجديد | direct | 1.00 |  |  |  |
| text/onboarding_guide.md | Onboarding Guide / دليل الموظف الجديد >  | direct | 1.00 |  |  |  |
| text/onboarding_guide.md | Onboarding Guide / دليل الموظف الجديد >  | direct | 1.00 |  |  |  |
| text/onboarding_guide.md | Onboarding Guide / دليل الموظف الجديد >  | direct | 1.00 |  |  |  |
| text/parking_circular_2019_cp1256.txt | - | direct | 1.00 |  |  |  |
| hr/leave_policy_v2.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v2.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v2.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v2.docx | p.1 | direct | 1.00 |  |  |  |
| hr/leave_policy_v2.docx | p.2 | direct | 1.00 |  |  |  |
| hr/leave_policy_v2.docx | p.2 | direct | 1.00 |  |  |  |

## 6. Spot checks: image-only slides, scans, images (final text)

**images/email_maintenance_notice.png ** (ocr)

```
[نص من صورة] إعلان سيتم إيقاف خدمة البريد الإلكتروني للصيانة الدورية يوم الجمعة 20 فبراير 2026 من الساعة 1:00 حتى الساعة 5:00 فجراً إدارة تقنية المعلومات
[وصف الصورة] (1) هذا صورة من وثيقة إعلانية.
(2) لا يوجد أي عناصر تربط أو تشير في هذا الصورة.
```

**images/org_chart.png ** (ocr)

```
[نص من صورة] الرئيس التنفيذي خالد سعيد العمري نائب الرئيس للعمليات طارق محمد الحربي المالية الموارد البشرية تقنية المعلومات مكتب إدارة المشاريع العمليات الصحة والسلامة والبيئة
[وصف الصورة] (1) هذا صورة تخطيطية (diagram).

(2) البنية:
الرئيس التنفيذي خالد سعيد العمري -> reports to / connects to -> مك
```

**images/receipt_88123.jpg ** (ocr)

```
[نص من صورة] مؤسسة الأفق للتوريدات فاتورة ضريبية مبسطة رقم الإيصال: 88123 التاريخ: 2026-02-11 قفازات سلامة × 50 ................ 1,250.00 خوذات سلامة × 30 ................ 2,550.00 ضريبة القيمة المضافة 570.50 الإجمالي شامل الضريبة: 4,370.50 ريال
```

**images/incidents_by_quarter_2025.png ** (ocr)

```
[نص من صورة] المحوادث المسجلة حسب الربع - 2025 الربع الرابع الربع الثالث الربع الثاني الربع الأول 2 4 3 5
[وصف الصورة] (1) هذا صورة لرسم بياني عمودي.
(2) الربع الرابع -> يرتبط بقيمة 2.
الربع الثالث -> يرتبط بقيمة 4.
الربع الثاني -> يرتبط بقيمة 3.
الربع الأول -> يرتبط بقيمة 5.
```

**images/whiteboard_sprint14.tiff ** (ocr)

```
[نص من صورة] Sprint 14 goals - Finish API authentication - Load test the search endpoint - Deadline: 18 June 2026
[وصف الصورة] (1) هذا صورة من مستند.
(2) لا يوجد عناصر تربط أو تشير في هذه الصورة.
```

**pdf/safety_report_2025_scanned.pdf 1** (ocr)

```
تقرير الصحة والسلامة لعام 2025 بلغ عدد الحوادث المسجلة 14 حادثاً خلال عام 2025 في جميع مواقع الشركة. وتلتزم الشركة بتطبيق أعلى معايير الجودة والسلامة في جميع مراحل تنفيذ المشاريع، بدءاً من التصميم وحتى التسليم النهائي للعميل.
```

**pdf/safety_report_2025_scanned.pdf 2** (ocr)

```
مؤشرات السلامة عدد الإصابات المضيعة للوقت: 3 إصابات. إجمالي ساعات العمل: 2.4 مليون ساعة عمل. كما تواصل الشركة الاستثمار في تأهيل الكوادر الوطنية وتوفير بيئة عمل آمنة ومحفزة للإبداع والابتكار في جميع مواقعها.
```

**presentations/it_roadmap_2026.pptx 3** (ocr)

```
[text from image] Item Tier III Data centre tier 99.95% Uptime target 15 minutes Backup RPO
[image description] (1) It is a table.

(2) Table rows:
- Data centre tier -> Target: Tier III
- Uptime target -> Target: 99.95%
- Backup RPO -> Target: 15 minutes
```

**presentations/strategy_2026.pptx 5** (ocr)

```
[نص من صورة] هدف الاستدامة خفض استهلاك الطاقة بنسبة 15% بحلول نهاية 2026 في جميع مواقع الشركة
[وصف الصورة] (1) هذا صورة نصية.
(2) لا يوجد عناصر تربط أو تشير في الصورة.
```

## 7. Stage timings (CPU, whole corpus)

| stage | total s | max s (file) |
|---|---:|---:|
| chunk | 0.5 | 0.0 |
| embed | 56.6 | 6.6 |
| parse | 45.4 | 17.0 |
| enrich | 1.0 | 0.6 |
| tables | 1.1 | 0.1 |
| quality | 754.4 | 94.0 |
| finalize | 0.5 | 0.0 |

## 8. Run totals (incl. LLM usage)

```
{
 "units": 99,
 "chunks": 223,
 "points": 122,
 "tables": 19,
 "path:ocr": 9,
 "llm_calls": 1,
 "ocr_pages": 2,
 "ocr_images": 9,
 "path:direct": 90,
 "llm_failures": 1,
 "vision_images": 8,
 "llm_skipped_breaker_open": 168
}
```

## 9. Appendix: CER/WER of every scored page/unit

| file | unit | type | path | CER | CER norm | WER | WER norm | word recall |
|---|---|---|---|---:|---:|---:|---:|---:|
| admin/jeddah_branch_announcement.docx | - | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| admin/meeting_minutes_2026_03.docx | - | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| admin/memo_it_relocation_bilingual.docx | - | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| finance/business_travel_policy.docx | § Business Travel Policy | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| finance/business_travel_policy.docx | § Business Travel Policy > Air travel | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| finance/business_travel_policy.docx | § Business Travel Policy > Expense claims | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| finance/business_travel_policy.docx | § Business Travel Policy > Per diem | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/hr_newsletter_q4_2025.docx | - | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v1.docx | § سياسة الإجازات | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v1.docx | § سياسة الإجازات > أحكام عامة | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v1.docx | § سياسة الإجازات > الإجازة السنوية | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v1.docx | § سياسة الإجازات > الإجازة المرضية | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v1.docx | § سياسة الإجازات > جدول أنواع الإجازات | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v2.docx | § سياسة الإجازات | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v2.docx | § سياسة الإجازات > أحكام عامة | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v2.docx | § سياسة الإجازات > الإجازة السنوية | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v2.docx | § سياسة الإجازات > الإجازة المرضية | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v2.docx | § سياسة الإجازات > العمل عن بعد | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/leave_policy_v2.docx | § سياسة الإجازات > جدول أنواع الإجازات | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/training_program_2026.docx | § برنامج التدريب والتطوير 2026 | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| hr/training_program_2026.docx | § برنامج التدريب والتطوير 2026 > الساعات التدريبية | docx | direct | 0.430 | 0.414 | 0.645 | 0.645 | 1.000 |
| hr/training_program_2026.docx | § برنامج التدريب والتطوير 2026 > الميزانية | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| images/email_maintenance_notice.png | - | png | ocr | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| images/incidents_by_quarter_2025.png | - | png | ocr | 0.264 | 0.253 | 0.556 | 0.556 | 0.944 |
| images/org_chart.png | - | png | ocr | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| images/receipt_88123.jpg | - | jpg | ocr | 0.089 | 0.089 | 0.091 | 0.091 | 0.909 |
| images/whiteboard_sprint14.tiff | - | tiff | ocr | 0.064 | 0.064 | 0.200 | 0.200 | 1.000 |
| it/information_security_policy.docx | § Information Security Policy | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| it/information_security_policy.docx | § Information Security Policy > 1. Passwords | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| it/information_security_policy.docx | § Information Security Policy > 2. Multi-factor authentication | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| it/information_security_policy.docx | § Information Security Policy > 3. Devices | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| it/information_security_policy.docx | § Information Security Policy > 4. Incident reporting | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| it/information_security_policy.docx | § Information Security Policy > 5. Email | docx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| legacy/archive_policy.doc | § سياسة حفظ السجلات والأرشفة | doc | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| legacy/archive_policy.doc | § سياسة حفظ السجلات والأرشفة > مدد الاحتفاظ | doc | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| legacy/q1_2026_review.ppt | slide 1 | ppt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| legacy/q1_2026_review.ppt | slide 2 | ppt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| legacy/ramadan_hours_announcement.rtf | - | rtf | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| legacy/vehicle_policy.odt | § سياسة استخدام سيارات الشركة | odt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| legacy/vehicle_policy.odt | § سياسة استخدام سيارات الشركة > استبدال السيارات | odt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| misc/offsite_planning.yaml | - | yaml | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/annual_report_2025.pdf | p.1 | pdf | direct | 0.071 | 0.071 | 0.154 | 0.154 | 1.000 |
| pdf/annual_report_2025.pdf | p.2 | pdf | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/annual_report_2025.pdf | p.3 | pdf | direct | 0.266 | 0.266 | 0.421 | 0.421 | 1.000 |
| pdf/annual_report_2025.pdf | p.4 | pdf | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/finance_flash_report_q1_2026.pdf | p.1 | pdf | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/internal_audit_summary_2025.pdf | p.1 | pdf | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/internal_audit_summary_2025.pdf | p.2 | pdf | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/legacy_encoded_circular_2019.pdf | p.1 | pdf | direct | 0.015 | 0.000 | 0.091 | 0.000 | 1.000 |
| pdf/research_brief_two_column.pdf | p.1 | pdf | direct | 0.405 | 0.398 | 0.571 | 0.563 | 0.987 |
| pdf/research_brief_two_column.pdf | p.2 | pdf | direct | 0.015 | 0.012 | 0.059 | 0.039 | 0.980 |
| pdf/restricted/restructuring_plan_2027.pdf | p.1 | pdf | direct | 0.056 | 0.050 | 0.167 | 0.125 | 0.917 |
| pdf/restricted/restructuring_plan_2027.pdf | p.2 | pdf | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/safety_report_2025_scanned.pdf | p.1 | pdf | ocr | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/safety_report_2025_scanned.pdf | p.2 | pdf | ocr | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| pdf/supply_contract_C-2026-118.pdf | p.1 | pdf | direct | 0.035 | 0.035 | 0.143 | 0.143 | 0.929 |
| presentations/it_roadmap_2026.pptx | slide 1 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/it_roadmap_2026.pptx | slide 2 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/it_roadmap_2026.pptx | slide 3 | pptx | ocr | 0.438 | 0.438 | 0.571 | 0.571 | 0.929 |
| presentations/it_roadmap_2026.pptx | slide 4 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/projects_status_q1_2026.pptx | slide 1 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/projects_status_q1_2026.pptx | slide 2 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/projects_status_q1_2026.pptx | slide 3 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/strategy_2026.pptx | slide 1 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/strategy_2026.pptx | slide 2 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/strategy_2026.pptx | slide 3 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/strategy_2026.pptx | slide 4 | pptx | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/strategy_2026.pptx | slide 5 | pptx | ocr | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| presentations/strategy_2026.pptx | slide 6 | pptx | direct | 0.373 | 0.373 | 0.545 | 0.545 | 1.000 |
| presentations/strategy_2026.pptx | slide 7 | pptx | direct | 0.425 | 0.435 | 0.571 | 0.571 | 1.000 |
| procurement/procurement_procedure.docx | - | docx | direct | 0.095 | 0.095 | 0.111 | 0.111 | 0.889 |
| text/backup_service.log | - | log | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| text/departments.json | - | json | direct | 0.123 | 0.123 | 0.100 | 0.100 | 1.000 |
| text/evacuation_notes_utf16.txt | - | txt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| text/intranet_news.html | - | html | direct | 0.127 | 0.128 | 0.108 | 0.108 | 0.892 |
| text/it_helpdesk_faq.txt | - | txt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| text/mail_system_config.xml | - | xml | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| text/no_smoking_notice_iso8859-6.txt | - | txt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| text/onboarding_guide.md | - | md | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |
| text/parking_circular_2019_cp1256.txt | - | txt | direct | 0.000 | 0.000 | 0.000 | 0.000 | 1.000 |

