# Phase 36: large SSB data from another application, on a schedule I can change

Start this **after Phase 35 is finished**. Branch from the Phase 35 result, keep `new-version` updated, do not merge or deploy. Keep all current models. Keep it simple: DuckDB and the existing Postgres, Redis worker and Docker setup. No Kafka, Spark or new database server unless your own measurements prove that DuckDB is not enough.

## Two parts

The SSB data comes from **another application on my side**. The real link can only be made on my computer.

- **Part A, now, in the cloud:** the permanent store, the safe import, the scheduler, the admin page and all tests, using a **fake source application** that you write (one small HTTP API, one Postgres database, one folder).
- **Part B, later, on my computer:** connect the real application, load the full history once, then turn on the schedule. Prepare a guide `CONNECT_SSB_SOURCE.md` with simple steps. Do not guess details of the real application.

## Scope: SSB data only

- The scheduled import is **only for the SSB data**.
- **Do not change how normal documents are imported** (PDF, Word, Excel, scans): same upload screen, versions, permissions, OCR and search as now.
- The two imports must not block each other: an SSB delivery must not delay a document upload for long, and an OCR job must not delay an SSB delivery. Test both running at the same time.
- Run a short document check (20 questions) once at the end. Compare it with the numbers already saved; do not run older versions again.

## Verified findings (confirm each with a test)

1. **History would be lost.** `permitted_ssb_tables` reads only the latest version of each `ssb:table:*` document. If a delivery holds only the new 6 hours, it replaces the older data.
2. **A second file is ignored.** `_SSB_TABLE_KEYS` accepts one fixed document per table, and `open_store` keeps only the first relation per dataset.
3. **Every question copies all tables.** `_view` in `understanding/store.py` runs `CREATE TEMP TABLE ... AS SELECT` over each whole table for every question, converting text to dates and numbers each time. Time grows with the data.
4. **No automatic import exists.** `ingest-ssb` is a manual command built for a sample. Uploads are limited to 200 MB.
5. **SSB records also become searchable documents.** Check how many text chunks one delivery creates, and how long embedding them on the CPU takes. It must stay far below the shortest schedule you allow.

## Build

### 1. One permanent store per table
- Keep an append-only history with real types (timestamps, numbers), sorted by ship and time, partitioned by month.
- Convert once at import, never per question. Questions open it read-only and do not copy it.
- Keep summary tables per ship and day (reports, distance, highest speed, gaps) and update only the days that changed. A gap can cross two deliveries, so include the last earlier report.
- Permissions are still checked in SQL before a table is opened.

### 2. Safe import
- One command does everything: `import-ssb`. It fetches, checks, imports and publishes. It must be safe to run twice.
- The source is a small adapter with three ready types: **HTTP API**, **read-only database query**, **folder of files**. Column names are mapped in a config file, not in code.
- Fetch only what is new: remember the last imported time or ID, and read a little earlier again (overlap, default 24 hours) to catch late rows. Move this mark only after a successful publish.
- Handle pages, time-outs and retries. Read only from the source; never write to it.
- Address and password of the source go in `.env` only, never in git, logs or on the page. Allow network access to that one address only. A program on Windows is not reachable as `localhost` from a Docker container: document the right address.
- Support both kinds of delivery: **only new rows**, and **a full copy**. Detect or configure this per table. Never guess silently.
- Tables differ: AIS reports, events and sightings are **added**. Tracked ships, area contacts and screening are **current state**: update them and keep the earlier values with their dates.
- Remove duplicates by record ID, or by ship + time when there is no ID. Accept late and corrected records. Importing the same file twice changes nothing.
- Check columns, dates, positions and speeds first. Put bad rows aside with a reason. If too many rows are bad, reject the delivery and keep the old data.
- Publish in one step: questions see the old data or the new data, never half of each. Keep the previous state for a quick undo.
- Import in the background at low priority. Chat must stay available.
- Only one import at a time. After a crash or power cut, continue or undo safely.

