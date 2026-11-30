# Evaluation foundation

Accuracy is measured, never assumed. Contents:

| Part | What | Command |
|---|---|---|
| `generate_corpus/` | Synthetic documents for a fictional company, plus `manifest.json` (ground truth) | `make corpus` |
| `generate_corpus/verify.py` | Re-extracts every file with independent libraries and checks each fact is where the manifest says | `make verify-corpus` |
| `datasets/` | Test set (`synthetic_v1.jsonl`), its YAML source, JSON Schema, builder and validator | `make dataset`, `make validate-dataset` |
| `parse_check.py`, `tables_check.py` | Every text fact is extracted by the production parsers; every table calculation is reproduced by SQL over the extracted DuckDB tables | `make parse-check`, `make tables-check` |
| `ocr_benchmark.py` | OCR engines compared on pixel-only units (CER, speed) | `make ocr-benchmark` |
| `extraction_report.py` | After ingesting the corpus: status per file, CER/WER per page, file type and extraction path, every attempt scored like-for-like, worst 10 pages, fact recovery, quality scores, timings, LLM usage | `make extraction-report` |
| `real_world/` | ~20 real public Arabic files (reports, scans, slide exports, Word templates, open-data Excel). No ground truth: qualitative report with samples and failures. Only URLs, licences and hashes are committed | `make real-world` |

The corpus is **not committed**: `make corpus` regenerates it deterministically from the
seed (default `20261129`). The test set **is** committed, and a test fails if it is stale.

All data here is fictional. "Eastern Sands Engineering Solutions (ESES)" / شركة رمال الشرق
للحلول الهندسية is an imaginary organisation.

## Requirements (development only)

- LibreOffice (`soffice`). It converts .docx to PDF and to the legacy formats.
- Pillow built with libraqm, for correct Arabic shaping in rendered images.
- The `corpus` dependency group (installed by `make install`). It is never shipped and is
  excluded from the licence gate.
- Fonts are vendored in `generate_corpus/fonts/` (Noto, Amiri: SIL OFL 1.1).

## The corpus (47 files)

| Area | Files and what they test |
|---|---|
| Word | Leave policy v1 and v2 (versioning, heading styles, table, footnote). IT security policy (EN; tracked change 8→12, comment, footnote). Procurement procedure (no heading styles; numbered bold lines; table; **text box**). Minutes (plain paragraphs only). Bilingual memo. Travel policy (EN; table). Training programme (key fact **only inside an embedded image**). |
| Legacy | `.doc`, `.rtf`, `.odt`, `.ppt`, `.xls` (made with LibreOffice from OOXML sources) |
| PowerPoint | Strategy deck (AR): bullets, table, **speaker-notes-only fact**, **image-only slide**, native chart, free text boxes. IT roadmap (EN): image of a table. Project status (AR + EN terms). |
| Excel / delimited | Budget (RTL sheets, title row, **3-row merged header**, totals, notes sheet). HQ staff directory. Projects register (title rows above the header, one sheet per year). Salary scale (**restricted**). `vendors.csv` (UTF-8 BOM). `fleet_maintenance.tsv`. |
| PDF | Digital annual report (repeated header/footer, page numbers, table). **Two-column RTL** brief. **Scanned** safety report (no text layer; skew, noise). **Mixed** contract (text + table image). **Password-protected** board resolution. **Presentation-form** legacy circular. **Corrupted** file. **Restricted** restructuring plan. EN audit summary. |
| Images | Scanned notice (PNG), receipt (JPEG), org chart (diagram), bar chart, whiteboard (TIFF) |
| Text | UTF-8 FAQ, **Windows-1256** circular (CRLF), **UTF-16** notes, **ISO-8859-6** notice, Markdown (AR/EN headings), log, JSON array of records, nested XML, HTML with a `<script>`/`<style>` **trap**, unknown `.yaml`, binary `.bin` |

Expected ingestion status: 44 `ready`, 3 `failed` (encrypted, corrupted, binary).

### Ground truth

- Every question-worthy fact is registered in `generate_corpus/facts.py`.
- Each builder records a **placement** for every fact it writes: the file, the unit
  (page / slide / sheet / section / lines), the exact evidence text, and the check type:
  - `text`: the evidence is in the text layer;
  - `ocr_only`: the evidence exists only as pixels;
  - `unreadable`: the file is expected to fail.
- Table answers (counts, sums, maxima) are **computed** from the seeded data. A tied maximum
  (an ambiguous answer) makes the generator re-draw, deterministically.
