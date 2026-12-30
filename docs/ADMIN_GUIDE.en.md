# Administrator guide

This guide is for the people who run the system day to day. Installation is in
[INSTALL.md](INSTALL.md); upgrades are in [UPGRADE.md](UPGRADE.md). An Arabic version of
this guide is in [ADMIN_GUIDE.ar.md](ADMIN_GUIDE.ar.md).

All commands run on the server in the installation folder (e.g. `/opt/rag`). `dc` below
means `docker compose -f docker-compose.prod.yml`.

## 1. How it works (one minute)

1. Users upload documents. The **worker** extracts the text: parser first, then a second
   extractor, then OCR or the vision model when the text is unreadable.
2. It checks the quality of every page, splits the text into chunks and indexes them.
   Pages that stay unreadable are flagged **needs review** and are not indexed.
3. Every chunk carries the **roles** allowed to see its document. A question searches only
   chunks the asker's roles may read; the filter is applied inside the search itself.
4. The answer comes only from those chunks, in the language of the question, with
   numbered citations. If the documents don't contain the answer, the system says it was
   **not found**: it never answers from general knowledge.

## 2. Users and roles

**Admin → Users** (permission `manage_users`):
- **Add user:** set a temporary password; the user must change it at first sign-in.
- **Edit:** roles, display name, or a new temporary password (which signs the user out
  everywhere).
- **Deactivate** an account rather than deleting it, so the audit trail stays readable.
  Deactivation signs the user out at once.
- **Unlock** an account that was locked after repeated failed sign-ins (default: 5
  failures lock it for 15 minutes).

**Admin → Roles** (permission `manage_roles`): a role is a set of permissions, and the
same roles decide **which documents are visible**. The built-in roles:

| Role | Can |
|---|---|
| Super admin | everything |
| Admin | users, all conversations, audit log, usage dashboard |
| Uploader | upload, update, delete documents, set visibility, chat |
| Chat user | chat, own history |
| Auditor | read-only: all conversations, audit log, evaluation results, usage |

Create roles for document audiences (e.g. `hr`, `finance`) with no permissions or with
`chat`, then give them to the users of that department. A role that is in use cannot be
deleted.

**Sessions:** sign-in lasts until the browser closes, or until **30 minutes without
activity** (`AUTH_IDLE_TIMEOUT_MINUTES`). Changing a password signs out the user's other
browsers.

## 3. Documents

**Documents → Upload documents** (permission `upload_document`): several files at once,
any format. Choose the roles that may see them, or leave it empty for the default
(**Admin → Settings**).

| Status | Meaning | Action |
|---|---|---|
| Uploaded / Parsing / OCR / Chunking / Indexing | being processed (the list refreshes itself) | wait; large scans take minutes |
| Ready | answerable | — |
| Needs review | some pages stayed unreadable after every fallback; the readable pages are indexed | open the document and look at the pages marked ⚠: preview of the original next to the extracted text, quality score, reason |
| Failed | the file could not be read (corrupted, password-protected, unsupported) | the reason is shown; fix the file and upload it as a new version |

**On a document's page:**
- **Preview:** each page / slide / sheet, the original next to the extracted text.
- **Upload new version:** the new version replaces the old one **once it is processed**;
  answers never use a half-processed version.
- **Re-process from stage:** after changing OCR or quality settings, or a model (see the
  upgrade guide).
- **Visibility:** takes effect immediately, including in search.
- **Delete:**
  - with `DOCUMENT_DELETE_MODE=hard` it is gone at once;
  - with `trash` it disappears from answers at once and can be restored from
    **Documents → Trash** for `TRASH_RETENTION_DAYS` days. After that it is deleted
    permanently.

**Citations:** clicking a citation number opens the source.
- PDF pages, Word and PowerPoint files show the page or slide image with the passage
  boxed.
- Other formats show the extracted text with the passage highlighted.
- **Download original** is always available.

### Vessel data import (page "Vessel data import")

Only for the vessel (SSB) data; documents are uploaded as before.

- **Import now** fetches new rows once. **Trial run** checks everything and saves nothing. **Stop the
  import** leaves the old data untouched. **Undo the last import** goes back and pauses the schedule.
- **Schedule:** every so many minutes or hours, or fixed times of day. A change works at once. It is
  off until you turn it on. After a failure it tries again after 15 minutes, up to 3 times.
- **Months of full detail:** empty means that nothing is ever deleted.
- Setting up the source for the first time: `CONNECT_SSB_SOURCE.md`.

## 4. Conversations and privacy

- Users see and delete their own conversations. Deleting hides the conversation from the
  user; the audit log keeps only metadata (who asked, when; never the text).
- **Admin → All conversations** (`view_all_history`) lists everyone's conversations.
  Opening one is itself recorded in the audit log.
- Whether admins may read conversations **users deleted** is a policy setting:
  `ADMIN_CAN_VIEW_DELETED_HISTORY`, or **Admin → Settings**.

## 5. Audit log and usage

