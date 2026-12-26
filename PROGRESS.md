# PROGRESS - Phase 33: semantic understanding

Updated: 2026-12-26. Branch `phase33-semantic-understanding` (from
`phase32-evidence-first-intelligence`). The earlier log is `docs/archive/PROGRESS_phase32.md`.
Decisions: `docs/DECISIONS.md` D-33-*. Checks on the real computer:
`docs/PHASE33_NEEDS_MY_COMPUTER.md`. All numbers: `eval/reports/phase33/`.

## State

| Phase | State |
|---|---|
| 0 Clean-up, fair evaluation, synthetic SSB fixture | done |
| 1 All seven SSB tables, direct bilingual answers | done |
| 2 One understanding step, regex routing deleted | done |
| 3 Arabic document retrieval | @@P3@@ |
| 4 OCR | layout reading done and measured with Tesseract; Nuqta on the full set needs a GPU |
| 5 Time budget, chat screen, feedback review | done |

## How a question is answered now

`QueryPipeline.answer` -> `Understanding.ask`: exact slots (`slots.py`) -> entity linking
(`entities.py`) -> same wording as a verified example, else nearest examples + LLM -> `Meaning`
JSON -> `parser.check` (nothing written may be dropped; one repair; else ask back) -> vessel data:
`execute.py`, `relations.py`, `register.py` -> `answer.py`; everything else -> document lanes in
`pipeline.py`. There is no other router.

## Resume here

- Synthetic data: `make corpus`; `python -m eval.ssb.synthetic.generate`.
- Vessel questions: `python -m eval.ssb.synthetic.run_eval --split heldout --out FILE` (resumable).
- Never add a held-out question (`meanings_heldout.yaml`) to `examples_extra.yaml` or the prompt.
- After changing `meanings_dev.yaml` or `examples_extra.yaml`:
  `python -m eval.ssb.synthetic.build_examples`.
- Retrieval: `python -m eval.retrieval.ablation translate|index|score|report`.
- OCR: `python -m eval.ocr.benchmark run|report`.

## Open

@@OPEN@@