### 2b. Schedule that I can change
- Use a **small scheduler service in Docker Compose** that starts `import-ssb`. It starts again by itself after a restart.
- **I change the schedule on the admin page, not in a file:** every N minutes or hours, or fixed times of day. Store it in Postgres with its time zone (default Africa/Cairo). The first value is every 6 hours. A change works at once, without a restart, and the page shows the next planned time.
- Do not accept a schedule shorter than an import really takes; show the measured time as the reason.
- Do not use cron inside WSL: it stops when WSL stops, and I could not change it from the page. **Do not add Airflow now**: it needs its own services and database, and there is only one job. Because everything is one command, Airflow can call the same command later.
- If the computer was off or asleep, run **one** catch-up import after start, covering everything missed.
- Never start a second import while one is running. Retry a failed import after 15 minutes, up to 3 times, then show a warning.
- The schedule is **off** until I turn it on.

### 2c. Buttons on the admin page
- **Import now:** runs the same command as the schedule, also when the schedule is off. It shows the progress and then the result: rows added, repeated, rejected. While an import is running it is disabled, so pressing it twice never starts two imports. It does not move the planned times.
- **Cancel:** stops the running import and leaves the old data untouched.
- **Pause / Resume** the schedule.
- **Test connection:** checks the source and shows the column names and 10 sample rows, without saving anything.
- Only administrators may see or use these; check it on the server too. Record who pressed or changed what, and when. Texts in Arabic and English.

### 3. Answers must know how fresh the data is
- Every vessel answer shows "data up to <date and time>". Warn when the data is older than the current schedule allows (planned interval plus 2 hours). When the schedule is off, show only the date.
- Define "now", "today" and "last 24 hours" clearly from the newest data time, and say so in the answer.
- Do not call a ship silent just because a delivery is late or missing: a gap in deliveries is not a gap of the ship.
- Refresh the ship-name and value indexes after each delivery, and clear cached answers that used old data.

### 4. Admin page
- Last import, next planned import, started by (schedule or person), rows added / duplicate / rejected, time taken, data size, free disk space, and an undo button.
- Clear warning when a delivery is late or fails.

### 5. Storage and backup
- Configurable retention: for example full detail for 12 months, daily summaries for ever. **Never delete anything until I choose the period.**
- Back up only what changed, and test a restore.

## Test

- Generate 1, 5 and 20 million AIS reports, and 30 days of deliveries every 6 hours, with late, repeated, broken and missing ones.
- Answers after many small deliveries must equal the answers after one full import.
- Schedule and buttons, with a fake clock: change from 6 hours to 1 hour, fixed times, computer off for a day, "Import now" during a scheduled import, cancel halfway, source off, wrong password, renamed column, a user who is not an administrator.
- Ask questions continuously during an import: no errors and no mixed data.
- **Keep testing short.** Test only the current version, never older phases. Do not switch steps off one at a time. Most of this phase is data code, so test it without the model.
- With the model, run once at the end: `claude_questions.jsonl` (120 questions). At most 2 hours of model time in total. Bigger runs go to my computer.

| | Target |
|---|---|
| Data part of an answer (without the model), 20 million rows | ≤ 1 s for one ship, ≤ 3 s for all ships |
| One normal delivery, ready for questions | ≤ 15 minutes |
| Extra answer time while importing | ≤ 20% |
| Lost or repeated rows | 0 |

Measure on the cloud CPU now, and add the same tests to `scripts/run_on_my_computer.sh`.

## Do not wait for answers now

Support every case above and write these questions at the top of `CONNECT_SSB_SOURCE.md`. I will answer them on my computer:

1. What is the application, and does it offer an API, a database or exported files?
2. Is there a "last updated" time or a growing ID to fetch only new rows?
3. Can it change or delete old rows?
4. Which time zone are its times in?
5. About how many rows per day, and how much history exists?
6. How long must full detail be kept? Until I answer, delete nothing.

`CONNECT_SSB_SOURCE.md` must guide me through: test the connection, show 10 sample rows, check the column mapping, dry run without saving, back up, load the history, compare row counts with the source, one manual import, then turn on the schedule. Each step says what a good result looks like and how to undo it.

## Report

One page: what was built, times for 1 / 5 / 20 million rows before and after, what is not tested, and what is left for Part B on my computer.