- **Admin → Audit log:** sign-ins (and failures, lockouts), uploads, deletions, visibility
  and role changes, questions asked (metadata), conversations viewed, evaluation runs,
  setting changes. Filter by action or user.
- **Admin → Usage:** questions per day, active users, the share of "not found" answers,
  answer time p50/p95, errors, 👍/👎 feedback with comments, documents by status.
  - A rising "not found" share usually means missing documents or wrong visibility.
  - Repeated 👎 on the same topic is worth an evaluation question (§6).

## 6. Measuring accuracy on your own documents (Evaluation page)

This is how you check, on your classified documents, that answers are right.

1. **Admin → Evaluation → New test set.** Add 30–100 real questions people ask. For each:
   - **Must contain:** the values a correct answer has to include (numbers, names,
     dates). Separate them with commas; `a|b` means either one is fine.
   - **Expected source files:** file names, to check citations.
   - **The answer should be "not found":** for questions the documents can't answer.
     These test that the system doesn't invent answers.
   - **Ask as roles:** to test permissions. A question about HR-only documents asked as
     `chat_user` must give "not found".
2. **Run.** The questions are answered exactly like a user's, one at a time; the page
   updates as it goes.
3. **Read the results:**
   - **accuracy**;
   - correct "not found";
   - **citation** correctness;
   - **language match** (target ≥ 98 %);
   - numbers found in the sources;
   - answer time;
   - plus each question's answer and ✓/✗.

Run the same set again after any change (new documents, new model, re-processing) and
compare. A change that lowers accuracy should be undone.

### Learning from disliked answers

Vessel questions are understood with the help of verified examples. Disliked answers can become new
ones, after a person has checked them:

```bash
python -m app.cli review export /tmp/review.jsonl
```

Each line holds the question and how it was understood (`meaning`). Correct `meaning`, set `verified`
to `true` on the lines that are right, and leave the others alone. Then:

```bash
python -m app.cli review import /tmp/review.jsonl
```

Real vessel names are replaced by invented ones, and questions with identifiers are refused, because
examples may be used for every user's question. Restart the API to use them. Delete the review file
afterwards: it contains users' questions.

### Reading scanned documents again

After an OCR change, `python -m app.cli reocr NEW_COLLECTION --dry-run` lists the scanned documents.
Make a backup, then repeat with `--backup-done`, check some documents, and finish with `--switch`.

## 7. Health and logs

```bash
make doctor
```

Everything should be OK; each line says what is wrong and what to do.

| Task | Command |
|---|---|
| state of the services | `dc ps` |
| logs of a service (`api`, `worker`, `vllm`, `frontend`, `postgres`) | `dc logs --tail 200 api` |
| restart one service | `dc restart api` |
| restart everything | `dc up -d` |

Processing resumes after a restart (stages are resumable).

## 8. Backups and restore

- **Backup** (nightly cron job, admin guide setup in INSTALL §8): `make backup`. It writes
  `data/backups/<timestamp>/` with the database, the vector index, the documents and the
  settings, plus checksums.
  - Copy it off the server to encrypted storage.
  - Test a restore on a spare machine every few months.
- **Restore** (replaces all current data):

```bash
scripts/restore.sh data/backups/20261201-023000
```

It verifies the checksums, stops the application, restores the database, documents and
vector collections, restarts, and runs `doctor`. The previous documents folder is kept as
`data/storage.old` until you delete it.

## 9. Common problems

| Symptom | Likely cause | What to do |
|---|---|---|
| "The system is busy" in chat | more questions at once than `CONCURRENCY_CHAT_QUEUE_MAX` | normal at extreme peaks; if frequent, see the GPU sizing guide |
| Answers slow (> 30 s) | GPU memory too small for the load, or the reranker on CPU | `make doctor` (gpu); load test; GPU_REMEASURE #19 / #22 |
| Many "not found" answers | documents not uploaded, wrong visibility roles, or pages needing review | check the document's roles and status; add an evaluation question |
| Document stuck in a processing status | the worker stopped | `dc logs worker`; `dc restart worker` (processing resumes) |
| Arabic text garbled in a scanned page | OCR quality | the page is flagged needs review; re-scan at 300 dpi, or re-process |
| Users signed out often | idle timeout | `AUTH_IDLE_TIMEOUT_MINUTES` in `.env`, then `dc up -d api` |
| API does not start: "unsafe production settings" | a weak secret, remote models allowed, or insecure cookies | the message names the setting; fix `.env` |
| `doctor`: egress FAIL | the server can reach the internet | apply the firewall (INSTALL §6) |

## 10. Security checklist (monthly)

- [ ] `make doctor`: all OK, egress blocked.
- [ ] No unexpected users or roles; inactive accounts deactivated.
- [ ] The audit log shows no unusual failed sign-ins or lockouts.
- [ ] Backups present, copied off the server, and a restore tested recently.
- [ ] The TLS certificate has not expired (`openssl x509 -enddate -noout -in data/tls/cert.pem`).
- [ ] The evaluation set re-run after any change, with accuracy unchanged or better.
