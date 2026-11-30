# Arabic repair rules and quality signals: real_world

Generated 2026-11-30T18:02:26.041203+00:00. 105 PDF pages with a text layer; raw = the primary extractor's text before repairs. No ground truth: false positives are judged by reading the examples.

## Repair rules

| rule | pages | matches |
|---|---:|---:|
| reversed_word | 30 | 329 |
| split_tanween | 0 | 0 |
| percent_before_number | 7 | 50 |
| arabic_comma_before_number | 13 | 33 |
| flipped_code | 1 | 1 |
| period_before_number | 2 | 2 |
| stray_brackets | 8 | 11 |

### Examples (before → after)

**arabic_comma_before_number**

* `arab_sdr_2015_ar.pdf` p.3
  ```
  BEFORE: نة األمم المتحدة االقتصادية واالجتماعية ،11-8575 بيروت، لبنان. ⏎ لغربي آسيا )اإلسكوا(
  AFTER:  نة األمم المتحدة االقتصادية واالجتماعية 11،-8575 بيروت، لبنان. ⏎ لغربي آسيا )اإلسكوا(
  ```
* `arab_sdr_2015_ar.pdf` p.9
  ```
  BEFORE: ُّ ُّ التغير في درجات الحرارة في الفترة ،2100-2081 نسبة إلى ما هي عليه في الفترة المر
  AFTER:  ُّ ُّ التغير في درجات الحرارة في الفترة 2100،-2081 نسبة إلى ما هي عليه في الفترة المر
  ```
* `arab_sdr_2015_ar.pdf` p.9
  ```
  BEFORE:  ّ رات في معدالت هطول األمطار في الفترة ،2100-2081 نسبة إلى الفترة المرجعية -1986 200
  AFTER:   ّ رات في معدالت هطول األمطار في الفترة 2100،-2081 نسبة إلى الفترة المرجعية -1986 200
  ```

**flipped_code**

* `wb_development_committee_ar.pdf` p.3
  ```
  BEFORE: مل بشأن تغي 2CO ثان ي أك س يد الكربون - -19COVID مرض فيروس كورونا المستجد 2019 )كوفيد 19
  AFTER:  مل بشأن تغي 2CO ثان ي أك س يد الكربون - COVID-19 مرض فيروس كورونا المستجد 2019 )كوفيد 19
  ```

**percent_before_number**

* `wb_mena_update_2025_ar.pdf` p.5
  ```
  BEFORE: أل وشمال أفريقيا لادعمًا متواضًعًا قدره %1.9 في المتوسط في عام 2024؛ غير أنه ارابتعا
  AFTER:  أل وشمال أفريقيا لادعمًا متواضًعًا قدره 1.9% في المتوسط في عام 2024؛ غير أنه ارابتعا
  ```
* `wb_mena_update_2025_ar.pdf` p.5
  ```
  BEFORE: ارع وتيرة هذا المعدل بشكل طفيف ليصل إلى %2.6 في عام ،2025 وإلى %3.7 في عام .2026 ومع
  AFTER:  ارع وتيرة هذا المعدل بشكل طفيف ليصل إلى 2.6% في عام 2025، وإلى 3.7% في عام .2026 ومع
  ```
* `wb_mena_update_2025_ar.pdf` p.5
  ```
  BEFORE: كل طفيف ليصل إلى %2.6 في عام ،2025 وإلى %3.7 في عام .2026 ومع ذلك، ال تزال هذه التوق
  AFTER:  كل طفيف ليصل إلى 2.6% في عام 2025، وإلى 3.7% في عام .2026 ومع ذلك، ال تزال هذه التوق
  ```

**period_before_number**

* `wb_development_committee_ar.pdf` p.4
  ```
  BEFORE: يد من الد ارسة بعد اجتماعات الربيع لعام .2023 ⏎ . 2 يتطلب الوضع الراهن اتخاذ إجراءات مو
  AFTER:  يد من الد ارسة بعد اجتماعات الربيع لعام .2023 ⏎ . 2 يتطلب الوضع الراهن اتخاذ إجراءات مو
  ```
