# Connect the real source of the vessel data

Everything here was tested in the cloud with a **made-up** source (an HTTP API, a PostgreSQL
database and a folder). Nothing was tested with your real application.

## Answer these first (send them to me, or fill in the file in step 2)

1. What is the application, and does it offer an API, a database (which one?) or exported files?
2. Is there a "last updated" time or a growing ID to fetch only new rows? Does a delivery hold only
   new rows, or a full copy?
3. Can it change or delete old rows? If a row is missing in a full copy: is it over, or must it stay?
4. Which time zone are its times in?
5. About how many rows per day, and how much history exists?
6. How long must full detail be kept? **Until you answer, nothing is ever deleted.**

*PostgreSQL works now. SQL Server, MySQL or Oracle need one more driver in the image: tell me.*

## Prepare

**1. Address and password.** Open `.env` and fill in the three lines. A program on this Windows
computer is `host.docker.internal`, never `localhost`. For a folder, leave them empty and let the
application write its files to `data/ssb-inbox`.

```
SSB_SOURCE_URL=http://host.docker.internal:8080
SSB_SOURCE_USER=...
SSB_SOURCE_PASSWORD=...
```

For PostgreSQL: `postgresql://host.docker.internal:5432/DATABASE`, with a user that may only read.

**2. Names of the columns.** Copy the example, then change the right-hand side of each line. The
file explains every setting.

```bash
cp configs/ssb_source.example.yaml configs/ssb_source.yaml
```

**3. Restart**, so that the services read `.env`:

```bash
docker compose -f docker-compose.prod.yml up -d
```

Undo: empty the three lines, run the same command again.

## Check, then load

Do steps 4 to 10 in order. Every step says what a good result looks like. The buttons are on the
page **Vessel data import** (استيراد بيانات السفن), which only a super administrator sees.

**4. Test connection and 10 sample rows.** Button *Test connection*, or:

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli test-ssb-source
```

- Good: `"ok": true`, and up to 10 rows for every table.
- `source_off`: wrong address, the application is off, or the Windows firewall blocks it.
  `source_login`: wrong user or password.
- Undo: nothing to undo, nothing was saved.

**5. Check the columns.** In the same result, `missing` must be empty for every table. Look at one
row: is the time really in the zone of `time_zone`? Is speed in knots? Are latitude and longitude
not exchanged?

- Undo: correct `configs/ssb_source.yaml` and repeat step 4. No restart is needed.

**6. Trial run without saving.** Button *Trial run*, or:

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli import-ssb --dry-run
```

- Good: `"state": "done"`, `added` is about the number of rows you expect, `rejected` is 0 or very
  small. The reasons for rejected rows are in the result.
- This reads the whole history, so it can take a while. *Stop the import* is safe at any time.
- Undo: nothing to undo.

**7. Back up.** Then load.

```bash
scripts/backup.sh
```

- Good: the last line starts with `done`.

**8. Load the history once.** Button *Import now*, or:

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli import-ssb
```

- Good: `"state": "done"` with the counts of step 6. *Data up to* on the page is the newest time
  in the source. 20 million rows took 1.6 minutes in the cloud, plus the time your source needs.
- From now on, questions use the imported tables and no longer the uploaded sample files.
- Undo: button *Undo the last import*. Questions use the uploaded files again.

**9. Compare with the source.** This reads everything again and saves nothing:

```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli import-ssb --compare
```

- Good: `added` 0 and `corrected` 0 for every table, or only the few rows that arrived meanwhile.
  `received` is the number of rows in the source; `repeated` are those that we have already.
- If `added` is large: the source changed much meanwhile, or rows arrive later than
  `overlap_hours`. Send me the result (it holds only counts).

**10. One more import by hand.** Button *Import now*.

- Good: done in seconds to minutes, `added` is only what is new. Ask a question you know the answer
  to; below the answer stands *Data up to ...*.
- Undo: button *Undo the last import*.

**11. Turn on the schedule.** On the page: *Every 6 hours*, *Turn on*.

- Good: *Next planned import* shows a time. An interval shorter than an import really takes is
  refused. After a failure it tries again three times, 15 minutes apart, then shows a warning.
- Undo: *Pause* or *Turn off*. *Import now* works also when the schedule is off.

## Good to know

- "Now", "today" and "last 24 hours" in a question count from the newest position report in the
  data (UTC), not from the clock of the computer. The answer says so.
- Rows that arrive later than `overlap_hours` (24) after the newest row are missed only when the
  source has no "received" or "updated" column. Step 9 finds them.
- A time without a report of any ship is treated as a missing delivery, not as silent ships.
- Backup: `scripts/backup.sh` copies only new files of this data to `data/backups/ssb-files`. Keep
  that folder together with the backups; `scripts/restore.sh` needs it.
- Only the services `ssb-gateway` and nginx touch the outside network. The gateway passes
  connections to the host and port of `SSB_SOURCE_URL` and to nothing else.
