# Phase 2 summary: ingestion

Dev machine: CPU only (4 cores, 15 GB RAM). Speeds are CPU numbers. `docs/GPU_REMEASURE.md`
lists everything that must be re-measured on the GPU server. Source reports are in
`eval/reports/` (dated 2026-11-30).

## Acceptance (CLAUDE.md §14)

| Criterion | Result |
|---|---|
| All corpus files `ready` or justified `needs_review` | Synthetic: **50/50 as expected**: 47 ready, 3 failed by design (password-protected, corrupted, binary). Real-world: 17 ready, 4 needs_review, each justified below |
| Per-page quality scores | `phase2_ingestion_20261130.md` §5 (every unit) |
| Readable Arabic from image-only slides and scans | Spot checks in `phase2_ingestion` §6; 12/12 OCR-only facts recovered; OCR CER per category below |
| Excel tables queryable in DuckDB | **21/21** table answers reproduced by SQL (`make tables-check`) |

## a) CER

CER is the character error rate against ground truth. "Strict" keeps diacritics, digits
and punctuation, and collapses whitespace. Levels L0-L4 (`cer_breakdown_20261130.md`)
remove one error source at a time:

| Level | What it removes |
|---|---|
| L0 | nothing: whitespace counted |
| L1 | whitespace (= strict) |
| L2 | + punctuation |
| L3 | + Arabic orthographic variants |
| L4 | + reading order |

### Synthetic corpus: per file type (direct path)

| type | units | CER raw (L0) | CER strict (L1) | order-free (L4) | missing words | spurious words |
|---|---:|---:|---:|---:|---:|---:|
| pdf | 13 | 0.011 | 0.003 | 0.000 | 0.0% | 0.0% |
| docx | 29 | 0.020 | 0.014 | 0.000 | 0.0% | 0.0% |
| pptx | 12 | 0.052 | 0.035 | 0.000 | 0.0% | 0.0% |
| doc / odt / ppt / rtf | 7 | 0.000 | 0.000 | 0.000 | 0.0% | 0.0% |
| txt / log / md / yaml / xml | 8 | ≤0.122 | 0.000 | 0.000 | 0.0% | 0.0% |
| html | 1 | 0.131 | 0.076 | 0.078 | 5.7% | 0.0% |
| json | 1 | 0.202 | 0.123 | 0.123 | 0.0% | 12.9% |

- **Direct path overall:** strict CER **0.015**. 62 % of it is reading order: an image's
  text placed at the image's position, a footer text box read first, chart labels paired
  with their values. 32 % is two by-design differences: the HTML navigation bar is
  dropped, and JSON key names are added. Punctuation accounts for 3 % and Arabic
  orthography for 2 %.
- **Real character/word errors** in PDF, Word and PowerPoint text: **0**, with no missing
  or spurious words.
- **Excel/CSV** units are measured by SQL reproduction, not CER (21/21 above).

### Synthetic corpus: per extraction path

| path | units | strict CER | word recall | note |
|---|---:|---:|---:|---|
| direct (parsers, incl. repairs) | 71 | 0.015 | 0.998 | |
| pdfium second extractor | 0 chosen | — | — | never needed on synthetic pages. Damage test: recall 1.000 on 4 of 5 pages, 0.817 on the contract (table cells missing) |
| OCR as deployed (Nuqta-Arabic-OCR-0.8B) | 9 | 0.065 (order-free 0.014) | 0.976 | per category below |
| vision (Qwen3-VL-4B) | 8 images | n/a | 0.373 of truth words | free-text descriptions are never CER-scored; they add structure (who reports to whom) on top of OCR text |

### Synthetic corpus: OCR model comparison (same images)

