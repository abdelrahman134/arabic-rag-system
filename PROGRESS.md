# PROGRESS - Phases 35 to 38

Updated: 2026-12-31. Branch `phase35-fewer-wrong-answers` (from `phase34-quality-12gb`);
`new-version` is always the same commit. Draft pull request `new-version` -> `main`, not merged.
The earlier log is `docs/archive/PROGRESS_phase34.md`.

Goal: fewer wrong answers. Every result has three numbers: right, asked back, wrong.
Models unchanged (Qwen3-8B). No keyword lists for meaning.

**Phase 35 finished** (frozen at `40b5cf2`, `docs/PHASE35_REPORT.md`).
**Phase 35b finished** (frozen at `b6fb266`, `docs/PHASE35B_REPORT.md`, do not merge yet): 30 of 33
new questions right, 15 of 17 earlier wrong ones fixed, 84 to 55 s per question. Raw answers: `eval/phase35/results/`.
**Small fix after 35b finished** (six points, D-35-6): 24 of 24 development questions right after
repairs, 1,153 backend tests pass.
**«معلومات عن» fixed** (D-35-7): 12 of 12 full answers right.
**Phase 36 Part A built** (`docs/PHASE36_TASK.md`, D-36, report `docs/PHASE36_REPORT.md`): scheduled
import of the vessel data from another application, tested with a made-up source only
(`eval/phase36/fake_source.py`).

| Part | Where |
|---|---|
| Store, import, undo, compare | `backend/app/ssb_import/`, `understanding/store.py` |
| Schedule and service | `ssb_import/schedule.py`, `ssb-scheduler` in `docker-compose.prod.yml` |
| Only way out of the closed network | `ssb_import/gateway.py`, `ssb-gateway` |
| Admin page and API | `frontend/src/pages/admin/SsbImport.tsx`, `backend/app/api/ssb_import.py` |
| "Data up to ...", today, yesterday, last hours | `prompts/understanding/clock.v1.yaml`, `understanding/answer.py` |
| Backup of new files only | `scripts/ssb_store_backup.py` |
| Speed test | `eval/phase36/bench.py`, results `eval/phase36/results_cloud.jsonl` |
| Part B, on the user's computer | `CONNECT_SSB_SOURCE.md`, step `import-tests` of `scripts/run_on_my_computer.sh` |

Final run of Phase 36 (`663b831`, 2 hours): documents 20 of 20; ship questions 96 of 120 answered,
read by hand: English 46 right, 2 wrong; Arabic 40 right, 8 wrong; 24 not measured, among them all
"no answer" ones. One fault (gap length read as "last hours") was from Phase 36 and is fixed.

**Repaired** (`docs/PHASE36B_REPORT.md`, D-37): the combined check no longer overrules a correct first
reading. On the final code 117 of the 120 questions and 23 of 26 new ones are measured, none wrong.
Not measured on it: H20 en + ar, H23 en, g5 ar, g13 en + ar. All of these questions are development
data now; only the 468 closed ones can say how good the system is.

**Phase 37 (documents) finished, not good enough yet** (`docs/PHASE37_DOCUMENTS_REPORT.md`, D-38): the
faults are repaired; the final run measured 28 of 118 questions: 11 right, 6 asked back, 3 wrong
"not found", 8 wrong or partly wrong. Repairs made after it are not measured. Questions, raw
answers and tools: `eval/documents37/`. Main code: `generation/document_lane.py`, `document_plan.py`.

**Phase 37b, steps 1-3 done, not measured with a model** (D-39, top of the same report): versions, "which
document?", table counts. Waiting for a Qwen3-8B key: 3 trial questions, part summaries, then the
118 questions once by API. Never on the CPU again.

**Phase 38 (read documents correctly) built and measured without the language model**
(`docs/PHASE38_DOCUMENTS_REPORT.md`, D-40). Pack, score script and raw results: `eval/docpack38/`. Main
code: `ingestion/cell_reading.py`, `digit_shapes.py`, `page_layout.py`, `parsers/pdf.py`,
`tables/extract.py`. The 94 questions of the pack were **not asked**: they are the step `documents38` of
`scripts/run_on_my_computer.sh`. Stored PDFs and scans must be read again (`RUN_WHEN_I_RETURN.md`).

Next: Part B by the user (answers to the six questions, the real source, the 468 unopened questions, the document questions).

Rule for this and all later phases (from the user): test only the current version, with one final
run of at most 2 hours of model time. Never run older versions again. Bigger tests run on the
user's GPU.

## Final run (`claude_questions.jsonl`, 87 of 120 answered in 2 hours, 33 not measured)

| Part | English right / asked / wrong | Arabic right / asked / wrong |
|---|---|---|
| everyday | 19 / 0 / 1 | 19 / 0 / 1 |
| hard | 14 / 0 / 3 | 11 / 1 / 6 |
| no_answer | 2 / 0 / 4 | 3 / 1 / 2 |

Failures have been read: this set is no longer held-out. The three `heldout_*.yaml` files are
still unopened and are run once by `scripts/run_on_my_computer.sh heldout`.

