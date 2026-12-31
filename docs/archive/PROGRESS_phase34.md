# PROGRESS - Phase 34: quality on a 12 GB GPU

Updated: 2026-12-29. Branch `phase34-quality-12gb` (from `phase33-semantic-understanding`).
The earlier log is `docs/archive/PROGRESS_phase33.md`. Results: `eval/reports/phase34/`.

Pushed to `abdelrahman134/arabic-rag-system` (public), branches `phase34-quality-12gb` and
`new-version` (always the same commit). `datanewabdo-tech/arabic-rag-system` refuses the push (403).

## State

| Part | State |
|---|---|
| A1 Old keyword routing gone | done: `docs/PHASE34_WORD_LISTS.md` |
| A2 Understanding | done and measured; voting off (D-34-2), check for left-out parts on (D-34-1) |
| A3 Document search | done: settings unchanged (D-34-3), full answers measured, old versions work (D-34-6) |
| A4 OCR | done: Nuqta and Tesseract measured, pages read in one piece (D-34-4) |
| A5 Application | done |
| 34b Seven error types | done and measured on a new held-out set: `docs/PHASE34B_REPORT.md` (D-34-7, D-34-8) |
| B Script and guide | ready, tested only with stand-ins for Docker and the GPU: `RUN_WHEN_I_RETURN.md` |

## Resume here

Part A and Phase 34b are finished: `docs/PHASE34B_REPORT.md`, `docs/PHASE34_REPORT.md` (do not merge yet).
Proposed next: ask back when a condition of the question is not in the reading (58 of 224 held-out
answers are wrong). `eval/phase34b/ssb_heldout2.yaml` has been read: a new held-out set is needed. Next is Part B on the user's
computer: `RUN_WHEN_I_RETURN.md`, then read `data/part-b/RESULTS_TO_SEND.md`.

Never tune on the files listed in `eval/phase34/FROZEN.sha256`.

## Measured so far

Tesseract, share of wrong characters on real pages (`eval/reports/phase34/ocr/when_to_clean.json`):

| Pages | Before | Layout reading |
|---|---|---|
| All 70 | 34.0 % | 34.3 % |
| 16 modern printed laws | 2.9 % | 2.7 % |
| 54 other pages, mostly old books | 43.2 % | 43.6 % |

Noise and lighting clean-up gave no reliable gain and stay off.

Vessel questions, correct answers, Phase 33 and Phase 34 (Qwen3-8B on CPU):

| Questions per language | English | Arabic |
|---|---|---|
| Held-out, 114 | 97 to 109 | 88 to 97 |
| Held-out without k19, 111 | 95 to 106 | 86 to 94 |
| Conversations, 26 | 10 to 17 | 10 to 12 |
| Two-part set, 15 | 2 to 9 | 1 to 6 |

The first three rows were measured before the check for left-out parts (D-34-1).
Document questions, right passage reaches the model: English 94 of 103, Arabic 96 of 103.

Document answers (answerable, 26): English 23 to 24, Arabic 24 to 24. Old versions (8): 3 to 7 in
both. Nuqta on 15 unseen real pages: 4.2 % to 3.7 % wrong characters, 178 to 82 s per page (CPU).

## Open

- Passwords in the git history are public now and must be changed on the server.
- No test page has a stamp: stamp reading is neither built nor measured.
- 8 of 69 document facts have no questions (free API limit reached).
- The Arabic questions were not reviewed by a native speaker.
- Held-out item k19 was seen (date ranges) and its cause was fixed: every held-out score is
  reported with and without it. k30 and k31 resemble development questions requested by the user.
