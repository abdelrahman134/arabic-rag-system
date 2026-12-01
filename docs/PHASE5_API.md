# Phase 5: backend API

FastAPI under `/api`, with OpenAPI docs at `/api/docs` (schema: `docs/api/openapi.json`,
regenerate with `make openapi`). Serve with `make api` (`python -m app.cli api`). Create the
first administrator with `python -m app.cli create-user <name> --roles super_admin`; the
password comes from `RAG_NEW_USER_PASSWORD` or a prompt and must be changed at first login.

## Acceptance

| Check | Result |
|---|---|
| API tests for every endpoint, including permission-denied cases | `backend/tests/test_api.py`: 19 tests, every one of the 53 operations, with 403 cases for each protected group, 401 for missing or bad tokens, and 404 (not 403) for documents and conversations the user may not see |
| Live wiring | uvicorn + real pipeline (Qdrant `chunks_desc`, bge-m3, reranker, Gemma 4 free tier): login → 47 visible documents → SSE answer with citation `[1]` → citation located (DOCX section) |
| `make check` | lint, mypy --strict, licences, secret scan, all tests pass |

## Permissions (who can call what)

| Area | Permission | Notes |
|---|---|---|
| login, refresh, logout, `/auth/me`, password, `/config`, `/health` | any user / public | `/config` and `/health` need no token |
| chat (`POST /chat`, feedback, `/chat/status`) | `chat` | retrieval uses only the user's roles (the Qdrant filter) |
| own conversations (list, read, rename) | `view_own_history` | other users' conversations → 404 |
| delete own conversation (soft) | `delete_own_history` | |
| all conversations | `view_all_history` | deleted ones only when `ADMIN_CAN_VIEW_DELETED_HISTORY=true`; every read is audited |
| list and read documents, originals, page images, units | visibility | one of the document's roles, its uploader, or `view_all_documents_admin` |
| upload, new version | `upload_document` | choosing non-default roles also needs `set_document_visibility` |
| rename, re-process | `update_document` | |
| visibility | `set_document_visibility` | updates every chunk payload in Qdrant |
| delete | `delete_document` | hard delete (index points, files, rows); the audit log keeps the metadata |
| users | `manage_users` | can't deactivate or change roles of themselves |
| roles, permissions | `manage_roles` | super_admin is fixed; roles in use or seeded can't be deleted |
| role list (for the visibility picker) | `manage_users`, `manage_roles` or `set_document_visibility` | |
| audit log | `view_audit_log` | |
| usage dashboard, feedback list | `view_usage_dashboard` | |
| evaluation sets and runs | `run_evaluation` (write), `view_evaluation` (read) | `view_evaluation` was added for the auditor role |
| settings | `manage_settings` | five runtime keys; everything else is env |

## Endpoints

