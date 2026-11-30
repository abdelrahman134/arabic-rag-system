# Decision log

One entry per significant decision: what, why, alternatives. Newest at the bottom.
Status: **accepted** unless noted.

---

## D-001 — Tooling: uv, Python 3.12, exact pins (Phase 1)

- **What:** `uv` manages `backend/.venv` from `backend/pyproject.toml` + `uv.lock`.
  Python 3.12 (Docker and dev). Every dependency pinned to an exact version. Ruff (lint +
  format) and mypy `--strict`. `make check` = lint + typecheck + licence check + tests.
- **Why:** 3.12 is the version with the broadest support across docling, vLLM and torch
  (approved by the project owner). The lockfile makes offline installs reproducible.
- **Alternatives:** Poetry (slower, no advantage here); pip-tools (fine, but uv also
  manages the interpreter).

## D-002 — Model providers: `local` vs `remote`, guarded by `ALLOW_REMOTE_MODELS` (Phase 1)

*Project-owner decision, 2026-11-29.*

- **What:**
  - Every model group (LLM, embeddings, reranker, OCR, VLM) has
    `<GROUP>_PROVIDER=local|remote` plus `BASE_URL`, `API_KEY` and `MODEL`. `remote` = any
    hosted OpenAI-compatible API, used in development. `local` = vLLM or an in-process CPU
    model, used in production.
  - The client code is the same for both, so switching is configuration only. The LLM is
    called only through `app/generation/llm_client.py`.
  - `ALLOW_REMOTE_MODELS` (default `false`) must be `true` for any remote call. When it
    is on, a WARNING is logged at startup, plus an ERROR if `APP_ENV=production`.
  - The check runs at startup (`validate_model_access`) and again before every call
    (`assert_endpoint_allowed`).
  - A `local` endpoint whose `BASE_URL` is a public host is treated as remote, so a
    misconfiguration cannot leak data. Private IPs, loopback, single-label Docker names
    and `LOCAL_MODEL_HOSTS` count as local.
  - Only synthetic and public data may be sent to remote models.
- **Development hardware:** the 12 GB GPU server is not used during development.
- **Phase 4 benchmark rule:** the LLM comparison must test the actual open-weight
  candidates at the sizes and quantizations that fit 12 GB. They run on a hosted provider
  that serves those exact weights, or on a rented 12 GB GPU, never on a larger cloud
  model. Each report records the serving provider and the quantization
  (`LLM_SERVING_PROVIDER_LABEL`, `LLM_QUANTIZATION_LABEL`).
- **Why:** this keeps development fast while making sure accuracy numbers reflect what
  will be deployed. Classified production data can never reach a hosted API by accident.
- **Alternatives:** separate client classes per provider were rejected because they
  duplicate code paths that could diverge. A single global "offline mode" flag was
  rejected because it is too coarse and cannot catch a misconfigured "local" URL.

## D-003 — No PyMuPDF in delivered code; pypdfium2 as second PDF extractor; licence gate (Phase 1)

*Project-owner decision, 2026-11-29.*

- **What:**
  - PyMuPDF (AGPL-3.0 or paid commercial licence) is not used anywhere in delivered code.
    The second PDF extractor in Phase 2 will be **pypdfium2** (Apache-2.0 / BSD-3).
  - The dev-only corpus generator also avoids PyMuPDF. It uses pypdfium2 to rasterise
    pages and pypdf (BSD-3) for encryption, so no exception was needed.
  - `make license-check` (`scripts/check_licenses.py`) checks every runtime dependency
    of the backend, using the lockfile closure with environment markers evaluated.
    - It fails on GPL, AGPL, SSPL, RSAL, BUSL, Commons Clause, any non-commercial (NC)
      licence, and UNKNOWN licences.
    - LGPL fails unless listed in `scripts/license_allowlist.json` with a written
      justification.
    - It also fails if `backend/app` imports `fitz`/`pymupdf` or a corpus-only library.
  - Dev tools and the `corpus` dependency group are excluded because they are never
    shipped.
- **Why:** the client may use the system commercially, and AGPL obligations would apply
  to the whole delivered product.
- **Alternatives:** buying a PyMuPDF commercial licence (cost, and it is the client's
  decision); pdfplumber/pdfminer.six (MIT, but weaker for Arabic than pdfium).

## D-004 — Valkey instead of Redis for the queue/cache (Phase 1) — *flagged for owner review*

- **What:** the `redis` compose service runs `valkey/valkey:9.2.1-trixie` (BSD-3).
  Clients use the standard `redis` Python package (MIT), which is protocol-compatible.
- **Why:** the spec names Redis. Redis 7.4 is RSALv2/SSPLv1, and Redis 8 adds AGPLv3 as a
  third option. None of these is a clean fit for a commercial on-prem delivery. Valkey is
  the Linux Foundation fork of Redis 7.2 (BSD) and is a drop-in replacement.
- **Alternatives:** Redis 7.2.x (BSD, but at end of life); Redis 8 under AGPL (probably
  acceptable for an unmodified server, but needs a legal opinion). Reverting is a
  one-line image change.

