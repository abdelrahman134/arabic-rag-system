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
| 3 Arabic document retrieval | done: relevance gate corrected; stems, translated dense search and more candidates measured and left out |
| 4 OCR | done; Nuqta measured on 9 pages only (CPU), the full set needs a GPU |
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

- Everything in `docs/PHASE33_NEEDS_MY_COMPUTER.md`: SSB-25, Inventory-36, question bank, document
  sets, Nuqta 4B, re-reading the real scans.
- Pushing was refused (no write access for the session), so there is no pull request yet.
- Below target on held-out vessel questions: English meaning accuracy 86 % and consistency 82 %
  (target 90 %).
- Not fixed: a question that needs an outdated document version (search holds only the latest one).
- The Arabic questions were not reviewed by a native speaker.
- Word lists that remain do not route: `_LIST_TABLE` (more passages for list questions) and
  `_sql_family_ok`, `_MULTI_PART`, `_DOC_TOPIC` (guards in the document lanes).

## Results (Qwen3-8B Q4_K_M on CPU, synthetic data)

| Set | Old English | New English | Old Arabic | New Arabic |
|---|---|---|---|---|
| Vessel questions, held-out, same 20 | 3/10 | 9/10 | 2/10 | 10/10 |
| Vessel questions, held-out, 100 | not run | 45/50 | not run | 46/50 |
| Document questions, validation, 20 | 7/10 | 8/10 | 9/10 | 10/10 |
| Evidence found, held-out facts | 13/17 | 15/17 | 12/17 | 14/17 |
