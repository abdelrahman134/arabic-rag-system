# Phase 37b: asking less, counting right (2026-12-31)

**Status: steps 1-3 are built and tested without the language model. No model was run**, because no key for Qwen3-8B was in the environment. How well the model fills in the new replies is therefore **not measured**. Do not merge yet. The 468 ship questions are closed.

| | Before | Now |
|---|---|---|
| Earlier versions | one replaced file anywhere brought the fault back (4 failing tests) | only the documents the question names, or that clearly hold the answer, are checked; the old version is searched only there |
| One report in two languages | asked which one | the one in the language of the question |
| Older and newer law or policy | asked which one | the newest one answers, and the others are named |
| "Each law", "both reports" | asked, or nothing found | compared; without names, the documents with a passage about it are compared |
| "How many basins" | all rows counted, or no calculation | the model marks rows of another kind (legend, headings), **code counts** the rest and shows the counted rows; same way in Arabic |

- **When it still asks:** the documents differ, or no date decides. "Newest" is the stored effective date or the year in the title; a law of next year is not used. The system does not read whether a law was formally repealed, so the answer says "newest", not "in force".
- **Large tables:** above 200 rows all rows are counted as before.
- **The basin question:** the table has 11 water systems and, below them in the map legend, 4 more rows called "basin". The expected answer is 11; 15 could also be argued. I did not change it.
- **Cost:** one more short model call only when several documents fit or a whole table is counted.

Tests: 1,353 backend tests pass; the 140 saved ship answers are unchanged; right passages for comparisons (53 of 60) and lists (127 of 130) are unchanged.

**API and local results can differ.** Your computer uses the smaller AWQ version of Qwen3-8B; an API normally runs the full one. A run by API shows whether the method works. Only the run on your computer shows how good your system is.

**Next, with a key:** 3 questions to check JSON and that thinking is off, then the part summaries, then all 118 questions once; the 90 never asked are reported apart from the 28 already seen.

---

# Phase 37: better answers from ordinary documents (2026-12-31)

**Recommendation: do not merge yet.** The faults are repaired and tested without the language model, but answers are **not shown to be good enough**: the final run reached only 28 of 118 questions on this slow CPU, and 11 were right. Run `scripts/run_on_my_computer.sh` first. The 468 ship questions are still closed.

| Your 10 findings | Confirmed? | Now |
|---|---|---|
| 1 Ship records take half of the search places | yes, failing test | fixed |
| 2 Sentences kept by shared words | yes, failing test | fixed: chosen by meaning, best passage whole |
| 3 One search for a comparison | seen in the code | fixed: one search and up to 5 passages per side; a missing side is named |
| 4 Summary reads 5 passages, not said | seen in the code | a stored summary of every part, pages are named; **not tested here, see below** |
| 5 Lists stop at 12 passages | seen in the code | fixed: up to 60 passages; says when there may be more |
| 6 Library questions by search | seen in the code | fixed: database query with the user's permissions |
| 7 Named document is no filter | seen in the code | fixed; asks when two fit |
| 8 Tables lose their header on the next page | yes, failing test | fixed; a real table over 4 pages is one table with 26 rows |
| 9 Files waiting for review are not mentioned | seen in the code | fixed, only for files the user may read |
| 10 Arabic questions on the wrong path | yes, also English ones | **partly**: a second reading helps, wrong paths remain |

For findings 3-7 and 9 the test was written together with the repair, not before it. Also repaired: three picture pages hid a whole 36-page report; an empty column moved values. Step 5 (rule from a document, then the ship query) is built and tested **with stand-ins only**.

## Right passages, without the language model (all 108 questions with documents)
The new code got a perfect reading of each question, so real use can be lower. Target 95 %.

| | English, old -> new | Arabic, old -> new |
|---|---|---|
| Comparisons | 23 -> 27 of 30 | 22 -> 26 of 30 |
| Lists | 53 -> 64 of 65 | 38 -> 63 of 65 |
| Summaries (no stored part summaries here) | 14 -> 16 of 48 | 11 -> 16 of 48 |
| Right table offered | 9 -> 9 of 9 | 9 -> 9 of 9 |

## Final run with Qwen3-8B, every answer read by hand
| Type (English / Arabic) | Right | Asked back | Wrong "not found" | Wrong or partly wrong |
|---|---|---|---|---|
| Compare (3 / 2) | 1 / 1 | 1 / 1 | 1 / 0 | 0 / 0 |
| Summary (3 / 2) | 0 / 0 | 1 / 1 | 0 / 1 | 2 / 0 |
| List (3 / 2) | 1 / 0 | 1 / 1 | 0 / 0 | 1 / 1 |
| Table (3 / 2) | 1 / 1 | 0 / 0 | 1 / 0 | 1 / 1 |
| Library (2 / 2) | 1 / 1 | 0 / 0 | 0 / 0 | 1 / 1 |
| Not in the documents (2 / 2) | 2 / 2 | 0 / 0 | 0 / 0 | 0 / 0 |
| **All (16 / 12)** | **6 / 5** | **3 / 3** | **2 / 1** | **5 / 3** |

90 questions were not measured. 28 answers are too few for a percentage or a language gap. Correct "not found": 4 of 4. Wrong file cited: 0. Permission leaks: none in the tests; the run used one user only.

**Repaired after this run, not measured again:** a year in a title was read as "earlier version" (3 answers); an empty library search hid what a named report says (1); "each law" was answered with "which document?" (2; tried on 3 questions of mine: 3 read correctly, 2 with the old instruction); csv files counted as Excel (2).

## Still weak
- **Long summaries.** Part summaries are made by the model at import and were not made here.
- **Asking back** when a report exists in Arabic and English, or two laws fit (4 answers).
- **Tables:** "how many basins" counted all rows; the Arabic question was not calculated at all.
- A comparison that names neither document ("the two reports") finds nothing.

## Time, and your documents
- **Per question here:** 202 s on average (library 23 s, comparison 285 s). Your graphics card is not measured.
- **Import again:** no new reading or OCR, but `app.cli reprocess` once (commands in `RUN_WHEN_I_RETURN.md`). 66 documents took 53 s here with stored vectors; new vectors about 1.1 s per passage on this CPU. The part summaries come on top; the script measures them.

## What to know about the test
- 59 questions, not 60: one two-page table is missing (daily limit of the writer). Written by another model and frozen, but **after** the code changes had begun. The code was changed once more after I saw passage counts, and again after the 28 answers, so **those 28 are no longer unseen**.
- The final run was interrupted three times by my test server (memory, time limit; one long step is unexplained). The lost time was taken off the 2 hours.
- Text read from pictures was cut short for this import. Arabic was not checked by a native speaker. The expected number of Excel files left out `.xls`; I corrected that, and no result changed.
- Final code: 1,327 backend tests pass; the 140 saved ship answers replayed without the model are all the same.

Raw answers and my reading: `eval/documents37/results/`.
