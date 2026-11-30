# Real-world extraction report (qualitative, no ground truth)

Generated 2026-11-30T18:02:12.094517+00:00 on the dev CPU. Files, URLs and licences: `eval/real_world/sources.yaml`; hashes: `sources.lock.json`. Long PDFs were cut to their first pages (column *pages*).

Status counts: ready 17, needs_review 4

## Overview

| file | kind | status | pages | units | paths | review | quality | repairs | tables | chunks | reversed words | total s |
|---|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| arab_sdr_2015_ar.pdf | report | **ready** | 12/212 | 12 | direct 11, second 1 | 0 | 0.92 | 4 | 0 | 27 | 2.8% | 172 |
| escwa_oes_2018_ar.pdf | report | **ready** | 10/41 | 10 | direct 8, ocr 1, second 1 | 0 | 0.93 | 5 | 0 | 23 | 3.8% | 270 |
| expro_procedure_guide_template_ar.docx | word | **ready** |  | 7 | direct 7 | 0 | 1.00 | 0 | 1 | 7 | 0.0% | 12 |
| hdx_syria_airports.xlsx | excel | **ready** |  | 1 | direct 1 | 0 | 1.00 | 0 | 1 | 1 | 0.0% | 1 |
| hdx_syria_hpc_needs_2025.xlsx | excel | **ready** |  | 1 | direct 1 | 0 | 1.00 | 0 | 1 | 275 | 0.0% | 267 |
| hdx_syria_market_price_index_2024_09.xlsx | excel | **ready** |  | 2 | direct 2 | 0 | 1.00 | 0 | 3 | 1126 | 0.0% | 2620 |
| hdx_uae_admin_boundaries.xlsx | excel | **ready** |  | 7 | direct 7 | 0 | 0.94 | 0 | 7 | 55 | 0.0% | 43 |
| kitab_al_muwashsha_1886_scan.pdf | scan | **ready** | 8/248 | 8 | direct 3, ocr 5 | 0 | 0.96 | 2 | 0 | 12 | 1.0% | 77 |
| ksu_powerpoint_training_ar.pdf | slides_pdf | **ready** | 2/2 | 2 | direct 1, ocr 1 | 0 | 0.97 | 0 | 0 | 4 | 1.7% | 6 |
| moh_policies_guide_offices_ar.pdf | government | **ready** | 10/27 | 10 | direct 10 | 0 | 0.99 | 0 | 3 | 19 | 0.1% | 41 |
| moh_services_model_ar.pdf | government | **ready** | 10/18 | 10 | direct 8, ocr 2 | 0 | 0.97 | 12 | 2 | 16 | 0.3% | 149 |
| moh_strategic_plan_faolex_ar.pdf | government | **ready** | 10/62 | 10 | direct 3, ocr 4, second 3 | 0 | 0.96 | 18 | 0 | 24 | 2.4% | 262 |
| momah_comm_plan_slides_ar.pdf | slides_pdf | **ready** | 12/25 | 12 | direct 5, ocr 5, second 2 | 0 | 0.96 | 0 | 0 | 12 | 1.8% | 397 |
| nca_corporate_policy_template_ar.docx | word | **ready** |  | 7 | direct 7 | 0 | 1.00 | 0 | 2 | 21 | 0.0% | 18 |
| nca_procedure_template_ar.docx | word | **needs_review** |  | 15 | direct 14, none 1 | 1 | 0.97 | 0 | 10 | 26 | 0.0% | 18 |
| nca_risk_management_template_ar.docx | word | **needs_review** |  | 6 | direct 4, none 2 | 2 | 0.85 | 0 | 2 | 14 | 0.0% | 11 |
| un_1398124_ar.pdf | report | **ready** | 10/45 | 10 | direct 6, ocr 1, second 3 | 0 | 0.90 | 6 | 0 | 25 | 4.9% | 253 |
| un_a_ac96_917_1999_ar.pdf | scan | **ready** | 8/41 | 8 | ocr 8 | 0 | 1.00 | 0 | 0 | 13 | 0.0% | 975 |
| wb_development_committee_ar.pdf | report | **ready** | 10/48 | 10 | direct 9, second 1 | 0 | 0.94 | 18 | 0 | 23 | 2.5% | 135 |
| wb_mena_update_2025_ar.pdf | report | **needs_review** | 10/10 | 10 | direct 9, none 1 | 1 | 0.82 | 77 | 0 | 23 | 4.9% | 166 |
| wb_wdr2019_overview_ar.pdf | report | **needs_review** | 10/32 | 10 | direct 1, none 4, ocr 1, second 4 | 4 | 0.53 | 6 | 0 | 13 | 2.3% | 232 |

## Failures and units needing review

* **nca_procedure_template_ar.docx** (needs_review): 1 of 15 unit(s) unreadable after all fallbacks; readable units are indexed, flagged units are not
  * p.22: symbols inside words (random characters / broken font mapping)
