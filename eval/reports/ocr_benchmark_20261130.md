# OCR benchmark (synthetic corpus)

Generated 2026-11-30T08:30:20.243900+00:00. Hardware: CPU only (dev machine, 4 cores) - see GPU_REMEASURE.

CER = character edit distance / reference length on the strict form (diacritics, digits and punctuation kept; whitespace collapsed). `cer_norm` uses the §6 search normalisation. Facts = OCR-only facts whose evidence appears in the output.

## Text images (scanned pages, image-only slides, embedded and standalone images)

| engine | n | CER | CER (normalised) | WER | word recall | facts | s/image |
|---|---:|---:|---:|---:|---:|---:|---:|
| tesseract | 8 | 0.290 | 0.290 | 0.488 | 0.637 | 5/9 | 1.1 |
| rapidocr-ppocrv5-arabic | 8 | 0.445 | 0.444 | 0.543 | 0.523 | 3/9 | 0.9 |
| nuqta:Nuqta-Arabic-OCR-0.8B | 8 | 0.054 | 0.054 | 0.108 | 0.980 | 9/9 | 30.1 |

## Diagrams and charts (labels only; the vision path describes them)

| engine | n | CER | word recall | facts |
|---|---:|---:|---:|---:|
| tesseract | 2 | 0.237 | 0.951 | 1/2 |
| rapidocr-ppocrv5-arabic | 2 | 0.502 | 0.554 | 0/2 |
| nuqta:Nuqta-Arabic-OCR-0.8B | 2 | 0.095 | 0.972 | 2/2 |

## Per sample

| engine | sample | kind | CER | facts | s | error |
|---|---|---|---:|---:|---:|---|
| tesseract | hr/training_program_2026.docx image | embedded_image | 0.429 | 1/1 | 0.2 |  |
| tesseract | images/email_maintenance_notice.png | image | 0.100 | 0/1 | 1.0 |  |
| tesseract | images/incidents_by_quarter_2025.png | diagram | 0.308 | 1/1 | 0.2 |  |
| tesseract | images/org_chart.png | diagram | 0.198 | 0/1 | 0.4 |  |
| tesseract | images/receipt_88123.jpg | image | 0.207 | 1/1 | 0.7 |  |
| tesseract | images/whiteboard_sprint14.tiff | image | 0.021 | 1/1 | 0.8 |  |
| tesseract | pdf/safety_report_2025_scanned.pdf p.1 | scanned_page | 0.200 | 1/1 | 2.6 |  |
| tesseract | pdf/safety_report_2025_scanned.pdf p.2 | scanned_page | 0.357 | 1/2 | 2.6 |  |
| tesseract | presentations/it_roadmap_2026.pptx slide 3 | slide_image | 1.000 | 0/1 | 0.2 |  |
| tesseract | presentations/strategy_2026.pptx slide 5 | slide_image | 0.425 | 0/1 | 0.3 |  |
| rapidocr-ppocrv5-arabic | hr/training_program_2026.docx image | embedded_image | 0.662 | 1/1 | 1.3 |  |
| rapidocr-ppocrv5-arabic | images/email_maintenance_notice.png | image | 0.693 | 0/1 | 0.8 |  |
| rapidocr-ppocrv5-arabic | images/incidents_by_quarter_2025.png | diagram | 0.527 | 0/1 | 0.6 |  |
| rapidocr-ppocrv5-arabic | images/org_chart.png | diagram | 0.488 | 0/1 | 0.9 |  |
| rapidocr-ppocrv5-arabic | images/receipt_88123.jpg | image | 0.654 | 0/1 | 0.6 |  |
| rapidocr-ppocrv5-arabic | images/whiteboard_sprint14.tiff | image | 0.000 | 1/1 | 0.7 |  |
| rapidocr-ppocrv5-arabic | pdf/safety_report_2025_scanned.pdf p.1 | scanned_page | 0.364 | 0/1 | 1.4 |  |
| rapidocr-ppocrv5-arabic | pdf/safety_report_2025_scanned.pdf p.2 | scanned_page | 0.440 | 0/2 | 1.3 |  |
| rapidocr-ppocrv5-arabic | presentations/it_roadmap_2026.pptx slide 3 | slide_image | 0.000 | 1/1 | 0.6 |  |
| rapidocr-ppocrv5-arabic | presentations/strategy_2026.pptx slide 5 | slide_image | 0.388 | 0/1 | 0.8 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | hr/training_program_2026.docx image | embedded_image | 0.000 | 1/1 | 12.5 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | images/email_maintenance_notice.png | image | 0.000 | 1/1 | 33.0 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | images/incidents_by_quarter_2025.png | diagram | 0.264 | 1/1 | 30.5 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | images/org_chart.png | diagram | 0.000 | 1/1 | 38.9 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | images/receipt_88123.jpg | image | 0.089 | 1/1 | 53.2 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | images/whiteboard_sprint14.tiff | image | 0.064 | 1/1 | 31.2 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | pdf/safety_report_2025_scanned.pdf p.1 | scanned_page | 0.000 | 1/1 | 34.8 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | pdf/safety_report_2025_scanned.pdf p.2 | scanned_page | 0.000 | 2/2 | 34.5 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | presentations/it_roadmap_2026.pptx slide 3 | slide_image | 0.438 | 1/1 | 7.2 |  |
| nuqta:Nuqta-Arabic-OCR-0.8B | presentations/strategy_2026.pptx slide 5 | slide_image | 0.000 | 1/1 | 34.1 |  |

