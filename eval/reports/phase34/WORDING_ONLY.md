# Correct answers marked wrong only because of wording

Held-out vessel questions (`ssb_heldout`), scored with Qwen3-8B. All 43 wrong answers of the old
code and all 22 of the new code were read. **No score was changed.** The code was already frozen,
and none of this was used to change it.

## Marked wrong, but the answer is correct (3 questions, the same in both versions)

| Question | Answer given | Expected text |
|---|---|---|
| k27 (Arabic, wording 0): ما هو علم سفينة GULF FALCON؟ | الإمارات | United Arab Emirates |
| k27 (Arabic, wording 1): الراية اللي بتسير بيها GULF FALCON إيه؟ | الإمارات | United Arab Emirates |
| k27 (Arabic, wording 2): تحت أي علم تبحر GULF FALCON؟ | الإمارات | United Arab Emirates |

The answer uses the Arabic country name; the check only knows the English one. If these three
counted, Arabic would be 91 of 114 with the old code and 100 of 114 with the new code. The
difference between the versions stays the same (+9 questions).

## Not only wording: still wrong

| Question | Why it stays wrong |
|---|---|
| k09 (3 wordings, new code only): how many different days was GULF FALCONER seen? | The table lists all 5 days with their counts, but the number 5 is never stated. The user has to count the rows. |
| k33 (English and Arabic): ships in the area bound for Egypt | The answer counts tracked ships (3 or 5). The expected 39 is from the area contacts table. "In the area" was read as something else, so it is a different question. |
| k32 (Arabic): boats built after 2010 | "After 2010" was read as "2010 or later": 6 instead of 5. |
