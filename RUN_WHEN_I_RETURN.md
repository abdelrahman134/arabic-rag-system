# When you return: run Part B

Nothing on this page was run on your computer. The script was tested only with stand-ins for
Docker and the graphics card. It never deploys, merges, deletes data or changes the live
collection. Plan a quiet day: the application is stopped while the tests run.

**1. Open Ubuntu (WSL), go to the project and get the branch**

```bash
cd /mnt/d/arabic-rag-system
```
```bash
git fetch origin && git switch phase35-fewer-wrong-answers
```
If GitHub does not have the branch, use the `.bundle` file from the chat instead:
```bash
git fetch /path/to/phase35.bundle phase35-fewer-wrong-answers:phase35-fewer-wrong-answers && git switch phase35-fewer-wrong-answers
```

**2. Start the script**

```bash
scripts/run_on_my_computer.sh
```
It does these steps in order and asks you to type YES before it stops the application:

| Step | What it does |
|---|---|
| `check` | Docker, graphics card, disk, settings; switches to the local model |
| `backup` | full backup, and remembers the version that runs now |
| `build` | builds the new version (Phases 35 and 36) beside it |
| `test-phase35` | Phase 35 on your real data: at least 460 questions of the bank, documents, permissions, prompt injection |
| `heldout` | the 468 unopened held-out questions, once: everyday 200, hard 200, must not be answered 68. They ask about invented ships that are only in memory; your data is not read or changed |
| `import-tests` | Phase 36 with a made-up source: about 60 tests of the scheduled import, then its speed with 1, 5 and 20 million rows. Separate containers; your data is not touched. Needs about 10 GB free |
| `tune` | six graphics-card settings with 1, 10 and 50 users, then one hour of load |
| `ocr` | reads 70 real test pages on the graphics card |
| `report` | writes one results file with numbers only |

**3. If it stops**, it says why in one line. Fix that and start it again: it continues there.

```bash
scripts/run_on_my_computer.sh status
```

Only the new version is tested. No older version is asked anything.

**The real source of the vessel data** is connected afterwards, step by step:
[CONNECT_SSB_SOURCE.md](CONNECT_SSB_SOURCE.md). Please answer its six questions first.

**4. Send back** `data/part-b/RESULTS_TO_SEND.md`. It holds no question, answer, name or password.

**Go back to the old version** (your data stays as it is):

```bash
scripts/run_on_my_computer.sh rollback
```

**Later, only after the results are good and the new version is running**

Reading scans on the graphics card. The chat shows a maintenance message meanwhile and comes back
by itself; if the power fails, run it with `chat`, then again with `ingest`:
```bash
scripts/gpu_mode.sh ingest
```
```bash
scripts/gpu_mode.sh chat
```
Making replaced document versions searchable when someone asks for the old one (first line: only
a list; second line: changes the live collection, so back up first):
```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli index-earlier-versions --dry-run
```
```bash
docker compose -f docker-compose.prod.yml exec api python -m app.cli index-earlier-versions
```

Still open from Phase 33: change `POSTGRES_PASSWORD`, `AUTH_JWT_SECRET`, `QDRANT_API_KEY` and the
password in `tmp_nspo.sh`; they are in the git history.
