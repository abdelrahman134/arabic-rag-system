# PROGRESS - Phase 34: quality on a 12 GB GPU

Updated: 2026-12-27. Branch `phase34-quality-12gb` (from `phase33-semantic-understanding`).
The earlier log is `docs/archive/PROGRESS_phase33.md`. Results: `eval/reports/phase34/`.

Pushed to `abdelrahman134/arabic-rag-system` (public), branches `phase34-quality-12gb` and
`new-version` (always the same commit). `datanewabdo-tech/arabic-rag-system` refuses the push (403).

## State

| Part | State |
|---|---|
| A1 Old keyword routing gone | done: `docs/PHASE34_WORD_LISTS.md` |
| A2 Understanding | code done, **not measured** |
| A3 Document search | versions done; question sets and measuring tools ready, **not measured** |
| A4 OCR | uncertain numbers, table totals, 70 real pages done; Tesseract measured, **Nuqta not measured** |
| A5 Application | done |
| B Script and guide | ready, tested only with stand-ins for Docker and the GPU: `RUN_WHEN_I_RETURN.md` |

## Resume here

1. Old code on 228 held-out vessel questions: `before_ssb_heldout.jsonl` (resumable).
2. New code on the development questions (`--split dev_all --every 3`); tune only on these.
3. New code on `ssb_heldout`, both versions on `conversations`, `--vote` on and off.
   Compare with `python -m eval.compare_runs BEFORE AFTER SPLIT`.
4. `python -m eval.phase34.retrieval words|score|report` (after `eval.retrieval.ablation index`).
5. `python -m eval.phase34.run_docs run|report --out FILE`: answers, refusals and the verifier.
6. Nuqta on a part of the real pages, with the language model stopped.
7. Keep or revert each change, full checks, one-page report with merge or do not merge.

Never tune on the files listed in `eval/phase34/FROZEN.sha256`.

## Measured so far

Tesseract, share of wrong characters on real pages (`eval/reports/phase34/ocr/when_to_clean.json`):

| Pages | Before | Layout reading |
|---|---|---|
| All 70 | 34.0 % | 34.3 % |
| 16 modern printed laws | 2.9 % | 2.7 % |
| 54 other pages, mostly old books | 43.2 % | 43.6 % |

Noise and lighting clean-up gave no reliable gain and stay off.

## Open

- Passwords in the git history are public now and must be changed on the server.
- No test page has a stamp: stamp reading is neither built nor measured.
- 8 of 69 document facts have no questions (free API limit reached).
- The Arabic questions were not reviewed by a native speaker.
- Held-out item k19 was seen (date ranges) and its cause was fixed: every held-out score is
  reported with and without it. k30 and k31 resemble development questions requested by the user.