## D-005 — OpenAI Python SDK v3 as the LLM client (Phase 1)

- **What:** `openai==3.60.0` (Apache-2.0). It speaks to vLLM and to hosted
  OpenAI-compatible APIs. The SDK uses `httpx2` internally, so the wrapper and tests use
  `httpx2`, not `httpx`.
- **Why:** one well-known client for every OpenAI-compatible server. No bespoke HTTP code.
- **Alternatives:** LiteLLM (larger dependency surface, not needed); raw httpx (more code).

## D-006 — Logging: standard library with a JSON formatter (Phase 1)

- **What:** `app/core/logging.py` writes JSON lines, including `extra=` fields and
  non-ASCII text unescaped. Human-readable mode is available via `LOG_JSON=false`.
- **Why:** no extra dependency; logs are easy to search and to ship to an audit store.
- **Alternatives:** structlog, loguru (nice, but not needed).

## D-007 — Evaluation schema lives in the backend (Phase 1)

- **What:** `backend/app/evaluation/dataset.py` defines one test-set row (`EvalQuestion`,
  `SourceRef`), the cross-row rules, and JSONL I/O. `eval/` scripts import it.
- **Why:** the admin Evaluation page (Phase 5) must accept the client's own questions in
  exactly the same format, so the schema is part of the shipped application.
- **Alternatives:** a separate `eval` package (would duplicate the schema); plain JSON
  Schema only (loses the cross-field rules).

## D-008 — Question language detection counts words, not letters (Phase 1)

- **What:** `app/core/language.py` takes the majority of **words** by script, with the
  letter count as tie-breaker. Inputs with fewer than 3 letters ("ok", "لا", "2026") reuse
  the previous message's language.
- **Why:** the spec says "count Arabic vs. Latin letters". That misclassifies common Arabic
  questions with English names. Example: `ما موعد إطلاق Project Falcon؟` has 13 Latin vs
  11 Arabic letters, but 4 Arabic vs 2 Latin words. **Deviation from the spec; owner
  review requested.**
- **Alternatives:** a language-ID model (fastText/CLD3): heavier, and unreliable on short
  mixed queries.
- **Revision (Phase 2, owner-approved approach):** the mixed-case tests requested in the
  Phase 1 review found word *ties* that went the wrong way, e.g. `متى يبدأ مشروع Project
  Falcon ERP؟` (3 Arabic vs 3 Latin words). Grammatical function words (question words,
  prepositions, auxiliaries) in each language now count double, because borrowed names
  and codes are almost never function words. All 46 language tests pass.

## D-009 — Synthetic corpus: manifest-driven, verified ground truth (Phase 1)

- **What:**
  - Builders record where every fact is written (`manifest.json`).
  - Expected sources in the test set are resolved from the manifest.
  - Table answers are computed from seeded data.
  - `verify.py` re-extracts each file with independent readers and checks every placement.
  - The dataset build rejects any must-contain value not found in its cited source.
- **Why:** hand-typed page numbers and hand-computed sums are the most likely source of
  wrong "expected answers", and a wrong ground truth silently corrupts every accuracy
  number that follows.
- **Alternatives:** hand-written JSONL (error-prone); LLM-generated questions (not
  verifiable, and would need remote models).

## D-010 — Arabic in rendered images uses Amiri (Phase 1, dev-only)

- **What:** the corpus generator renders Arabic text in images with Amiri (OFL). Word,
  PowerPoint and PDF documents use Noto Naskh Arabic + Noto Sans.
- **Why:** Noto Naskh Arabic has no Latin letters or symbols (`% - / ×`). A single-font
  image renderer would show empty boxes for mixed lines such as "15%" or "2026-02-11".

## D-011 — Conflicting sources are a first-class test category (Phase 2, owner request)

- **What:** category `conflicting_sources`. It needs ≥ 2 files, `source_match: all`, and a
  must-contain value from each side. The corpus has 5 deliberate contradictions (headcount,
  Jeddah opening date, training budget, Q1 revenue, email retention), with 6 questions.
- **Why:** real client data contains contradictions. The expected behaviour is to state
  both values and cite both documents, never to pick one silently.
- **Care taken:** existing questions touching the same facts were checked; they already
  name their document, except q130, which was reworded to name both documents.

## D-012 — Per-unit ground-truth text for extraction metrics (Phase 2)

- **What:** `ground_truth.json` holds the true text of every page, slide, section, sheet
  and image (90 units).
  - Text drawn into pixels is captured at render time (`Image.info["drawn_text"]`), so it
    cannot drift from what was drawn.
  - PDF pages come from the source .docx split at its page breaks.
  - Headers/footers and page numbers are excluded, so the pipeline is expected to remove
    them.
- **Known limitation:** inside Word sections, image text is appended at the end of the
  section rather than at the image's position. Reports therefore show both
  order-sensitive CER and order-insensitive word recall.

## D-013 — PostgreSQL driver: psycopg 3 (LGPL-3.0), allowlisted — *flagged for owner review*