* `wb_development_committee_ar.pdf` p.8
  ```
  BEFORE: راسة بعد اجتماعات الربيع في أبريل/نيسان .2023 ⏎ . 2 التصدي للتحديات في مشهد سريع التغير
  AFTER:  راسة بعد اجتماعات الربيع في أبريل/نيسان .2023 ⏎ . 2 التصدي للتحديات في مشهد سريع التغير
  ```

**reversed_word**

* `kitab_al_muwashsha_1886_scan.pdf` p.5
  ```
  BEFORE:  also usually styled ⏎ »the Grammarian" .(ىيحنلا(‎ ⏎ 2) For لمح‎ نب Xo" read of course كمح
  AFTER:   also usually styled ⏎ »the Grammarian" .(النحيى(‎ ⏎ 2) For لمح‎ نب Xo" read of course كمح
  ```
* `kitab_al_muwashsha_1886_scan.pdf` p.5
  ```
  BEFORE: se and on .م‎ ,"ا 1. 5 falsely written .ىشوملا‎ ofr. p. ai. ⏎ 5) Cfr. Dozy, Suppl. voce 
  AFTER:  se and on .م‎ ,"ا 1. 5 falsely written .الموشى‎ ofr. p. ai. ⏎ 5) Cfr. Dozy, Suppl. voce 
  ```
* `kitab_al_muwashsha_1886_scan.pdf` p.5
  ```
  BEFORE:  ofr. p. ai. ⏎ 5) Cfr. Dozy, Suppl. voce .ىو‎ ⏎ 6) Fligel, Grammat. Schulen p. 129.
  AFTER:   ofr. p. ai. ⏎ 5) Cfr. Dozy, Suppl. voce .وى‎ ⏎ 6) Fligel, Grammat. Schulen p. 129.
  ```

**stray_brackets**

* `kitab_al_muwashsha_1886_scan.pdf` p.8
  ```
  BEFORE: The Index to the chapters is also a later addition. The principal orthographical peculiarities are: 1) the } of verbal forms ending in le is constantly omitted;
  AFTER:  The Index to the chapters is also a later addition. The principal orthographical peculiarities are: 1) the } of verbal forms ending in le is constantly omitted;
  ```
* `arab_sdr_2015_ar.pdf` p.8
  ```
  BEFORE: ص. 73 ً لصفع زوجته أو ضربها )الفئة العمرية 49-15 ( ً شرعيا الشكل 39-3 نسبة النساء اللواتي يعطين الرجل مبررا
  AFTER:  ص. 73 ً لصفع زوجته أو ضربها )الفئة العمرية 49-15 ً شرعيا الشكل 39-3 نسبة النساء اللواتي يعطين الرجل مبررا
  ```
* `moh_services_model_ar.pdf` p.6
  ```
  BEFORE: وان )تعمل تحت إ ( ئ ر شا (
  AFTER:  وان )تعمل تحت إ ئ ر شا 
  ```

## Quality signals on raw text

Pages whose raw text scores below 0.75: 24 of 105.

| signal | pages where it fired |
|---|---:|
| reversed Arabic words | 41 |
| mojibake / replacement characters | 11 |
| implausible characters | 8 |
| symbols inside words (random characters / broken font mapping) | 7 |
| reversed Arabic text (definite article at word end) | 2 |

Systemic reversal (repair not trusted, > 10% marker-reversed words): 12 pages.

### Pages below the threshold (for manual review)