* **nca_risk_management_template_ar.docx** (needs_review): 2 of 6 unit(s) unreadable after all fallbacks; readable units are indexed, flagged units are not
  * p.5: symbols inside words (random characters / broken font mapping)
  * p.8: symbols inside words (random characters / broken font mapping)
* **wb_mena_update_2025_ar.pdf** (needs_review): 1 of 10 unit(s) unreadable after all fallbacks; readable units are indexed, flagged units are not
  * p.2: no text
* **wb_wdr2019_overview_ar.pdf** (needs_review): 4 of 10 unit(s) unreadable after all fallbacks; readable units are indexed, flagged units are not
  * p.2: no text
  * p.4: no text
  * p.5: no text
  * p.9: no text

## Per-file samples

### arab_sdr_2015_ar.pdf

UN ESCWA et al. (via UN CC:Learn) — UN public document  
<https://www.uncclearn.org/wp-content/uploads/library/arab-sustainable-development-report-1st-arabic_1.pdf>  
languages: ar, en; signals: chars=16325, plausibility=1.0, letter_share=0.864, presentation_forms=0.0, reversed_words=0.028, mojibake=0.0, valid_words=1.0, article_share=0.366, reversed_article=0.0, noisy_tokens=0.003

*start (p.1, direct)*

```
[نص من صورة] People الإنسان Peace السلام Partnership الشراكة Prosperity الأرزقة
التقرير العربي للتنمية المستدامة العدد األول، 2015
[نص من صورة] برنامج الأمم المتحدة للبيئة
[نص من صورة] الأمم المتحدة الاسوا ESAWA
```

*p.2 (direct)*

```
اللجنة االقتصادية واالجتماعية لغربي آسيا
اللجنة االقتصادية واالجتماعية لغربي آسيا اللجنة االقتصادية واالجتماعية لغربي آسيا
اللجنة االقتصادية واالجتماعية لغربي آسيا
التقرير العربي للتنمية المستدامة
ّ ّ العدد األول، 2015
[نص من صورة] الأمم المتحدة بيروت
```


### escwa_oes_2018_ar.pdf

UN ESCWA — UN public document  
<https://digitallibrary.un.org/record/4037370/files/E_ESCWA_OES_2018_1-AR.pdf>  
languages: ar, en; signals: chars=10323, plausibility=0.999, letter_share=0.95, presentation_forms=0.0, reversed_words=0.038, mojibake=0.0, valid_words=1.0, article_share=0.267, reversed_article=0.0, noisy_tokens=0.007

*start (p.1, second)*

```
تقرير اإلسكوا السنوي 2017
اللجنة االقتصادية واالجتماعية لغربي آسيا )اإلسكوا(
```

*p.2 (direct)*

```
اللجنة االقتصادية واالجتماعية لغربي آسيا )اإلسكوا(
تقرير اإلسكوا السنوي 2017
[نص من صورة] UNITED NATIONS الاسوا ESAWA
```

*p.4 (direct)*

```
تصدير
فــي أيار/مايــو 2017، تشــرفت بطلــب مــن األميــن العــام لألمــم المتحــدة أنطونيــو غوتيريــش بتولــي رئاســة اللجنــة االقتصاديــة ً ً واالجتماعيـة لغربـي آسـيا )اإلسـكوا(، خلفـا للمتميـزة ريمـا خلـف التــي قــادت اإلســكوا خــال مرحلــة حافلــة بالتحديــات. وال يــزال ً بعيــدا عــن الحــل كل مــن النزاعــات التــي انتكبــت بهــا منطقتنــا فـي السـنوات األخيـرة وانعـدام االسـتقرار فيهـا؛ ولذا قبلـت هذه ً ً الواليـة بتواضـع وأنـا أعـي تمامـا حجـم العقبـات الماثلـة أمامنـا.
وعلــى جســ
```


### expro_procedure_guide_template_ar.docx

Saudi Expenditure & Projects Efficiency Authority (EXPRO) — published template (expro.gov.sa terms)  
<https://expro.gov.sa/api/uploads/%D9%86%D9%85%D9%88%D8%B0%D8%AC%20%D8%A7%D9%84%D8%AF%D9%84%D9%8A%D9%84%20%D8%A7%D9%84%D8%AA%D9%88%D8%AC%D9%8A%D9%87%D9%8A%20%D9%84%D9%88%D8%A7%D8%B6%D8%B9%D9%8A%20%D8%A7%D9%84%D8%A5%D8%AC%D8%B1%D8%A7%D8%A1%D8%A7%D8%AA.docx>  
languages: ar; signals: chars=946, plausibility=1.0, letter_share=0.958, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.337, reversed_article=0.0, noisy_tokens=0.0

*start (p.1, direct)*

```
الغرض
على الجهة تحديد الغرض من إعداد الإجراء ووقت استخدامه والأشخاص المعنيين بتطبيقه
```

*first table (p.1, 3 rows x 2 cols)*

```
المصطلحات | الوصف
إضافة أي مصطلح يتطلب تعري | إضافة تعريف المصطلح في هذ
 | 
```