- **What:** SQLAlchemy uses `psycopg[binary]==3.3.9`. It is listed in
  `scripts/license_allowlist.json` with a justification.
- **Why:** it is the standard, best-supported driver. It is imported unmodified as a
  separate package, which LGPL permits in proprietary software. The bundled libpq is under
  the PostgreSQL licence.
- **Alternatives:** pg8000 (BSD-3, pure Python: slower, less common); asyncpg (Apache-2.0,
  async-only, so it would need a second driver for Alembic and the workers).

## D-014 — Ingestion jobs: RQ, resumable stages, chat-load throttling (Phase 2, owner-approved)

- **What:**
  - RQ (BSD) on Valkey, queue `ingest`. The job id is `ingest-<version_id>`, so a version
    is never queued twice.
  - The pipeline is an ordered list of stages. Each stage clears its own previous output
    before writing (idempotent).
  - `ingest_jobs.completed_stage` lets a killed worker resume after its last completed
    stage. An exception marks the version `failed` with a reason, and a retry starts over.
  - Between stages the worker waits while Redis key `chat:inflight` is above
    `CONCURRENCY_INGEST_PAUSE_WHEN_CHAT_INFLIGHT_OVER` (bounded wait).
  - A new version becomes `is_latest` only when it finishes successfully, and only if it is
    the newest successful version, so answers never come from a half-indexed version.
- **Alternatives:** Celery (more features than needed by a solo team).

## D-015 — Ingestion schema (Phase 2)

- **Tables:** `roles`, `documents`, `document_roles` (visibility), `document_versions`
  (unique SHA-256, status, `is_latest`), `units` (page/slide/sheet/section/image/text with
  extraction path, quality score and flags, `needs_review`), `extraction_attempts` (every
  extractor tried, with score: for audit and tuning), `chunks` (parent/child),
  `tables` (DuckDB registry), `ingest_runs` (run-level stats, including LLM calls/tokens),
  `ingest_jobs`, `llm_cache`.
- Users, permissions and chat tables come in Phase 5.
- After Phase 3, schema changes need owner approval (CLAUDE.md §0).

## D-016 — Parser per format; Docling for PDF only (Phase 2) — *flagged for owner review*

- **What:**
  - **PDF:** Docling 2.154 (layout + TableFormer, Docling's OCR disabled; our fallback
    chain owns OCR), using the **pypdfium2** text-layer backend by default. Docling's own
    `docling-parse` backend is used as a second extractor.
  - **.docx / .pptx / .xlsx** (and legacy formats after LibreOffice → OOXML): native
    readers (raw WordprocessingML via lxml, python-pptx, openpyxl).
  - **Text family:** own small parsers.
- **Why (measured on the eval corpus, not assumed):**
  - Docling's default PDF backend broke Arabic. It split the lam-alef ligature and
    reordered the pieces (`الأداء المالي` → `أداء المالي ال`, `استهلاك` → `استهل اك`) and
    reversed word order in table cells (`عدد الموظفين` → `الموظفين عدد`). The pypdfium2
    backend kept both correct and still dropped running headers/footers.
  - Docling's Word backend **dropped footnotes**; its PowerPoint backend **dropped speaker
    notes and chart values**. The spec requires all three, and the OOXML readers capture
    them losslessly.
  - Result: every one of the 104 facts placed in a text layer is extracted into the
    correct unit (`make parse-check`). The 3 expected failures fail with clear reasons.
- **Remaining PDF text-layer defects** (handled by the quality stage, measured by CER):
  - `%10`/`،2024` punctuation placement;
  - mixed codes reordered (`C-2026-118` → `-2026-118C`);
  - mirrored parentheses;
  - tanween words reversed by raw pdfium (`يوماً` → `امويً`).
- **Alternatives:** Docling for everything with supplementary extraction (two code paths
  per format, harder to reason about); pdfminer (weaker for Arabic).

## D-017 — Format normalisation and unknown formats (Phase 2)

- Tracked changes are accepted at XML level **before** any LibreOffice conversion of a Word
  file (`w:del`/`w:moveFrom` removed, `w:ins`/`w:moveTo` unwrapped).
- Legacy `.doc/.rtf/.odt/.wpd/.ppt/.odp/.xls/.ods` are converted to OOXML. The LibreOffice
  `.txt` export is never used.
- **Unknown formats:** plain-text detection runs *before* LibreOffice, a small reordering
  of spec §9d, because LibreOffice only wraps plain text in a document. If LibreOffice
  output has plausibility < 0.9 or Arabic/Latin letter share < 0.3, the file fails. Tests
  found that LibreOffice "converts" random bytes into CJK-looking text, so the output must
  be checked.
- **Encoding detection:** BOM, then strict UTF-8, then Windows-1256 vs ISO-8859-6 scored
  by Arabic-letter share and common Arabic words (charset-normalizer only as an extra
  candidate).
- **Word page numbers:** approximated by rendering the change-accepted .docx to PDF and
  matching each section's first tokens. They are flagged `approx_page`.
