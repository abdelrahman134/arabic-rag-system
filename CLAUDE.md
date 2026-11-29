# Project: Local Arabic/English RAG Knowledge Assistant

You are the lead engineer on this project. I am a solo developer. Read this whole file before writing any code, and re-read the relevant section before starting each phase.

## 0. How to work with me

- Build the project in the **phases listed in section 14**, in order. At the end of each phase: run the tests, run the phase's acceptance checks, summarize what you built and what failed, and **stop and wait for my approval** before starting the next phase.
- Before starting a phase, show me a short plan (files to create, libraries to add, open questions). Ask me before any decision that is hard to reverse (database schema changes after Phase 3, changing a core library, changing the embedding model).
- **Accuracy is the top priority**, above speed of development and above feature count. Never fake, mock, or hard-code results to make a test pass. If something does not work well, tell me honestly with numbers.
- Model names and library versions in this file were chosen in late 2026. **Verify** each one exists, check its license (the client may use this commercially, so flag any non-commercial license such as CC-BY-NC), and pin exact versions. If something better or more suitable exists, propose it with reasoning; do not silently swap.
- Keep everything **configurable** (section 11). No model name, URL, path, or threshold hard-coded in business logic.
- Write clean, typed Python (type hints, Pydantic models), docstrings on public functions, and tests (pytest) for every module. Use English for code and comments.
- Keep a `docs/DECISIONS.md` log: one short entry per significant decision (what, why, alternatives).

## 1. Goal

A fully local (on-premise, no external APIs at runtime) Retrieval-Augmented Generation system where:

- Authorized users upload documents of **any format** (Word, PDF, PowerPoint, Excel, images, scans, text, and others) through a web app.
- Users ask questions in **Arabic or English** and get accurate, cited answers from those documents.
- The answer language always matches the **question language**, regardless of the document language.
- Access is controlled by **roles**, chat history is kept, and everything runs on a single server.

The real client data is **classified**; I will never see it. The system must therefore be generic, robust to unknown document layouts, and self-evaluating (the client must be able to measure accuracy on their own data).

## 2. Constraints and context

| Item | Value |
|---|---|
| Hardware (current) | Single server, ~100 GB RAM, one NVIDIA GPU with 12 GB VRAM. Must be upgradable to a bigger GPU via config only. |
| Users | ~1,000 total, not simultaneous. Design for **30–50 concurrent questions at peak**. |
| Latency target | Answer complete within **30 seconds** at peak load (p95). |
| Data volume | Unknown but large. Must scale to hundreds of thousands of chunks. |
| Document formats | PDF (digital, scanned, mixed), Word (.docx, .doc, .rtf, .odt), PowerPoint (.pptx, .ppt), Excel (.xlsx, .xls, .csv), images (.png, .jpg, .tiff, etc.), text files (.txt, .md, .json, .xml, .html, .log), and any other format via fallback (5.1, 9d). No fixed layout. Mostly Modern Standard Arabic, some English, mixed-language files possible. |
| Versions | If a new version of a document is uploaded, only the latest version is used for answers. |
| Production network | Production server may be **fully offline (air-gapped)**. Development machine has internet. |
| UI | Web app, mobile-responsive. **Arabic (RTL) default**, English (LTR) option. |
| Integrations | None. The app manages its own users (no LDAP/AD). |
| Team | Solo developer. Prefer fewer, well-known components over clever complexity. |

## 3. Functional requirements

1. **Document management:** upload (single and bulk), see processing status, preview extracted text next to the original page, re-process a document/page, replace with a new version, delete, set which roles can see each document.
2. **Chat:** ask questions, follow-up questions using conversation context, answers with citations (file name + page/slide/sheet) that open the original source, answer in the question's language.
3. **"Not found" behavior:** if the answer is not in the documents the user can access, say so clearly. Never answer from the model's general knowledge.
4. **Any question type** (see the router in section 7): specific facts, document summaries, comparisons, calculations on tables, and questions about the documents themselves (metadata).
5. **History:** stored without practical limit. Users can delete their own conversations. Admins/auditors can view all conversations.
6. **Permissions:** role-based (section 9).
7. **Admin screens:** users and roles, documents and their processing quality, audit log, usage dashboard, evaluation page.
8. **Evaluation page:** authorized users enter test questions with expected answers; the system runs them and reports accuracy metrics. This is how the client measures accuracy on classified data.
9. **Feedback:** thumbs up/down plus optional comment on each answer, stored and viewable by admins.

