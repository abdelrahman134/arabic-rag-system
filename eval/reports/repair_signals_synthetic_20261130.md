# Arabic repair rules and quality signals: synthetic

Generated 2026-11-30T16:24:16.298344+00:00. 13 PDF pages with a text layer; raw = the primary extractor's text before repairs. No ground truth: false positives are judged by reading the examples.

## Repair rules

| rule | pages | matches |
|---|---:|---:|
| reversed_word | 0 | 0 |
| split_tanween | 3 | 5 |
| percent_before_number | 3 | 3 |
| arabic_comma_before_number | 1 | 1 |
| flipped_code | 1 | 1 |
| period_before_number | 1 | 1 |
| stray_brackets | 1 | 1 |

### Examples (before → after)

**arabic_comma_before_number**

* `annual_report_2025.pdf` p.2
  ```
  BEFORE: حو 185 مليون ريال، بنمو قدره %10 عن عام ،2024 مدفوعة بنمو قطاع المياه والطاقة. وتعمل 
  AFTER:  حو 185 مليون ريال، بنمو قدره 10% عن عام 2024، مدفوعة بنمو قطاع المياه والطاقة. وتعمل 
  ```

**flipped_code**

* `supply_contract_C-2026-118.pdf` p.1
  ```
  BEFORE: عقد رقم -2026-118C ⏎ ) ( ) أبرم هذا العقد بين شركة رمال الشر
  AFTER:  عقد رقم C-2026-118 ⏎ أبرم هذا العقد بين شركة رمال الشر
  ```

**percent_before_number**

* `annual_report_2025.pdf` p.2
  ```
  BEFORE:  عام 2025 نحو 185 مليون ريال، بنمو قدره %10 عن عام ،2024 مدفوعة بنمو قطاع المياه وا
  AFTER:   عام 2025 نحو 185 مليون ريال، بنمو قدره 10% عن عام 2024، مدفوعة بنمو قطاع المياه وا
  ```
* `research_brief_two_column.pdf` p.1
  ```
  BEFORE: بية في الجبيل خفضت استهلاك الطاقة بنسبة %18 مقارنة بخط الأساس، دون التأثير على جودة
  AFTER:  بية في الجبيل خفضت استهلاك الطاقة بنسبة 18% مقارنة بخط الأساس، دون التأثير على جودة
  ```
* `supply_contract_C-2026-118.pdf` p.1
  ```
  BEFORE: تزم الطرف الثاني بتقديم ضمان بنكي بنسبة %10 من قيمة العقد.
  AFTER:  تزم الطرف الثاني بتقديم ضمان بنكي بنسبة 10% من قيمة العقد.
  ```

**period_before_number**

* `restructuring_plan_2027.pdf` p.1
  ```
  BEFORE: طاع العمليات والسلامة ا رابتعا ً من عام .2027
  AFTER:  طاع العمليات والسلامة اعتباراً من عام 2027.
  ```

**split_tanween**

* `research_brief_two_column.pdf` p.2
  ```
  BEFORE:  والسلامة في جميع مراحل تنفيذ المشاريع، ا ءدب ً من التصميم وحتى التسليم النهائي للعميل.
  AFTER:   والسلامة في جميع مراحل تنفيذ المشاريع، بدءاً من التصميم وحتى التسليم النهائي للعميل.
  ```
* `research_brief_two_column.pdf` p.1
  ```
  BEFORE:  والسلامة في جميع مراحل تنفيذ المشاريع، ا ءدب ً من التصميم وحتى التسليم النهائي للعميل.
  AFTER:   والسلامة في جميع مراحل تنفيذ المشاريع، بدءاً من التصميم وحتى التسليم النهائي للعميل.
  ```
* `research_brief_two_column.pdf` p.1
  ```
  BEFORE:  والسلامة في جميع مراحل تنفيذ المشاريع، ا ءدب ً من التصميم وحتى التسليم النهائي للعميل.
  AFTER:   والسلامة في جميع مراحل تنفيذ المشاريع، بدءاً من التصميم وحتى التسليم النهائي للعميل.
  ```

**stray_brackets**

* `supply_contract_C-2026-118.pdf` p.1
  ```
  BEFORE: ) ( ) أبرم هذا العقد بين شركة رمال الشرق للحلول الهندسية الطرف الأول وشركة المدى للمقاولات الطرف ( الثاني لتوريد وتركيب مضخات محطة الضخ الرئيسية.
  AFTER:  أبرم هذا العقد بين شركة رمال الشرق للحلول الهندسية الطرف الأول وشركة المدى للمقاولات الطرف الثاني لتوريد وتركيب مضخات محطة الضخ الرئيسية.
  ```

## Quality signals on raw text

Pages whose raw text scores below 0.75: 0 of 13.

| signal | pages where it fired |
|---|---:|
| reversed Arabic words | 1 |

Systemic reversal (repair not trusted, > 10% marker-reversed words): 0 pages.

### Pages below the threshold (for manual review)

| file | page | raw score | reasons | path chosen | final score | review |
|---|---:|---:|---|---|---:|---|

Samples of flagged pages (first 300 characters of raw text):