* DuckDB `64cb0a0bbbcf_u3_t1`: 1 rows; columns المصطلحات, الوصف, is_total_row

### hdx_syria_airports.xlsx

OCHA (HDX) — CC BY-IGO  
<https://data.humdata.org/dataset/635679c8-e193-418b-b0f1-5446fb980fb8/resource/c2286685-20a2-48bd-8ebf-09329bb78dde/download/syria_airports_20231126.xlsx>  
languages: en; signals: chars=502, plausibility=1.0, letter_share=0.789, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.0, reversed_article=0.0, noisy_tokens=0.0

*start (sheet Sheet1, direct)*

```
Country Admin1 Admin1_cod Admin2 Admin2_cod Admin3 Admin3_cod District Name Lat Long
Syria Damascus SY01 Damascus Syrian Arab Republic Damascus International Airport 33.41064 36.51427
Syria Aleppo SY02 Aleppo Syrian Arab Republic Aleppo International Airport 36.18056 37.22444
Syria Lattakia SY06 Latakia Syrian Arab Republic Latakia International Airport 35.40111 35.94861
Syria Deir-ez-Zor SY09 Deir-ez-zor Syrian Arab Republic Deir-ez-zor National Airport 35.28528 40.17583
Syria Al-Hasakeh SY08 K
```

*first table (sheet Sheet1, 6 rows x 11 cols)*

```
Country | Admin1 | Admin1_cod | Admin2 | Admin2_cod | Admin3 | Admin3_cod | District
Syria | Damascus | SY01 |  |  |  |  | Damascus
Syria | Aleppo | SY02 |  |  |  |  | Aleppo
Syria | Lattakia | SY06 |  |  |  |  | Latakia
Syria | Deir-ez-Zor | SY09 |  |  |  |  | Deir-ez-zor
Syria | Al-Hasakeh | SY08 |  |  |  |  | Kamishly
```

* DuckDB `4d87a160f56e_u1_t1`: 5 rows; columns Country, Admin1, Admin1_cod, Admin2, Admin2_cod, Admin3, Admin3_cod, District, Name, Lat

### hdx_syria_hpc_needs_2025.xlsx

OCHA (HDX) — CC BY-IGO  
<https://data.humdata.org/dataset/cfd515f3-e45c-4c6b-a0f4-1a517f0b726f/resource/64b4ace4-f4bd-44ab-ad1e-fe6243a357e9/download/syria_hpc_needs_2025.xlsx>  
languages: en; signals: chars=33981, plausibility=1.0, letter_share=0.253, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.0, reversed_article=0.0, noisy_tokens=0.0

*start (sheet JIAF PiN and Severity, direct)*

```
16471143.478920301 2461947 7814564 15870988 6394685 6565121 7026395.011031 14565154.083499104 14434848 14310573 16259898 6740593 8454729 15387311
admin1Name_en admin1Pcode admin2Name_en admin2Pcode admin3Name_en admin3Pcode Inter-sector Severity_HNO_2025 Inter-sector PiN_HNO_2025 CCCM_severity CCCM_pin Education_severity Education_pin Health_severity Health_pin Nutrition_severity Nutrition_pin NFI_severity NFI_pin Shelter_severity Shelter_pin Food_severity Food_pin WASH_severity WASH_pin ERL_sev
```

*first table (sheet JIAF PiN and Severity, 273 rows x 34 cols)*

```
 |  |  |  |  |  |  | 16471143.478920301
admin1Name_en | admin1Pcode | admin2Name_en | admin2Pcode | admin3Name_en | admin3Pcode | Inter-sector Severity_HNO | Inter-sector PiN_HNO_2025
#adm1 +name | #adm1 +code | #adm2 +name | #adm2 +code | #adm3 +name | #adm3 +code | #severity + code | #inneed +ind +total
Deir-ez-Zor | SY09 | Abu Kamal | SY0902 | Abu Kamal | SY090200 | 4 | 57190
Aleppo | SY02 | Menbij | SY0205 | Abu Qalqal | SY020501 | 4 | 46924
Idleb | SY07 | Idleb | SY0700 | Abul Thohur | SY070001 | 4 | 2200
```

* DuckDB `96cf19e0c863_u1_t1`: 273 rows; columns column_1, column_2, column_3, column_4, column_5, column_6, column_7, column_8, column_9, column_10

### hdx_syria_market_price_index_2024_09.xlsx

OCHA (HDX) — CC BY-IGO  
<https://data.humdata.org/dataset/0446a0dc-fad2-4756-9e76-cf8a22392628/resource/e64752fb-b841-46c6-a0b3-1847e40eb58a/download/market-price-index-syria-september-2024.xlsx>  
languages: en; signals: chars=457358, plausibility=1.0, letter_share=0.794, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.0, reversed_article=0.0, noisy_tokens=0.0

*start (sheet info, direct)*

