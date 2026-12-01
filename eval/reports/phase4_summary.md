# Phase 4 summary: generation and routing

Date: 2026-12-01. Dataset `eval/datasets/synthetic_v1.jsonl`, 119 questions:
- 102 answerable
- 6 permission (must refuse)
- 9 unanswerable (must refuse)
- 2 chit-chat

Retrieval is the Phase 3 setup with descriptions (`chunks_desc`), plus the threshold changes in
D-031.

**Model**
- Candidate: `generativelanguage.googleapis.com:gemma-4-26b-a4b-it` (Gemini API free tier,
  provider-default full precision; Gemma licence).
- Judge (faithfulness): `gemma-4-31b-it`, same provider, fixed for every run.
- Remote calls were made only on the synthetic set, with `ALLOW_REMOTE_MODELS=true` set
  locally for the evaluation.

Reports:
- `answers_gemma4-26b_20261201.{md,json}` (v1, first full run)
- `answers_gemma4-26b_v2_20261201.{md,json}` (v2, after the fixes)

## Only one candidate could be evaluated

The plan was to compare 2–3 open-weight models that fit in 12 GB. That could not be done:

| Provider | Status (checked 2026-11-30) |
|---|---|
| Gemini API (free) | works; the only Gemma models are Gemma 4 26B-A4B and 31B, and **neither fits 12 GB** (26B-A4B at Q4_K_M is about 17 GB) |
| Groq (`api.groq.com`) | HTTP 401 "Invalid API Key": no key in this environment |
| GitHub Models (`models.github.ai`) | returns a plain-text "OK" to every request (proxy stub), so it is unusable |

The numbers below therefore come from a **full-precision stand-in that is larger than the
target**. Treat them as an upper bound for the pipeline. They do not show how a model that fits
12 GB performs. Choosing the model is still open: GPU_REMEASURE #19 lists the re-run needed on
quantized candidates (for example Qwen3-8B/14B AWQ, Apache-2.0; Gemma 3 12B QAT, Gemma licence).
`eval.answer_eval` takes `--label` and runs the same comparison for each candidate.

## Acceptance (v2)

| Check | Target | v1 | **v2** |
|---|---|---:|---:|
| Accuracy, all questions | — | 85.7 % | **94.1 %** |
| Accuracy, answerable | — | 84.3 % | **94.1 %** |
| Correct "not found" (15 must-refuse) | — | 93.3 % | **93.3 %** |
| False refusals | — | 8 | **2** |
| Language match | ≥ 98 % | 98.3 % | **99.2 %** ✅ |
| Faithfulness (judge, supported claims) | — | 100 % (50/93 judged) | **99.5 % (89/100 judged)** |
| Numbers in answer found in sources | — | 97.3 % | **99.4 %** |
| Citation correct: file | — | 95.7 % | **99.0 %** |
| Citation correct: file + location | — | 92.6 % | **96.0 %** |
| Invalid citation markers | 0 | 0 | **0** |
| Conflicting sources: both values, both cited | — | 83.3 % | **100 %** |
| **Permission leaks** | **0** | 0 | **0** ✅ |
| Latency p50 (free-tier API + CPU rerank) | — | 42.7 s | 29.4 s |

**Faithfulness coverage.** The judge's free-tier quota was rate-limited (many 429s and an open
breaker). In v2, 11 of 100 answers have no verdict even after two `--rejudge-missing` passes.
Unjudged answers are not counted as supported. The only unsupported claim in v2 is q128's
incorrect "not stated".

## What changed between v1 and v2 (D-031)

1. **Threshold per query.** The rerank threshold now gates the query on its top hit, and other
   hits are kept down to a 0.01 floor. Second sources are no longer dropped (compare and
   conflicting sources).
2. **Cross-lingual rescue.** Low-scoring queries are reranked against their translation.
3. **SQL prompt v2.** It excludes total rows, returns the identifying columns plus the value,
   and uses descriptive aliases. Small results are passed to the generator as
   `column = value` lines.
4. **Compare** keeps 5 documents instead of 3. **Metadata** answers include the matching
   passage.

## The 7 remaining wrong answers

| id | category | cause | kind |
|---|---|---|---|
| q080 | table_calc | names the right project ("Cooling tower refurbishment") but not its ID P-2026-02, which the grader requires | strict grader / SQL column choice |
| q100 | ocr_image | answers "أربعة" (four); the grader looks for the digit "4" | grader false negative |
| q186 | unanswerable | answers "20 employees in جدة" from the staff directory; arguably correct, so the label is debatable | dataset ambiguity |
| q157 | follow_up | empty answer: the free-tier Gemma returned only reasoning | provider artefact |
| q093 | ocr_image | SQL filter on the OCR'd row label matched nothing, so the answer was "not found" | real: OCR text vs SQL equality |
| q128 | cross_lingual | the source is retrieved, but the model says the org chart does not state it | real: cross-lingual reading |
| q134 | compare | answered "not found" (it failed in v1 too); cause not yet isolated | real: compare retrieval/generation |

With the first four counted as right, accuracy would be about 97.5 %. The reported figure
stays 94.1 %.

Per category (v2):
- 100 %: fact, summary, version, metadata, conflicting sources, permission, table_fact
- 92.3 %: cross_lingual
- 90 %: table_calc
- 87.5 %: follow_up
- 83.3 %: compare
- 81.8 %: ocr_image

## Routing

Routes matched the expected route in most categories. Exceptions:
- **table_fact:** 5 of 12 were routed to `fact` instead of `table_calc`. The answers are all
  correct, because the row chunks are retrievable.
- **ocr_image:** 3 of 11 were routed to `table_calc` instead of `fact`, because OCR'd tables
  are also in DuckDB. q093 and q100 are among them.
- **permission:** 3 of 6 got a different route (fact or summary). All 6 were still refused
  correctly, with 0 leaks, because the permission filter runs inside retrieval for every
  route.

SQL fell back to fact twice.

## Limitations (recorded, not fixed)

1. One candidate only, and it does not fit 12 GB (above).
2. Free-tier artefacts affect the numbers: HTTP 503s, answers containing only reasoning, and
   judge rate limits (partial faithfulness coverage).
3. Latency is not representative. CPU rerank takes about 15–21 s per query, and the hosted
   model's reasoning adds more (GPU_REMEASURE #17, #20).
4. Text-to-SQL uses exact equality on text labels. OCR'd labels can differ slightly (q093). A
   fuzzy or `ILIKE` match is a candidate fix for later.
5. Synthetic set only; there are no real-document questions yet.
