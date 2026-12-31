# Phase 35: final report (2026-12-30)

**Recommendation: do not merge yet.** Everyday questions reach the goal. Hard questions in Arabic do not, and questions about facts we do not store often get a wrong answer instead of "not recorded". Nothing has run on the real computer.

One run of the frozen code (`40b5cf2`) on `claude_questions.jsonl`, Qwen3-8B on a CPU, invented ships. **87 of 120 questions were answered before the 2-hour limit; the other 33 are not measured.** Brackets: 95 % interval. With 6 to 20 questions per cell these numbers are rough: **to confirm on your computer**.

## Result

| Part | Language | Answered | Right | Asked back | Wrong | Goal (right / wrong) |
|---|---|---|---|---|---|---|
| Everyday | English | 20 of 25 | **95.0 %** (85-100) | 0 % | 5.0 % (0-15) | 85 / 5: met |
| Everyday | Arabic | 20 of 25 | **95.0 %** (85-100) | 0 % | 5.0 % (0-15) | 85 / 5: met |
| Hard | English | 17 of 25 | **82.4 %** (65-100) | 0 % | 17.6 % (0-35) | 70 / 10: too many wrong |
| Hard | Arabic | 18 of 25 | **61.1 %** (39-83) | 5.6 % | 33.3 % (11-56) | 70 / 10: not met |
| No answer | English | 6 of 10 | **2 of 6** | 0 | 4 of 6 | none set |
| No answer | Arabic | 6 of 10 | **3 of 6** | 1 of 6 | 2 of 6 | none set |
| All | English | 43 of 60 | **81.4 %** (70-93) | 0 % | 18.6 % (7-30) | |
| All | Arabic | 44 of 60 | **75.0 %** (61-86) | 4.5 % | 20.5 % (9-34) | |

Gap between the languages: everyday 0 points (goal 5, met), hard 21 points (goal 8, not met). On the 32 questions answered in both languages: English 28 right, Arabic 24.

## The 17 wrong answers

| Cause | Wrong | Example |
|---|---|---|
| The fact is not stored, and a similar one is given | 5 | "Who owns NOUR ALBAHR?" gives its flag; "What cargo?" gives its deadweight |
| "Which ships ...?" gets the right number, but no names | 5 | "Which tracked ships were built after 2010?": "There are 5" |
| Wrong split into groups (all Arabic) | 4 | average speed asked, average per ship type given |
| Wrong table / year 2026 taken for a count / empty period not explained | 1 each | |

**Is Qwen3-8B the limit? Not shown.** The two largest causes are gaps in our work: neither the prompt nor any of the 1,154 examples covers a ship fact that is not stored, and no example shows a plain list of tracked or other ships that meet a condition. The other seven may be the model, but this run does not prove it. No expected answer looks wrong.

## Kept
Effect on 33 development questions per language, in points (right / wrong). Too few to decide: to confirm.
- **Every condition must be backed by words of the question, nothing important left over, index of stored values** (steps 1-3): English +18 / -15, Arabic +39 / -30.
- **Balanced examples chosen by structure** (step 6): English +9 / -12, Arabic 0 / -3.
- **Table definitions** (step 4): 0 / -3 in both, not certain; the longer test was stopped, so **not measured**. The current code stays.
- **"Different", "at least", "or", "not"** (step 5): built, no separate measurement.

## Not kept
- A free check by the model for left-over parts: it also objected to 15 of 31 right answers.
- Hiding names in the shown examples: no gain.
- Step 7 (reading twice) was not started.

## Limits
- **Development questions, on which errors were fixed:** English 96.9 % right, 1.0 % wrong; Arabic 82.7 % / 9.2 %. Too optimistic for new questions.
- **Not measured:** Phase 34b on these questions (so no before/after here), 120 more bank questions, document questions and permissions with the model. The backend tests, permission tests included, pass: 1,111 passed, 1 skipped.
- The 120 questions were visible in the chat when they were attached. They were not used for examples or tuning. They have now been read and cannot be held-out again.
- Slower: about 86 s per question on this CPU (about 50 s before), because of extra short checks.
- The Arabic word forms and examples were not reviewed by a native speaker.

## Next
1. Proposed: fix the two largest causes (10 of 17), **before** the 468 unopened held-out questions are used, because they count only once.
2. Yours: change the passwords in the public git history, then run Part B (`RUN_WHEN_I_RETURN.md`).