- `verify.py` proves each placement with readers independent of the generator: raw OOXML
  XML (tracked insertions accepted, deletions dropped), python-pptx, openpyxl, pypdfium2,
  pypdf, and decoding with the declared encoding.
  - It also asserts that `ocr_only` facts are **absent** from the text layer.
  - It asserts that the presentation-form trap is real (pypdf sees U+FBxx/U+FExx glyphs).
  - A test corrupts the manifest three ways and checks all three are caught.

### Extractor behaviour measured while building the corpus (input for Phase 2)

These were observed, not assumed. The Phase 2 quality checks must handle them.

1. **pypdfium2 reverses some Arabic words** in LibreOffice-made PDFs: words ending in
   tanween (`يوماً` → `امويً`), and at line wraps. It also reorders mixed tokens
   (`PRC-07` → `-07PRC`). The verifier therefore matches PDF text word by word, allowing
   reversal. The ingestion pipeline needs a "reversed Arabic" quality signal.
2. **Presentation-form PDFs:** pypdf and poppler return isolated presentation forms;
   pdfium maps them back to logical-order letters. pdfium is therefore a valid second
   extractor for this case (spec 9a), not only OCR.
3. **LibreOffice ignores tracked changes on export:** both the deleted and inserted text
   appear (`812` in PDF and .txt output). Any LibreOffice path for .docx must accept the
   changes first.
4. **LibreOffice's .txt export drops text boxes.**
5. The Noto Arabic fonts have **no Latin letters or symbols** (`% - / ×`). Images use
   Amiri. A production renderer must use fonts with Latin coverage, or font fallback.

## The test set (`datasets/synthetic_v1.jsonl`)

113 questions: 77 Arabic (68%) and 36 English (32%). Counts per category are in
`datasets/synthetic_v1.stats.md`.

- **Schema:** `backend/app/evaluation/dataset.py` (Pydantic). The exported JSON Schema is
  `datasets/schema/eval_question.schema.json`. The same schema is used for the client's own
  questions on the admin Evaluation page.
- **Authoring:** edit `datasets/source/questions_v1.yaml`, then run `make dataset`. Expected
  sources are **resolved from the manifest**, never typed by hand. The build fails, and
  writes nothing, if:
  - a source is superseded, failed, or invisible to the question's role;
  - a `must` value is not found in the cited unit's text or evidence;
  - a permission test's forbidden file is actually visible to the role;
  - coverage minimums or the 65–75% Arabic share are not met.

### Field conventions

| Field | Convention |
|---|---|
| `expected_sources` | `page` for PDF, `slide` for PowerPoint, `sheet` for Excel (for CSV/TSV the sheet is the file stem), `section` (heading path joined by ` > `) for Word/Markdown/HTML, `line_start`/`line_end` for text and logs. A source with only `file` means the whole document (summary/metadata questions). |
| Sections in unstyled Word files | The section is the bold heading line as written (e.g. `2. حدود الصلاحيات المالية`), with no parent path, because the real heading tree has to be inferred. Retrieval scoring should match on the last path segment. |
| `source_match` | `any`: one listed source retrieved = hit. `all`: every listed **file** must be retrieved (comparisons). |
| `answer_must_contain` | Exact values compared after digit/diacritic normalisation. `a\|b` lists alternatives (word forms such as `يومين\|يومان`, or `50,000\|50000`). |
| `forbidden_sources` | Must never be retrieved or cited: superseded versions (version tests), restricted files (permission tests), and the encrypted file. Any hit counts as a **leak**. |
| `user_role` | `chat_user` (general), `hr`, `executive`. Visibility per file is in the manifest. |
| Follow-ups | `follow_up_of` names an earlier question (same role); `standalone_question` is the expected condensed form. |

### Known deliberate traps

- **Annual report vs HQ directory.** The annual report gives company-wide figures (1,140
  employees, 37 projects). The HQ staff directory (80 rows) and the PMO projects register
  are subsets. Questions name the document they mean.
- **Tracked changes.** The deleted value (`8`) must never be given as the minimum password
  length (q039, q110).
- **Hidden HTML text.** A gym discount exists only in `<script>`/`<style>`, so q180 must
  return "not found".
- **Failed document.** The dividend exists only in the encrypted PDF, so q181 must return
  "not found".
- **Unanswerable look-alikes.** A *maximum* password length (only a minimum exists),
  2022 revenue (the chart starts at 2023), and paternity leave.