## 4. Tech stack

| Layer | Choice | Notes |
|---|---|---|
| Backend API | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic | Async where useful. |
| Background jobs | Celery or RQ with Redis | Separate queues: `ingest` (low priority), `chat` is handled synchronously by the API with a concurrency limiter. |
| App database | PostgreSQL 16 | Users, roles, permissions, documents, versions, conversations, messages, feedback, audit log, eval sets. |
| Vector + keyword search | Qdrant | Dense + sparse (hybrid) vectors, payload filtering for permissions. |
| Table data | DuckDB | Tables extracted from Excel and from tables inside other documents, for text-to-SQL. |
| File storage | Local filesystem (abstracted behind an interface) | Original files, rendered page images, extracted Markdown. |
| Document parsing | Docling; LibreOffice headless for legacy formats (.doc, .ppt, .xls, .rtf, .odt) | Verify Arabic/RTL handling in Docling output. |
| OCR / vision | Nuqta-Arabic-OCR (verify), alternatives Baseer, QARI-OCR; a general vision-language model for charts/diagrams | Make the OCR backend pluggable. Use 8-bit quantization where 4-bit hurts accuracy. |
| Embeddings | BAAI/bge-m3 (dense + sparse) | Runs on CPU by default (configurable). |
| Reranker | BAAI/bge-reranker-v2-m3 | CPU by default (ONNX/int8 if needed for speed). |
| LLM serving | vLLM (OpenAI-compatible API) | Continuous batching for concurrency. GPU dedicated to the LLM. |
| LLM | Candidates to benchmark in Phase 4: Command R7B Arabic, Jais 3 (small sizes), Qwen3 family (7–8B), ALLaM | Quantized (AWQ/GPTQ) to fit 12 GB with KV cache. **Check licenses.** Final choice decided by the evaluation set. |
| Frontend | React + TypeScript (Vite or Next.js), i18next, Tailwind | RTL/LTR switching, mobile-responsive. |
| Evaluation | RAGAS + custom metrics | Uses the local LLM as judge where needed. |
| Load testing | Locust | |
| Deployment | Docker Compose | Offline bundle (section 12). |

## 5. Ingestion pipeline

Goal: convert **any** file into clean, structured Markdown with rich metadata, then chunk it. The system must not depend on any expected content layout; it relies only on format-level structure (pages, slides, sheets, headings, paragraphs, tables, images) and on quality checks.

### 5.1 Flow

1. **Upload** → store original, compute SHA-256 hash. If the hash already exists, report a duplicate and do not re-index.
2. **Versioning:** if the uploader marks it as a new version of an existing document (or the same title/path is uploaded), create a new version, index it, then remove the old version's chunks from the search index (keep the old file in storage for audit).
3. **Normalize format:** convert legacy formats with LibreOffice headless.
4. **Parse** with Docling into a structured representation, per page/slide/sheet.
5. **Quality check each page/slide** (format-agnostic):
   - extracted character count vs. page area and image coverage,
   - ratio of valid Arabic/English word tokens,
   - detection of broken Arabic (reversed text, isolated presentation-form glyphs U+FB50–U+FEFF, mojibake),
   - large images with little or no text.
