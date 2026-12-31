# Repair of the Phase 35b fault (2026-12-30)

**Recommendation: ready for Part B on your computer; merge after it.** Qwen3-8B on a CPU, invented ships, 1 hour of model time. The 468 held-out questions are still closed.

| Questions, final code, every answer read | Right | Asked back | Wrong | Not measured |
|---|---|---|---|---|
| The 10 wrong ones | 10 | 0 | 0 | 0 |
| The 24 never measured in Phase 36 | 24 | 0 | 0 | 0 |
| The other 86 of the 120 | 83 | 0 | 0 | 3 (H20 en + ar, H23 en) |
| New: split, stored fact, "how many different" | 11 | 0 | 0 | 1 (g5 ar) |
| New: must be refused, or stay one total | 12 | 0 | 0 | 2 (g13) |

These questions were used to find and repair faults, so this is **no score for new questions**. The 468 will show that. The four "not measured" with an earlier answer were right before the last change; it needs one more short model reply for them, and the hour was used up. The scorer counts N03 (en) as wrong; its expected answer is the known wrong one.

## What changed
- **Split:** the combined check can no longer remove a split alone. If the question names the column ("by type"), the split stays at once. Otherwise one tie-break is asked, and a split stays only when two of three readings name the same one.
- **"Not recorded":** needs the lookup to agree. A fact that names a stored column, table or used value is never refused. Owner, crew, cargo, captain and fuel are still refused in both languages.
- **"How many different":** a list by destination now also says "11 different destinations".
- No word lists were added. About one question in six now asks the split check.

My first version kept a wrong split in two questions that were right before (H06 en, H09 ar). Replaying all saved readings showed it, and the "same split" rule above repaired it.

## Tests
- **Cairo time zone:** the SQL half of the truth calculation cut days in the computer's zone. It now uses UTC.
- **Six import tests:** a real leak, not chance. At log level INFO, the normal level in production, the HTTP library wrote the **address of your source** into the log. The tests saw it only when an earlier test had switched INFO on. Fixed, and tested at the most detailed level.
- Backend: 1,271 passed, in UTC and again with `TZ=Africa/Cairo`.

Raw answers: `eval/phase35/results/phase36b_*.jsonl`.
