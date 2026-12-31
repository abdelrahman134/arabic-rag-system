# Phase 34b: final report (2026-12-29)

**Recommendation: do not merge yet.** Phase 34b is the best of the three versions, but on new, harder questions it answers only about half correctly, about one answer in four is wrong, and nothing has run on the real computer.

Scored only with Qwen3-8B, on a CPU, on synthetic data. Brackets: 95 % interval.

## New held-out set (120 questions per language)
Written by another model, checked by a second model, frozen before any application change. The application code was not changed after these runs started.

| Version | English | Arabic | Gap |
|---|---|---|---|
| Phase 33 | 40.0 % (30.0-50.8) | 30.0 % (20.0-40.8) | 10.0 |
| Phase 34 | 47.5 % (35.8-58.3) | 38.3 % (27.5-49.2) | 9.2 |
| **Phase 34b** | **57.5 %** (46.7-67.5) | **45.0 %** (34.2-55.8) | 12.5 |
| Change 34 to 34b | +10.0 (+4.2 to +16.7) | +6.7 (-0.8 to +15.0), not certain | |

Four of the 60 meanings have a wrong expected answer (a daily average expected as one overall average, 0 km for a ship without positions, ship names expected instead of the navy, a yes/no value stored as text). The file stays as frozen. Without them (112 per language): English 41.1 / 49.1 / **59.8 %**, Arabic 32.1 / 41.1 / **48.2 %**.

**Why so much lower than the old set:** most questions have a condition plus a grouping, two conditions, or "one of two values", and many ask about "other ships". The old set had simpler questions close to the development ones, so its 88-96 % was too optimistic.

**Wrong answers did not go down.** Of the 224 questions without the four faulty meanings:

| | Right | Asks back, refuses or finds nothing | Wrong answer |
|---|---|---|---|
| Phase 33 | 82 | 103 | 39 |
| Phase 34 | 101 | 69 | 54 |
| Phase 34b | 121 | 45 | **58** |

In 19 of the 58 a condition of the question was left out without saying so; in 17 the wrong table was used.

## Old held-out set, rescored with Arabic country names (114 per language)
Phase 33: English 85.1 %, Arabic 77.2 to 79.8 %. Phase 34: English 95.6 %, Arabic 85.1 to 87.7 %. English is unchanged.

## The seven error types (new development questions, right answers)

| Type | Questions per language | English, 34 to 34b | Arabic, 34 to 34b |
|---|---|---|---|
| 1 Number of days ¹ | 6 | 6 to 6 | 6 to 6 |
| 2 Grouping | 10 | 8 to 10 | 9 to 10 |
| 3 Dialect word after a name ¹ | 6 | 6 to 6 | 6 to 6 |
| 4 Place names | 8 | 7 to 8 | 4 to 8 |
| 5 "After 2010" | 8 | 4 to 7 | 6 to 8 |
| 6 Both totals ¹ | 6 | 6 to 6 | 6 to 6 |
| 7 "In the area" | 8 | 3 to 7 | 2 to 7 |
| Similar questions that must not change | 16 | 13 to 15 | 13 to 15 |

¹ Phase 34 did not fail on these new questions. The fault was reproduced and fixed only in tests without the model.

- **Type 7 is not solved:** on the held-out set, questions about area ships are right in 5 of 22 (English) and 9 of 22 (Arabic); "other ships" and "non-tracked ships" are often read as tracked ships.
- **Older development questions (165 per language):** English 150 to 149, Arabic 154 to 152. On the 40 older Phase 34 questions "youngest vessel" now gives the oldest one.

## Not kept
- Reading again when a reading contradicts itself: the second reading was wrong too.
- A first version of the dialect fix cut "أمل 7" to "7"; found on older questions and corrected.

## Limits
- The new set has no "not found" questions. Some Arabic wordings are unnatural; no native speaker reviewed them.
- It has now been read and cannot serve as held-out again.
- Tests: 951 passed, 1 skipped.

## Next
1. Proposed next phase: compare the reading with every condition in the question, and ask back when one is missing. This targets the wrong answers.
2. Yours: change the passwords that are in the public git history, then run Part B (`RUN_WHEN_I_RETURN.md`).