```
Assistance Coordination Unit - ACU Syria
Information Management Unit - IMU
Market Price Index in Syria
About the data:
Type Cleaned Timeline Date of Data 2024 - September
Data Collection Level Local Market Timeline Sharing date 2024-10-24
Data Collection Level Local Market Timeline
Timeline
Database
About
This study includes information on the population of all cities and communities outside the control of the Regime in Syria. The study is updated monthly, in that IMU enumerators of ACU track th
```

*first table (sheet info, 22 rows x 14 cols)*

```
 |  |  |  |  |  |  | 
 |  |  |  |  | Assistance Coordination U |  | 
 |  |  |  |  | Information Management Un |  | 
 |  |  |  |  | Market Price Index in Syr |  | 
 |  |  |  |  |  |  | 
 |  |  |  |  |  |  | 
```

* DuckDB `7dfbd9680cba_u1_t1`: 4 rows; columns Type, Cleaned, Timeline, Date of Data, 2024 - September, column_6, is_total_row
* DuckDB `7dfbd9680cba_u1_t2`: 1 rows; columns column_1, column_2, column_3, column_4, column_5, column_6, column_7, column_8, column_9, is_total_row
* DuckDB `7dfbd9680cba_u2_t1`: 4452 rows; columns #, Year, Month, Admin1Pcode, Admin3Pcode, Governorate - Admin1, Sub-district - Admin3, Category, Commodity, Price

### hdx_uae_admin_boundaries.xlsx

OCHA (HDX) — CC BY-IGO  
<https://data.humdata.org/dataset/23d41c1f-41ef-4957-a47e-b8c08c984d83/resource/5bdc25ec-57d5-4c54-824e-06d96f9f7fda/download/are_admin_boundaries.xlsx>  
languages: en; signals: chars=15946, plausibility=1.0, letter_share=0.196, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.77, reversed_article=0.0, noisy_tokens=0.0

*start (sheet are_admin0, direct)*

```
iso2 iso3 adm0_name adm0_name1 adm0_name2 adm0_name3 adm0_pcode valid_on valid_to version area_sqkm lang lang1 lang2 lang3 center_lat center_lon
AE ARE United Arab Emirates الإمارات العربية المتحدة AE 2023-05-15 v01 70926.93597631 en ar 24.35065817 55.1468601
```

*first table (sheet are_admin0, 2 rows x 17 cols)*

```
iso2 | iso3 | adm0_name | adm0_name1 | adm0_name2 | adm0_name3 | adm0_pcode | valid_on
AE | ARE | United Arab Emirates | الإمارات العربية المتحدة |  |  | AE | 2023-05-15
```

* DuckDB `5fee025bf46f_u1_t1`: 1 rows; columns iso2, iso3, adm0_name, adm0_name1, adm0_name2, adm0_name3, adm0_pcode, valid_on, valid_to, version
* DuckDB `5fee025bf46f_u2_t1`: 1 rows; columns iso2, iso3, adm0_name, adm0_name1, adm0_name2, adm0_name3, adm0_pcode, valid_on, valid_to, area_sqkm
* DuckDB `5fee025bf46f_u3_t1`: 7 rows; columns adm1_name, adm1_name1, adm1_name2, adm1_name3, adm1_pcode, adm0_name, adm0_name1, adm0_name2, adm0_name3, adm0_pcode

### kitab_al_muwashsha_1886_scan.pdf

Wellcome Library (Internet Archive) — Public Domain Mark 1.0  
<https://www.archive.org/download/b30095852/b30095852.pdf>  
languages: en; signals: chars=5529, plausibility=0.991, letter_share=0.852, presentation_forms=0.0, reversed_words=0.01, mojibake=0.0, valid_words=0.998, article_share=0.289, reversed_article=0.04, noisy_tokens=0.008

*start (p.1, direct)*

```
KITAB AL-MUWASSA
OF
ABU 'T-TAYYIB MUHAMMED IBN ISHAQ AL-WASSA
EDITED FROM THE MANUSCRIPT OF LEYDEN
BY
RUDOLPH E. BRUNNOW 28.10.
[text from image] إسحاق
ae 476
Leven E. J. BRILL 1886
```

*p.2 (ocr)*

```
22501405235
```


### ksu_powerpoint_training_ar.pdf

King Saud University (faculty page) — published university material  
<https://faculty.ksu.edu.sa/sites/default/files/tdryb_powerpoint.pdf>  
languages: ar, en; signals: chars=1917, plausibility=1.0, letter_share=0.968, presentation_forms=0.0, reversed_words=0.017, mojibake=0.0, valid_words=1.0, article_share=0.251, reversed_article=0.06, noisy_tokens=0.0

*start (p.1, direct)*

```
1 قم بإنشاء عرض تقديمي للموضوع التالي: - 2 أنشئ عدد مناسب من الشرائح. - 3 قم بإدراج صور)قصاصة فنية( مناسبة على كل شريحة حسب تصورك. - 4 اختر تصميم مناسب لكل شريحة - 5 قم بعمل حركة مخصصة لكل كائن على الشرائح. - 6 أضف أزرار إجراءات في كل شريحة لإلنتقال إلى الشريحة التالية والسابقة.
7 اضف رقم الشريحة والتأريخ والتذييل باسمك.
إنها ال نسانية بعينها أعلن وزير الصحة الدكتور توفيق بن فوزان الربيعة عن صدور أمر خادم الحرمين الشريفين الملك ل جميع ال م و اطن ين والمقيمين ومخالف ي ً سلمان بن عبدالعزيز آل سعود
```