## Rules for the tests

- `eval/phase35/FROZEN.sha256` lists the four held-out files, frozen before the first code change
  (commit `0b26ce1`). Do not open the `heldout_*.yaml` files, do not tune on any of them, never
  edit an expected answer. Single failures are read only after the final run.
- `claude_questions.jsonl` was shown in the chat when it was attached. It is not used for tuning.
- `dev35` (the Phase 34b held-out set) is the development set now. Errors are fixed on it, so its
  scores say little about new questions.

## State

| Step | State |
|---|---|
| 0 Five review findings | all confirmed |
| 1 Conditions carry their words | built (`understanding/ground.py`) |
| 2 Nothing important left over | built; a free-form model check was tried and **not kept**: alarm on 15 of 31 right and 14 of 21 wrong answers |
| 3 Value index | built (`values.py`, `values.yaml`); forms reviewed by a model only, not by a native Arabic speaker |
| 4 Table definitions | built (`layer.py`) |
| 5 Different values, "at least", "or", "not" | built |
| 6 Balanced examples, chosen by structure | built (1154 examples) |
| 7 Two-pass reading | not started; only if 1-6 are not enough |
| Steps measured one at a time | 1-3 and 6 kept (below); 4 not measured further, code kept; masking names in shown examples: no gain, not kept |
| Question bank, understanding only | natural wordings measured (below); 120 original wordings: not measured |
| Held-out comparison 34b / 35 | cancelled by the user, not measured |
| Report, decisions, pull request text | done |

## Measured so far (dev35, 98 questions per language, Qwen3-8B on CPU)

| Version | Language | Right | Asked back | Wrong |
|---|---|---|---|---|
| Phase 34b | English | 56.1 % (43.9-68.4) | 15.3 % | 28.6 % |
| Phase 34b | Arabic | 42.9 % (30.6-55.1) | 21.4 % | 35.7 % |

| Phase 35 (`7e95401`) | English | 86.7 % | 4.1 % | 9.2 % |
| Phase 35 (`7e95401`) | Arabic | 72.4 % | 7.1 % | 20.4 % |
| Phase 35 (`93cd8c9`) | English | 92.9 % (87.8-96.9) | 2.0 % | 5.1 % |
| Phase 35 (`93cd8c9`) | Arabic | 76.5 % (68.4-84.7) | 7.1 % | 16.3 % |
| Phase 35 (`1939ec4`) | English | 96.9 % (93.9-100) | 2.0 % | 1.0 % |
| Phase 35 (`1939ec4`) | Arabic | 81.6 % (73.5-89.8) | 9.2 % | 9.2 % |
| Phase 35 (`2fc2bc7`) | English | 96.9 % | 2.0 % | 1.0 % |
| Phase 35 (`2fc2bc7`) | Arabic | 82.7 % | 8.2 % | 9.2 % |

Errors were fixed on these same questions between the runs. No more tuning on them.

Question bank, 60 questions in natural wordings per language, understanding only (table, ship,
record, dates, conditions). Also used for fixing errors:

| Version | English understood / asked / misread | Arabic |
|---|---|---|
| `1939ec4` | 44 / 4 / 12 | 38 / 6 / 16 |
| `bffd1c2` ordinary words are no ship names | 49 / 4 / 7 | 44 / 6 / 10 |
| `2fc2bc7` a named report or file is not counted in the tables | 52 / 1 / 7 | 47 / 3 / 10 |

The document check (`78ec39e`) also sent 5 questions about a named sighting record to the
documents. 1,676 of the 4,911 bank questions name a record by its ID, so this mattered: the check
is now skipped when the question has a record ID (`fb78382`): English 54 / 1 / 5, Arabic 50 / 3 / 7.

Steps switched off one at a time, 33 development questions per language (too few for a decision:
**to confirm on the user's computer**). Change that the step brings, in points:

| Step | English right / asked / wrong | Arabic right / asked / wrong | Decision |
|---|---|---|---|
| 1-3 evidence, left-over parts, value index (one switch) | +18.2 / -3.0 / -15.2 (-27.3 to -3.0) | +39.4 / -9.1 / -30.3 (-45.5 to -15.2) | keep |
| 4 table definitions | 0 / +3.0 / -3.0 (-9.1 to 0) | 0 / +3.0 / -3.0 (-9.1 to 0) | unclear, longer test stopped: not measured; code kept |
| 6 balanced examples by structure | +9.1 / +3.0 / -12.1 (-24.2 to -3.0) | 0 / +3.0 / -3.0 (-9.1 to 0) | keep |

Cost: a question takes about 85 s on this CPU instead of about 50 s, because of the short checks.

## Resume here

1. Proposed, waits for the user: facts that are not stored (owner, captain, cargo) must be answered
   with "not recorded"; "which ships ..." with a condition must list the names. 10 of the 17 wrong
   answers. Best before the unopened held-out files are used.
2. Part B on the user's computer.

## Open

- Passwords in the git history are public and must be changed on the server.
- Part B on the user's computer: `RUN_WHEN_I_RETURN.md`; it must score at least 460 questions of
  the question bank.
