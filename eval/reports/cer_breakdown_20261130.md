# CER breakdown (Phase 2 review)

Generated 2026-11-30T14:12:50.065400+00:00. Method: see module docstring of `eval/accuracy_breakdown.py`. All CERs are character-weighted over units; word error rates are order-free (multiset) at level L3 and divided by truth words.

## 1. Direct path

**All direct-path units** — strict CER 0.0145 (raw, whitespace counted: 0.0268)

| source of character errors | CER points | share of strict CER |
|---|---:|---:|
| whitespace / line breaks (already excluded from strict CER) | 0.0123 | - |
| punctuation and symbols | 0.0004 | 3% |
| Arabic orthographic variants (diacritics, alef/ya/ta-marbuta, tatweel) | 0.0004 | 2% |
| reading order / layout (incl. table cell order) | 0.0091 | 62% |
| real character / word errors (order-free residual, L4) | 0.0047 | 32% |

**Direct-path units containing tables** — strict CER 0.0309 (raw, whitespace counted: 0.0838)

| source of character errors | CER points | share of strict CER |
|---|---:|---:|
| whitespace / line breaks (already excluded from strict CER) | 0.0529 | - |
| punctuation and symbols | -0.0005 | -2% |
| Arabic orthographic variants (diacritics, alef/ya/ta-marbuta, tatweel) | -0.0001 | -0% |
| reading order / layout (incl. table cell order) | 0.0100 | 32% |
| real character / word errors (order-free residual, L4) | 0.0215 | 70% |

**Direct-path units without tables** — strict CER 0.0112 (raw, whitespace counted: 0.0154)

| source of character errors | CER points | share of strict CER |
|---|---:|---:|
| whitespace / line breaks (already excluded from strict CER) | 0.0041 | - |
| punctuation and symbols | 0.0006 | 5% |
| Arabic orthographic variants (diacritics, alef/ya/ta-marbuta, tatweel) | 0.0004 | 4% |
| reading order / layout (incl. table cell order) | 0.0089 | 79% |
| real character / word errors (order-free residual, L4) | 0.0013 | 12% |

### CER per file type, at every level

| file type | units | CER raw (L0) | CER strict (L1) | no punct (L2) | orthography-normalised (L3) | order-free (L4) | missing words | spurious words |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| doc | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| docx | 29 | 0.020 | 0.014 | 0.014 | 0.013 | 0.000 | 0.0% | 0.0% |
| html | 1 | 0.131 | 0.076 | 0.077 | 0.078 | 0.078 | 5.7% | 0.0% |
| json | 1 | 0.202 | 0.123 | 0.123 | 0.123 | 0.123 | 0.0% | 12.9% |
| log | 1 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| md | 1 | 0.122 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| odt | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| pdf | 13 | 0.011 | 0.003 | 0.001 | 0.000 | 0.000 | 0.0% | 0.0% |
| ppt | 2 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| pptx | 12 | 0.052 | 0.035 | 0.036 | 0.036 | 0.000 | 0.0% | 0.0% |
| rtf | 1 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| txt | 4 | 0.007 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| xml | 1 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| yaml | 1 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |

### File types with more than 1 % missing or spurious words (examples)

**html**: missing 5.7%, spurious 0.0%

* `text/intranet_news.html` (direct): missing ['الاخبار', 'الرئيسيه']; spurious []

**json**: missing 0.0%, spurious 12.9%

* `text/departments.json` (direct): missing []; spurious ['ar', 'code', 'departments', 'en', 'extension', 'floor', 'head', 'name', 'name']


## 2. OCR path

### As deployed: units ingestion routed to OCR (Nuqta-Arabic-OCR-0.8B)

| category | units | CER raw (L0) | CER strict (L1) | no punct (L2) | orthography-normalised (L3) | order-free (L4) | missing words | spurious words |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| all OCR units | 9 | 0.088 | 0.065 | 0.045 | 0.045 | 0.014 | 0.9% | 0.5% |
| image | 5 | 0.097 | 0.070 | 0.036 | 0.034 | 0.016 | 0.9% | 0.9% |
| scanned_page | 2 | 0.012 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| slide_image | 2 | 0.250 | 0.219 | 0.209 | 0.209 | 0.044 | 3.4% | 0.0% |

