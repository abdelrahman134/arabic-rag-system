# Phase 37: better answers from documents

Start after Phase 36 Part A. This phase is about **ordinary documents** (PDF, Word, Excel, PowerPoint, scans), not the ship tables. Keep all current models. Do not merge or deploy. Do not change permissions. Work through all steps without waiting for me and push after each one.

## Where we are

Finding **one fact** already works on the test documents: the right passage is found for 91% of English and 93% of Arabic questions. But the test set has only about 55 short synthetic files, and its questions ask for one fact each. Summaries, comparisons, lists, long documents and real files are hardly tested. **Do not spend this phase on more single-fact tuning.**

## Findings from a code review

Confirm each with a failing test first. If one is wrong, say so.

1. **Half of the search places go to ship records.** `Retriever.search` without `corpus` mixes MAIN and SSB one by one and then cuts to 20, so an ordinary document question keeps only 10 document passages. The cloud tests may not show this, because the ship texts are not loaded there.
2. **Words still decide what the model reads.** When passages are too long, `_format_sources` keeps the sentences that share words with the question. In a small test, "How many days of leave does company staff get for a wedding?" lost the sentence "A worker who gets married receives five days off". This is the old word-matching problem in a new place.
3. **Comparisons use one search for both sides.** The second document is easily missed: `doc014_doc_multi_document` failed in the old and the new version for this reason.
4. **Summaries read at most 5 passages** of the first document found, plus a stored short summary. For a long document the answer can miss most of it and does not say so.
5. **Lists stop at 12 passages** and do not say that there may be more.
6. **Questions about the library are answered by search.** `_metadata` shows at most 8 documents that match the words. "How many documents do we have?", "which files were added this month?" and "list all contracts" need the database.
7. **A document named by the user is not used as a filter.** "In the leave policy, ..." still searches everything.
8. **Tables that continue on the next page lose their header.** Chunks never cross a page. In a test, the second page's first row (`Hose | 35 | 12`) became the header.
9. **Hidden documents are not mentioned.** Files marked `needs_review` are left out of search, and the user only sees "not found".
10. **Some Arabic questions take the wrong path.** In the Phase 34 run, 2 of 32 were read as a table calculation and 1 as a summary.

## Steps, in this order

### 1. Search
- When the question is about documents, give all places to documents. Search the ship texts only when the question needs them.
- Find the document the user names (title, file name, "the leave policy", Arabic and English, typos) by meaning, and search inside it. If two fit, ask. If nothing is found inside it, say so and offer a search in all documents.
- Choose sentences for the model by meaning, not by shared words: use the reranker or the embeddings on smaller pieces, and always keep the best passage found by search complete with its neighbours.

### 2. Questions that need more than one passage
- **Compare:** search separately for each side, then answer in a table. If one side is missing, say which.
- **Summary:** read the whole document in parts, store a summary per section at import time, and build the answer from them. Say which pages were covered.
- **List all:** collect from every matching passage, remove repeats, and say when the list may be incomplete.
- **Library questions:** count, filter by type, date and title directly in the database, with the user's permissions inside the query.

### 3. Tables
- Join a table that continues over pages, and repeat its header in every part.
- Merged cells, two header rows, units in the header and total rows must stay correct.
- Calculations always run in code. Show the rows that were used.

### 4. Honest answers
- Every statement points to file and page, and the page opens at the right place.
- When documents disagree, show both with dates and say which one is in force.
- If only part of the question is answered, say which part is missing.
- If a file the user is allowed to read is waiting for review, say: "There is a file that may hold the answer, but its text was not read reliably." Never mention files the user may not see.

### 5. A question that needs both ships and documents
Example: "Which of our tracked ships break the age limit in the chartering policy?" First read the rule from the document, then run the ship query with it, and show both sources. Only if steps 1-4 are finished.

## Testing: short and useful

- Build **60 new questions** by a separate author, each in Arabic and English (120 in total), frozen before you change code: 15 compare, 10 summary, 10 list, 10 table (5 of them over two pages), 5 library, 10 not in the documents.
- Use **longer and more real documents**: the public Arabic laws already used for OCR, other public reports of 20-100 pages in both languages, and files I may attach. Load a few thousand ship texts too, so that finding 1 shows up.
- Most checks need no language model: was the right passage found, and did it reach the prompt? Run those often.
- With the language model: one final run of the current version only, **at most 2 hours**. No runs of older versions.
- Read the final answers yourself, not only the score. Commit the raw answers.

| | Target |
|---|---|
| Right passages reach the model (all sides of a comparison) | ≥ 95% |
| Correct answers, each language | ≥ 85% |
| Correct "not found" | ≥ 95% |
| Arabic-English gap | ≤ 5 points |
| Answers with a wrong page or file | 0 |
| Permission leaks | 0 |

These are goals. Report the real numbers.

## Report

One page: each finding (confirmed or not, fixed or not), results by type of question and language, what is still weak, time per question, and whether documents must be imported again on my computer and how long that takes.
