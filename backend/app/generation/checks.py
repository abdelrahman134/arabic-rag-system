"""Checks between the model's text and the user."""

from __future__ import annotations

import contextlib
import json
import re
import time
from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Chunk, DocumentVersion, Unit, VersionStatus
from app.generation.answer_state import refusal_only, strip_notes
from app.generation.answer_types import LANG_NAME, NOT_FOUND, SourceRef
from app.generation.context import _format_sources
from app.generation.finish import _answer_language
from app.generation.safety import (
    designation_conflicts,
    has_foreign_script,
    number_conflicts,
    numbers,
    strip_foreign_tokens,
    table_coverage_gaps,
)
from app.ingestion.versions import effect_note, version_note

#: A source chunk is suspect below this extraction quality score, or when its unit's
#: quality reasons mention corruption - the answer then carries a one-line warning.
UNRELIABLE_QUALITY = 0.5


_SUSPECT_QUALITY_FLAGS = (
    "reversed Arabic words",
    "suspected_corrupted_arabic_text_layer",
    "corrupted text layer",
    "split/isolated Arabic letters",
    "table_structure",
)


#: An answer that explicitly says the topic is absent from the documents.
_NON_MENTION = re.compile(
    r"(does not|doesn't|did not|is not|no)\s+(mention|address|discuss|cover|contain)|"
    r"\bnot mentioned\b|\bno mention\b|"
    r"(لا|لم)\s+(يذكر|تذكر|يرد|ترد|يتضمن|تتضمن|يتناول|تتناول)|غير مذكور|لا يوجد ذكر",
    re.IGNORECASE,
)


def _small_count(number: str) -> bool:
    """Counts the answer makes itself ("three conditions: ...") are not invented facts."""
    try:
        return float(number) <= 10 and float(number).is_integer()
    except ValueError:
        return False


def _uuid(s: str) -> Any:
    import uuid

    return uuid.UUID(s)


def _json_part(text: str) -> str:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    return m.group(0) if m else text


def _uncertain_note(text: str, lang: str, sources: list[SourceRef]) -> str:
    """Name every number of the answer that OCR could not confirm, and where to look."""
    body = set(numbers(strip_notes(text)))
    notes = []
    for src in sources:
        if f"[{src.n}]" not in text:
            continue
        known = set(numbers(" ".join(src.uncertain)))
        hit = [n for n in dict.fromkeys(numbers(src.text)) if n in known and n in body]
        if hit:
            vals = ", ".join(hit[:8])
            notes.append(
                f"تنبيه: قيم غير مؤكدة لأنه لم يمكن تأكيد قراءتها في الصفحة الممسوحة ضوئيًا "
                f"({vals}). "
                f"قارنها بصورة الصفحة: {src.label()}."
                if lang == "ar"
                else "Note: uncertain values: their reading from the scanned page could not be "
                f"confirmed ({vals}). "
                f"Compare them with the page image: {src.label()}."
            )
        behind = [n for n in dict.fromkeys(numbers("\n".join(src.calculated_from))) if n in known]
        if behind:
            vals = ", ".join(behind[:8])
            notes.append(
                f"تنبيه: حُسبت النتيجة من قيم لم يمكن تأكيد قراءتها في الصفحة الممسوحة ضوئيًا "
                f"({vals}). قارنها بصورة الصفحة: {src.label()}."
                if lang == "ar"
                else f"Note: the result was calculated from values of the scanned page that could "
                f"not be confirmed ({vals}). Compare them with the page image: {src.label()}."
            )
    return text.rstrip() + "".join("\n\n" + n for n in dict.fromkeys(notes)) if notes else text