6. **Fallback chain** per page that fails the check: render page to image → Arabic OCR model → if diagram/chart, vision-language model description → if still failing, mark the page `needs_review` (never silently index garbage).
7. **Excel:** for each sheet, detect header rows (handle merged cells and multi-row headers), then (a) store the table in DuckDB with a registered schema description, and (b) create text chunks where each row (or small group of rows) repeats the column headers. Do the same for tables found inside Word/PDF/PowerPoint.
8. **PowerPoint:** one unit per slide: title + body text + tables + speaker notes + image OCR/description.
9. **Images:** OCR + short description.
9a. **PDF:** decide per page whether it is digital text, scanned, or mixed (text layer + images). Digital pages: extract with Docling; if Arabic comes out reversed, as presentation-form glyphs, or with broken word order, retry with a second extractor (e.g. PyMuPDF) and keep the better result by quality score, else fall back to OCR on the rendered page. Scanned pages: OCR. Mixed pages: extract the text layer and OCR the images. Handle multi-column layouts (correct reading order, RTL for Arabic), remove repeated headers/footers and page numbers, keep tables as tables (same rules as Excel tables), and keep the page number for every chunk. Password-protected or corrupted PDFs → `failed` with a clear reason.
9b. **Word (.docx, and .doc/.rtf/.odt via LibreOffice):** use heading styles to build the heading path; if the document has no heading styles, infer headings from formatting (bold, larger font, numbering) or fall back to paragraph-based sections. Extract body text, tables, text boxes, footnotes/endnotes, and OCR embedded images. Use the final text (accept tracked changes, ignore comments, but store comments as metadata). Remove repeated headers/footers. Word has no reliable page numbers, so cite by section heading (and approximate page if available from a PDF rendering).
9c. **Text files (.txt, .md, .csv, .tsv, .json, .xml, .html, .log):** detect encoding before reading (UTF-8, UTF-8 with BOM, UTF-16, and **Windows-1256 / ISO-8859-6 for older Arabic files**); normalize line endings. `.txt`/`.log`: no structure, so use blank lines as paragraph boundaries, then sentence-aware chunking; cite by line range. `.md`/`.html`: use their headings for the heading path (strip scripts/styles from HTML). `.csv`/`.tsv`: treat exactly like an Excel sheet (DuckDB + row chunks with repeated headers). `.json`/`.xml`: flatten into readable key-path text, and treat arrays of uniform records as tables.
9d. **Unknown formats:** try LibreOffice conversion, then plain-text extraction with encoding detection; if both fail, mark `failed` with the reason and show it in the UI.
10. **Store** the clean Markdown per page, page images, and a per-page quality score.
11. **Document-level enrichment** (LLM, background, low priority): a short summary (in the document's language and an Arabic version), keywords, detected language(s), and section-level summaries for long documents. These power the summary and metadata routes.
12. **Chunk** (5.2), **embed**, and **index** in Qdrant with full metadata.

Each document has a status: `uploaded → parsing → ocr → chunking → embedding → ready` or `failed` / `needs_review`, shown live in the UI.

### 5.2 Chunking

- **Sentence-aware chunking** (research on Arabic RAG found it outperformed fixed-size, recursive and semantic chunking). Split on Arabic and English sentence boundaries (`.` `؟` `?` `!` `؛` and line breaks), then group sentences up to ~400 tokens (configurable) with ~1–2 sentences of overlap.
- Respect boundaries: never cross page/slide/sheet boundaries for small units; keep headings with their content; **never split a table** unless it is larger than the limit, and then split by rows while repeating the header row.
- **Contextual header** on each chunk: document title, heading path (e.g. `HR Policy > Leave > Sick leave`), page/slide number, plus a 1–2 sentence LLM-generated description of the chunk in context. The header is embedded together with the chunk text.
- **Parent-child:** index small child chunks for retrieval; store parent sections (~1,500 tokens or the full section/slide) to send to the LLM.
- Chunk metadata (Qdrant payload): `chunk_id, document_id, version_id, is_latest, file_name, file_type, page, slide, sheet, heading_path, language, allowed_role_ids, parent_id, created_at, quality_score`.

## 6. Arabic and language handling

- **Normalization for keyword/sparse search only** (keep original text for display and for the LLM): unify أ إ آ → ا, ى → ي, ة → ه, remove diacritics (tashkeel), remove tatweel (ـ), normalize Arabic-Indic digits ٠-٩ to Western digits for indexing. Apply the same normalization to queries.
- **Question language detection** in code (not by the LLM): count Arabic vs. Latin letters; majority wins; if neither (numbers only, "ok"), reuse the previous message's language; user profile can override.
- **Cross-lingual retrieval:** bge-m3 handles Arabic↔English semantically. Additionally translate the query to the other language (LLM, short prompt) and run keyword search with both versions; merge results.
- **Answer language rule:** the answer must be in the question's language even if all sources are in the other language. Put the rule in the system prompt **and** repeat it right before the answer. Write the Arabic rule in Arabic:
  - AR: `أجب باللغة العربية الفصحى فقط، حتى لو كانت المصادر باللغة الإنجليزية. ترجم المعلومات بدقة دون إضافة أي شيء غير موجود في المصادر. اترك أسماء الأشخاص والأنظمة والرموز والمصطلحات التقنية كما هي، ويمكنك إضافة الترجمة بين قوسين.`
  - EN: `Answer in English only, even if the sources are in Arabic. Translate the information accurately without adding anything not in the sources. Keep names, system names, codes and technical terms as written, with a translation in parentheses if helpful.`
- **Post-check:** detect the answer's language; if it doesn't match, regenerate once with a stronger reminder; if it still fails, translate the answer with a separate call.
- Numbers, dates, names, codes and amounts are copied exactly. Digit style (Western vs. Arabic-Indic) is applied in code by a display setting, not by the LLM.
- Citations always link to the **original-language** source passage so users can verify translations.

## 7. Query pipeline

1. **Auth + permission resolution:** get the user's role IDs.
2. **Condense:** rewrite follow-up questions into a standalone question using recent history (LLM, short prompt). Keep the original question for display.
3. **Detect language** (section 6).
4. **Route** (LLM classifier with strict JSON output + rule-based hints) into one of:
   - `fact` → hybrid retrieval → rerank → answer.
   - `summary` (of a named/identified document) → precomputed document/section summaries + top sections.
   - `compare` → identify documents, retrieve per document, answer with a structured comparison.
   - `table_calc` → text-to-SQL on DuckDB (only tables the user may access), validate SQL (read-only, whitelist tables, row limit), execute, answer from results, cite the source sheet. If SQL fails twice, fall back to `fact`.
   - `metadata` (e.g. "what was uploaded last week?", "which files mention X?") → query PostgreSQL / document summaries, filtered by permissions.
   - `chitchat` (greetings, thanks) → short reply without retrieval.
5. **Hybrid retrieval:** dense (bge-m3) + sparse (bge-m3 sparse or BM25 on normalized text) in Qdrant, merged with Reciprocal Rank Fusion. **Permission filter (`allowed_role_ids` ∩ user roles) and `is_latest = true` are applied inside the Qdrant query**, never after generation. Retrieve ~30 candidates (configurable).
6. **Rerank** with bge-reranker-v2-m3; keep top 5–8 (configurable). Apply a **minimum relevance threshold**; if nothing passes, return the "not found" answer without calling the LLM for generation.
7. **Expand** children to parents, de-duplicate, fit within the context budget.
8. **Generate** (section 8).
9. **Optional verification step** (config flag, off by default for load reasons): a second LLM call checks each sentence of the answer against the sources and removes unsupported sentences.
10. **Persist** message, sources, route, timings, token counts; write audit log.
11. **Stream** the answer to the UI (Server-Sent Events) so users see progress well before 30 s.

## 8. Generation rules (system prompt requirements)

- Answer **only** from the provided sources. If the sources don't contain the answer, say clearly that the information was not found in the available documents (in the question's language).
- Every factual sentence carries a citation marker `[n]` mapping to a source (file, page/slide/sheet). The UI renders markers as clickable links.
- Do not invent numbers, names or dates; copy them exactly.
- If sources conflict, say so and cite both.
- Temperature 0–0.2. Concise by default; longer when the user asks for detail.
- Never reveal content from documents not included in the provided sources.
- Prompts live in versioned template files under `app/prompts/`, not inline in code.

