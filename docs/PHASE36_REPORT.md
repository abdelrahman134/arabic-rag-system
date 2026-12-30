# Phase 36, Part A: scheduled import of the vessel data (2026-12-30)

**Update: the open errors below are repaired, see `PHASE36B_REPORT.md`.**

**Recommendation at that time: do not merge yet.** The import works and is fast. The final run showed 9 wrong answers that are still open; 8 come from the Phase 35b change, none from the import; see Tests.

**Built and tested with a made-up source application only.** No real source, no real computer yet. The schedule is off until you turn it on, and nothing is ever deleted until you choose a period.

## What was built

- **History is kept.** Each delivery is added to monthly files; tables of current state keep earlier values with their dates. Questions read the files in place and no longer copy them.
- **One command, `import-ssb`,** fetches (API, PostgreSQL or folder), checks, imports and publishes in one step. Late, repeated, corrected and broken rows are handled. Undo is one button.
- **Schedule and buttons** on a new admin page, Arabic and English, administrators only: Import now, Trial run, Stop, Pause, Test connection, Undo.
- **Answers say "Data up to ...".** "Now", "today", "yesterday" and "last 24 hours" count from the newest position report, and the answer says so. Before, "How many events today?" silently counted all events.
- **Closed network stays closed:** one small service can reach the address of your source and nothing else.
- Backups copy only new files; a restore was tested. Normal document import is unchanged.

## Times (cloud computer, 4 cores, data part without the model)

| Reports | First load | One delivery | One ship, before → after | All ships, before → after |
|---|---|---|---|---|
| 1 million | 7 s | 0.4 s | 0.20 → 0.05 s | 0.31 → 0.09 s |
| 5 million | 24 s | 0.6 s | 0.59 → 0.06 s | 1.08 → 0.11 s |
| 20 million | 95 s | 1.6 s | 2.31 → 0.07 s | 4.27 → 0.38 s |

Slowest question of each kind.

| Target | Result |
|---|---|
| 20 million: one ship ≤ 1 s, all ships ≤ 3 s | 0.07 s and 0.38 s |
| Delivery ready ≤ 15 minutes | 1.6 s (12,960 rows; the fetch from your application comes on top) |
| Extra answer time during an import ≤ 20 % | about 7 % for the model (only 3 calls each) and 0.04 s for the data part |
| Lost or repeated rows | 0 in all tests: 30 days of small deliveries give the same data as one full import |

## Tests

One final run with the model (code `663b831`, Qwen3-8B on a CPU, 2 hours), all answers read.

**Documents: no loss.** 20 of 20 right. 19 answers are the same as the saved ones; one that was made up before is now "not found".

**Ship questions (`claude_questions.jsonl`): worse than the saved answers.** 96 of 120 were answered in the time. **The other 24 are not measured, among them all 20 "no answer" questions.**

| Part | English right / asked / wrong | Arabic right / asked / wrong |
|---|---|---|
| Everyday (25 each) | 24 / 0 / 1 | 20 / 0 / 5 |
| Hard (23 of 25 each) | 22 / 0 / 1 | 20 / 0 / 3 |
| Together | 46 of 48 = 96 % | 40 of 48 = 83 % |

All 10 wrong ones were right in a saved run of an earlier version. This set has been read and repaired on before, so this is no score for new questions. The automatic score is one better in Arabic (41): it passed E05, which is wrong when read.

| Cause | Wrong | State |
|---|---|---|
| "Longer than 12 hours" also taken for "the last 12 hours" (E05 ar) | 1 | from Phase 36; **fixed after the run**, with tests, and this answer is right again |
| A stored fact called "not recorded" (E01 ar, E09 en, E16 ar, E21 ar) | 4 | **open** |
| "Per type / for each ship" lost, only the total given (E23 ar, H01 en + ar, H16 ar) | 4 | **open** |
| List per destination, without the asked number 11 (H23 ar) | 1 | open |

The first 8 open ones come from the combined check of Phase 35b: it overrules a correct first reading. In H23 the first reading itself was wrong. Phase 35b re-ran only 50 of the 120 questions, so **its report was too positive**. I did not repair them: there was no model time left to test a repair.

Backend tests: 1,252 passed. Frontend: 22 passed.

## Not tested

- Your real application, its volume and its network; Windows with Docker Desktop; a GPU.
- A database other than PostgreSQL: only its driver is included.
- Arabic texts were not reviewed by a native speaker.

## Known weaknesses

- Rows that arrive more than 24 hours late are missed when the source has no "received" or "updated" time. `import-ssb --compare` finds them.
- «كام بلاغ موقع وصل امبارح؟» is still read as sightings instead of position reports. The answer names the table it used.
- A question without a written date costs one more short model call (middle value 7 s here, 14 s on average).
- Every delivered row is also kept as it came, which about doubles the storage.

## Left for you (Part B)

1. Answer the six questions at the top of `CONNECT_SSB_SOURCE.md`.
2. Run `scripts/run_on_my_computer.sh`. It now includes the import tests and the 468 unopened questions.
3. Follow `CONNECT_SSB_SOURCE.md` step by step, then turn on the schedule.
4. Still open from before: change the passwords that are in the public git history.

Raw answers: `eval/phase35/results/phase36_final_96.jsonl`, `eval/reports/phase36_docs.jsonl`.
