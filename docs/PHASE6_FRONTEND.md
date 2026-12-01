# Phase 6: frontend

React 19 + TypeScript 7 + Vite 8, React Router 7, i18next (ar/en), Tailwind 4. Source is in
`frontend/`.
- Development: `make frontend-install`, then `make api` and `make frontend-dev`. Vite proxies
  `/api` to `:8000`.
- Checks: `make frontend-check`, which is part of `make check`.

## Acceptance

| Check | Result |
|---|---|
| Arabic RTL by default, English LTR toggle | `<html dir/lang>` switches with the language; the choice is saved per user (`PATCH /auth/me`) and per browser |
| Per-message direction for mixed content | each message gets `dir` from its detected language (`ar` → rtl, `en` → ltr), else `dir="auto"`; question inputs, titles and file names use `dir="auto"`; numbers, sizes and dates are isolated with `<bdi>` |
| Desktop and 375 px mobile | Playwright run on the live stack at 1366×900 and 375×812: login, chat, citation viewer, documents, document preview, every admin page. **No horizontal page overflow at 375 px on any page; no console errors.** Navigation collapses into a menu below 1280 px; the conversation list becomes a drawer below 1024 px |
| All strings translated | 309 keys, same set in `ar.json` and `en.json` (generated from one table). `scripts/check-i18n.mjs` fails on a missing key in either language, an unknown `t("key")`, or hard-coded text in JSX; it was checked to catch planted English and Arabic text |
| Role-based UI hides unauthorised actions | navigation is filtered by permission; buttons are rendered only with the permission (upload, re-process, rename, visibility, delete, user and role edits, evaluation runs, settings); routes are guarded. Tested in Vitest and in the browser with a `chat_user` (sees only Chat and Documents, no upload button, `/admin/users` shows "no permission"). The API enforces every check regardless (Phase 5 tests) |

## Pages

- **Login**, and **change password** (forced when `must_change_password`; reachable from the
  user name in the header).
- **Chat**:
  - conversation list with search, rename and delete (drawer on mobile);
  - streaming status: "waiting in queue (position n)", then "searching…";
  - answers with tables and lists; citation markers `[n]` as buttons, plus a source list;
  - 👍/👎 with a comment; answer time; digits follow `DIGIT_STYLE` for Arabic answers.
- **Citation viewer**:
  - PDF pages: the page image with the cited passage boxed (block coordinates from the
    API), next to the extracted text with the same passage highlighted;
  - image documents: the image;
  - other formats: the extracted text with the passage highlighted;
  - always: download the original.
- **Documents**:
  - search and status filter; bulk upload with visibility; status badges that refresh while
    processing;
  - detail page: versions, new version, rename, re-process from a stage, visibility editor,
    delete, and a side-by-side preview (original page image vs extracted text, quality
    score, extraction path, review flags) per page, slide or sheet.
- **Admin**:
  - users (create with a temporary password, roles, activate/deactivate, unlock, reset
    password);
  - roles (create, permissions, delete unused);
  - all conversations (with deleted ones when the policy allows; opening one is audited);
  - audit log (filter by action and user);
  - usage dashboard (questions per day, users, not-found rate, latency p50/p95, errors,
    feedback, documents by status) and the feedback list;
  - evaluation (test sets with must-contain values, expected files, "should be not found"
    and ask-as-roles; runs with accuracy, not-found, citations, language match, numbers and
    latency, plus per-question results);
  - settings (the five runtime keys, and the effective server configuration read-only).

## Live check (2026-12-01)

Real stack: API, PostgreSQL, Qdrant `chunks_desc`, bge-m3 and the reranker on the dev CPU,
and Gemma 4 26B-A4B on the free tier.
- Arabic question: answered with citation `[1]` to `leave_policy_v2.docx`; the viewer
  highlighted the passage.
- English question on a PDF: "6 findings, 2 high risk", cited to
  `internal_audit_summary_2025.pdf` p.1; the viewer showed the page image with 2 highlight
  boxes.
- Upload through the UI: the document was created and queued.

Screenshots are in `docs/screenshots/`.

## Tests

- `frontend/src/app.test.tsx` (11 Vitest tests):
  - locale parity; direction switching;
  - navigation per role; upload button gating;
  - SSE parsing across chunk boundaries;
  - citation buttons only for real sources; tables and lists;
  - digit style; passage matching despite Arabic spelling variants;
  - a chat round-trip with a streamed answer.
- Licences: `scripts/check-licenses.mjs` checks the production dependency tree (14 packages,
  all MIT or Apache-2.0).
