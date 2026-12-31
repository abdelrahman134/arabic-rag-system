# Phase 38: reading documents correctly (2026-12-31)

**Status: all reading goals are reached on the pack. Do not merge yet.** The 94 questions were not asked:
no key or address for Qwen3-8B is set up (the connected services do not offer it), and Qwen is not run on this CPU. They are the step `documents38` of
`scripts/run_on_my_computer.sh`. The 468 ship questions are closed.

**These numbers are optimistic.** I repaired the faults while looking at these same 30 scans, and they are
made by a program. Real old paper will be worse. The Arabic was not checked by a native speaker.

| 30 scans, one run before and one after | Goal | Before | After |
|---|---|---|---|
| Table cells right, damage 1 and 2 | 95 % | 67.2 % (ar 92.7, en 12.6) | **98.6 %** (ar 97.9, en 100) |
| Table cells right, damage 3 | 85 % | 61.2 % (ar 86.7, en 20.0) | **95.9 %** (ar 93.3, en 100) |
| Wrong numbers without a warning | under 1 % | 29.1 % (ar 7.8, en 65.9) | **0 of 447** |
| Wrong numbers with a warning / missing | | 0 / 26 | 8 / 1, all Arabic |
| Right numbers marked unclear without need | | 0 | 25 (5.6 %; ar 23, en 2) |
| Numbers under stamps right or marked | 6 of 6 | 6 of 6 | **6 of 6**, all right |
| Two-column pages in the right order | 6 of 6 | 3 of 6 (ar 3 of 4, en 0 of 2) | **6 of 6** |
| Seconds per page: tables / columns / stamps / mixed (3 pages at once, one processor thread each) | | 225 / 129 / 114 / 82 | 115 / 159 / 140 / 64 |

| Import of the 10 documents | Before | After |
|---|---|---|
| PDF with broken text can be found | no: rubble was stored (63 % single letters) | **yes**, read from the page picture |
| Three good pages of the damaged scan can be found | yes | **yes**; answers now also name page 3 as unreadable |
| Equipment table of the manual | 6 of 84 rows | **84 of 84 rows**, `YT-026` found |
| Arabic safety report, contract and manual: words in pieces | 40 to 46 % single letters | 1 to 5 % |

**What was wrong:** English tables were read from right to left; merged cells lost their rows; numbers had
one reader and no check; Docling cut Arabic words into letters. Unclear numbers are now marked in the
answer, with a link to the page. **Found in the real Egyptian labour law:** about 500 different words had
letters in a wrong order («قفوًا» for «وفقًا», «مويًا» for «يومًا», «ال» for «لا»). They are now put right by
the place of the letters on the page.

**The 7 missing comparison sides:** 6 are left, 54 of 60 instead of 53. General causes repaired: the names
of the documents filled the search; 12 titles were too few to choose from (now 16); a chosen
document in the other language was dropped for a low score (both such questions of the new pack now
get both contracts). Of the 6 left, 4 belong to one question about "numeric limits", which many passages
fit; 1 has English ship names in Arabic letters; 1 passage is in place 8 and 5 are read.

**Nothing got worse?** Lists 130 of 130 (127 before; part of this is the check, which now ignores the
letter order inside a word, because the quotes were copied from the wrong spellings). 15 real book pages:
4.4 % wrong letters, 4.5 % before. That check showed that stains and yellow paper were taken for
stamps; repaired, and the 6 stamps of the pack are found as before. 140 of 140 saved ship answers
unchanged. 1,395 backend tests pass in UTC and in Cairo time.

**Still weak**
- Faint or tiny Arabic digits: `٢` and `٣` are mixed up at damage 3. They are marked, not repaired.
- Names in small print: 5 of 670 cells have one wrong letter, without a mark.
- One real report (76 pages, World Bank) has a damaged font: 6 pages now go to OCR, others still have swapped letters.
- A few Arabic words in PDFs are still cut («مستع دًا»).
- Not measured: whether Qwen uses the marks well, and all 94 answers.

**On your computer: yes, stored PDFs and scans must be read again once**, also ordinary Arabic PDFs. The
commands are in `RUN_WHEN_I_RETURN.md` (backup, `READ_ALL=1 scripts/gpu_mode.sh ingest`, `reprocess`).

No wrong expected answer was found in the pack. Raw results: `eval/docpack38/results/`.