| file | page | raw score | reasons | path chosen | final score | review |
|---|---:|---:|---|---|---:|---|
| kitab_al_muwashsha_1886_scan.pdf | 5 | 0.35 | reversed Arabic words | ocr | 0.98 |  |
| kitab_al_muwashsha_1886_scan.pdf | 6 | 0.13 | reversed Arabic words, reversed Arabic text (definite article at word end) | ocr | 0.99 |  |
| kitab_al_muwashsha_1886_scan.pdf | 7 | 0.00 | reversed Arabic words, reversed Arabic text (definite article at word end) | ocr | 1.00 |  |
| moh_strategic_plan_faolex_ar.pdf | 6 | 0.60 | reversed Arabic words | second | 0.95 |  |
| moh_strategic_plan_faolex_ar.pdf | 10 | 0.00 | reversed Arabic words | second | 0.95 |  |
| momah_comm_plan_slides_ar.pdf | 1 | 0.47 | reversed Arabic words | ocr | 1.00 |  |
| momah_comm_plan_slides_ar.pdf | 3 | 0.50 | reversed Arabic words | ocr | 1.00 |  |
| momah_comm_plan_slides_ar.pdf | 5 | 0.43 | reversed Arabic words | ocr | 1.00 |  |
| un_1398124_ar.pdf | 3 | 0.40 | reversed Arabic words | ocr | 0.99 |  |
| un_1398124_ar.pdf | 4 | 0.71 | reversed Arabic words | second | 0.80 |  |
| un_a_ac96_917_1999_ar.pdf | 1 | 0.11 | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters | ocr | 1.00 |  |
| un_a_ac96_917_1999_ar.pdf | 2 | 0.15 | implausible characters | ocr | 1.00 |  |
| un_a_ac96_917_1999_ar.pdf | 3 | 0.00 | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters | ocr | 1.00 |  |
| un_a_ac96_917_1999_ar.pdf | 4 | 0.00 | symbols inside words (random characters / broken font mapping), implausible characters | ocr | 1.00 |  |
| un_a_ac96_917_1999_ar.pdf | 5 | 0.00 | symbols inside words (random characters / broken font mapping), implausible characters | ocr | 1.00 |  |
| un_a_ac96_917_1999_ar.pdf | 6 | 0.00 | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters | ocr | 1.00 |  |
| un_a_ac96_917_1999_ar.pdf | 7 | 0.00 | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters | ocr | 1.00 |  |
| un_a_ac96_917_1999_ar.pdf | 8 | 0.01 | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters | ocr | 1.00 |  |
| wb_development_committee_ar.pdf | 1 | 0.69 | reversed Arabic words | second | 0.92 |  |
| wb_wdr2019_overview_ar.pdf | 1 | 0.57 | reversed Arabic words, mojibake / replacement characters | ocr | 1.00 |  |
| wb_wdr2019_overview_ar.pdf | 3 | 0.16 | reversed Arabic words, mojibake / replacement characters | second | 0.75 |  |
| wb_wdr2019_overview_ar.pdf | 6 | 0.22 | reversed Arabic words, mojibake / replacement characters | second | 0.75 |  |
| wb_wdr2019_overview_ar.pdf | 7 | 0.56 | reversed Arabic words, mojibake / replacement characters | second | 0.89 |  |
| wb_wdr2019_overview_ar.pdf | 10 | 0.35 | mojibake / replacement characters | second | 0.97 |  |

Samples of flagged pages (first 300 characters of raw text):

* `kitab_al_muwashsha_1886_scan.pdf` p.5
  ```
  PREFACE. ⏎ The text published for the first time in this volume is a work of a comparatively little-known grammarian, who lived in the latter half of the third and beginning of the fourth century A. H. ع(‎ circa A. D. 860—936). His name is given by different authors with slight variations. The Fihrist
  ```
* `kitab_al_muwashsha_1886_scan.pdf` p.6
  ```
  form of the name given on the title-pages of the Manuscript. ⏎ The information we have respecting the author is very meagre. Nothing is known of his origin, except that the name al-A'Trabi proves him to have been of Bedouin extraction. He was a pupil of some of the most distinguished grammarians of hi
  ```
* `kitab_al_muwashsha_1886_scan.pdf` p.7
  ```
  v ⏎ S) 18 — ك. مشوملا 17( — ك. ‎بهذملا (16 — .S ‎ناولسلا (15 بهعذلا ,)ةلسلس: Qifti gives the title of a large work 19) S‏ ضايرلا رز") Book of the Flowers of the Gardens"); and the‏ author himself quotes several others in this book: 20) a dis-‏ quisition on the superiority of truth to falsehood (p. Pf,
  ```