*p.2 (ocr)*

```
madam@ksu.edu.sa
```


### moh_policies_guide_offices_ar.pdf

Saudi Ministry of Health — published government document (moh.gov.sa terms)  
<https://www.moh.gov.sa/Documents/Policies-procedures-guide-offices-MOH.pdf>  
languages: ar; signals: chars=10582, plausibility=0.991, letter_share=0.969, presentation_forms=0.0, reversed_words=0.001, mojibake=0.0, valid_words=1.0, article_share=0.379, reversed_article=0.0, noisy_tokens=0.002

*start (p.1, direct)*

```
[نص من صورة] وزارة الصحة Ministry of Health
دلـيـــــــــــــل
سياسات وإجراءات تنظيم العمل لمكاتب وزارة الصحة
```

*p.2 (direct)*

```
[نص من صورة] وزارة الصحة Ministry of Health
الهدف من الدليل
يهدف هذا الدليل إلى حوكمة و توحيد إجراءات العمل بين مكاتب فروع الوزارة، والتقليل من اختلافات في أداء ادوار لدارات التابعة لفروع وزارة الصحة في المناطق / المحافظات .
كما ننوه أن الدليل يتم التحديث عليه بشكل دوري بما يتواكب مع المرحلة التحولية.
[نص من صورة] وزارة الصحة Ministry of Health
```

*first table (p.4, 8 rows x 4 cols)*

```
عنوان السياسة | رقم السياسة | صفحات السياسة | بديل للسياسة رقم
سياسة إيضاح مهام فرق مكتب |  |  | NA
مستوى السياسة (نوع السياس | تاريخ الاعتماد | تاريخ التطبيق | تاريخ المراجعة القادمة
سياسة مشتركة |  |  | 
الغرض |  |  | نطاق التطبيق
حوكمة وتوضيح المهام والمس | حوكمة وتوضيح المهام والمس | حوكمة وتوضيح المهام والمس | مكتب وزارة الصحة.
```

* DuckDB `3be35091368a_u4_t1`: 7 rows; columns عنوان السياسة, رقم السياسة, صفحات السياسة, بديل للسياسة رقم, is_total_row
* DuckDB `3be35091368a_u6_t1`: 6 rows; columns عنوان السياسة, رقم السياسة, صفحات السياسة, بديل للسياسة رقم, is_total_row
* DuckDB `3be35091368a_u8_t1`: 5 rows; columns عنوان السياسة, رقم السياسة, صفحات السياسة, بديل للسياسة رقم, is_total_row

### moh_services_model_ar.pdf

Saudi Ministry of Health — published government document (moh.gov.sa terms)  
<https://www.moh.gov.sa/Ministry/About/Health%20Policies/033.pdf>  
languages: ar, en; signals: chars=7051, plausibility=0.998, letter_share=0.952, presentation_forms=0.0, reversed_words=0.003, mojibake=0.0, valid_words=1.0, article_share=0.401, reversed_article=0.0, noisy_tokens=0.002

*start (p.1, direct)*

```
[نص من صورة] برنامج التحول الوطني
[نص من صورة] رؤية VISION 2030 المملكة العربية السعودية KINGDOM OF SAUDI ARABIA
[نص من صورة] وزارة الصحة Ministry of Health
ح مقت ر ر ر رتية ئ نموذج الخدمات الصحية والمنافذ ال ئ 
 
بالمطارات والموان ومحطات القطار
V.1
```

*p.2 (ocr)*

```
©GCMGM
```

*first table (p.9, 18 rows x 4 cols)*

```
المنشأة | الجهة المشغلة | حزمة الخدمات  الصحية | مقدم الخدمة
مطارات مناطق  الحج | الهيئة العامة  ي للط   تا | P | وزارة الصحة )الصحة العامة
مطارات مناطق  الحج | الهيئة العامة  ي للط   تا | C |   وزارة الصحة )عيادات ضي
مطارات مناطق  الحج | الهيئة العامة  ي للط   تا | R | وزارة الصحة )إدارة الطوار
مطارات مناطق  الحج | الهيئة العامة  ي للط   تا | E | الجهات ذات االختصاص )هيئة
مطارات مناطق  الحج | الهيئة العامة  ي للط   تا | O | الجهة المشغلة أو جهة متعا
```

