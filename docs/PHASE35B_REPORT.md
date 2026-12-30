# Phase 35b: short fix round (2026-12-30)

**Correction after Phase 36: this report is too positive.** Only 50 of the 120 questions were re-run here. The later run found 9 more wrong answers among the others and the repeated ones, 8 of them caused by the combined check of this phase (`PHASE36_REPORT.md`, Tests).

**Recommendation: do not merge yet.** The five fixes work on most questions, and answers are faster. One fault is left that is worth fixing first: Arabic "per ..." questions (لكل) can lose their split. Nothing has run on the real computer.

One run of the frozen code (`b6fb266`), Qwen3-8B on a CPU, invented ships. The 468 held-out questions are still unopened.

## Result

| Questions | Language | Right | Asked back | Wrong |
|---|---|---|---|---|
| **33 not measured before** | English | 16 of 17 | 0 | 1 |
| | Arabic | 14 of 16 | 1 | 1 |
| **17 wrong last time** | English | 8 of 8 | 0 | 0 |
| | Arabic | 7 of 9 | 0 | 2 |

- Only the 33 say something about new questions, and they are few: 30 of 33 right.
- The fixes were made for the 17, so 15 of 17 shows that the fixes work, not how good the system is.
- I read all 50 answers as well as scoring them.

## The five fixes

| Fix | Result |
|---|---|
| 1. Fact not stored | All 7 such questions (owner, cargo, captain, fuel; both languages) are answered "not recorded", in the user's words, with no similar field offered. None of the other 43 was refused as "not recorded" by mistake. |
| 2. Names for "which / list" | All 5 earlier failures now give the names. Long lists: count, first 20 names, all rows in the CSV export (backend tests only; no such question in the run). |
| 3. No split unless asked | The average and the count that were split (H06, H09 Arabic) are right. The opposite fault remains, see below. |
| 4. Periods and years | A period without data is named as such, with the period the data covers. 2026 is read as a year. |
| 5. Speed | See below. |

## Speed (this CPU)

| | Before | After |
|---|---|---|
| Model calls per question | 3.8 (87 questions) | 2.7 (50 questions) |
| Seconds per question | 84 | 55 |
| The same 17 questions, seconds | 101 | 51 |

- One combined check replaces up to five short ones. The check for a second question is skipped when only one thing is asked.
- Reading the question is unchanged at about 35 s and is now two thirds of the time.
- Part of the gain comes from the test server: it now keeps the beginning of the combined check in memory. 8 of 133 calls came from the cache, which makes "after" look slightly better. The times on a GPU will be different.

## The 4 wrong answers and the one asked back

| Question | What happened |
|---|---|
| H04, H22 Arabic: "... لكل ميناء / لكل بحرية" | Only the total is given. **Both readings had found the split; our own code removed it**, because the quoted words did not name the column. |
| H13 Arabic: events of two ships, "لكل من" | Split by severity instead of by ship. The model missed it in both readings. |
| H23 English: how many different destinations | Counts ships (12) instead of destinations (11). |
| E15 Arabic: warship sightings at Souda Bay (asked back) | "Warship" was taken for a stored ship type. |

## Limits
- Development questions: 38 written for this round, all right after repairs. Errors were fixed on them, so this is not a measure of quality.
- The scorer passed one development answer that was wrong ("no AIS fixes" for a question about the load). I found it by reading; the cause is fixed, the scorer is not changed.
- Arabic texts and examples were not reviewed by a native speaker. "2 سفينة" is poor Arabic (should be سفينتان).
- Backend tests: 1,135 passed.

## Raw answers
`eval/phase35/results/`: `phase35_final_87.jsonl` (last round), `phase35b_new33.jsonl`, `phase35b_repeat17.jsonl`, and the development runs `phase35b_dev_*.jsonl`. Each row of this round has the time of every model call.

## Next
1. Proposed: keep a split when both readings agree on it (H04, H22). Small, and best done before the 468 held-out questions, because they count only once.
2. Yours: change the passwords in the public git history, then run Part B (`RUN_WHEN_I_RETURN.md`).
