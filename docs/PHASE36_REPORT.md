# Phase 36, Part A: scheduled import of the vessel data (2026-12-30)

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

The final run with the model (20 document questions, then `claude_questions.jsonl`) is still going. Its results will be added here.

## Not tested

- Your real application, its volume and its network; Windows with Docker Desktop; a GPU.
- A database other than PostgreSQL: only its driver is included.
- Arabic texts were not reviewed by a native speaker.

## Known weaknesses

- Rows that arrive more than 24 hours late are missed when the source has no "received" or "updated" time. `import-ssb --compare` finds them.
- «كام بلاغ موقع وصل امبارح؟» is still read as sightings instead of position reports. The answer names the table it used.
- Each question costs one more short model call (about 7 s here).
- Every delivered row is also kept as it came, which about doubles the storage.

## Left for you (Part B)

1. Answer the six questions at the top of `CONNECT_SSB_SOURCE.md`.
2. Run `scripts/run_on_my_computer.sh`. It now includes the import tests and the 468 unopened questions.
3. Follow `CONNECT_SSB_SOURCE.md` step by step, then turn on the schedule.
4. Still open from before: change the passwords that are in the public git history.