| engine | text images: strict CER | order-free CER | scans | image-only slides | standalone images | diagrams (order-free) | s/image (CPU) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Nuqta-Arabic-OCR-0.8B** (chosen) | **0.054** | **0.006** | 0.000 | 0.219 (0.044 order-free) | 0.057 | 0.044 | 31.0 |
| Tesseract 5.3.4 (ara+eng) | 0.290 | 0.324 | 0.275 | 0.713 | 0.138 | 0.036 | 0.9 |
| RapidOCR PP-OCRv5 Arabic | 0.445 | 0.423 | 0.400 | 0.194 | 0.535 | 0.422 | 0.9 |

### Real-world corpus

There is no ground truth (owner decision), so **no CER can be computed**. What can be
measured:

- **Quality scores:** every file is in `real_world_extraction_20261130.md`.
- **Extraction paths:** see (b).
- **Repair and signal behaviour:** see (c).
- **Spot-check samples:** per file, in the same report.

## b) How often each extraction path was used

| corpus | units | direct | second extractor (pdfium) | OCR | vision | none (needs_review) |
|---|---:|---:|---:|---:|---:|---:|
| synthetic | 99 | 90 | 0 | 9 | 0 as the only path (8 images described alongside OCR) | 0 |
| real-world (vision off) | 108 | 66 | 13 | 21 | 0 (off) | 8 |

Real-world OCR also read **58 embedded images** (26 page OCRs in total).

## c) Arabic repair rules and reversed-Arabic signals on real-world files

105 real-world PDF pages with a text layer (`repair_signals_real_world_20261130.md`).