* DuckDB `0db66d53877a_u9_t1`: 17 rows; columns المنشأة, الجهة المشغلة, حزمة الخدمات الصحية, مقدم الخدمة, is_total_row
* DuckDB `0db66d53877a_u10_t1`: 12 rows; columns column_1, column_2, R, وزارة الصحة )إدارة الطوارئ بمديرية الشئون الصحية بالمنطقة(, is_total_row

### moh_strategic_plan_faolex_ar.pdf

Saudi Ministry of Health (via FAOLEX) — published government document  
<https://faolex.fao.org/docs/pdf/sau216363.pdf>  
languages: ar, en; signals: chars=15317, plausibility=1.0, letter_share=0.83, presentation_forms=0.0, reversed_words=0.024, mojibake=0.0, valid_words=0.985, article_share=0.263, reversed_article=0.002, noisy_tokens=0.014

*start (p.1, ocr)*

```
وزارة الصحة Ministry of Health وزارة الصحة Ministry of Health الخطة الاستراتيجية 1441 – 1445ه 1
```

*p.2 (ocr)*

```
بسم الله الرحمن الرحيم وزارة الصحة Ministry of Health 2
```


### momah_comm_plan_slides_ar.pdf

Saudi Ministry of Municipalities and Housing — published government document (momah.gov.sa terms)  
<https://momah.gov.sa/sites/default/files/2026-03/dlyl%20bna%20alkhtt%20alatsalyt_1.pptx_.pdf>  
languages: ar, en; signals: chars=3107, plausibility=1.0, letter_share=0.939, presentation_forms=0.0, reversed_words=0.018, mojibake=0.0, valid_words=1.0, article_share=0.326, reversed_article=0.006, noisy_tokens=0.002

*start (p.1, ocr)*

```
دليل بناء الخطة الاتصالية حملة إعلامية، تسويقية، علاقات عامة وزارة البلديات والإسكان Ministry of Municipalities and Housing إعداد الإدارة العامة للإعلام والاتصال المؤسسى الدليل بناء الخطة الاتصالية حملة إتاحة تسويقية، علاقات عامة نسخة العاشرة | 25 أغسطس 2025 م
```

*p.2 (ocr)*

```
وزارة البلديات والإسكان Ministry of Municipalities and Housing
```


### nca_corporate_policy_template_ar.docx

Saudi National Cybersecurity Authority — published template (NCA terms; illustrative example)  
<https://cdn.nca.gov.sa/ar/corporate_cybersecurity_policy_template_v1.0-ar.docx>  
languages: ar; signals: chars=10805, plausibility=1.0, letter_share=0.952, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.378, reversed_article=0.0, noisy_tokens=0.103

*start (p.1, direct)*

```
هذا المربع مخصّص لأغراض توجيهية. احذف جميع المربعات التوجيهية بعد تعبئة النموذج. يجب تحرير البنود الملوّنة باللون الأزرق بصورة مناسبة. ويجب إزالة التظليل الملون بعد إجراء التعديلات.
أدخل شعار الجهة بالضغط على الصورة الموضحة.
.
نموذج السياسة العامة للأمن السيبراني
استبدل <اسم الجهة> باسم الجهة في مجمل صفحات الوثيقة. وللقيام بذلك، اتبع الخطوات التالية:
اضغط على مفتاحي "Ctrl" و"H" في الوقت نفسه.
أضف "<اسم الجهة>" في مربع البحث عن النص.
أدخل الاسم الكامل لجهتك في مربع "استبدال" النص.
اضغط على "المزي
```

*first table (p.1, 4 rows x 2 cols)*

```

التاريخ: | 
الإصدار: | 
المرجع: | 
```

* DuckDB `20a700cf93a3_u1_t1`: 1 rows; columns التوقيع, التاريخ, الاسم, الدور, is_total_row
* DuckDB `20a700cf93a3_u1_t2`: 1 rows; columns النسخة, التاريخ, عُدلَ بواسطة, أسباب التعديل, is_total_row

### nca_procedure_template_ar.docx

Saudi National Cybersecurity Authority — published template (NCA terms; illustrative example)  
<https://backend.nca.gov.sa/api/public/cms/files/d327f09e-78c1-4b8a-8dbe-95d96e767769_PROCEDURE_Cybersecurity-Document-Development-Procedure_Template_ar_v0.4.docx>  
languages: ar; signals: chars=9981, plausibility=1.0, letter_share=0.971, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.419, reversed_article=0.0, noisy_tokens=0.04

*start (p.1, direct)*

```
هذا المربع مخصّص لأغراض توجيهية. احذف جميع المربعات التوجيهية بعد تعبئة النموذج. يجب تحرير البنود الملوّنة باللون الأزرق بصورة مناسبة. والبنود الملوّنة باللون الأخضر هي أمثلة يجب حذفها. ‏ ويجب إزالة التظليل الملوّن بعد إجراء التعديلات.
أدخل شعار الجهة بالضغط على الصورة الموضحة.
نموذج إجراء تطوير وثائق الأمن السيبراني
اختر التصنيف اختر التصنيف
التاريخ:
الإصدار:
المرجع: استبدل <اسم الجهة> باسم الجهة في مجمل صفحات الوثيقة. وللقيام بذلك، اتبع الخطوات التالية: اضغط على مفتاحي "Ctrl" و"H" في الوقت نفس
```

*first table (p.1, 4 rows x 3 cols)*

```
اختر التصنيف | اختر التصنيف | 
التاريخ: | 
الإصدار: | 
المرجع: | استبدل <اسم الجهة> باسم ا
```

* DuckDB `41378f954ff3_u1_t1`: 1 rows; columns الدور, المسمى الوظيفي, الاسم, التاريخ, التوقيع, is_total_row
* DuckDB `41378f954ff3_u1_t2`: 1 rows; columns النسخة, التاريخ, عٌدلَ بواسطة, أسباب التعديل, is_total_row
* DuckDB `41378f954ff3_u1_t3`: 1 rows; columns معدل المراجعة, التاريخ لأخر مراجعة, تاريخ المراجعة القادمة, is_total_row

### nca_risk_management_template_ar.docx

Saudi National Cybersecurity Authority — published template (NCA terms; illustrative example)  
<https://cdn.nca.gov.sa/ar/cybersecurity_risk_management_policy_template_v1.0.docx>  
languages: ar; signals: chars=6502, plausibility=1.0, letter_share=0.946, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=0.998, article_share=0.353, reversed_article=0.0, noisy_tokens=0.062

*start (p.1, direct)*

```
هذا المربع مخصّص لأغراض توجيهية. احذف جميع المربعات التوجيهية بعد تعبئة النموذج. يجب تحرير البنود الملوّنة باللون الأزرق بصورة مناسبة. ويجب إزالة التظليل الملون بعد إجراء التعديلات.
أدخل شعار الجهة بالضغط على الصورة الموضحة.
نموذج سياسة إدارة مخاطر الأمن السيبراني
التاريخ:
الإصدار:
المرجع: استبدل <اسم الجهة> باسم الجهة في مجمل صفحات الوثيقة. وللقيام بذلك، اتبع الخطوات التالية: اضغط على مفتاحي "Ctrl" و"H" في الوقت نفسه. أضف "<اسم الجهة>" في مربع البحث عن النص. أدخل الاسم الكامل لجهتك في مربع "است
```

*first table (p.1, 4 rows x 2 cols)*

```

التاريخ: | 
الإصدار: | 
المرجع: | استبدل <اسم الجهة> باسم ا
```

* DuckDB `569203049ee7_u1_t1`: 1 rows; columns التوقيع, التاريخ, الاسم, الدور, is_total_row
* DuckDB `569203049ee7_u1_t2`: 1 rows; columns أسباب التعديل, عُدّل بواسطة, التاريخ, النسخة, is_total_row

### un_1398124_ar.pdf

United Nations — UN public document  
<https://digitallibrary.un.org/record/4038335/files/1398124_AR.pdf>  
languages: ar, en; signals: chars=12725, plausibility=0.998, letter_share=0.946, presentation_forms=0.0, reversed_words=0.049, mojibake=0.0, valid_words=0.998, article_share=0.246, reversed_article=0.0, noisy_tokens=0.009

*start (p.1, direct)*

```
[نص من صورة] التقرير السنوي 2016
[نص من صورة] UNITED NATIONS الاسكوا ESCWA
التنمية المستدامة من الرؤية إلى التنفيذ
```

*p.2 (direct)*

```
اللجنة االقتصادية واالجتماعية لغربي آسيا )اإلسكوا(
[نص من صورة] التقرير السنوي 2016
التنمية المستدامة من الرؤية إلى التنفيذ
[نص من صورة] UNITED NATIONS الاسوا ESCWA
```


### un_a_ac96_917_1999_ar.pdf

United Nations (UNHCR Executive Committee) — UN public document  
<https://digitallibrary.un.org/record/277551/files/A_AC.96_917-AR.pdf>  
languages: ar; signals: chars=9792, plausibility=1.0, letter_share=0.928, presentation_forms=0.0, reversed_words=0.0, mojibake=0.0, valid_words=1.0, article_share=0.341, reversed_article=0.007, noisy_tokens=0.003

*start (p.1, ocr)*

```
الأمم المتحدة A Distr. GENERAL A/AC.96/917* 27 July 1999 ARABIC Original: ENGLISH اللجنة التنفيذية لبرنامج المفوض السامي الدورة الخمسون تقرير مجلس مراجعي الحسابات إلى الجمعية العامة عن حسابات صناديق التبرعات التي يديرها مفوض الأمم المتحدة السامي لشؤون اللاجئين عن السنة المنتهية في ٣١ كانون الأول/ديسمبر ١٩٩٨* * أُعيد إصدارها لأسباب فنية. ** ثمة مرفق يتضمن إجراءات المتابعة التي اتخذتها الإدارة لتنفيذ التوصيات التي قدمها المجلس في تقريره عن عام ١٩٩٧، فضلاً عن تعليقات المجلس. (A) GE.99-03772
```

*p.2 (ocr)*

```
A/AC.96/917 Page 2 المحتويات الفصل الصفحة الأول - تقرير مجلس مراجعي الحسابات ٣ - ٣٢ موجز ٣ - ٤ ألف - مقدمة ٥ - ٨ باء - المسائل المالية ٨ - ١٤ جيم - المسائل الإدارية ١٤ - ٣٢ دال - شكر وتقدير ٣٢ مرفق متابعة الإجراءات المتخذة لتنفيذ التوصيات التي قدمها مجلس مراجعي الحسابات في تقريره عن السنة المنتهية في ٣١ كانون الأول/ديسمبر ١٩٩٧ ٣٣ - ٣٨ الثاني - رأي مراجعي الحسابات ٣٩ الثالث - بيان بمسؤوليات المفوض السامي والموافقة على البيانات المالية ٤٠ الرابع - البيانات المالية للسنة المنتهية في ٣١ كانون الأول/
```


### wb_development_committee_ar.pdf

World Bank — public consultation document (World Bank terms of use)  
<https://consultations.worldbank.org/content/dam/sites/consultations/doc/migration/DevelopmentCommitteePaper-AR.pdf>  
languages: ar; signals: chars=17415, plausibility=1.0, letter_share=0.965, presentation_forms=0.0, reversed_words=0.025, mojibake=0.0, valid_words=1.0, article_share=0.338, reversed_article=0.0, noisy_tokens=0.0

*start (p.1, second)*

```
[نص من صورة] مجموعة البنك الدولي
تطور مجموعة البنك الدولي: تقرير إلى المحافظين
لجنة التنمية
مارس/آذار 2023
نُشِ رت هذه الوثيقة في الأصل باللغة الإنجليزية. وفي حالة وجود أي اختلافات بين النسخة المترجمة والأصل، لا ي ُ عتد إلا بالوثيقة الأصلية التي صدرت باللغة الإنجليزية .
```

*p.7 (direct)*

```
[نص من صورة] الرؤية والرسالة رؤيتنا هي إيجاد عالم خالٍ من الفقر. رسالتنا المقترحة المؤقتة المعززة هي القضاء على الفقر المدقع وتعزيز الرخاء المشترك من خلال تعزيز التنمية المستدامة والقادرة على الصمود والشاملة للجميع. نموذج العمل اللبنات الأساسية نهج مجموعة البنك الدولي الواحد والتعاقبي المعارف النموذج الفُطري الشراكات من أجل تحقيق أهداف التنمية المستدامة الأهداف توسيع نطاق الأثر وتعظيم الاستفادة منه مساندة النواتج الفُطرية الجيدة مع التصدي في الوقت نفسه للتحديات العالمية المشاركة على المستويين ال
```


### wb_mena_update_2025_ar.pdf

World Bank — CC BY 3.0 IGO  
<https://documents1.worldbank.org/curated/en/099727204232525914/pdf/IDU-2caa361a-cb96-4c47-8246-ec493aa50397.pdf>  
languages: ar; signals: chars=15808, plausibility=1.0, letter_share=0.942, presentation_forms=0.0, reversed_words=0.049, mojibake=0.0, valid_words=1.0, article_share=0.263, reversed_article=0.0, noisy_tokens=0.001

*start (p.1, direct)*

```
كيف يمكن للقطاع الخاص تعزيز النمو أ أوسط وشمال أفريقيا
في منطقة الشرق األ
[نص من صورة] أبريل/نيسان 2025
[نص من صورة] روبرتا غاتي، هارون أوندر، عاصف م. إسلام، جيسيكا توريس، جيانلوكا ميلي، فيديريكو بينيت، سومين تشون، رنا لطفي، إلياس سوفانوف Public Disclosure Authorized
[نص من صورة] مجموعة البنك الدولي
```

*p.3 (direct)*

```
أ وسط وشمال أفريقيا تقرير أحدث المستجدات الا ر أ
ر قتصادية لمنطقة الرشق األ أبريل/نيسان 2025
أ وسط كيف يمكن للقطاع الخاص تعزيز النمو في منطقة الشرق األ وشمال أفريقيا
[نص من صورة] مجموعة البنك الدولي
```


### wb_wdr2019_overview_ar.pdf

World Bank — CC BY 3.0 IGO (World Bank Open Knowledge Repository)  
<https://documents1.worldbank.org/curated/en/183231543324703827/pdf/WDR2019-Overview-Arabic.pdf>  
languages: ar; signals: chars=5793, plausibility=0.999, letter_share=0.884, presentation_forms=0.0, reversed_words=0.023, mojibake=0.0003, valid_words=1.0, article_share=0.305, reversed_article=0.003, noisy_tokens=0.003

*start (p.1, ocr)*

```
تقرير رئيسي لمجموعة البنك الدولي 2019 تقرير عن التنمية في العالم الطبيعة المتغيرة للعمل عرض عام مجموعة البنك الدولي يمكن تحميل التقرير كاملاً من على الموقع الآتي: http://www.worldbank.org/en/publication/wdr2019
```

*p.3 (second)*

```
[نص من صورة] تقرير عن التنمية في العالم 2019
تقرير عن التنمية في العالم 2019
الطبيعة
المتغى
ي ة للعمل
عرض عام
```


