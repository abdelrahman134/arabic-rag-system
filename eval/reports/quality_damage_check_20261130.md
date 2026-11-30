# Quality-check damage test (Phase 2 review)

Generated 2026-11-30T14:17:56.840245+00:00. Production `QualityStage`; acceptance threshold QUALITY_MIN_SCORE = 0.75. Scenarios: **A** real fallbacks (second extractors read the real PDF, page OCR available); **B** the text layer itself is damaged (second extractors return the same damage), so real page OCR (Nuqta-Arabic-OCR-0.8B) must recover; **C** OCR also returns damaged text, so the unit must be flagged needs_review. Final CER is against ground truth.

## Damaged direct text: is it rejected?

| page | damage | clean score | damaged score | rejected (< threshold) | reasons |
|---|---|---:|---:|---|---|
| annual_report_2025.pdf p.2 | reversed_arabic | 1.00 | 0.00 | yes | reversed Arabic words, reversed Arabic text (definite article at word end), no Arabic definite articles (gibberish or wrong encoding) |
| annual_report_2025.pdf p.2 | mojibake | 1.00 | 0.00 | yes | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters |
| annual_report_2025.pdf p.2 | empty | 1.00 | 0.00 | yes | no text |
| annual_report_2025.pdf p.2 | random_chars | 1.00 | 0.00 | yes | symbols inside words (random characters / broken font mapping) |
| annual_report_2025.pdf p.2 | random_arabic_letters | 1.00 | 0.43 | yes | reversed Arabic words, no Arabic definite articles (gibberish or wrong encoding) |
| annual_report_2025.pdf p.2 | reversed_arabic_10pct | 1.00 | 0.85 | **NO** | reversed Arabic words |
| annual_report_2025.pdf p.3 | reversed_arabic | 1.00 | 0.00 | yes | reversed Arabic words, reversed Arabic text (definite article at word end) |
| annual_report_2025.pdf p.3 | mojibake | 1.00 | 0.00 | yes | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters |
| annual_report_2025.pdf p.3 | empty | 1.00 | 0.00 | yes | no text |
| annual_report_2025.pdf p.3 | random_chars | 1.00 | 0.00 | yes | symbols inside words (random characters / broken font mapping) |
| annual_report_2025.pdf p.3 | random_arabic_letters | 1.00 | 0.42 | yes | reversed Arabic words, no Arabic definite articles (gibberish or wrong encoding) |
| annual_report_2025.pdf p.3 | reversed_arabic_10pct | 1.00 | 1.00 | **NO** |  |
| restructuring_plan_2027.pdf p.1 | reversed_arabic | 0.87 | 0.00 | yes | reversed Arabic words, no Arabic definite articles (gibberish or wrong encoding) |
| restructuring_plan_2027.pdf p.1 | mojibake | 0.87 | 0.00 | yes | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters |
| restructuring_plan_2027.pdf p.1 | empty | 0.87 | 0.00 | yes | no text |
| restructuring_plan_2027.pdf p.1 | random_chars | 0.87 | 0.00 | yes | symbols inside words (random characters / broken font mapping) |
| restructuring_plan_2027.pdf p.1 | random_arabic_letters | 0.87 | 0.44 | yes | reversed Arabic words, no Arabic definite articles (gibberish or wrong encoding) |
| restructuring_plan_2027.pdf p.1 | reversed_arabic_10pct | 0.87 | 0.61 | yes | reversed Arabic words |
| research_brief_two_column.pdf p.1 | reversed_arabic | 0.96 | 0.00 | yes | reversed Arabic words, reversed Arabic text (definite article at word end), no Arabic definite articles (gibberish or wrong encoding) |
| research_brief_two_column.pdf p.1 | mojibake | 0.96 | 0.00 | yes | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters |
| research_brief_two_column.pdf p.1 | empty | 0.96 | 0.00 | yes | no text |
| research_brief_two_column.pdf p.1 | random_chars | 0.96 | 0.00 | yes | symbols inside words (random characters / broken font mapping) |
| research_brief_two_column.pdf p.1 | random_arabic_letters | 0.96 | 0.40 | yes | reversed Arabic words, no Arabic definite articles (gibberish or wrong encoding) |
| research_brief_two_column.pdf p.1 | reversed_arabic_10pct | 0.96 | 0.83 | **NO** | reversed Arabic words |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic | 1.00 | 0.00 | yes | reversed Arabic words, reversed Arabic text (definite article at word end), no Arabic definite articles (gibberish or wrong encoding) |
| supply_contract_C-2026-118.pdf p.1 | mojibake | 1.00 | 0.00 | yes | symbols inside words (random characters / broken font mapping), mojibake / replacement characters, implausible characters |
| supply_contract_C-2026-118.pdf p.1 | empty | 1.00 | 0.00 | yes | no text |
| supply_contract_C-2026-118.pdf p.1 | random_chars | 1.00 | 0.00 | yes | symbols inside words (random characters / broken font mapping) |
| supply_contract_C-2026-118.pdf p.1 | random_arabic_letters | 1.00 | 0.44 | yes | reversed Arabic words, no Arabic definite articles (gibberish or wrong encoding) |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic_10pct | 1.00 | 0.86 | **NO** | reversed Arabic words |