## 9. Users, roles, permissions

- Permission-based RBAC: permissions are rows in the database, roles are sets of permissions, users have one or more roles. Adding a role needs no code change.
- Permissions (initial set): `chat`, `upload_document`, `update_document`, `delete_document`, `set_document_visibility`, `view_all_documents_admin`, `view_own_history`, `delete_own_history`, `view_all_history`, `manage_users`, `manage_roles`, `view_audit_log`, `view_usage_dashboard`, `run_evaluation`, `manage_settings`.
- Seeded roles: **Super admin** (all), **Admin** (users, all history, audit log, dashboard), **Uploader** (upload/update/delete documents, set visibility, chat), **Chat user** (chat, own history), **Auditor** (read-only: all history, audit log, eval results).
- **Document visibility:** each document has a set of allowed roles chosen at upload (default configurable). Stored on every chunk. Changing visibility updates the chunk payloads.
- Auth: username/password (argon2 hashing), JWT access + refresh tokens, account lockout after repeated failures, password policy configurable.
- **History deletion vs. audit:** user deletion is a soft delete (hidden from the user). The audit log keeps question metadata. Whether admins can still read the full text of user-deleted conversations is a **config flag** (`ADMIN_CAN_VIEW_DELETED_HISTORY`), because it is a client policy decision.
- Audit log: logins, uploads, deletions, visibility changes, role changes, questions asked (user, time, conversation id), evaluation runs.