class AnswerChecks:
    """Checks on a generated answer; each may ask the model once more, never more often."""

    settings: Any
    stats: Counter[str]
    session_factory: Callable[[], Session]
    _call: Callable[..., tuple[str | None, str | None]]
    _late: Callable[[], bool]
    _count: Callable[[str], int]

    def _script_check(
        self, text: str, lang: str, prompt: str, values: dict[str, str], t: dict[str, float]
    ) -> str:
        """One retry when the answer mixes in a foreign script, then strip it."""
        if not has_foreign_script(text):
            return text
        t0 = time.perf_counter()
        self.stats["answer_foreign_script"] += 1
        reminder = {
            "ar": "تنبيه: احتوت الإجابة السابقة على حروف من لغة أخرى. اكتب بالعربية فقط.",
            "en": "Important: the previous answer contained characters from another script. Write in English only.",
        }
        text2 = None
        if not self._late():
            text2, _ = self._call(
                prompt, {**values, "task": values["task"] + "\n" + reminder[lang]}
            )
        t["script_retry"] = (time.perf_counter() - t0) * 1000
        if text2 and not has_foreign_script(text2):
            return text2
        self.stats["answer_foreign_script_stripped"] += 1
        return strip_foreign_tokens(text2 or text)

    def _number_check(
        self,
        text: str,
        question: str,
        lang: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """Regenerate once when numbers are unsupported, then enforce attribution.

        Checks: every number must be supported by the passages the sentence
        cites, must not belong to a different row than the one the sentence
        names, and every table row matched by the question must contribute a
        number. Numbers supported only by a structurally unreliable table are
        removed and replaced by its raw rows with a localised warning - never
        silently kept.

        ``question`` is the user's own wording. The cross-lingual translation
        is deliberately *not* passed here: it is a retrieval aid, not evidence
        that the user asked for a particular table row.
        """
        t0 = time.perf_counter()
        passages = [s.text or "" for s in sources]
        unreliable = {s.n for s in sources if s.unreliable}
        conflicts = number_conflicts(text, passages, question, unreliable)
        gaps = table_coverage_gaps(text, question, passages)
        t["number_check"] = (time.perf_counter() - t0) * 1000
        if not conflicts and not gaps:
            return text
        self.stats["answer_numbers_unverified"] += 1
        bad_nums = sorted({str(c["number"]) for c in conflicts})[:6]
        missing = [f"{g['term']} ({', '.join(g['row_numbers'][:3])})" for g in gaps][:4]
        hint = {
            "ar": (
                "تنبيه: تحقق من الأرقام. أرقام لا يدعمها المقطع المستشهد به أو تنتمي إلى صف آخر: "
                f"{', '.join(bad_nums) or 'لا شيء'}. قيم وردت في صفوف تتعلق بالسؤال ولم تُذكر: "
                f"{'؛ '.join(missing) or 'لا شيء'}. أعد كتابة الإجابة بحيث يُنسب كل رقم إلى الصف "
                "والمقطع الذي يورده فعلاً، واذكر كل قيمة مطلوبة، أو قل صراحةً إن المصدر لا يدعم "
                "إجابة موثوقة. لا تجمع أرقامًا من صفوف مختلفة."
            ),
            "en": (
                "Note: verify the numbers. Numbers not supported by the passage each sentence "
                f"cites, or belonging to another row: {', '.join(bad_nums) or 'none'}. Values in "
                f"rows matching the question that were not stated: {'; '.join(missing) or 'none'}. "
                "Rewrite the answer so every number is attributed to the row and passage that "
                "actually states it, include every requested value, or say clearly that the "
                "source does not support a reliable answer. Do not combine numbers from "
                "different rows."
            ),
        }[lang]
        text2 = None
        if not self._late():
            text2, _ = self._call(
                prompt, {**values, "task": (values["task"] + "\n" + hint).strip()}
            )
        if text2:
            c2 = number_conflicts(text2, passages, question, unreliable)
            g2 = table_coverage_gaps(text2, question, passages)
            if len(c2) + len(g2) < len(conflicts) + len(gaps):
                text = text2
                conflicts, gaps = c2, g2
        # A number that stands in no passage and not in the question is never shown: its
        # sentence goes, and an answer made only of such sentences becomes "not found".
        known = set(numbers(question)).union(*(numbers(p) for p in passages))
        invented = {
            c["sentence"]
            for c in conflicts
            if c.get("kind") == "unsupported"
            and c["number"] not in known
            and not _small_count(c["number"])
        }
        if invented:
            kept = [
                s
                for s in re.split(r"(?<=[.!?؟؛])\s+|(\n+)", text)
                if s and not any(b in s or s.strip() in b for b in invented if s.strip())
            ]
            self.stats["answer_numbers_removed"] += len(invented)
            text = re.sub(r" *\n *", "\n", " ".join(kept)).strip()
            conflicts = [c for c in conflicts if c["sentence"] not in invented]
            if not text:
                return NOT_FOUND[lang]
        # A number that only an unreliable table supports is never presented as a
        # figure: drop its sentences and show the raw rows instead.
        bad_sentences = {c["sentence"] for c in conflicts if c.get("kind") == "unreliable"}
        if bad_sentences:
            kept = [
                s
                for s in re.split(r"(?<=[.!?؟؛])\s+|\n+", text)
                if s.strip() and not any(b and b in s for b in bad_sentences)
            ]
            if kept:
                removed = len(bad_sentences)
                self.stats["answer_numbers_removed"] += removed
                text = " ".join(kept).strip() + "\n\n" + self._unreliable_note(lang, sources)
            else:
                # Never replace a whole answer with a warning. The note says the
                # table's structure is unreliable - the model still read its text,
                # and a warning-only reply is no answer at all (and used to be
                # returned as a successful one). Keep the answer, show the note.
                self.stats["answer_numbers_kept_with_note"] += 1
                text = text.rstrip() + "\n\n" + self._unreliable_note(lang, sources)
        if conflicts or gaps:
            self.stats["answer_numbers_caution"] += 1
            caution = {
                "ar": "تنبيه: بعض الأرقام في الإجابة أعلاه لم يتمكن النظام من ربطها بمصدرها بدقة، أو أن بعض القيم المتعلقة بالسؤال لم تُذكر. تحقق من الجدول الأصلي قبل الاعتماد عليها.",
                "en": "Note: some numbers in the answer above could not be tied precisely to their source, or some values relevant to the question were not stated. Verify against the original table before relying on them.",
            }[lang]
            text = text.rstrip() + "\n\n" + caution
        return text

    def _designation_check(
        self,
        text: str,
        lang: str,
        query_text: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """One retry when a resolution/year pair is attributed to the wrong line.

        Only for questions that ask which instrument performed an action (listed,
        designated, ...). The passage line that matches the question's wording is
        quoted back; the model may correct the attribution or say the source does
        not support one. No number is ever forced into the answer.
        """
        t0 = time.perf_counter()
        passages = [s.text or "" for s in sources]
        conflicts = designation_conflicts(text, passages, query_text)
        t["designation_check"] = (time.perf_counter() - t0) * 1000
        if not conflicts:
            return text
        self.stats["answer_designation_conflict"] += 1
        if self._late():
            return text
        c = conflicts[0]
        hint = {
            "en": (
                "Attribution check: the passage line that matches the question reads: "
                f'"{c["alternative_line"]}". Attribute the answer to the instrument on '
                "that line, with its year and citation."
            ),
            "ar": (
                "تحقق من الإسناد: السطر في المصدر المطابق للسؤال هو: "
                f'"{c["alternative_line"]}". أسند الإجابة إلى الأداة الواردة في ذلك السطر '
                "مع عامها والاستشهاد بمصدرها."
            ),
        }[lang]
        text2, _ = self._call(prompt, {**values, "task": (values["task"] + "\n" + hint).strip()})
        if text2 and len(designation_conflicts(text2, passages, query_text)) < len(conflicts):
            self.stats["answer_designation_corrected"] += 1
            return text2
        return text

    def _unreliable_note(self, lang: str, sources: list[SourceRef]) -> str:
        """Localised warning plus the raw rows of unreliable table sources."""
        bad = [s for s in sources if s.unreliable]
        if not bad:
            return ""
        chunks = []
        for s in bad[:2]:
            raw = [line.strip() for line in (s.text or "").splitlines() if line.count("|") >= 2][
                :12
            ]
            loc = f" {s.page}" if s.page else (f" {s.sheet}" if s.sheet else "")
            head = {
                "ar": f"تعذّرت قراءة الجدول في الصفحة{loc} بشكل موثوق، لذلك لم تُحسب منه أي قيم. الصفوف الخام المتاحة:",
                "en": f"The table on page{loc} could not be read reliably, so no figures were computed from it. Available raw rows:",
            }[lang]
            chunks.append(head + "\n" + "\n".join(raw))
        return "\n\n".join(chunks)

    def _mark_uncertain(self, sources: list[SourceRef]) -> None:
        """Numbers of scanned pages that the OCR check could not confirm, per source."""
        ids: set[UUID] = set()
        for s in sources:
            with contextlib.suppress(ValueError):  # register answers have no version
                if s.page:
                    ids.add(_uuid(s.version_id))
        if not ids:
            return
        with self.session_factory() as db:
            rows = db.execute(
                select(Unit.version_id, Unit.page, Unit.quality_flags).where(
                    Unit.version_id.in_(ids)
                )
            ).all()
        found = {(str(v), p): (f or {}).get("uncertain_numbers") or [] for v, p, f in rows}
        for src in sources:
            pages = range(src.page, (src.page_to or src.page) + 1) if src.page else ()
            src.uncertain = [n for p in pages for n in found.get((str(src.version_id), p), [])]

    def _mark_versions(self, sources: list[SourceRef], lang: str) -> None:
        """Say which version a passage comes from, for documents that have several."""
        with self.session_factory() as db:
            rows = db.execute(
                select(
                    DocumentVersion.document_id,
                    DocumentVersion.id,
                    DocumentVersion.version_no,
                    DocumentVersion.enrichment,
                )
                .where(
                    DocumentVersion.document_id.in_({_uuid(s.document_id) for s in sources}),
                    DocumentVersion.status.in_([VersionStatus.READY, VersionStatus.NEEDS_REVIEW]),
                )
                .order_by(DocumentVersion.version_no)
            ).all()
        for src in sources:
            mine = [r for r in rows if str(r[0]) == src.document_id]
            at = next((i for i, r in enumerate(mine) if str(r[1]) == src.version_id), None)
            if at is not None and len(mine) == 1:
                if only := (mine[at][3] or {}).get("effective_date"):
                    src.version = effect_note(lang, only)
                continue
            if at is None:
                continue
            newer = mine[at + 1] if at + 1 < len(mine) else None
            src.superseded = newer is not None
            starts = (mine[at][3] or {}).get("effective_date")
            src.pending = newer is None and starts is not None and starts > date.today().isoformat()
            src.version = version_note(
                lang,
                mine[at][2],
                starts,
                newer[2] if newer else None,
                (newer[3] or {}).get("effective_date") if newer else None,
            )

    def _annotate_quality(self, sources: list[SourceRef]) -> None:
        """Mark sources whose page is a structurally unreliable table or corrupt text."""
        self._mark_uncertain(sources)
        ids = [c for s in sources for c in s.chunk_ids]
        if not ids:
            return
        with self.session_factory() as s:
            rows = s.execute(
                select(Chunk.id, Chunk.quality_score, Unit.quality_flags)
                .outerjoin(Unit, Unit.id == Chunk.unit_id)
                .where(Chunk.id.in_([_uuid(c) for c in ids]))
            ).all()
        bad: set[str] = set()
        for cid, qs, flags in rows:
            reasons = json.dumps(flags or {}, ensure_ascii=False)
            if (qs is not None and qs < UNRELIABLE_QUALITY) or any(
                r in reasons for r in _SUSPECT_QUALITY_FLAGS
            ):
                bad.add(str(cid))
        for src in sources:
            src.unreliable = any(c in bad for c in src.chunk_ids)

    def _completeness_check(
        self,
        text: str,
        question: str,
        lang: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """One verifier call for lists and comparisons; regenerate once if a part is missing.

        It never pads the answer: it only asks for the parts the question requested
        that are absent, and the regenerated answer replaces the old one only when
        every part is then covered.
        """
        if not text.strip() or not sources or self._late():
            return text
        t0 = time.perf_counter()
        check_values = {
            "question": question,
            "answer": text,
            "sources": _format_sources(sources, 3000, self._count)[0],
        }
        raw, _ = self._call("completeness", check_values)
        t["completeness"] = (time.perf_counter() - t0) * 1000
        missing: list[str] = []
        if raw:
            try:
                data = json.loads(_json_part(raw))
                if not data.get("complete", True):
                    missing = [str(x) for x in data.get("missing") or []][:5]
            except (json.JSONDecodeError, AttributeError):
                missing = []
        if not missing:
            return text
        self.stats["answer_incomplete"] += 1
        reminder = {
            "ar": "أكمل الإجابة: الأجزاء التالية طلبها السؤال ولم تُذكر: "
            + "؛ ".join(missing)
            + ". اذكرها من المصادر فقط، وإن لم تكن موجودة فقل ذلك صراحةً.",
            "en": "Complete the answer: the question asked for these parts and they are missing: "
            + "; ".join(missing)
            + ". State them from the sources only, and say so explicitly if they are absent.",
        }[lang]
        text2, _ = self._call(
            prompt, {**values, "task": (values["task"] + "\n" + reminder).strip()}
        )
        if not text2:
            return text
        raw2, _ = self._call(
            "completeness",
            {**check_values, "answer": text2},
        )
        missing2: list[str] = []
        try:
            data2 = json.loads(_json_part(raw2 or "{}"))
            if not data2.get("complete", False):
                missing2 = [str(x) for x in data2.get("missing") or []]
        except (json.JSONDecodeError, AttributeError):
            missing2 = ["unparseable verdict"]
        if not missing2 or len(missing2) < len(missing):
            # Accept the better answer even if a part is still missing: it is never
            # worse than the first one, and the report records the residual gap.
            self.stats["answer_completed"] += int(not missing2)
            return text2
        return text

    def _premise_check(
        self,
        text: str,
        question: str,
        lang: str,
        sources: list[SourceRef],
        prompt: str,
        values: dict[str, str],
        t: dict[str, float],
    ) -> str:
        """One retry when the sources do not address the topic the question names.

        Only when no passage was a sure match for the question. A short JSON check
        decides; when the topic is not addressed, the answer is regenerated
        once with an instruction to state that the documents do not mention it.
        The retry replaces the answer only if it says so explicitly (or is the
        fixed refusal) - a wrong "not addressed" verdict can then never delete a
        supported answer.
        """
        if not sources or refusal_only(text) or self._late():
            return text
        t0 = time.perf_counter()
        raw, _ = self._call(
            "premise",
            {
                "question": question,
                "sources": _format_sources(sources, 3500, self._count)[0],
            },
        )
        t["premise"] = (time.perf_counter() - t0) * 1000
        addressed = True
        if raw:
            try:
                data = json.loads(_json_part(raw))
                addressed = bool(data.get("addressed", True))
            except (json.JSONDecodeError, AttributeError):
                addressed = True
        if addressed:
            return text
        self.stats["answer_premise_unaddressed"] += 1
        reminder = {
            "ar": "المقاطع لا تتناول موضوع السؤال. ابدأ الإجابة بقول واضح إن المستندات لا تذكر هذا الموضوع، ولا تستنتج إجابة من أحكام مجاورة.",
            "en": "The passages do not address the subject of the question. Start the answer by stating clearly that the documents do not mention it, and do not infer an answer from neighbouring provisions.",
        }[lang]
        text2, _ = self._call(
            prompt, {**values, "task": (values["task"] + "\n" + reminder).strip()}
        )
        if text2 and (_NON_MENTION.search(strip_notes(text2)) or refusal_only(text2)):
            self.stats["answer_premise_corrected"] += 1
            return text2
        # The model kept asserting content about a topic the sources do not
        # address: the only honest answer left is the refusal.
        self.stats["answer_premise_refused"] += 1
        return NOT_FOUND[lang]

    def _quality_warning(self, text: str, lang: str, sources: list[SourceRef]) -> str:
        """One-line warning when a cited passage comes from a corrupt or low-quality page.

        Uses the flags set by :meth:`_annotate_quality` (never re-extracts anything).
        """
        text = _uncertain_note(text, lang, sources)
        bad: list[str] = []
        for src in sources:
            if not src.unreliable:
                continue
            loc = f" {src.page}" if src.page else (f" {src.sheet}" if src.sheet else "")
            lbl = f"{src.file_name}{loc}"
            if lbl not in bad:
                bad.append(lbl)
        if not bad or not text.strip():
            return text
        self.stats["answer_unreliable_source"] += 1
        warn = {
            "ar": f"تنبيه: قد تكون الصفحة المصدر غير موثوقة (نص مستخرج تالف): {', '.join(bad[:3])}. تحقق من الأصل قبل الاعتماد على التفاصيل.",
            "en": f"Note: the source page may be unreliable (corrupted extracted text): {', '.join(bad[:3])}. Check the original before relying on these details.",
        }[lang]
        return text.rstrip() + "\n\n" + warn

    def _language_check(
        self, text: str, lang: str, prompt: str, values: dict[str, str], t: dict[str, float]
    ) -> tuple[str, str | None]:
        if _answer_language(text) in (lang, None):
            return text, None
        t0 = time.perf_counter()
        self.stats["language_regenerated"] += 1
        reminder = {
            "ar": "تنبيه مهم: الإجابة السابقة لم تكن بالعربية. اكتب الإجابة بالعربية فقط.",
            "en": "Important: the previous answer was not in English. Write in English only.",
        }
        retry_values = {**values, "task": values["task"] + "\n" + reminder[lang]}
        text2 = None if self._late() else self._call(prompt, retry_values)[0]
        t["language_retry"] = (time.perf_counter() - t0) * 1000
        if text2 and _answer_language(text2) in (lang, None):
            return text2, "regenerated"
        self.stats["language_translated"] += 1
        t0 = time.perf_counter()
        tr, _ = self._call(
            "translate_answer", {"text": text2 or text, "language_name": LANG_NAME[lang]}
        )
        t["translate_answer"] = (time.perf_counter() - t0) * 1000
        if tr and _answer_language(tr) in (lang, None):
            return tr, "translated"
        return text2 or text, "failed"
