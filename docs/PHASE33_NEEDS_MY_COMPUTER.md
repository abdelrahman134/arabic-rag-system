# Phase 33 - what must run on the real computer

Nothing here was run for you. Run the blocks in order in **WSL (Ubuntu)**; every block says what
must be true before the next one. **The application is stopped from step 4 to step 8** (the checks
need the GPU memory of the running api), so choose a quiet time.

The checks use a separate container from the new image with your real database, models and Qwen3-8B.
Steps 1 to 6 change no stored data. Step 7 changes the stored text of scanned documents, which is
why it needs the backup.

## 1. Change the leaked secrets

`tmp_37.env`, `tmp_eval.env` and `tmp_nspo.sh` were committed earlier and stay in the git history.
Change `POSTGRES_PASSWORD`, `AUTH_JWT_SECRET`, `QDRANT_API_KEY` and the password in `tmp_nspo.sh`.
Changing `AUTH_JWT_SECRET` signs every user out.

## 2. Back up

```bash
cd /mnt/d/arabic-rag-system
```
```bash
scripts/backup.sh data/backups/before-phase33
```
```bash
(cd data/backups/before-phase33 && sha256sum -c SHA256SUMS)
```
Every line must say `OK`. Note the image that is running now; it is your way back:
```bash
cp .env data/backups/before-phase33/previous.env && grep '^RAG_.*IMAGE=' .env
```

## 3. Get the branch and build a candidate image

```bash
git fetch origin phase33-semantic-understanding
```
```bash
git switch phase33-semantic-understanding
```
```bash
docker build -t rag-backend:phase33 backend/
```
```bash
docker build -t rag-frontend:phase33 frontend/
```
There is no database migration.
Your `.env` may still hold the old relevance gate, which causes false "not found" answers. This
changes it if it is there (step 9 restores the old file):
```bash
sed -i 's|^RETRIEVAL_RERANK_MIN_SCORE=.*|RETRIEVAL_RERANK_MIN_SCORE=0.02|' .env
```

## 4. Stop the application and open a shell in the new image

```bash
docker compose -p rag-prod -f docker-compose.prod.yml stop frontend api worker
```
```bash
RAG_BACKEND_IMAGE=rag-backend:phase33 docker compose -p rag-prod -f docker-compose.prod.yml run --rm --no-deps --name phase33 -v "$PWD/eval:/eval" -v "$PWD/data/backups:/backups" -e PYTHONPATH=/app:/ api bash
```
Steps 5 to 7 are typed **inside this shell**. First check that the model takes the schema:
```bash
python -m app.cli ask "كم عدد السفن في السجل؟"
```
It must answer with a number of vessels, not with "the language model is not answering".

## 5. Vessel questions on Qwen3-8B

```bash
python /eval/ssb/run_ssb_eval.py --label p33
```
```bash
python /eval/ssb/run_inventory_eval.py --label p33
```
```bash
python /eval/ssb/question_bank/run_question_bank_eval.py --dataset /eval/ssb/question_bank_derived/splits/development_questions.jsonl --label p33_dev --limit 460
```
The last one takes the same number of questions from each of the 23 categories in both languages.

## 6. Document questions on Qwen3-8B

```bash
python /eval/phase37/run_document_eval.py --questions /eval/phase37/document_validation_questions_p33.jsonl --results /eval/phase37/results/p33_validation.json --label p33-val
```
The sealed set may be run **once**, on the final candidate only. Its answers are in the file
handed over outside git; copy it to `data/backups/sealed33/` first:
```bash
python /eval/phase37/run_document_eval.py --questions /eval/phase37/document_sealed_questions_p33.jsonl --expected /backups/sealed33/document_sealed_expected.json --results /eval/phase37/results/p33_sealed.json --label p33-sealed
```
Permissions and prompt injection:
```bash
python /eval/phase37/run_security_eval.py
```

## 7. Read the scanned documents again (new collection)

Lists them only:
```bash
python -m app.cli reocr chunks_p33 --dry-run
```
Optional, recommended: compare OCR models first, on the 63 test pages with known text:
```bash
python -m eval.ocr.benchmark run --engine nuqta --variant layout
```
```bash
python -m eval.ocr.benchmark run --engine nuqta --variant layout --model-path /models/ocr/nuqta-arabic-ocr-4b --tag nuqta4b
```
```bash
python -m eval.ocr.benchmark report
```
Build the new collection. Searches keep using the old one; the stored text of the scanned
documents is replaced, so going back needs the backup of step 2:
```bash
python -m app.cli reocr chunks_p33 --backup-done
```
Open a few of the documents and compare them with the scans, then:
```bash
python -m app.cli reocr chunks_p33 --switch
```
Set `QDRANT_COLLECTION=chunks_p33` in `.env`. Leave the shell with `exit`.

## 8. Must pass before merging

| Check | Must be |
|---|---|
| SSB-25 | at least 25/25, as before |
| Inventory-36 | at least 36/36, as before |
| Question bank sample | better than the current image on the same sample, in Arabic **and** in English |
| Document validation set | not lower than the current image in either language |
| Security run | 0 leaks |

A wording difference is not a pass or a failure by itself: read the failed answers of SSB-25 and
Inventory-36, because these questions are now answered from their meaning and are worded anew.
For the current image's numbers, repeat steps 4 to 6 with the image noted in step 2 and the code of
`phase32-evidence-first-intelligence`.

Only then start the new version:
```bash
sed -i 's|^RAG_BACKEND_IMAGE=.*|RAG_BACKEND_IMAGE=rag-backend:phase33|' .env
```
```bash
grep -q '^RAG_FRONTEND_IMAGE=' .env && sed -i 's|^RAG_FRONTEND_IMAGE=.*|RAG_FRONTEND_IMAGE=rag-frontend:phase33|' .env || echo 'RAG_FRONTEND_IMAGE=rag-frontend:phase33' >> .env
```
```bash
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker frontend
```

## 9. Go back

Without step 7, the old settings and images are enough (`previous.env` is the `.env` of step 2):
```bash
cp data/backups/before-phase33/previous.env .env
```
```bash
docker compose -p rag-prod -f docker-compose.prod.yml up -d api worker frontend
```
After step 7, also restore the data. This **replaces all current data**, including documents and chats added since the backup:
```bash
scripts/restore.sh data/backups/before-phase33
```