## 10. Chat history and context

- Store all conversations and messages in PostgreSQL (no practical limit).
- Send to the LLM: the condensed standalone question plus the last N turns (configurable, e.g. 6). For long conversations, maintain a rolling summary of older turns.
- Conversation titles generated automatically (short, in the conversation language).

## 11. Configuration and upgradability

- All settings via environment variables + a `settings.py` (Pydantic Settings), with a documented `.env.example`.
- Configurable: LLM endpoint/model name/max context, embedding model and device (cpu/cuda), reranker model and device, OCR backend and device, chunk sizes, overlap, top-k values, rerank threshold, verification on/off, concurrency limits, history turns, default document visibility, digit display style, UI default language.
- **Model swap = config change.** LLM is called only through an OpenAI-compatible client wrapper.
- **Embedding change:** provide a management command `reembed_all` that re-embeds from stored clean text (never re-parses files) into a new Qdrant collection, then switches an alias atomically.
- Hardware profiles: `profile_12gb` (current) and `profile_24gb_plus` example configs.

## 12. Performance and deployment

- vLLM on the GPU only (`gpu_memory_utilization` ~0.9, `max_model_len` tuned to fit KV cache for ~30–50 concurrent sequences; document the chosen values).
- Embedding and reranker on CPU by default; batch them; use ONNX Runtime if needed.
- Concurrency limiter + request queue in the API; the UI shows "waiting in queue" status.
- **Chat has priority over ingestion.** Ingestion workers throttle themselves when chat load is high; optional "process at night" mode for bulk uploads.
- Caching: query embeddings and identical recent questions (per permission set) with short TTL.
- **Load test (Locust):** 50 concurrent users, realistic mix of question types; report p50/p95 latency. Target p95 < 30 s.
- **Docker Compose** services: `api`, `worker`, `frontend` (served by nginx), `postgres`, `redis`, `qdrant`, `vllm`, `ocr` (if separate).
- **Offline bundle:** script `scripts/build_offline_bundle.sh` that saves all Docker images (`docker save`) and downloads all model weights into a `models/` folder; `scripts/install_offline.sh` loads them on the server with no internet. Models are mounted from local paths, never downloaded at startup. Test the install with networking disabled.
- Backups: script for PostgreSQL dump + Qdrant snapshot + file storage, with restore instructions.
- Health checks for every service; graceful handling of restarts mid-ingestion (jobs resumable/idempotent).

## 13. Evaluation (the core of "accuracy")

- **Synthetic test corpus generator** (`eval/generate_corpus/`): creates realistic fake internal documents for an imaginary organization in Arabic and English: Word (memos, policies, minutes), PowerPoint (inconsistent layouts, slides that are only images, Arabic text in images), Excel (merged cells, multi-row headers, multiple sheets), PDFs (digital Arabic PDFs, scanned PDFs, mixed text+image PDFs, two-column layouts, a password-protected one), Word files with and without heading styles (including tables, text boxes, footnotes and tracked changes), text files (.txt in UTF-8 and in Windows-1256 encoding, .md, .csv, .json), and scanned-style images (rendered with noise/rotation). Include mixed Arabic/English files and two versions of one document.
- **Test set** (`eval/datasets/*.jsonl`): ~100+ questions with expected answers and expected source file/page, covering: simple facts, answers in tables, Excel calculations, content inside slide images, Arabic questions on English docs and vice versa, multi-document comparisons, summaries, follow-up questions, version questions (must use latest), permission tests (a restricted user must NOT get restricted content), and **unanswerable questions** (must return "not found").
- Also support public Arabic QA datasets (e.g. ARCD) as an extra retrieval benchmark.
- **Metrics:** retrieval hit@5 and MRR; RAGAS context precision, context recall, faithfulness, answer relevancy; answer correctness; citation correctness; correct "not found" rate; language-match rate; permission-leak count (must be 0); latency.
- `eval/run_eval.py` produces a report (Markdown + JSON) and compares with the previous run. Every change to chunking, models or prompts is judged by this report.
- The same evaluation runs from the **admin Evaluation page** on the client's own questions.