* `moh_strategic_plan_faolex_ar.pdf` p.6
  ```
  مقدمة ⏎ ف ي لفت ٍ ٍةإنسانيةوحكيمةمن والة أم ر هذه البالد "حفظهم هللا"،كفل النظام األساس ي للحك م ب امل م لكةال ع ربي ةال سع وديةالعالج ُ والرعاية الصحية املجانية للمواطنين، حيث نصت املادة )31( من النظام األس عن ى الدولةبالصحةالعامة، اس ي للحك م ع ل ى ُ  ⏎ أن "ت وتوفر الرعاية الصحية لكل مواطن وأ س ر ته 
  ```
* `moh_strategic_plan_faolex_ar.pdf` p.10
  ```
  الت ح و ل ال صح ي ⏎ ع ـ ـم ل مجـ ـ ل س الـ ـ شؤون االق ـ ـتصادي ـ ـةوال ـ ـتنميةم ـ ـنذ ا جـتماع ـ ـهاأل و ل ال ـ ـم نعقد ي ـ ـوم األ ربـعاء 1436/4/22 هـ عـلى تحـديـد تـوجـهات الـدولـة فـيما يـخص األهـداف الـتي أنـش ئ املجـلس مـن أجـلها، حـيث أوصـى بـعدة تـوجـهات، ومـن ضـمنها الـفقرة الـخامـسة عشـرة ا
  ```
* `momah_comm_plan_slides_ar.pdf` p.1
  ```
  دلیل بناء الخطة الاتصالیة حملة إعلامیة، تسویقیة، علاقات عامة ⏎ ٕعداد الإدارەت العامهت للإعلام والاتصال المؤسسیي
  ```
* `momah_comm_plan_slides_ar.pdf` p.3
  ```
  دلیل بناء الخطة الاتصالیة
  ```
* `momah_comm_plan_slides_ar.pdf` p.5
  ```
  امتثــالاً لمضامــین رؤیــة المملكــة 2030 فــي تأســیس منھجیــة متكاملــة للعمــل، وتقدیمھــا وفــق أفضــل الممارســات، یطیــب للإدارة العامـة للإعلام والاتصال المؤسسـي، أن تقـدِّم ھـذا الدلیـل الاسترشـادي، لإعـداد العـروض التقدیمیـة للخطـط الاتصالیة والحمـلات؛ بھـدف توحیـد الجھـود وتكاملھـا، نتطلع
  ```
* `un_1398124_ar.pdf` p.3
  ```
  © 2016 األمم المتحدة ⏎ ً ⏎ ً ا ⏎ جميع الحقوق محفوظة عالمي ⏎ ٕ طلبــات )ا ٔ عــادة( طبــع مقتطفــات مــن المطبوعــة ا َّ َّ و تصويرهــا توج ٕ ٕ ــه الــى لجنــة األمــم المتحــدة االقتصاديــة واالجتماعيــة ٓ لغربـي اسـيا )اإلسـكوا(. ⏎ ّ ّ جميــع الطلبــات األخــرى المتعلقــة بالحقــوق والتراخيــص وال ســيما ا
  ```
* `un_1398124_ar.pdf` p.4
  ```
  وعـام 2016 ً ً هـو أيضـا األخيـر لواليتـي التـي كان لــي خاللهــا شــرف الخدمــة فــي األمــم المتحــدة، فــي منصــب وكيلــة األميــن العــام ً ً واألمينــة التنفيذيــة لإلســكوا. وكان لــي يومــا شــرف الخدمــة فــي حكومــة األردن، حيــث شــغلت منصــب نائــب رئيــس الــوزراء، وخدمــة األمـم المتحـد
  ```
* `un_a_ac96_917_1999_ar.pdf` p.1
  ```
  Distr. GENERAL A/AC.96/917* 27 July 1999 ARABIC Original: ENGLISH W º Sv¦W º v^¦ ⏎ Ul§¶§_UiW Yh[§Y`§ Álf§©±Ãg§ ⏎ ªUWUlc »w YUx§Yx`§¥ªUWUlc§x`§i k` ii[  ÁÃNn Ul§©gc[§§¶ Uig [§ªUwiW[§¯Up Ï××ÖiWl¯¿Ã§ÁUÑÏ~ Y[§Y
  ```
* `un_a_ac96_917_1999_ar.pdf` p.2
  ```
   ÑÐÑ ⏎ ªU[c§
  ```