## What ingestion did

| page | damage | scenario | path chosen | final score | needs_review | final CER |
|---|---|---|---|---:|---|---:|
| annual_report_2025.pdf p.2 | reversed_arabic | A | second | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | reversed_arabic | B | ocr | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | reversed_arabic | C | none | 0.45 | yes | 0.383 |
| annual_report_2025.pdf p.2 | mojibake | A | second | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | mojibake | B | ocr | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | mojibake | C | none | 0.00 | yes | 1.550 |
| annual_report_2025.pdf p.2 | empty | A | second | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | empty | B | ocr | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | empty | C | none | 0.00 | yes | 1.000 |
| annual_report_2025.pdf p.2 | random_chars | A | second | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | random_chars | B | ocr | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | random_chars | C | none | 0.00 | yes | 0.833 |
| annual_report_2025.pdf p.2 | random_arabic_letters | A | second | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | random_arabic_letters | B | ocr | 1.00 | no | 0.243 |
| annual_report_2025.pdf p.2 | random_arabic_letters | C | none | 0.50 | yes | 0.817 |
| annual_report_2025.pdf p.2 | reversed_arabic_10pct | A | direct | 1.00 | no | 0.056 |
| annual_report_2025.pdf p.2 | reversed_arabic_10pct | B | direct | 1.00 | no | 0.056 |
| annual_report_2025.pdf p.2 | reversed_arabic_10pct | C | direct | 1.00 | no | 0.056 |
| annual_report_2025.pdf p.3 | reversed_arabic | A | second | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | reversed_arabic | B | ocr | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | reversed_arabic | C | none | 0.22 | yes | 0.484 |
| annual_report_2025.pdf p.3 | mojibake | A | second | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | mojibake | B | ocr | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | mojibake | C | none | 0.00 | yes | 1.339 |
| annual_report_2025.pdf p.3 | empty | A | second | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | empty | B | ocr | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | empty | C | none | 0.00 | yes | 1.000 |
| annual_report_2025.pdf p.3 | random_chars | A | second | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | random_chars | B | ocr | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | random_chars | C | none | 0.00 | yes | 0.855 |
| annual_report_2025.pdf p.3 | random_arabic_letters | A | second | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | random_arabic_letters | B | ocr | 1.00 | no | 0.492 |
| annual_report_2025.pdf p.3 | random_arabic_letters | C | none | 0.50 | yes | 0.823 |
| annual_report_2025.pdf p.3 | reversed_arabic_10pct | A | direct | 1.00 | no | 0.065 |
| annual_report_2025.pdf p.3 | reversed_arabic_10pct | B | direct | 1.00 | no | 0.065 |
| annual_report_2025.pdf p.3 | reversed_arabic_10pct | C | direct | 1.00 | no | 0.065 |
| restructuring_plan_2027.pdf p.1 | reversed_arabic | A | second | 1.00 | no | 0.028 |
| restructuring_plan_2027.pdf p.1 | reversed_arabic | B | second | 1.00 | no | 0.338 |
| restructuring_plan_2027.pdf p.1 | reversed_arabic | C | second | 1.00 | no | 0.338 |
| restructuring_plan_2027.pdf p.1 | mojibake | A | second | 1.00 | no | 0.028 |
| restructuring_plan_2027.pdf p.1 | mojibake | B | ocr | 1.00 | no | 0.000 |
| restructuring_plan_2027.pdf p.1 | mojibake | C | none | 0.00 | yes | 1.563 |
| restructuring_plan_2027.pdf p.1 | empty | A | second | 1.00 | no | 0.028 |
| restructuring_plan_2027.pdf p.1 | empty | B | ocr | 1.00 | no | 0.000 |
| restructuring_plan_2027.pdf p.1 | empty | C | none | 0.00 | yes | 1.000 |
| restructuring_plan_2027.pdf p.1 | random_chars | A | second | 1.00 | no | 0.028 |
| restructuring_plan_2027.pdf p.1 | random_chars | B | ocr | 1.00 | no | 0.000 |
| restructuring_plan_2027.pdf p.1 | random_chars | C | none | 0.00 | yes | 0.852 |
| restructuring_plan_2027.pdf p.1 | random_arabic_letters | A | second | 1.00 | no | 0.028 |
| restructuring_plan_2027.pdf p.1 | random_arabic_letters | B | ocr | 1.00 | no | 0.000 |
| restructuring_plan_2027.pdf p.1 | random_arabic_letters | C | none | 0.50 | yes | 0.817 |
| restructuring_plan_2027.pdf p.1 | reversed_arabic_10pct | A | second | 1.00 | no | 0.028 |
| restructuring_plan_2027.pdf p.1 | reversed_arabic_10pct | B | second | 1.00 | no | 0.056 |
| restructuring_plan_2027.pdf p.1 | reversed_arabic_10pct | C | second | 1.00 | no | 0.056 |
| research_brief_two_column.pdf p.1 | reversed_arabic | A | second | 1.00 | no | 0.000 |
| research_brief_two_column.pdf p.1 | reversed_arabic | B | ocr | 1.00 | no | 0.332 |
| research_brief_two_column.pdf p.1 | reversed_arabic | C | none | 0.51 | yes | 0.425 |
| research_brief_two_column.pdf p.1 | mojibake | A | second | 1.00 | no | 0.000 |
| research_brief_two_column.pdf p.1 | mojibake | B | ocr | 1.00 | no | 0.332 |
| research_brief_two_column.pdf p.1 | mojibake | C | none | 0.00 | yes | 1.671 |
| research_brief_two_column.pdf p.1 | empty | A | second | 1.00 | no | 0.000 |
| research_brief_two_column.pdf p.1 | empty | B | ocr | 1.00 | no | 0.332 |
| research_brief_two_column.pdf p.1 | empty | C | none | 0.00 | yes | 1.000 |
| research_brief_two_column.pdf p.1 | random_chars | A | second | 1.00 | no | 0.000 |
| research_brief_two_column.pdf p.1 | random_chars | B | ocr | 1.00 | no | 0.332 |
| research_brief_two_column.pdf p.1 | random_chars | C | none | 0.00 | yes | 0.848 |
| research_brief_two_column.pdf p.1 | random_arabic_letters | A | second | 1.00 | no | 0.000 |
| research_brief_two_column.pdf p.1 | random_arabic_letters | B | ocr | 1.00 | no | 0.332 |
| research_brief_two_column.pdf p.1 | random_arabic_letters | C | none | 0.48 | yes | 0.817 |
| research_brief_two_column.pdf p.1 | reversed_arabic_10pct | A | direct | 1.00 | no | 0.041 |
| research_brief_two_column.pdf p.1 | reversed_arabic_10pct | B | direct | 1.00 | no | 0.041 |
| research_brief_two_column.pdf p.1 | reversed_arabic_10pct | C | direct | 1.00 | no | 0.041 |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic | A | second | 1.00 | no | 0.193 |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic | B | ocr | 1.00 | no | 0.000 |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic | C | none | 0.35 | yes | 0.480 |
| supply_contract_C-2026-118.pdf p.1 | mojibake | A | second | 1.00 | no | 0.193 |
| supply_contract_C-2026-118.pdf p.1 | mojibake | B | ocr | 1.00 | no | 0.000 |
| supply_contract_C-2026-118.pdf p.1 | mojibake | C | none | 0.00 | yes | 2.658 |
| supply_contract_C-2026-118.pdf p.1 | empty | A | second | 1.00 | no | 0.193 |
| supply_contract_C-2026-118.pdf p.1 | empty | B | ocr | 1.00 | no | 0.000 |
| supply_contract_C-2026-118.pdf p.1 | empty | C | none | 0.00 | yes | 1.000 |
| supply_contract_C-2026-118.pdf p.1 | random_chars | A | second | 1.00 | no | 0.193 |
| supply_contract_C-2026-118.pdf p.1 | random_chars | B | ocr | 1.00 | no | 0.000 |
| supply_contract_C-2026-118.pdf p.1 | random_chars | C | none | 0.00 | yes | 1.468 |
| supply_contract_C-2026-118.pdf p.1 | random_arabic_letters | A | second | 1.00 | no | 0.193 |
| supply_contract_C-2026-118.pdf p.1 | random_arabic_letters | B | ocr | 1.00 | no | 0.000 |
| supply_contract_C-2026-118.pdf p.1 | random_arabic_letters | C | none | 0.47 | yes | 1.359 |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic_10pct | A | direct | 1.00 | no | 0.075 |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic_10pct | B | direct | 1.00 | no | 0.075 |
| supply_contract_C-2026-118.pdf p.1 | reversed_arabic_10pct | C | direct | 1.00 | no | 0.779 |

## Summary per damage

| damage | rejected | A: recovered by fallback | B: recovered by OCR | C: needs_review |
|---|---:|---:|---:|---:|
| reversed_arabic | 5/5 | 4/5 | 3/5 | 4/5 |
| mojibake | 5/5 | 4/5 | 4/5 | 5/5 |
| empty | 5/5 | 4/5 | 4/5 | 5/5 |
| random_chars | 5/5 | 4/5 | 4/5 | 5/5 |
| random_arabic_letters | 5/5 | 4/5 | 4/5 | 5/5 |
| reversed_arabic_10pct | 1/5 | 1/5 | 0/5 | 0/5 |

