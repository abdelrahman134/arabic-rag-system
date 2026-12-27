# Regexes and word lists that touch the user's question (Phase 34, A1)

State at the end of Phase 33 (`c2c4b80`). Routing itself was already done only by the understanding
step (`Understanding.ask`). The lists below still changed *how* a question was handled afterwards.

## Deleted in Phase 34

| Was in | Name | What it decided | Replaced by |
|---|---|---|---|
| `generation/pipeline.py:135` | `_LIST_TABLE` | list question: more passages, one retry | `task: list` in the meaning |
| `generation/pipeline.py:105` | `_MULTI_PART` | several parts: completeness check | `parts` in the meaning |
| `generation/pipeline.py:112` | `_DOC_TOPIC` | "what does X say about Y": check that sources address Y | weak evidence score, any wording |
| `generation/pipeline.py:101,1680` | `_PROGRESS`, `_omits_progress`, `_progress_excerpt` | "why did it fail" questions | completeness check for questions with parts |
| `generation/pipeline.py:1805` | `_FAMILY_EVIDENCE`, `_sql_family_ok` | which vessel table a question means | vessel questions never reach the document table lane; vessel tables are excluded there |
| `generation/pipeline.py:1585` | `_STATUS_PAIRS` | "met / missed" questions | removed; the SQL sees the whole question |
| `generation/pipeline.py:1452` | `_TABLE_STOP`, `_table_match_score` | which table a question means, by shared words | reranker score of question and table description |
| `generation/tablecalc.py` | whole module (14 patterns) | min, max, sum, above, below, compare when DuckDB was missing | removed; text answer instead |
| `generation/safety.py:380` | `_DESIGNATION` | "listed / designated" questions | rare question words taken from the passages, no list |
| `understanding/parser.py` | `_neighbour` | answered from the nearest example when the LLM was down | retry once, then a clear message |

## Kept, because they read exact things

| Where | What | Why |
|---|---|---|
| `understanding/slots.py` | MMSI, IMO, record ids, ISO and written dates (month names), numbers, coordinates | exact values |
| `understanding/entities.py` | letters-to-sound table for Arabic and Latin spellings | finds a stored vessel *name*, no meaning |
| `understanding/layer.py` | labels of stored codes (`critical` = حرج), country names | translates stored *values*; also the text the LLM is shown |
| `understanding/parser.py` | `_NAMED` | column names whose stored values must not be dropped when they stand in the question |
| `generation/table_rank.py` | page number written in the question | exact value |
| `generation/pipeline.py` | 9- and 7-digit ids | an SQL row of another vessel is refused |

## Kept, because they read answers or documents, not the question

`answer_state.py` (our own "not found" sentences), `_NON_MENTION` (the answer says "not mentioned"),
`_UNTRUSTED_DIRECTIVE` and `_FORGED_META` (prompt injection inside documents), number, citation and
sentence splitting, stop words of the number check (`safety.py`, `evidence/verify.py`), table
extraction and OCR patterns, `table_sql.py` (forbidden SQL), `evaluation/` (grading only).

`backend/tests/test_phase34_no_keyword_routing.py` fails when a new word pattern appears in the
question path.

Production: the understanding step has no switch, so it is always on. When the model does not
answer, or its JSON is unusable, it is asked once more; then the user is asked to rephrase.