| rule / signal | pages | matches | false positives (manual reading) |
|---|---:|---:|---|
| reversed word (ة/ى/mark-initial) | 30 | 329 | **Many.** 217 matches are kashida fragments starting with tatweel and 14 are detached hamza marks: both are false positives. 44 are genuine ة/ى reversals. 15 of the 49 matches that reached final text are false positives (D-029 #1) |
| split tanween («ا ءدب ً») | 0 | 0 | — (seen only on the synthetic pdfium pages) |
| % before number | 7 | 50 | none seen in the examples |
| ، before number | 13 | 33 | none seen in the examples |
| flipped code («-07PRC») | 1 | 1 | none |
| period before line-final number | 2 | 2 | none |
| stray brackets (malformed lines only) | 8 | 11 | harmless: removes isolated brackets on lines that were already broken |
| signal: reversed marker words | 41 pages | | also counts kashida fragments. It pushed 2 good MOMAH slide pages below the threshold (they were OCR'd, and the result was correct) |
| signal: reversed definite article | 2 pages | | **0 false positives**: both pages are genuinely reversed (the 1886 scan's OCR layer) |
| signal: systemic reversal (repair not trusted) | 12 pages | | true positives in the samples read (MOH strategic plan p.10: 210 reversed words; broken old-UN font) |
| signal: symbols inside words | 7 pages | | true positives on PDF pages (broken legacy font). **False positive on Word templates** with `<placeholder>` fields: 3 units flagged (D-029 #2) |

**24 of 105 pages scored below the threshold.** I read the raw-text sample of all 24:

- **19 true positives:** genuinely broken text. Examples:
  - split letters and lost «لا» (MOH strategic plan, World Bank, UN 1398124);
  - legacy-font garbage (all 8 pages of UN A/AC.96/917);
  - U+FFFD replacement characters and «عىل» for «على» (WDR 2019).
- **2 false positives:** MOMAH slides p.3 and p.5 are good Arabic, written with kashida
  («امتثــالاً») and Persian letter forms (ی, ھ). The tatweel-initial fragments count as
  "reversed words".
- **3 borderline:**
  - MOMAH p.1 has a detached hamza and odd letter forms from the source font.
  - 1886 scan p.5-6 are English preface pages containing a few genuinely reversed Arabic
    words.
- **All 24 went to a fallback** (OCR or pdfium) and ended with a final score of
  0.75-1.00. For the two false positives, the OCR text is correct and even cleaner
  (kashida removed, ی→ي), so the cost was CPU time, not lost content.

The false-positive sources, all recorded in D-029:

- the marker-letter signal and repair on kashida and detached-hamza text;
- `<placeholder>` fields in Word templates.

Examples (before → after):

- **Correct, split tanween (synthetic):** «المشاريع، ا ءدب ً من التصميم» → «المشاريع، بدءاً من التصميم»
- **Correct, reversed word (1886 scan):** «falsely written .ىشوملا» → «falsely written .الموشى» (al-Muwashshā)
- **Correct, % and ، (synthetic):** «بنمو قدره %10 عن عام ،2024» → «بنمو قدره 10% عن عام 2024،»
- **Wrong, kashida fragment (UN 1398124 p.4):** «تمييــز ّ ــة» → «تمييــز ّ ةــ». The fragment was already split; the repair flips it.
- **Wrong, detached hamza (MOMAH slides p.1):** «ٕعداد» → «دادعٕ». That page went to OCR, so the change did not reach the index.

## d) Damage test (`quality_damage_check_20261130.md`)

The production QualityStage was run on 5 real Arabic PDF pages, each damaged six ways.

| damage | rejected | A: recovered by real fallbacks | B: text layer damaged, recovered by OCR | C: nothing usable → needs_review |
|---|---:|---:|---:|---:|
| reversed Arabic | 5/5 | 4/5 | 4/5 | 5/5 |
| mojibake | 5/5 | 4/5 | 4/5 | 5/5 |
| empty text | 5/5 | 4/5 | 4/5 | 5/5 |
| random characters | 5/5 | 4/5 | 4/5 | 5/5 |
| random Arabic letters | 5/5 | 4/5 | 4/5 | 5/5 |
| 10 % of words reversed | 1/5 | 1/5 | 1/5 | 1/5 |

- "Recovered" means content-word recall ≥ 0.95.
- **The two non-recoveries are always the same two pages:**
  - **A:** the contract page. pdfium loses the table cells (recall 0.817).
  - **B:** the two-column page. Nuqta skips part of it (recall 0.668).
- **Sparse reversal** is a known blind spot: CER stays at 0.04-0.08.

## e) Known limitations

Details are in `DECISIONS.md` D-028 and D-029 and `GPU_REMEASURE.md` items 11-15.

1. **Page OCR of multi-column pages** loses content (67 % recall). Fix idea: OCR per layout
   region, or the 4B OCR model on GPU.
2. **pdfium's raw text drops table cells**, so a fallback to it loses tables.
3. **Quality thresholds** are calibrated mostly on synthetic data.
4. **Sparse reversal** (about 10 % of words) is mostly not rejected.
5. **Vision is slow on CPU:** a mean of 237 s per real image. The real-world run used OCR only.
6. **The word-reversal repair** over-fires on kashida-justified and detached-hamza text.
7. **`<placeholder>` template fields** trigger the noise signal: 3 units are not indexed.
8. **Blank or solid-colour pages** become needs_review instead of counting as empty.
9. **No genuine Arabic .pptx or legacy .doc** in the real-world set. Owner files dropped
   into `eval/real_world/files/` are picked up but never committed.
10. **Enrichment:** no descriptions exist in either corpus's main index.
    - Hugging Face returned HTTP 402 (no credits).
    - Development now uses Gemma 4 on the Gemini API free tier. `gemma-4-26b-a4b-it` is
      the smallest Gemma served there, and it does **not** fit 12 GB at 4-bit (Q4_K_M
      ≈ 17 GB), so it is a development stand-in.
    - Descriptions are being generated into a separate index for the Phase 3
      comparison.

## Working-method changes made at the owner's request

- **Incremental ingestion:** stage fingerprints (`reprocess`) and an OCR/vision result cache.
- **Fast iteration subset:** `make subset`; the whole corpus runs only at the end of a phase (`make full-eval`).
- **Free-tier LLM client:**
  - paced requests;
  - backoff on 429 errors;
  - a used-up daily quota → outputs marked, the run continues;
  - reasoning blocks stripped from the output;
  - the provider and model are recorded in every cache entry and report.