| Operation | Name | Description |
|---|---|---|
| `POST /api/auth/login` | Login | Username/password login. Repeated failures lock the account for a while. |
| `POST /api/auth/refresh` | Refresh | Rotate: the presented refresh token is revoked and a new pair issued. |
| `POST /api/auth/logout` | Logout | Revoke the given refresh token (the access token expires on its own). |
| `GET /api/auth/me` | Me | Profile and effective permissions (the UI hides actions the user can't take). |
| `PATCH /api/auth/me` | Update Me | Update own language preference / display name. |
| `POST /api/auth/password` | Change Password | Change own password (policy enforced); other sessions' refresh tokens are revoked. |
| `GET /api/users` | List Users | All users. |
| `POST /api/users` | Create User | Create a user with a temporary password. |
| `PATCH /api/users/{user_id}` | Update User | Change roles, activation, display name; unlock. |
| `POST /api/users/{user_id}/password` | Reset Password | Set a temporary password (the user must change it at next login). |
| `GET /api/roles` | List Roles | All roles (also used to pick document visibility). |
| `POST /api/roles` | Create Role | New role (no code change needed). |
| `PATCH /api/roles/{role_id}` | Update Role | Edit description and permissions. |
| `DELETE /api/roles/{role_id}` | Delete Role | Delete an unused, non-seeded role (in use -> 409). |
| `GET /api/permissions` | List Permissions | The permission catalogue. |
| `GET /api/documents` | List Documents | Documents the user can see (all of them with ``view_all_documents_admin``). |
| `POST /api/documents` | Upload Documents | Upload one or more files as new documents (bulk upload). Processing is queued. |
| `GET /api/documents/{doc_id}` | Get Document | One document with every version (404 if not visible). |
| `PATCH /api/documents/{doc_id}` | Rename Document | Change the title. |
| `DELETE /api/documents/{doc_id}` | Remove Document | Delete a document and everything derived from it. |
| `GET /api/versions/{version_id}/units` | Version Units | Extracted text per unit with quality, for the side-by-side preview. |
| `GET /api/versions/{version_id}/original` | Version Original | The uploaded file. |
| `GET /api/units/{unit_id}/image` | Unit Image | Rendered page / slide image (what the citation opens). |
| `GET /api/versions/{version_id}/locate` | Locate Unit | The unit a citation points at (page / slide / sheet of a version). |
| `POST /api/documents/{doc_id}/versions` | Upload Version | Replace a document with a new version (it becomes latest once processed). |
| `PUT /api/documents/{doc_id}/visibility` | Change Visibility | Set the roles that may see the document; chunk payloads are updated too. |
| `POST /api/versions/{version_id}/reprocess` | Reprocess Version | Queue re-processing from ``from_stage`` (one of the pipeline stages). |
| `GET /api/stages` | Stages | Pipeline stage names (for the re-process menu). |
| `POST /api/chat` | Ask | Ask a question. Server-sent events: ``conversation``, ``queued``, ``started``, |
| `GET /api/chat/status` | Chat Status | Current load (the UI shows 'waiting in queue'). |
| `GET /api/conversations` | My Conversations | The user's conversations (newest first). |
| `GET /api/conversations/{conv_id}` | My Conversation | One of the user's conversations. |
| `PATCH /api/conversations/{conv_id}` | Rename Conversation | Rename. |
| `DELETE /api/conversations/{conv_id}` | Delete Conversation | Soft delete: hidden from the user; the audit log keeps the metadata. |
| `PUT /api/messages/{message_id}/feedback` | Give Feedback | Thumbs up/down on an answer in one of the user's own conversations. |
| `GET /api/admin/conversations` | All Conversations | Every user's conversations (admins / auditors). User-deleted ones are listed only |
| `GET /api/admin/conversations/{conv_id}` | Any Conversation | Read any conversation (audited). Deleted ones follow the policy flag. |
| `GET /api/eval/sets` | List Sets | All evaluation sets. |
| `POST /api/eval/sets` | Create Set | New set with its items. |
| `GET /api/eval/sets/{set_id}` | Get Set | A set with its items. |
| `PUT /api/eval/sets/{set_id}` | Update Set | Replace name, description and items. |
| `DELETE /api/eval/sets/{set_id}` | Delete Set | Delete a set and its runs. |
| `POST /api/eval/sets/{set_id}/runs` | Start Run | Start a run in the background (one question at a time). |
| `GET /api/eval/runs` | List Runs | Runs, newest first. |
| `GET /api/eval/runs/{run_id}` | Get Run | A run with every graded row. |
| `GET /api/admin/audit` | Audit Log | Filterable audit log (newest first). |
| `GET /api/admin/audit/actions` | Audit Actions | Distinct actions (for the filter menu). |
| `GET /api/admin/usage` | Usage | Questions, users, latency, not-found rate, feedback and documents. |
| `GET /api/admin/feedback` | Feedback | Feedback with the rated answer and the question before it. |
| `GET /api/admin/settings` | Get Settings Page | Editable values (current) and the read-only effective configuration. |
| `PUT /api/admin/settings` | Put Settings | Change editable values (validated, stored, applied immediately, audited). |
| `GET /api/config` | Public Config | Unauthenticated UI bootstrap values. |
| `GET /api/health` | Health | Liveness + database reachability (used by the compose health check). |

## Known limitations

See D-033: no token-level streaming; no rolling summary of long conversations; page-level
re-processing re-runs the whole version; page images exist only for PDFs and image files;
evaluation runs from the page have no LLM faithfulness judge; the limiter counts per API
process.
