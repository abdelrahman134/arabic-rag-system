# Phase 38: reading documents correctly (2026-12-31)

**Status: all reading goals are reached on the pack. Do not merge yet.** The 94 questions were not asked:
no hosted Qwen address is set up, and Qwen is not run on this CPU. They are the step `documents38` of
`scripts/run_on_my_computer.sh`. The 468 ship questions are closed.

**These numbers are optimistic.** I repaired the faults while looking at these same 30 scans, and they are
made by a program. Real old paper will be worse. The Arabic was not checked by a native speaker.

| 30 scans, one run before and one after | Goal | Before | After | Arabic | English |
|---|---|---|---|---|---|
| Table cells right, damage 1 and 2 | 95 % | 67.2 % | **98.6 %** (493 of 500) | | |
| Table cells right, damage 3 | 85 % | 61.2 % | **95.9 %** (163 of 170) | | |
| Table cells right, all | | 65.7 % | **97.9 %** (656 of 670) | 91.3 -> 96.9 % | 14.7 -> 100 % |
| Wrong numbers without a warning | under 1 % | 29.1 % | **0 of 447** | 7.8 -> 0 % | 65.9 -> 0 % |
| Wrong numbers with a warning / missing | | 0 / 26 | 8 / 1 | 8 / 1 | 0 / 0 |
| Right numbers marked unclear without need | | 0 | 25 (5.6 %) | 23 | 2 |
| Numbers under stamps right or marked | 6 of 6 | 6 of 6 | **6 of 6**, all right | 4 of 4 | 2 of 2 |
| Two-column pages in the right order | 6 of 6 | 3 of 6 | **6 of 6** | 3 -> 4 of 4 | 0 -> 2 of 2 |
| Seconds per page with a table (one processor thread) | | 225 | 115 | | |

| Import of the 10 documents | Before | After |
|---|---|---|
| PDF with broken text can be found | no: rubble was stored (63 % single letters) | **yes**, read from the page picture |
| Three good pages of the damaged scan can be found | no: the whole file was hidden | **yes**; page 3 is reported as unreadable |
| Equipment table of the manual | 6 of 84 rows; the words of all columns broken | **84 of 84 rows**, `YT-026` found |
| Words of the Arabic safety report, contract and manual in pieces | 40 to 46 % single letters | 1 to 5 % |

**What was wrong:** the page was not straightened before the lines were searched; English tables were read
from right to left; merged cells lost their rows; numbers had one reader and no check; Docling cut
Arabic words into letters. Unclear numbers are now marked in the answer, with a link to the page.

**The 7 missing comparison sides:** COMPARE_LINE

**Nothing got worse?** REGRESSION_LINE

**Still weak**
- Faint or tiny Arabic digits: `٢` and `٣` are mixed up at damage 3. They are marked, not repaired.
- Names in small print: 5 of 670 cells have one wrong letter, without a mark.
- One real report (76 pages, World Bank) has a font table with wrong letters. Its words are whole now, but some letters stay swapped.
- Not measured: whether Qwen uses the marks well, and all 94 answers.

**On your computer: yes, stored PDFs and scans must be read again once**, also ordinary Arabic PDFs. The
commands are in `RUN_WHEN_I_RETURN.md` (backup, `READ_ALL=1 scripts/gpu_mode.sh ingest`, `reprocess`).

No wrong expected answer was found in the pack. Raw results: `eval/docpack38/results/`.