## Sample outputs (first 300 characters)

**tesseract - hr/training_program_2026.docx image**

```
ove ساعات التدريب الإلزامية لكل aby 40 ساعة سنوياً
```

**tesseract - images/email_maintenance_notice.png**

```
إعلان
سيتم le) خدمة البريد الإلكتروني للصيانة الدورية
يوم dak! 20 فبراير 2026
من الساعة 1:00 حت الساعة 5:00 خِراً
إدارة تقنية المعلومات
```

**tesseract - images/incidents_by_quarter_2025.png**

```
الحوادث المسجلة حسب الريع - 2025
5
4
3
2
الربع الرابع الربع الثالث الربع الثاني الربع الأول
```

**tesseract - images/org_chart.png**

```
الرئيس التنفيذي
خالد سعيد العمري
نائب الرئيس للعمليات المالية الموارد البشرية تقنية المعلومات مكتب إدارة المشاريع
طارق ut الحربي
العمليات الصحة والسلامة
والبيئة
```

**rapidocr-ppocrv5-arabic - hr/training_program_2026.docx image**

```
الدر
متطلبات
سنوياً
ساعة
40
موظف
الإلزامية
ار
ساعات
عدد
```

**rapidocr-ppocrv5-arabic - images/email_maintenance_notice.png**

```
iK?
س لة
يوم الجعةفبراير
من الساعة حىااعة فراً
```

**rapidocr-ppocrv5-arabic - images/incidents_by_quarter_2025.png**

```
الحوادث المسجلة حسب الريع
5
4
3
2
الربع الرابع
```

**rapidocr-ppocrv5-arabic - images/org_chart.png**

```
ار ي
خالد سعيد العمري
مكتب إدارة المشاريع
تقنية المعلومات
المالية
طارق محمد الحري
الصحة والسلامة
والبيئة
```

**nuqta:Nuqta-Arabic-OCR-0.8B - hr/training_program_2026.docx image**

```
متطلبات التدريب الإلزامي عدد ساعات التدريب الإلزامية لكل موظف: 40 ساعة سنوياً
```

**nuqta:Nuqta-Arabic-OCR-0.8B - images/email_maintenance_notice.png**

```
إعلان سيتم إيقاف خدمة البريد الإلكتروني للصيانة الدورية يوم الجمعة 20 فبراير 2026 من الساعة 1:00 حتى الساعة 5:00 فجراً إدارة تقنية المعلومات
```

**nuqta:Nuqta-Arabic-OCR-0.8B - images/incidents_by_quarter_2025.png**

```
المحوادث المسجلة حسب الربع - 2025 الربع الرابع الربع الثالث الربع الثاني الربع الأول 2 4 3 5
```

**nuqta:Nuqta-Arabic-OCR-0.8B - images/org_chart.png**

```
الرئيس التنفيذي خالد سعيد العمري نائب الرئيس للعمليات طارق محمد الحربي المالية الموارد البشرية تقنية المعلومات مكتب إدارة المشاريع العمليات الصحة والسلامة والبيئة
```

