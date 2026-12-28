# Phase 34: final report (2026-12-28)

**Recommendation: do not merge yet.** The new version answers as many or more questions correctly in every test below, but Arabic vessel questions are below the 90 % target and nothing has run on the real computer or the real data. Decide after Part B.

Scored only with Qwen3-8B, on a CPU, on synthetic data. Before = Phase 33. The interval in brackets is 95 %.

## Before and after

| Test | Questions per language | English | Arabic |
|---|---|---|---|
| Vessel questions, held-out ¹ | 114 | 85.1 % to **95.6 %** (91.2-99.1) | 77.2 % to **85.1 %** (76.3-93.0) |
| The same without k19 (seen) | 111 | 95 to 106 right | 86 to 94 right |
| Also without k30 and k31 (close to development questions) | 105 | 94 to 100 right | 83 to 89 right |
| The same meaning in all 3 wordings right | 38 groups | 26 to 34 | 25 to 28 |
| Follow-up conversations ¹ | 26 | 10 to 17 | 10 to 12 |
| Two questions in one | 15 | 2 to 9 | 1 to 6 |
| Document answers, answerable | 26 | 23 to 24 | 24 to 24 |
| Document answers, correctly "not found" | 26 / 25 | 24 to 24 | 25 to 25 |
| Old document versions ² | 8 | 3 to 7 | 3 to 7 |
| Version named by its number, before and after its own fix ² | 4 | 3 to 3 | 3 to 4 |

¹ Measured before the check for left-out parts was added. On 105 development questions per language that check changed English from 98 to 99 right and Arabic from 101 to 101.
² Written for this test, and used to find and fix the faults. One document with two versions.

| Scanned pages | Pages | Before | After |
|---|---|---|---|
| Nuqta, wrong characters, real pages not used for the choice | 15 | 4.2 % | **3.7 %** |
| Nuqta, seconds per page (CPU) | 15 | 178 | **82** |
| Nuqta, all real pages, read whole | 70 | | 7.4 % (modern laws 1.0 %) |

The last code changes (old document versions) came after most of these runs. Checked: all 228 held-out and 30 two-part questions are still read the same way; the last examples added after that check are not shown for any of them. 4 of 128 document questions are read differently and are still answered correctly.

## Kept
- One understanding step instead of keyword routing; date ranges; a check before "Which vessel do you mean?"; a check that both halves of a question are answered (+5 to 6 s on the CPU).
- Table queries may not calculate with invented numbers ("900 days" of leave instead of 30).
- Old document versions are found and named in the answer.
- Scanned pages are read in one piece without the margins.

## Tried and not used
- Reading unsure questions three times: English 40 to 39, Arabic 37 to 35 right.
- Document search: 40 candidates, translated search, rewritten questions, Arabic word stems, a stricter limit. None clearly helped (today the right passage is found for 94 of 103 English and 96 of 103 Arabic questions).
- Cleaning noise and light on scans: no gain. Cutting pages into strips: worse.
- The answer verifier stays on "observe": switched on, it fixed 0 and broke 0 of 128.

## Still weak
- The gap between English and Arabic on vessel questions grew from 7.9 to 10.5 points (target: 5). Three Arabic answers are correct but marked wrong for their wording (`WORDING_ONLY.md`); with them Arabic is at 87.7 %.
- Arabic vessel answers that are wrong instead of refused: 12 before, 14 now. English: 7 to 4.
- Two questions in one: more than half still fail in Arabic.
- Old versions: some questions about version 1 are refused, and some right answers about version 2 carry a wrong note that no earlier version was found.
- Small samples, to confirm on the real computer: conversations, two-part, document answers, versions.
- Not measured: real tables in scans, stamps, speed on the graphics card. The Arabic questions were not reviewed by a native speaker. 8 of 69 document facts have no questions.

## What you must do
1. Change `POSTGRES_PASSWORD`, `AUTH_JWT_SECRET`, `QDRANT_API_KEY` and the password in `tmp_nspo.sh`: they are in the public git history.
2. Follow `RUN_WHEN_I_RETURN.md` (start: `scripts/run_on_my_computer.sh`) and send back `data/part-b/RESULTS_TO_SEND.md`.

Merge if Part B shows no leak, no result worse than the current version, and Arabic vessel questions close to the target on the real data.
