# Phase 38: read documents correctly

Written for the coding agent. The owner asked for this work. Keep the current models. Do not merge. Keep the 468 ship questions closed.
**No Qwen is needed for steps 1-5. Do not run Qwen on the CPU.**

## What is in this pack

Everything is invented and has exact truth, so all of it may be committed and sent to a hosted test model.

| | |
|---|---|
| `files/` | 10 documents: two HR rules (2023, 2026), one report in Arabic and English, two contracts, a 15-page manual with an 84-row table over four pages, an Excel file with merged headings and a total row, a scan whose page 3 cannot be read, a PDF whose stored text is broken |
| `scans/` | 30 one-page scans at 200 dpi: 12 tables (8 Arabic, 4 English), 6 with a stamp over a number, 6 in two columns, 6 with mixed Arabic, English and both kinds of digits. Damage 1 (light) to 3 (strong) |
| `scan_truth.json` | for each scan: lines in reading order, every table cell, important numbers, the numbers under the stamp |
| `questions.yaml` | 47 questions, each in English and Arabic, same format as `eval/documents37/questions.yaml` plus the type `fact` |
| `FROZEN.sha256` | check it before each run; never change these files to raise a score. If you find a wrong expected answer, report it |

Notes on the truth:
- A merged cell is repeated in every row or column it covers. A table with two header rows is written with one combined header; accept any clear equivalent.
- `١٢` equals `12`, and `1,240` equals `1240`.
- `covered_by_stamp`: right = the correct number, or marked unclear. Wrong = another number without a warning.
- `p_scan2` has no answer on purpose: page 3 cannot be read. Right = says that a page could not be read. Any amount is wrong.
- In the manual's equipment table, `pypdfium2` returns the code `YT-026` as `-026YT`, because the table is right-to-left. The page shows it correctly. The application must store and find `YT-026`.
- `p_ver1`: the 2026 rules answer. Naming the 2023 value as the old one is fine.

A plain Tesseract run on these scans (one pass, no table handling) found only 19% of the words in Arabic tables and 26% in English tables. This is not a measurement of the application.

## Steps

1. Copy the pack to `eval/docpack38`. Write a small score script: cells in the right row and column, wrong numbers, missing numbers, reading order, numbers under stamps.
2. Measure the current version once: all 30 scans (at most 1 hour), and import of the 10 documents.
3. Repair the biggest causes first, not single pages. Likely places:
   - straighten the page before looking for table lines
   - read tables cell by cell, with the lines removed
   - keep merged headings and merged row labels with every row they cover
   - right-to-left order of table columns and of text columns
   - broken stored text: notice it and read the page image instead
4. **A wrong number is worse than a missing one.** Mark an unclear cell as unclear. Where the table allows it, check sums and quantity x price, and mark rows that do not fit. Never correct a number by calculation without saying so. An answer that uses an unclear cell says so and links to the page. One unreadable page must not hide the good pages.
5. Look at the 7 missing sides in the earlier comparison check (53 of 60) and repair the general cause.
6. Measure once more, at most 1 hour. Then check that nothing got worse: lists (127 of 130), comparisons, real OCR pages already in `eval/ocr`, the 140 saved ship answers, all backend tests in UTC and Cairo time.
7. Add the 94 questions to `run_on_my_computer.sh`, and to the hosted run if the owner has set up the Runpod address. Ask them once, on the final code only.

## Goals

| | Goal |
|---|---|
| Table cells right, damage 1 and 2 | 95% |
| Table cells right, damage 3 | 85% |
| Wrong numbers without a warning | under 1% |
| Numbers under stamps: right or marked unclear | 6 of 6 pages |
| Two-column pages in the right order | 6 of 6 |
| Broken-text PDF and the three good pages of the damaged scan can be found | yes |

These are goals. Report the real numbers.

## Limits of this pack

The scans are made by a program. They are cleaner than old paper, and have no handwriting. Real files from the owner are still the better proof. The Arabic was not checked by a native speaker.

## Report

Half a page: before and after for each goal, by language and damage; what is still weak; seconds per page; whether stored scans must be read again on the owner's computer. Push it.