* `images/incidents_by_quarter_2025.png` (ocr): missing ['الحوادث']; spurious ['المحوادث']
* `presentations/it_roadmap_2026.pptx slide 3` (ocr): missing ['target']; spurious []

### Per OCR model on the same images (OCR benchmark outputs, re-scored)

Diagrams/charts have no single reading order, so their L4 (order-free) column is the meaningful one. Image regions embedded in Word files are listed as `embedded_image`.

| engine / category | units | CER raw (L0) | CER strict (L1) | no punct (L2) | orthography-normalised (L3) | order-free (L4) | missing words | spurious words |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| nuqta:Nuqta-Arabic-OCR-0.8B / ALL text images | 8 | 0.071 | 0.054 | 0.030 | 0.031 | 0.006 | 0.5% | 0.0% |
| nuqta:Nuqta-Arabic-OCR-0.8B / diagram | 2 | 0.142 | 0.095 | 0.096 | 0.092 | 0.044 | 2.5% | 2.5% |
| nuqta:Nuqta-Arabic-OCR-0.8B / embedded_image | 1 | 0.013 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| nuqta:Nuqta-Arabic-OCR-0.8B / image | 3 | 0.073 | 0.057 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| nuqta:Nuqta-Arabic-OCR-0.8B / scanned_page | 2 | 0.012 | 0.000 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| nuqta:Nuqta-Arabic-OCR-0.8B / slide_image | 2 | 0.250 | 0.219 | 0.209 | 0.209 | 0.044 | 3.4% | 0.0% |
| rapidocr-ppocrv5-arabic / ALL text images | 8 | 0.444 | 0.445 | 0.418 | 0.417 | 0.423 | 54.5% | 16.9% |
| rapidocr-ppocrv5-arabic / diagram | 2 | 0.514 | 0.502 | 0.498 | 0.498 | 0.422 | 42.5% | 10.0% |
| rapidocr-ppocrv5-arabic / embedded_image | 1 | 0.740 | 0.662 | 0.658 | 0.653 | 0.293 | 33.3% | 16.7% |
| rapidocr-ppocrv5-arabic / image | 3 | 0.528 | 0.535 | 0.488 | 0.489 | 0.504 | 64.9% | 13.0% |
| rapidocr-ppocrv5-arabic / scanned_page | 2 | 0.382 | 0.400 | 0.389 | 0.386 | 0.453 | 59.2% | 26.8% |
| rapidocr-ppocrv5-arabic / slide_image | 2 | 0.219 | 0.194 | 0.190 | 0.190 | 0.190 | 24.1% | 3.4% |
| tesseract / ALL text images | 8 | 0.299 | 0.290 | 0.275 | 0.276 | 0.324 | 25.4% | 26.5% |
| tesseract / diagram | 2 | 0.257 | 0.237 | 0.239 | 0.235 | 0.036 | 5.0% | 5.0% |
| tesseract / embedded_image | 1 | 0.429 | 0.429 | 0.421 | 0.427 | 0.440 | 41.7% | 16.7% |
| tesseract / image | 3 | 0.138 | 0.138 | 0.130 | 0.130 | 0.184 | 11.7% | 14.3% |
| tesseract / scanned_page | 2 | 0.301 | 0.275 | 0.233 | 0.232 | 0.265 | 15.5% | 45.1% |
| tesseract / slide_image | 2 | 0.713 | 0.713 | 0.709 | 0.709 | 0.797 | 79.3% | 17.2% |

| engine | mean s/image (dev CPU) |
|---|---:|
| nuqta:Nuqta-Arabic-OCR-0.8B | 31.0 |
| rapidocr-ppocrv5-arabic | 0.9 |
| tesseract | 0.9 |

