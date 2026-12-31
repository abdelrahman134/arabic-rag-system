"""Questions about ordinary documents that need more than one passage.

* the document the question names is searched first; when two fit, the user is asked;
* a comparison searches each side separately;
* a summary covers the whole document (its text, or the section summaries stored at import);
* "list all" reads every matching passage, in several calls when needed;
* a question about the library itself is a database query with the roles inside it.

Whatever was not covered is said by code, never left to the model.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import progress
from app.core.arabic import normalize_arabic
from app.core.corpus import MAIN
from app.core.language import question_language
from app.core.textutils import is_repeat, line_tokens
from app.db.models import Chunk, ChunkKind, DocumentVersion, Unit
from app.generation.answer_state import MISSING_INPUT, NOT_RETRIEVED
from app.generation.answer_types import NOT_FOUND, Answer, SourceRef
from app.generation.context import _diverse, _sources_from_sections
from app.generation.document_plan import (
    TYPES,
    Plan,
    Side,
    Title,
    by_nearness,
    library,
    nearest_titles,
    newest,
    period,
    read_plan,
)
from app.generation.finish import _CITE, _attach_coverage, merge_answers
from app.generation.prompts import PromptTemplate
from app.retrieval.search import Retriever, SearchResult

#: Files listed in one answer about the library.
MAX_FILES = 30
#: Files whose title and summary are compared with an asked subject.
MAX_JUDGED = 1000
#: Passages per side of a comparison.
PER_SIDE = 5
#: Lowest score of a passage from a document that the question chose.
CHOSEN_MIN_SCORE = 0.001
#: Fewer words than this are no search of their own.
MIN_WORDS = 2
#: Tokens of one passage when a whole document is given to the model.
PASSAGE_TOKENS = 900

SAY: dict[str, dict[str, str]] = {
    "en": {
        "which": "Which document do you mean?",
        "newer": "This is from “{doc}”, the newest one. There is also: {others}.",
        "not_inside": "“{doc}” does not say anything about this that I could find.",
        "elsewhere": "Another document may: {docs}.",
        "not_applied": "This rule could not be turned into a query of the tracked ships. Please "
        "ask for the ships with the limit you want, for example “ships built before 2000”.",
        "offer": "In all documents: {q}",
        "side_missing": "Nothing was found for this side: {sides}.",
        "side_unused": "The answer cites no passage for this side, so check it: {sides}.",
        "covers_all": "This summary covers the whole document{pages}.",
        "covers_some": "This summary covers only {pages} of {n}; the rest was not read.",
        "unread": "Not readable and therefore not covered: {pages}.",
        "range": " (pages 1-{n})",
        "pages": "pages {p}",
        "page": "page {p}",
        "unread_here": "Note: {pages} of “{doc}” could not be read, so nothing from there is "
        "used here.",
        "unread_maybe": "Note: {pages} of “{doc}” could not be read. The answer may be there; "
        "please look at the page itself.",
        "more": "This list may be incomplete: more passages match than could be read.",
        "count": "There are {n} documents{what} that you can open.",
        "none": "There is no document{what} that you can open.",
        "listing": "{n} documents{what}:",
        "rest": "... and {n} more.",
        "added": "added {d}",
        "about": " on “{x}”",
        "type": " of the type {x}",
        "from_to": " added from {a} to {b}",
        "newest": " added last",
        "review": "There is a file that may hold the answer, but its text was not read reliably: "
        "{docs}.",
    },
    "ar": {
        "which": "أي مستند تقصد؟",
        "newer": "هذه الإجابة من «{doc}»، وهو الأحدث. ويوجد أيضًا: {others}.",
        "not_inside": "لم أجد في «{doc}» ما يتعلق بهذا السؤال.",
        "elsewhere": "قد يوجد ذلك في مستند آخر: {docs}.",
        "not_applied": "تعذّر تحويل هذه القاعدة إلى استعلام عن السفن المتتبَّعة. اسأل عن السفن "
        "بالحد الذي تريده، مثل «السفن المبنية قبل عام 2000».",
        "offer": "في جميع المستندات: {q}",
        "side_missing": "لم أجد شيئًا عن هذا الطرف من المقارنة: {sides}.",
        "side_unused": "لا تستشهد الإجابة بأي مقطع عن هذا الطرف، فتحقق منه: {sides}.",
        "covers_all": "يشمل هذا الملخص المستند كاملًا{pages}.",
        "covers_some": "يشمل هذا الملخص {pages} فقط من أصل {n}، ولم يُقرأ الباقي.",
        "unread": "صفحات غير مقروءة ولذلك لا يشملها الملخص: {pages}.",
        "range": " (الصفحات 1-{n})",
        "pages": "الصفحات {p}",
        "page": "الصفحة {p}",
        "unread_here": "تنبيه: تعذّرت قراءة {pages} من «{doc}»، لذلك لم يُستخدم منها شيء هنا.",
        "unread_maybe": "تنبيه: تعذّرت قراءة {pages} من «{doc}». قد تكون الإجابة فيها، فراجع "
        "الصفحة نفسها.",
        "more": "قد تكون هذه القائمة غير كاملة: المقاطع المطابقة أكثر مما أمكن قراءته.",
        "count": "عدد المستندات{what} التي يمكنك فتحها: {n}.",
        "none": "لا يوجد مستند{what} يمكنك فتحه.",
        "listing": "المستندات{what} ({n}):",
        "rest": "... و{n} غيرها.",
        "added": "أضيف في {d}",
        "about": " عن «{x}»",
        "type": " من نوع {x}",
        "from_to": " المضافة من {a} إلى {b}",
        "newest": " المضافة أخيرًا",
        "review": "يوجد ملف قد يحتوي على الإجابة، لكن نصه لم يُقرأ بشكل موثوق: {docs}.",
    },
}
_ITEM = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_NUMBERED = re.compile(r"^(\s*)\d+([.)])\s+")


def spans(numbers: Sequence[int]) -> str:
    """1, 2, 3, 7 -> "1-3, 7"."""
    out: list[list[int]] = []
    for n in sorted(set(numbers)):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", normalize_arabic(text).lower())


def _best_of(a: SearchResult, b: SearchResult) -> SearchResult:
    """Two searches for the same thing as one: every passage once, the best first.

    A score counts relative to the best one of its own search: names in the question raise the
    scores of all passages that repeat them.
    """
    if a.not_found or b.not_found:
        return b if a.not_found and not b.not_found else a
    worth: dict[str, float] = {}
    sections: dict[str, Any] = {}
    for r in (b, a):
        top = max((h.rerank_score or 0.0 for h in r.hits), default=0.0) or 1.0
        for x in r.sections:
            key = " ".join(x.text.split())
            sections.setdefault(key, x)
            mine = max((h.rerank_score or 0.0 for h in x.hits), default=0.0) / top
            worth[key] = max(worth.get(key, 0.0), mine)
    return replace(
        a,
        sections=[sections[k] for k in sorted(sections, key=lambda k: -worth[k])],
        hits=list({h.chunk_id: h for h in [*b.hits, *a.hits]}.values()),
        translation=" ".join(x for x in (a.translation, b.translation) if x) or None,
    )


class DocumentLane:
    """Routes for documents; mixed into the query pipeline."""

    settings: Any
    stats: Counter[str]
    retriever: Retriever
    session_factory: Callable[[], Session]
    _ask_json: Callable[[PromptTemplate, dict[str, str]], str | None]
    _generate: Callable[..., Answer]
    _fact: Callable[..., Answer]
    _not_found: Callable[..., Answer]
    _late: Callable[[], bool]
    _count: Callable[[str], int]
    _budget: Callable[..., int]
    _table_calc: Callable[..., Answer]
    _answer_understood: Callable[..., Answer]
    understanding: Callable[[], Any]
    prompts: dict[str, PromptTemplate]

    # ------------------------------------------------------------------ what is asked
    def _embed(self, texts: list[str]) -> list[list[float]]:
        return self.retriever.embedder.embed(texts)

    def _plan(
        self, question: str, roles: list[int], t: dict[str, float], task: str
    ) -> tuple[Plan | None, list[Title]]:
        """(what the documents must give, every title the user may read)."""
        t0 = time.perf_counter()
        with self.session_factory() as s:
            titles = library(s, roles)
        if not titles:
            return None, []
        res = self.retriever.search(
            question, roles, corpus=MAIN, rerank=False, expand=False, top_k=20
        )
        found = [h.document_id for h in res.hits]
        near = nearest_titles(question, titles, self._embed, found)
        raw = self._ask_json(
            self.prompts["plan"],
            {
                "titles": "\n".join(f"{i}. {x.line()}" for i, x in enumerate(near, 1)),
                "question": question,
            },
        )
        plan = read_plan(raw, near)
        if plan is not None:
            self._drop_misread(plan, question, roles, near)
        t["plan"] = (time.perf_counter() - t0) * 1000
        return plan, titles

    def _drop_misread(
        self, plan: Plan, question: str, roles: list[int], near: list[Title]
    ) -> None:
        """Forget a title the model chose by mistake: it holds nothing, another document does,
        and that one's title is also nearer to the question. Then everything is searched."""
        sides = {s.title.document_id for s in plan.sides if s.title is not None}
        order = by_nearness(question, near, self._embed) if sides or plan.named else []
        ranks = {t.document_id: i for i, t in enumerate(order)}
        sure = self.settings.retrieval.rerank_sure_score

        def best(asked: str, documents: list[str] | None) -> tuple[float, str]:
            r = self.retriever.search(
                asked, roles, corpus=MAIN, documents=documents, expand=False, top_k=1
            )
            return max(((h.rerank_score or 0.0, h.document_id) for h in r.hits), default=(0.0, ""))

        def wrong(x: Title, asked: str) -> bool:
            if not ranks[x.document_id]:  # the nearest title: no search needed
                return False
            score, other = best(asked, None)
            nearer = ranks.get(other, len(ranks)) < ranks[x.document_id]
            if score < sure or other in sides or not nearer:
                return False
            return bool(best(asked, [x.document_id])[0] < sure)

        plan.sides = [
            replace(s, title=None) if s.title is not None and wrong(s.title, s.about) else s
            for s in plan.sides
        ]
        if not plan.sides and not plan.whole and len(plan.named) == 1:
            plan.named = [x for x in plan.named if not wrong(x, question)]

    def _documents(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float],
        task: str, planned: tuple[Plan | None, list[Title]] | None = None,
    ) -> Answer:
        """Answer from ordinary documents. ``task`` is the first reading of the question; the
        plan is the second. Where they differ, the evidence decides."""
        plan, titles = planned or self._plan(standalone, roles, t, task)
        if plan is not None and plan.rule:
            return self._rule_and_ships(question, lang, roles, t, plan)
        kind = {"table": "calculate"}.get(task, task)
        if plan is not None:
            if "compare" in (kind, plan.task):
                kind = "compare" if plan.sides or kind == "compare" else kind
            elif {"summary", "list"} == {kind, plan.task}:  # "all the duties in the policy"
                kind = "list"
            elif "summary" in (kind, plan.task):  # of a whole document, or of one subject
                kind = "summary" if plan.whole else "summary_part"
            elif "list" in (kind, plan.task) and "calculate" not in (kind, plan.task):
                kind = "list"
        named = plan.named if plan and kind != "compare" else []
        older: list[Title] = []
        if plan is not None and len(named) > 1:
            fits = self._fitting(standalone, roles, named, kind)
            if len(fits) > 1:
                relation, fits, older = self._relation(standalone, lang, fits)
                if relation == "each":
                    kind = "compare"
                    plan = replace(plan, sides=[Side(standalone, x) for x in fits[:4]])
                elif len(fits) > 1:
                    return self._which(question, standalone, lang, fits)
            named = [] if kind == "compare" else fits or named
        inside = [x.document_id for x in named] or None
        a: Answer
        if kind == "compare":
            a = self._compare(question, standalone, lang, roles, t, plan)
        elif kind == "summary":
            a = self._summary(question, standalone, lang, roles, t, named, plan)
        elif kind == "summary_part":
            k = self.settings.retrieval.list_question_top_k
            a = self._fact(
                question, standalone, lang, roles, t, top_k=k, task=kind, documents=inside
            )
        elif kind == "calculate" or (
            plan is not None and (plan.task == "calculate" or plan.counts)
        ):
            agreed = plan is None or (
                task == "table" and (plan.task == "calculate" or plan.counts)
            )
            a = self._table_calc(
                question, standalone, lang, roles, t, documents=inside, agreed=agreed,
                otherwise=self._list if kind == "list" else self._fact,
            )
        elif kind == "list":
            a = self._list(question, standalone, lang, roles, t, documents=inside)
        else:
            a = self._fact(question, standalone, lang, roles, t, documents=inside)
        if older and not a.not_found:
            a.text = a.text.rstrip() + "\n\n" + SAY[lang]["newer"].format(
                doc=named[0].title, others=", ".join(x.line() for x in older)
            )  # fmt: skip
        if a.not_found and named:
            a = self._not_inside(a, question, standalone, lang, roles, named[0])
        elif a.not_found:
            self._review_note(a, standalone, lang, roles, titles)
        self._unread_note(a, lang, named)
        return a

    def _unread_note(self, a: Answer, lang: str, named: list[Title]) -> None:
        """Pages without readable text in the documents the answer rests on, or in those that
        came closest when nothing was found: the answer may stand there."""
        if a.route == "summary":
            return  # says so itself
        used = {s.version_id for s in a.sources} | {x.version_id for x in named}
        if a.not_found:
            sure = self.settings.retrieval.rerank_sure_score
            close = [c for c in a.retrieval_candidates or [] if (c.get("score") or 0.0) >= sure]
            used |= {str(c.get("version_id")) for c in close[:3]}
        ids = []
        for x in used:
            with contextlib.suppress(ValueError, TypeError, AttributeError):
                ids.append(UUID(x))
        if not ids:
            return
        with self.session_factory() as s:
            rows = s.execute(
                select(DocumentVersion.file_name, Unit.page)
                .join(Unit, Unit.version_id == DocumentVersion.id)
                .where(DocumentVersion.id.in_(ids), Unit.needs_review.is_(True))
                .order_by(DocumentVersion.file_name, Unit.page)
            ).all()
        pages: dict[str, list[int]] = {}
        for name, page in rows:
            if page:
                pages.setdefault(name, []).append(page)
        for name, found in pages.items():
            say = SAY[lang]["pages" if len(found) > 1 else "page"].format(p=spans(found))
            key = "unread_maybe" if a.not_found else "unread_here"
            a.text = a.text.rstrip() + "\n\n" + SAY[lang][key].format(pages=say, doc=name)

    def _rule_and_ships(
        self, question: str, lang: str, roles: list[int], t: dict[str, float], plan: Plan
    ) -> Answer:
        """The rule from the documents, then the ship query with its limit; both are shown."""
        inside = [x.document_id for x in plan.named] or None
        rule = self._fact(plan.rule, plan.rule, lang, roles, {}, documents=inside)
        if rule.not_found:
            return replace(rule, question=question)
        ships = self._apply_rule(plan.ships, rule)
        u = self.understanding().ask(ships, lang, roles, [], part=True) if ships else None
        if u is None or u.meaning.domain != "vessel_data" or u.text is None:
            rule.text += "\n\n" + SAY[lang]["not_applied"]
            return replace(rule, question=question)
        found = self._answer_understood(u, ships, lang, roles, None)
        return merge_answers(question, lang, [plan.rule, ships or ""], [rule, found], t)

    def _apply_rule(self, question: str, rule: Answer) -> str | None:
        """The ship question with the limit of the rule in it. None: the rule gives no limit,
        or the new question has a number that neither the rule nor the question has."""
        year = datetime.now(UTC).year
        raw = self._ask_json(
            self.prompts["apply_rule"],
            {
                "question": question, "rule": rule.text,
                "year": str(year), "example": str(year - 30),
            },
        )  # fmt: skip
        try:
            ships = str(json.loads(raw or "")["ships"]).strip()
        except (ValueError, KeyError, TypeError):
            return None

        def numbers(text: str) -> set[int]:
            plain = _CITE.sub(" ", text).replace(",", "").replace("٬", "")
            return {int(n) for n in re.findall(r"\d+", plain)}  # also Arabic digits

        given = numbers(rule.text) | numbers(question)
        given |= {year, *(year - n for n in given)}
        return ships if ships and numbers(ships) <= given else None

    def _fitting(
        self, question: str, roles: list[int], named: list[Title], kind: str
    ) -> list[Title]:
        """Those of the named documents that could answer: with a passage about it."""
        if kind == "summary":
            return named
        out = []
        for x in named:
            res = self.retriever.search(
                question, roles, corpus=MAIN, documents=[x.document_id], expand=False, top_k=1
            )
            best = max((h.rerank_score or 0.0 for h in res.hits), default=0.0)
            out.append((best, x))
        top = max(s for s, _ in out)
        need = min(top / 2, self.settings.retrieval.rerank_sure_score)
        return [x for s, x in out if s and s >= need]

    def _relation(
        self, question: str, lang: str, fits: list[Title]
    ) -> tuple[str, list[Title], list[Title]]:
        """(how several fitting documents relate, those that answer, older ones to name).

        The model says how they relate; languages and dates are checked here, and what they
        do not support is asked back.
        """
        ids = [UUID(x.version_id) for x in fits]
        with self.session_factory() as s:
            stored = {
                str(v.id): v.enrichment or {}
                for v in s.scalars(select(DocumentVersion).where(DocumentVersion.id.in_(ids)))
            }
            parts: dict[str, list[Chunk]] = {}
            for c in s.scalars(
                select(Chunk)
                .where(Chunk.version_id.in_(ids), Chunk.kind == ChunkKind.PARENT)
                .order_by(Chunk.ordinal)
            ):
                parts.setdefault(str(c.version_id), []).append(c)
        first: dict[str, str] = {}
        speaks: dict[str, Any] = {}
        for x in fits:
            mine = parts.get(x.version_id, [])
            first[x.document_id] = " ".join(mine[0].text.split())[:200] if mine else ""
            found = Counter(
                c.language if c.language in ("ar", "en") and c.language
                else question_language(c.text)
                for c in mine if c.text.strip()
            )  # fmt: skip
            speaks[x.document_id] = (
                found.most_common(1)[0][0] if found else question_language(x.title)
            )
        raw = self._ask_json(
            self.prompts["relation"],
            {
                "question": question,
                "titles": "\n".join(
                    f"{i}. {x.line()} [{speaks[x.document_id]}] {first[x.document_id]}"
                    for i, x in enumerate(fits, 1)
                ),
            },
        )
        try:
            relation = str(json.loads(raw or "")["relation"])
        except (ValueError, KeyError, TypeError):
            relation = "unclear"
        if relation == "translation":
            same = [x for x in fits if speaks[x.document_id] == lang]
            if len({speaks[x.document_id] for x in fits}) == len(fits):
                return relation, same or fits[:1], []
        if relation == "newer":
            dates = {
                x.document_id: str(e)
                for x in fits
                if (e := stored.get(x.version_id, {}).get("effective_date"))
            }
            if last := newest(fits, dates, datetime.now(UTC).date()):
                return relation, [last], [x for x in fits if x is not last]
        return ("each" if relation == "each" else "unclear"), fits, []

    def _which(self, question: str, standalone: str, lang: str, fits: list[Title]) -> Answer:
        self.stats["asked_which_document"] += 1
        names = [x.line() for x in fits]
        mark = "؟" if lang == "ar" else "?"
        return Answer(
            question, standalone, lang, "which_document",
            SAY[lang]["which"] + "\n" + "\n".join(f"- {n}" for n in names),
            True, [], [], answer_state=MISSING_INPUT,
            choices=[f"{standalone.rstrip(' ?؟')} — {n}{mark}" for n in names],
        )  # fmt: skip

    def _not_inside(
        self, a: Answer, question: str, standalone: str, lang: str, roles: list[int], doc: Title
    ) -> Answer:
        """Say that the named document does not hold it, and offer the others."""
        say = SAY[lang]
        text = say["not_inside"].format(doc=doc.title)
        res = self.retriever.search(standalone, roles, corpus=MAIN, expand=False)
        sure = self.settings.retrieval.rerank_sure_score
        others = list(
            dict.fromkeys(
                h.file_name
                for h in res.hits
                if h.document_id != doc.document_id and (h.rerank_score or 0.0) >= sure
            )
        )[:3]
        if others:
            text += " " + say["elsewhere"].format(docs=", ".join(others))
        a.text, a.answer_state = text, NOT_RETRIEVED
        a.choices = [say["offer"].format(q=standalone)]
        return a

    def _review_note(
        self, a: Answer, question: str, lang: str, roles: list[int], titles: list[Title]
    ) -> None:
        """A file of the user that waits for review and may hold the answer is mentioned."""
        waiting = {x.document_id: x for x in titles if x.in_review}
        reranker = self.retriever.reranker
        if not waiting or reranker is None:
            return
        sure = self.settings.retrieval.rerank_sure_score
        res = self.retriever.search(
            question, roles, corpus=MAIN, expand=False, only_in_review=True, min_score=sure
        )
        hits = [h.document_id for h in res.hits if (h.rerank_score or 0.0) >= sure]
        pool = list(waiting.values())
        scores = reranker.score(question, [x.line() for x in pool])
        hits += [x.document_id for s, x in zip(scores, pool, strict=True) if s >= sure]
        names = list(dict.fromkeys(waiting[d].file_name for d in hits if d in waiting))[:3]
        if names:
            a.text += "\n\n" + SAY[lang]["review"].format(docs=", ".join(names))

    # ------------------------------------------------------------------ compare
    def _compare(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float],
        plan: Plan | None,
    ) -> Answer:
        sides = plan.sides if plan else []
        if len(sides) < 2:
            return self._fact(question, standalone, lang, roles, t, top_k=10, task="compare")
        t0 = time.perf_counter()
        progress.report("searching")
        results = self._each_side(sides, roles)
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        if (
            plan is not None
            and all(r.not_found for r in results)
            and not any(x.title for x in sides)
            and len(found := self._sides_found(standalone, roles)) > 1
        ):  # "both reports" without a name: the documents that say something about it
            return self._compare(question, standalone, lang, roles, t, replace(plan, sides=found))
        groups = [
            _diverse(r.sections, per_doc=PER_SIDE, docs=2)[:PER_SIDE] if not r.not_found else []
            for r in results
        ]
        sources: list[SourceRef] = []
        mine: list[list[SourceRef]] = [[] for _ in sides]
        seen: dict[str, SourceRef] = {}
        for rank in range(PER_SIDE):  # the best of every side first
            for i, g in enumerate(groups):
                if rank < len(g):
                    s = _sources_from_sections([g[rank]])[0]
                    key = " ".join(s.text.split())
                    if key not in seen:
                        seen[key] = s
                        sources.append(s)
                    mine[i].append(seen[key])
        used = Counter(x.title for x, g in zip(sides, groups, strict=True) if g)
        names = []
        for x, g in zip(sides, groups, strict=True):
            about = x.about.rstrip(" ?؟")
            if x.title is None or (g and used[x.title] > 1):  # one document has several sides
                names.append(about)
            else:  # nothing found: say what was looked for, and where
                names.append(x.title.title if g else f"{about} ({x.title.title})")
        missing = [n for n, g in zip(names, groups, strict=True) if not g]
        if not sources:
            return self._not_found(question, standalone, lang, "compare")
        for i, s in enumerate(sources, 1):
            s.n = i
        self._mark_versions(sources, lang)
        listing = "\n".join(
            f"- {n}: " + (" ".join(f"[{s.n}]" for s in g) or "-")
            for n, g in zip(names, mine, strict=True)
        )
        best = min(
            max((h.rerank_score or 0.0 for h in r.hits), default=0.0)
            for r, g in zip(results, groups, strict=True) if g
        )  # fmt: skip
        a = self._generate(
            question, standalone, lang, "compare_sides", sources, t,
            match_text=" ".join(r.translation or "" for r in results),
            weak=best < self.settings.retrieval.rerank_sure_score,
            more_task=listing,
        )  # fmt: skip
        a.route = "compare"
        a.retrieval_candidates = [
            {"file": h.file_name, "version_id": h.version_id, "document_id": h.document_id,
             "score": h.rerank_score}
            for r in results for h in r.candidates
        ]  # fmt: skip
        if a.not_found:
            return a
        chunks = {tuple(s.chunk_ids) for s in a.sources if s.n in a.cited}
        unused = [
            n for n, g in zip(names, mine, strict=True)
            if g and a.cited and not any(tuple(s.chunk_ids) in chunks for s in g)
        ]  # fmt: skip
        if missing:
            a.text += "\n\n" + SAY[lang]["side_missing"].format(sides="; ".join(missing))
        if unused:
            a.text += "\n\n" + SAY[lang]["side_unused"].format(sides="; ".join(unused))
        return _attach_coverage(a, results[0], lang)

    _mark_versions: Callable[[list[SourceRef], str], None]

    def _sides_found(self, question: str, roles: list[int]) -> list[Side]:
        """The documents with a passage about the question, best first, as sides."""
        res = self.retriever.search(question, roles, corpus=MAIN, top_k=10)
        with self.session_factory() as s:
            titles = {x.document_id: x for x in library(s, roles)}
        return [Side(question, titles[d]) for d in self._clearly(res) if d in titles][:3]

    def _clearly(self, res: SearchResult) -> list[str]:
        """Documents whose best passage is about as good as the best of all."""
        best: dict[str, float] = {}
        for h in res.hits:
            best[h.document_id] = max(best.get(h.document_id, 0.0), h.rerank_score or 0.0)
        if not best:
            return []
        need = min(max(best.values()) / 2, self.settings.retrieval.rerank_sure_score)
        return [d for d, x in sorted(best.items(), key=lambda b: -b[1]) if x >= need]

    def _each_side(self, sides: list[Side], roles: list[int]) -> list[SearchResult]:
        """Every side is searched with its words, and again without the names of the documents:
        inside a chosen document they say nothing, but they can fill the whole search."""
        names = {
            w for x in sides if x.title
            for w in _words(f"{x.title.title} {x.title.file_name.rsplit('.', 1)[0]}")
        }  # fmt: skip
        out = []
        for x in sides:
            found = self._side(x, roles)
            rest = re.sub(r"\w+", lambda m: "" if set(_words(m[0])) <= names else m[0], x.about)
            rest = " ".join(re.sub(r"\(\W*\)", " ", rest).split())
            if x.title and MIN_WORDS <= len(_words(rest)) < len(_words(x.about)):
                found = _best_of(found, self._side(replace(x, about=rest), roles))
            out.append(found)
        return out

    def _side(self, side: Side, roles: list[int]) -> SearchResult:
        if side.title is None:
            return self.retriever.search(side.about, roles, top_k=PER_SIDE)
        # The document is chosen, so a low score (other words, another language) hides nothing
        # but passages with nothing in common. An unused side is named under the answer.
        chosen = [side.title.document_id]
        found = self.retriever.search(
            side.about, roles, top_k=PER_SIDE, documents=chosen, min_score=CHOSEN_MIN_SCORE
        )
        same = {h.language for h in found.candidates} <= {None, "", found.language}
        if not found.not_found or same:
            return found
        # Between two languages even the right passage can score below everything. The best ones
        # are read all the same: the answer then says what the document has, or has not.
        return self.retriever.search(side.about, roles, top_k=2, documents=chosen, min_score=0.0)

    # ------------------------------------------------------------------ summary
    def _summary(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float],
        named: list[Title], plan: Plan | None = None,
    ) -> Answer:
        t0 = time.perf_counter()
        progress.report("searching")
        doc = named[0].document_id if named else None
        if doc is None:
            res = self.retriever.search(standalone, roles, top_k=12)
            if res.not_found:
                return self._not_found(question, standalone, lang, "summary")
            doc = res.hits[0].document_id
        budget = self._budget(lang, standalone, "summary")
        sources, note = self._whole(doc, roles, lang, budget)
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        if not sources:
            return self._not_found(question, standalone, lang, "summary")
        a = self._generate(question, standalone, lang, "summary", sources, t)
        if not a.not_found and a.text:
            a.text = a.text.rstrip() + "\n\n" + note
        return a

    def _whole(
        self, document_id: str, roles: list[int], lang: str, budget: int
    ) -> tuple[list[SourceRef], str]:
        """Passages that stand for a whole document, and what they cover."""
        say = SAY[lang]
        with self.session_factory() as s:
            if document_id not in {x.document_id for x in library(s, roles)}:
                return [], ""
            v = s.scalar(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == UUID(document_id),
                    DocumentVersion.is_latest.is_(True),
                )
            )
            if v is None:
                return [], ""
            chunks = list(
                s.scalars(select(Chunk).where(Chunk.version_id == v.id).order_by(Chunk.ordinal))
            )
            units = list(s.scalars(select(Unit).where(Unit.version_id == v.id)))
            stored = list((v.enrichment or {}).get("sections") or [])
        parents = [c for c in chunks if c.kind is ChunkKind.PARENT]
        first_child: dict[Any, Chunk] = {}
        for c in chunks:
            if c.kind is ChunkKind.CHILD:
                first_child.setdefault(c.parent_id, c)
        paged = [u for u in units if u.page]
        unread = sorted(u.page for u in paged if u.needs_review and u.page)
        n_pages = max((u.page or 0 for u in paged), default=0)

        def source(cs: list[Chunk], text: str, page: int | None, to: int | None) -> SourceRef:
            c = cs[0] if cs else None
            kid = first_child.get(c.id) if c is not None else None
            return SourceRef(
                0, "section", v.file_name, str(v.id), document_id, page=page, page_to=to,
                slide=c.slide if c else None, sheet=c.sheet if c else None,
                heading_path=c.heading_path if c else None,
                chunk_ids=[str(kid.id)] if kid is not None else [], text=text,
            )  # fmt: skip

        pages_all = say["range"].format(n=n_pages) if n_pages > 1 else ""
        whole = say["covers_all"].format(pages=pages_all)
        # a short document: its own text, joined to passages of a sensible size
        groups: list[list[Chunk]] = []
        for c in parents:
            size = sum(x.token_count for x in groups[-1]) if groups else 0
            if groups and size + c.token_count <= PASSAGE_TOKENS:
                groups[-1].append(c)
            else:
                groups.append([c])
        text_sources = [
            source(g, "\n".join(x.text for x in g), g[0].page, g[-1].page) for g in groups
        ]
        cost = sum(self._count(x.text) + 40 for x in text_sources)
        if cost <= budget:
            sources, note = text_sources, whole
        elif any(x.get("summary") for x in stored):
            by_unit = {u.id: u.ordinal for u in units}
            sources = []
            for x in stored:
                if not x.get("summary"):
                    continue
                span = range(int(x["unit"]), int(x.get("unit_to") or x["unit"]) + 1)
                mine = [c for c in parents if c.unit_id and by_unit.get(c.unit_id) in span]
                sources.append(source(mine, x["summary"], x.get("page"), x.get("page_to")))
            note = whole
            if len(sources) < len(stored):
                read = [
                    n for x in stored if x.get("summary") and x.get("page")
                    for n in range(x["page"], (x.get("page_to") or x["page"]) + 1)
                ]  # fmt: skip
                note = say["covers_some"].format(
                    pages=say["pages"].format(p=spans(read)) if read else str(len(sources)),
                    n=n_pages or len(stored),
                )
        else:  # no stored summaries: the beginning of evenly spread parts, and it is said
            room = max(1, budget // (PASSAGE_TOKENS // 2))
            step = max(1.0, len(parents) / room)
            picked = [parents[int(i * step)] for i in range(min(room, len(parents)))]
            sources = [source([c], c.text[: PASSAGE_TOKENS * 2], c.page, None) for c in picked]
            pages = [c.page for c in picked if c.page]
            note = say["covers_some"].format(
                pages=say["pages"].format(p=spans(pages)) if pages else str(len(picked)),
                n=n_pages or len(parents),
            )
        if unread:
            note += " " + say["unread"].format(pages=spans(unread))
        return [replace(x, n=i) for i, x in enumerate(sources, 1)], note

    # ------------------------------------------------------------------ list all
    def _list(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float],
        documents: list[str] | None = None,
    ) -> Answer:
        """Every item of something, from every passage that matches."""
        cfg = self.settings.retrieval
        t0 = time.perf_counter()
        progress.report("searching")
        res = self.retriever.search(
            standalone, roles, top_k=cfg.list_candidates, candidate_limit=cfg.list_candidates,
            documents=documents,
        )  # fmt: skip
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        if res.not_found:
            return _attach_coverage(
                self._not_found(question, standalone, lang, "list"), res, lang
            )
        good = [
            s for s in res.sections
            if max(h.rerank_score or 0.0 for h in s.hits) >= cfg.rerank_min_score
        ] or res.sections[:1]  # fmt: skip
        budget = self._budget(lang, standalone, "list")
        batches: list[list[SourceRef]] = [[]]
        used = 0
        left = 0
        for s in _sources_from_sections(good):
            need = self._count(s.text) + 40
            if batches[-1] and used + need > budget:
                if len(batches) >= cfg.list_max_calls:
                    left += 1
                    continue
                batches.append([])
                used = 0
            batches[-1].append(s)
            used += need
        parts: list[Answer] = []
        weak = max(h.rerank_score or 0.0 for h in res.hits) < cfg.rerank_sure_score
        kind = "list" if len(batches) == 1 else "list_part"
        for i, batch in enumerate(batches):
            if i and self._late():
                left += sum(map(len, batches[i:]))
                break
            sources = [replace(s, n=k) for k, s in enumerate(batch, 1)]
            self._mark_versions(sources, lang)
            a = self._generate(
                question, standalone, lang, kind, sources, t,
                match_text=res.translation or "",
                weak=i == 0 and weak,
            )  # fmt: skip
            if a.llm_error and not a.text:
                return a
            parts.append(a)
        a = join_lists(parts)
        a.route = "list"
        if not a.not_found and left:
            a.text += "\n\n" + SAY[lang]["more"]
        return _attach_coverage(a, res, lang)

    # ------------------------------------------------------------------ the library itself
    def _metadata(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        """Counted, filtered and listed by the database, not by search."""
        import json

        t0 = time.perf_counter()
        raw = self._ask_json(self.prompts["library"], {"question": standalone})
        t["plan"] = (time.perf_counter() - t0) * 1000
        try:
            q = json.loads(raw or "")
            want, kind = str(q["want"]), str(q.get("type") or "any")
            about = str(q.get("about") or "").strip()
        except (ValueError, KeyError, TypeError):
            return self._find_files(question, standalone, lang, roles, t)
        if want == "find":
            return self._find_files(question, standalone, lang, roles, t)
        t0 = time.perf_counter()
        with self.session_factory() as s:
            files = library(s, roles, details=True)
        say = SAY[lang]
        what = ""
        if kind in TYPES:
            files = [x for x in files if x.file_type.lower() in TYPES[kind]]
            what += say["type"].format(x=kind.capitalize() if kind != "pdf" else "PDF")
        today = datetime.now(UTC).date()
        start, end = period(
            str(q.get("added") or "any"), str(q.get("from") or ""), str(q.get("to") or ""), today
        )
        if start or end:
            files = [x for x in files if (start or x.added) <= x.added <= (end or x.added)]
            what += say["from_to"].format(a=start or "...", b=end or today)
        if about:
            files = self._about(files, about)
            what += say["about"].format(x=about)
        if q.get("newest") and files:
            last = max(x.added for x in files)
            files = [x for x in files if x.added == last]
            what += say["newest"]
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        a = Answer(question, standalone, lang, "metadata", "", False, [], [])
        if not files:
            if about:  # "regions named in the 2026 report": it asks what a document says
                plan, _ = self._plan(standalone, roles, t, "list")
                if plan is not None and (plan.named or any(x.title for x in plan.sides)):
                    return self._documents(question, standalone, lang, roles, t, plan.task)
            a.text = say["none"].format(what=what)
            return a
        shown = files[:MAX_FILES]
        a.sources = [
            SourceRef(i, "document", x.file_name, x.version_id, x.document_id,
                      text=f"Title: {x.title}\nFile: {x.file_name}\nAdded: {x.added}")
            for i, x in enumerate(shown, 1)
        ]  # fmt: skip
        lines = [
            f"{i}. {x.line()} — {say['added'].format(d=x.added)} [{i}]"
            for i, x in enumerate(shown, 1)
        ]
        if len(files) > len(shown):
            lines.append(say["rest"].format(n=len(files) - len(shown)))
        head = say["count" if want == "count" else "listing"].format(n=len(files), what=what)
        if want == "count" and len(files) > MAX_FILES:
            a.text, a.sources = head, []
        else:
            a.text, a.cited = "\n".join([head, "", *lines]), [s.n for s in a.sources]
        return a

    def _about(self, files: list[Title], about: str) -> list[Title]:
        """Documents of a kind or subject: by title, file name and stored summary, by meaning."""
        from app.core.arabic import search_tokens

        want = set(search_tokens(about))
        if len(files) > MAX_JUDGED:  # those that share a word first
            files = sorted(files, key=lambda x: not want & set(search_tokens(x.line())))
            files = files[:MAX_JUDGED]
        texts = [f"{x.line()}\n{x.summary}\n{x.keywords}".strip() for x in files]
        scores = (
            self.retriever.reranker.score(about, texts)
            if self.retriever.reranker is not None and files
            else [0.0] * len(files)
        )
        sure = self.settings.retrieval.rerank_sure_score
        return [
            x
            for x, s in zip(files, scores, strict=True)
            if s >= sure or (want and want <= set(search_tokens(x.line())))
        ]

    def _find_files(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        """Which files say something about a matter: their text is searched."""
        t0 = time.perf_counter()
        res = self.retriever.search(standalone, roles, top_k=10)
        passage: dict[str, str] = {}
        for h in res.hits:
            passage.setdefault(h.document_id, h.text[:600])
        with self.session_factory() as s:
            files = {x.document_id: x for x in library(s, roles, details=True)}
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        chosen = [files[d] for d in passage if d in files][:8]
        if not chosen:
            return self._not_found(question, standalone, lang, "metadata")
        sources = [
            SourceRef(
                i, "document", x.file_name, x.version_id, x.document_id,
                text=f"Title: {x.title}\nFile: {x.file_name} ({x.file_type})\nAdded: {x.added}\n"
                f"Summary: {x.summary or '-'}\nKeywords: {x.keywords or '-'}"
                f"\nMatching passage: {passage[x.document_id]}",
            )
            for i, x in enumerate(chosen, 1)
        ]  # fmt: skip
        return self._generate(question, standalone, lang, "metadata", sources, t)


def join_lists(parts: list[Answer]) -> Answer:
    """One list from the lists of several calls: citations numbered through, repeats removed."""
    good = [a for a in parts if not a.not_found and a.text]
    if not good:
        return parts[0]
    if len(good) == 1:
        return good[0]
    first = good[0]
    sources: list[SourceRef] = []
    lines: list[str] = []
    seen: list[set[str]] = []
    items = 0
    for k, a in enumerate(good):
        used = [s for s in a.sources if s.n in a.cited] or a.sources
        number = {s.n: len(sources) + i for i, s in enumerate(used, 1)}
        sources += [replace(s, n=number[s.n]) for s in used]

        def renumber(m: re.Match[str], number: dict[int, int] = number) -> str:
            n = number.get(int(m[1]))
            return f"[{n}]" if n else ""

        text = _CITE.sub(renumber, a.text)
        rows = [x for x in text.splitlines() if x.strip()]
        if k and any(_ITEM.match(x) for x in rows):
            rows = [x for x in rows if _ITEM.match(x)]  # one introduction is enough
        for x in rows:
            key = _CITE.sub("", x).strip()
            if is_repeat(key, seen):
                continue
            seen.append(line_tokens(key))
            if _NUMBERED.match(x):
                items += 1
                x = _NUMBERED.sub(rf"\g<1>{items}\g<2> ", x)
            lines.append(x)
    text = "\n".join(lines)
    return replace(
        first, text=text, sources=sources, cited=sorted({int(n) for n in _CITE.findall(text)})
    )


__all__ = ["NOT_FOUND", "SAY", "DocumentLane", "join_lists", "spans"]
