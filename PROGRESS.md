# PROGRESS - Phase 35: fewer wrong answers

Updated: 2026-12-30. Branch `phase35-fewer-wrong-answers` (from `phase34-quality-12gb`);
`new-version` is always the same commit. Draft pull request `new-version` -> `main`, not merged.
The earlier log is `docs/archive/PROGRESS_phase34.md`.

Goal: fewer wrong answers. Every result has three numbers: right, asked back, wrong.
Models unchanged (Qwen3-8B). No keyword lists for meaning.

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
| Steps measured one at a time | 1-3 and 6 kept (below); 4 and the masking of names in shown examples still running |
| Question bank, understanding only | natural wordings measured (below); 120 original wordings queued |
| Held-out comparison 34b / 35 | 34b baselines queued, Phase 35 after the code freeze |
| Report, decisions, pull request text | **open** |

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
| 4 table definitions | 0 / +3.0 / -3.0 (-9.1 to 0) | 0 / +3.0 / -3.0 (-9.1 to 0) | unclear, second third queued |
| 6 balanced examples by structure | +9.1 / +3.0 / -12.1 (-24.2 to -3.0) | 0 / +3.0 / -3.0 (-9.1 to 0) | keep |

Cost: a question takes about 85 s on this CPU instead of about 50 s, because of the short checks.

## Resume here

1. `python -m eval.phase35.run --split dev35 --out FILE` with the local model; `--rescore --show`
   prints the failures, `--compare dev35 BEFORE AFTER` the change with 95 % intervals.
2. Switch the steps off one at a time (`P35_STEPS`), revert what does not help, remove the switch.
3. Freeze the code, run `claude`, `everyday`, `hard` and `none` with commit `e05a8ff` (Phase 34b)
   and with this branch. Report the parts separately.
4. Document questions and permission tests must not lose anything.
5. `docs/PHASE35_REPORT.md` (one page), `docs/DECISIONS.md` (D-35-...), pull request text.

## Open

- Passwords in the git history are public and must be changed on the server.
- Part B on the user's computer: `RUN_WHEN_I_RETURN.md`; it must score at least 460 questions of
  the question bank.