## 14. Phases and acceptance criteria

**Phase 1 — Skeleton + evaluation foundation**
Repo structure, Docker Compose with Postgres/Redis/Qdrant, settings, logging, CI-style `make test`. Synthetic corpus generator and initial test set (section 13).
✅ Accept: `docker compose up` works; corpus of 40+ mixed files generated; test set file validated by a schema.

**Phase 2 — Ingestion**
Sections 5 and 6 (normalization). CLI to ingest a folder. Extraction preview data stored.
✅ Accept: all corpus files reach `ready` or a justified `needs_review`; report of per-page quality scores; extracted text of image-only slides and scans is readable Arabic (spot-check report with samples); Excel tables queryable in DuckDB.

**Phase 3 — Retrieval**
Hybrid search, permission filter, reranker, threshold, cross-lingual query expansion. CLI `search "question" --user X`.
✅ Accept: hit@5 reported per question category; permission tests show zero leaks; latency of retrieval stage measured.

**Phase 4 — Generation and routing**
vLLM setup, router, all routes, language rule + post-check, citations, not-found behavior, optional verification. Benchmark 2–3 candidate LLMs (licenses checked) on the full eval set.
✅ Accept: full evaluation report per LLM with a recommendation; language-match rate ≥ 98%; unanswerable questions correctly refused; no permission leaks.

**Phase 5 — Backend API**
Auth, RBAC, documents API, upload with status, chat API with SSE streaming, history (soft delete), feedback, audit log, evaluation API, usage metrics. OpenAPI docs.
✅ Accept: API tests for every endpoint including permission-denied cases.

**Phase 6 — Frontend**
Arabic RTL default + English LTR toggle (per-message direction for mixed content), mobile-responsive. Pages: login, chat (conversation list, streaming answers, clickable citations opening the source page image with highlighted passage, feedback), documents (upload, status, preview original vs extracted, re-process, versions, visibility), admin (users, roles, audit log, usage dashboard, evaluation page, settings).
✅ Accept: works on desktop and a 375px-wide mobile viewport; all strings translated; role-based UI hides unauthorized actions (and the API enforces it).

**Phase 7 — Hardening and delivery**
Load test, performance tuning, offline bundle + offline install test, backups, README (install, configure, operate, upgrade GPU/models), admin guide.
✅ Accept: p95 < 30 s at 50 concurrent users (or a report explaining what limits it and the options); offline install verified with network disabled.

## 15. Suggested repository layout

```
rag-system/
  CLAUDE.md
  docker-compose.yml
  .env.example
  Makefile
  backend/
    app/
      api/            # FastAPI routers
      core/           # settings, security, logging
      db/             # models, migrations (Alembic)
      ingestion/      # parsers, ocr, quality checks, chunking, enrichment
      retrieval/      # hybrid search, rerank, filters
      generation/     # router, prompts, llm client, verification
      prompts/        # versioned prompt templates (ar/en)
      tables/         # DuckDB text-to-SQL
      services/       # documents, chat, history, rbac, audit
      workers/        # background jobs
    tests/
  frontend/
  eval/
    generate_corpus/
    datasets/
    run_eval.py
    reports/
  scripts/            # offline bundle, install, backup, reembed_all
  docs/
    DECISIONS.md
    ARCHITECTURE.md
```

## 16. Non-negotiables (summary)

1. Permission filtering happens in the search query, never after generation.
2. Never index unreadable extraction silently; flag it.
3. Never answer from outside the provided sources; "not found" is a valid, expected answer.
4. Answer language = question language.
5. Every answer cites its sources, linked to the original page/slide/sheet.
6. Every change is measured with the evaluation set.
7. Runs fully offline in production.
