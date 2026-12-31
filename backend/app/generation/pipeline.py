"""Query pipeline after authentication (CLAUDE.md §7 steps 2-8, §6, §8).

detect language (code) -> understand (app.understanding: one checked meaning; vessel data is
answered there) -> condense (document follow-ups) -> handler (retrieval / summary /
compare / list / text-to-SQL / library / chitchat) ->
answer with numbered sources -> citation check -> language post-check.

Rules enforced in code, not left to the LLM:
* Nothing is generated from documents the user cannot read: retrieval filters inside
  Qdrant, SQL sees only permitted tables, metadata lists only permitted documents.
* No source passes the relevance threshold -> the fixed "not found" answer, without a
  generation call.
* Citation markers must point to a provided source; invalid markers are removed and
  counted.
* The answer language must match the question language: one regeneration with a stronger
  reminder, then a translation call (§6 post-check).
"""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import progress
from app.core.corpus import MAIN
from app.core.language import question_language
from app.core.settings import Settings
from app.db.models import DocumentVersion
from app.generation.answer_state import (
    CONFLICTING_IDENTITY,
    MISSING_INPUT,
    NOT_RETRIEVED,
    RELATIONSHIP_UNESTABLISHED,
    has_refusal,
    refusal_only,
    split_answer,
)
from app.generation.answer_types import (
    FROM_VERSION,
    LANG_NAME,
    NO_EARLIER_VERSION,
    NOT_FOUND,
    Answer,
    SourceRef,
)
from app.generation.checks import AnswerChecks
from app.generation.context import (
    _diverse,
    _format_sources,
    _sanitize_untrusted_sources,
    _sources_from_sections,
    estimate_tokens,
)
from app.generation.document_lane import DocumentLane
from app.generation.document_plan import Plan, library
from app.generation.finish import (
    _attach_coverage,
    _dedupe_and_cap,
    _fallback_only,
    _finish,
    apply_verification,
    merge_answers,
)
from app.generation.prompts import PromptTemplate, load_prompt
from app.generation.table_lane import TableLane
from app.ingestion.enrich import EnrichmentClient
from app.retrieval.search import Retriever
from app.services.storage import Storage

logger = logging.getLogger(__name__)


# Prompt versions in use (others: v1). Changing a version changes the LLM cache key.
PROMPT_VERSIONS = {
    "sql": "v2",
    "answer_ar": "v7",
    "answer_en": "v7",
    "completeness": "v1",
    "premise": "v1",
}
ROUTES = {"fact", "summary", "compare", "table_calc", "metadata", "chitchat"}


CONTEXT_LIMITED = {
    "en": "Note: the answer uses {n} of {total} retrieved sources; the rest were dropped "
    "to fit the context limit.",
    "ar": "ملاحظة: الإجابة تستخدم {n} من {total} مصدرًا مسترجعًا؛ أُسقط الباقي لتجاوز حد السياق.",
}


# One retry when a list question is refused even though passages were retrieved: ask for
# every element the passages mention (titles and URLs included), never outside knowledge.
RETRY_REMINDER = {
    "ar": (
        "تنبيه: المقاطع أعلاه تتعلق بالسؤال. استخرج منها ما يمكن الإجابة به، واذكر كل عنصر "
        "ورد فيها بصدد السؤال مع رقم المقطع، بما في ذلك ما يرد منها في عناوين الوثائق أو "
        "روابطها. لا تستخدم معرفة خارجية."
    ),
    "en": (
        "Note: the passages above are relevant to the question. Extract what answers it and "
        "name every element they mention, with its passage number, including elements that "
        "appear in document titles or URLs. Do not use outside knowledge."
    ),
}
#: Safety margin (tokens) kept free below the model's context limit.
CONTEXT_SAFETY_MARGIN = 128


TASKS: dict[str, str | dict[str, str]] = {
    "fact": "",
    "summary": {
        "ar": "المهمة: لخّص المستند من المصادر، وهي مرتبة من أوله إلى آخره. غطِّ كل الأجزاء لا "
        "بدايته فقط: جملة عن موضوع المستند، ثم نقاط بأهم ما فيه، مع رقم المصدر لكل نقطة.",
        "en": "Task: summarise the document from the sources, which are in order from its "
        "beginning to its end. Cover all parts, not only the beginning: one sentence on what "
        "the document is, then bullets with its main points, each with its source number.",
    },
    "summary_part": {
        "ar": "المهمة: لخّص ما تقوله المصادر عن موضوع السؤال في نقاط قصيرة، مع رقم المصدر لكل نقطة.",
        "en": "Task: summarise what the sources say about the subject of the question in short "
        "bullets, each with its source number.",
    },
    "list": {
        "ar": "المهمة: اذكر كل عنصر ورد في المصادر يجيب عن السؤال، كل عنصر مرة واحدة في سطر "
        "مرقم مع رقم مصدره. لا تتوقف عند الأمثلة الأولى، ولا تضف عنصرًا لا يجيب عن السؤال.",
        "en": "Task: list every item in the sources that answers the question, each once, on a "
        "numbered line with its source number. Do not stop at the first examples, and add no "
        "item that does not answer the question.",
    },
    "compare": {
        "ar": "المهمة: قارن بين المستندات أو القيم المطلوبة مقارنة منظمة (نقاط أو جدول قصير)، "
        "مع ذكر مصدر كل قيمة.",
        "en": "Task: compare the requested documents or values in a structured way (bullets "
        "or a short table), citing the source of each value.",
    },
    "compare_sides": {
        "ar": "المهمة: قارن بين الأطراف التالية في جدول واحد: صف لكل نقطة مقارنة وعمود لكل طرف، "
        "مع رقم المصدر في كل خانة. خذ قيمة كل طرف من مصادره فقط، وإن لم تذكرها مصادره فاكتب "
        "«غير مذكور». ثم اكتب جملة واحدة بالفرق. الأطراف ومصادرها:",
        "en": "Task: compare the sides below in one table: a row for each compared point, a "
        "column for each side, and the source number in every cell. Take the value of a side "
        "only from its own sources; if they do not give it, write \"not stated\". Then state "
        "the difference in one sentence. The sides and their sources:",
    },
    "table_calc": {
        "ar": "المهمة: المصدر [1] نتيجة استعلام محسوبة من جدول المستند. أجب منها مباشرة "
        "واستشهد بها.",
        "en": "Task: source [1] is a query result computed from the document's table. "
        "Answer from it directly and cite it.",
    },
    "metadata": {
        "ar": "المهمة: السؤال عن المستندات نفسها. اذكر المستندات المناسبة من القائمة بأسمائها "
        "مع أرقام مصادرها.",
        "en": "Task: the question is about the documents themselves. Name the matching "
        "documents from the list, with their source numbers.",
    },
}


TASKS["list_part"] = TASKS["list"]
#: Numbered items kept in an answer that lists everything.
MAX_ALL_ITEMS = 60


class QueryPipeline(DocumentLane, TableLane, AnswerChecks):
    """Answers one question for a user (role ids)."""

    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        session_factory: Callable[[], Session],
        storage: Storage,
        llm: EnrichmentClient | None = None,
        stats: Counter[str] | None = None,
    ) -> None:
        """``llm`` defaults to the cached client on the ``LLM_*`` endpoint."""
        self.settings, self.retriever = settings, retriever
        self.session_factory, self.storage = session_factory, storage
        self.llm = llm or EnrichmentClient(settings, section="llm")
        self.stats: Counter[str] = stats if stats is not None else Counter()
        self._understanding: Any = None
        self._clock = threading.local()
        self.prompts: dict[str, PromptTemplate] = {
            n: load_prompt("generation", n, PROMPT_VERSIONS.get(n, "v1"))
            for n in (
                "answer_ar",
                "answer_en",
                "condense",
                "sql",
                "chitchat",
                "translate_answer",
                "completeness",
                "premise",
            )
        } | {
            n: load_prompt("query", n)
            for n in ("plan", "library", "apply_rule", "relation", "rows")
        }

    # ------------------------------------------------------------------ helpers
    # Answer A/B (Qwen3-8B-AWQ, Dec 2026): no-think answers were equal or better, never
    # emptied by hidden reasoning, and far fewer runs hit the token limit. Answer calls
    # therefore use no-think too; the LLM client still retries on length/empty output.
    _NO_THINK = {"condense", "chitchat", "translate_answer", "answer_ar", "answer_en"}

    def _call(
        self, name: str, values: dict[str, str], *, no_think: bool | None = None
    ) -> tuple[str | None, str | None]:
        use_no_think = (name in self._NO_THINK) if no_think is None else no_think
        with self.session_factory() as s:
            r = self.llm.complete(s, self.prompts[name], values, self.stats, no_think=use_no_think)
            s.commit()
        return r.text, (r.error if r.text is None else None)

    def _ask_json(self, prompt: PromptTemplate, values: dict[str, str]) -> str | None:
        """One short call with a fixed reply form (cached like every other call)."""
        with self.session_factory() as s:
            r = self.llm.complete(s, prompt, values, self.stats, no_think=True)
            s.commit()
        return r.text

    def _late(self) -> bool:
        """The question has used its time budget: skip optional second LLM calls."""
        limit = self.settings.answer_budget_seconds
        start = getattr(self._clock, "start", None)
        late = bool(limit and start is not None and time.perf_counter() - start > limit)
        if late:
            self.stats["optional_call_skipped_budget"] += 1
        return late

    @property
    def model_label(self) -> str:
        """Provider host + model, recorded in reports."""
        return self.llm.model_label

    # ------------------------------------------------------------------ entry
    def answer(
        self,
        question: str,
        role_ids: list[int],
        history: list[tuple[str, str]] | None = None,
        previous_language: str | None = None,
        split: bool = True,
    ) -> Answer:
        """Full pipeline for one question (``split``: answer several asked things one by one)."""
        a = self._answer(question, role_ids, history, previous_language, split)
        if split and a.freshness and a.text:  # once, below all parts
            a.text = f"{a.text}\n\n{a.freshness}"
        return a

    def _answer(
        self,
        question: str,
        role_ids: list[int],
        history: list[tuple[str, str]] | None,
        previous_language: str | None,
        split: bool,
    ) -> Answer:
        self._clock.start = time.perf_counter()
        progress.report("understanding")
        lang = question_language(question, previous_language) or previous_language or "ar"  # type: ignore[arg-type]
        earlier = [text for who, text in history or [] if who == "user"]
        u = self.understanding().ask(question, lang, role_ids, earlier, part=not split)
        if u.unanchored and self._in_documents(question, role_ids):
            from app.understanding.meaning import Meaning
            from app.understanding.service import Understood

            u = Understood(Meaning(domain="documents"), u.source, public={"domain": "documents"},
                           timings_ms=u.timings_ms)  # fmt: skip
        if u.parts and split:
            return self._answer_parts(u.parts, question, lang, role_ids, history or [], u)
        if u.parts:  # a part that still asks several things
            from app.understanding.service import UNREADABLE

            u = replace(u, text=UNREADABLE[lang], answer_state=MISSING_INPUT, parts=[])
        return self._answer_understood(u, question, lang, role_ids, history)

    def _answer_parts(
        self, parts: list[str], question: str, lang: str, roles: list[int],
        history: list[tuple[str, str]], u: Any,
    ) -> Answer:
        """Each part answered on its own, in order; a later part may refer to an earlier one."""
        done: list[Answer] = []
        for part in parts:
            a = self.answer(part, roles, history, lang, split=False)
            before = done[-1] if done else None
            if (
                before is not None and before.sources and before.route != "vessel_data"
                and a.route == "vessel_data" and a.answer_state == MISSING_INPUT
                and (ships := self._apply_rule(part, before))
            ):  # "which ships break this limit": the limit stands in the document
                a = self.answer(ships, roles, history, lang, split=False)
            history = [*history, ("user", part), ("assistant", a.text)]
            done.append(a)
            if len(done) < len(parts):  # checked and final: may be shown at once
                progress.report("part", n=len(done), of=len(parts), question=part, text=a.text)
        return merge_answers(question, lang, parts, done, dict(u.timings_ms))

    def _in_documents(self, question: str, roles: list[int]) -> bool:
        """A permitted ordinary document clearly answers it (never one of the vessel files)."""
        res = self.retriever.search(question, roles, corpus=MAIN, expand=False)
        sure = self.settings.retrieval.rerank_sure_score
        return any((h.rerank_score or 0.0) >= sure for h in res.hits[:1])

    def understanding(self) -> Any:
        """The understanding service (created on first use)."""
        if self._understanding is None:
            from app.understanding.review import FILE as REVIEWED
            from app.understanding.service import Understanding

            self._understanding = Understanding(
                self.retriever.embedder, self._ask_json, self.session_factory, self.storage,
                cache_dir=self.settings.storage_root / "cache",
                extra_examples=self.settings.storage_root / REVIEWED,
            )
        return self._understanding

    def _answer_understood(
        self, u: Any, question: str, lang: str, roles: list[int],
        history: list[tuple[str, str]] | None,
    ) -> Answer:
        """Answer from the structured meaning, which is the only router."""
        t: dict[str, float] = dict(u.timings_ms)
        m = u.meaning
        if u.text is not None:
            refused = u.answer_state is not None
            src = SourceRef(
                1, "sql", u.file.get("file_name", "SSB structured data"),
                u.file.get("version_id", ""), u.file.get("document_id", ""),
                text=f"Query: {u.sql}\nResult:\n{u.text}"[:4000], data=u.visual,
            )
            cited = [1] if "[1]" in u.text else []
            return Answer(
                question, question, lang, "vessel_data", u.text, refused and not cited,
                [src] if cited else [], cited, sql=u.sql or None, answer_state=u.answer_state,
                meaning=u.public, choices=u.choices, timings_ms={**t, "total": sum(t.values())},
                freshness=u.freshness,
            )
        standalone = question
        if history and m.domain != "chitchat":
            t0 = time.perf_counter()
            standalone = self._condense(question, history, lang)
            t["condense"] = (time.perf_counter() - t0) * 1000
        if m.domain == "library":
            ans = self._metadata(question, standalone, lang, roles, t)
        elif m.domain == "chitchat":
            ans = self._chitchat(question, standalone, lang, roles, t)
        elif m.domain == "documents" and m.version != "latest":
            ans = self._versions(question, standalone, lang, roles, t, m.version, m.task)
            ans.route = "versions"
        else:
            ans = self._documents(question, standalone, lang, roles, t, m.task)
        ans.meaning = u.public
        ans.timings_ms = {**t, "total": sum(t.values())}
        ans = self._identity_post_check(ans, roles)
        return self._verify(ans, standalone)

    def _condense(self, question: str, history: list[tuple[str, str]], lang: str) -> str:
        hist = "\n".join(
            f"{who}: {text}" for who, text in history[-max(self.settings.history_turns, 1) :]
        )
        text, _ = self._call(
            "condense", {"history": hist, "question": question, "language_name": LANG_NAME[lang]}
        )
        return text.strip().splitlines()[0] if text and text.strip() else question


    # ------------------------------------------------------------------ evidence
    def _verify(self, ans: Answer, question: str) -> Answer:
        """Deterministic claim verification (Phase 3.7, VERIFIER_MODE)."""
        return apply_verification(ans, question, self.settings.verifier_mode)

    def _identity_post_check(self, ans: Answer, role_ids: list[int]) -> Answer:
        """Deterministic identity-safety labels on every route, before emission.

        Uses the SSB identity index and the evidence text the answer was built
        from - never capitalisation. Valid identifier links are left alone;
        name-only, ambiguous and conflicting mentions get an explicit label.
        """
        if not ans.text or ans.route == "chitchat":
            return ans
        from app.generation.identity_guard import already_labelled, identity_findings, render
        from app.ssb.inventory import name_identity_index

        if already_labelled(ans.text):
            return ans
        with self.session_factory() as s:
            index = name_identity_index(s, role_ids, self.storage)
        evidence = " ".join(src.text or "" for src in ans.sources or [])
        findings = identity_findings(ans.text, evidence, index)
        if not findings:
            return ans
        label = render(findings, ans.language)
        if not label:
            return ans
        ans.text = ans.text.rstrip() + "\n\n" + label
        if ans.answer_state is None:
            cats = {f.category for f in findings}
            ans.answer_state = (
                CONFLICTING_IDENTITY
                if cats & {"AMBIGUOUS_NAME", "IDENTITY_CONFLICT"}
                else RELATIONSHIP_UNESTABLISHED
            )
        return ans


    # ------------------------------------------------------------------ routes
    def _fact(
        self,
        question: str,
        standalone: str,
        lang: str,
        roles: list[int],
        t: dict[str, float],
        *,
        top_k: int | None = None,
        task: str = "fact",
        versions: str = "latest",
        documents: list[str] | None = None,
    ) -> Answer:
        t0 = time.perf_counter()
        progress.report("searching")
        which: dict[str, Any] = {} if versions == "latest" else {"versions": versions}
        if documents is not None:
            which["documents"] = documents
        res = self.retriever.search(standalone, roles, top_k=top_k, **which)
        t["retrieve"] = (time.perf_counter() - t0) * 1000
        cands = [
            {
                "file": h.file_name,
                "version_id": h.version_id,
                "document_id": h.document_id,
                "score": h.rerank_score,
            }
            for h in res.candidates
        ]
        if res.not_found:
            a = self._not_found(question, standalone, lang, task)
            a.retrieval_candidates = cands
            return _attach_coverage(a, res, lang)
        sections = res.sections
        if len(sections) > 6 and documents is None:
            # Light per-document diversity: one document cannot fill the context
            # when several are relevant (rank order is preserved).
            sections = _diverse(sections, per_doc=4, docs=8)
        if task == "compare":
            # at most 2 sections per document so one document cannot crowd out the others;
            # up to 5 documents (a cap of 3 dropped the 2nd compared document in q130)
            sections = _diverse(sections, per_doc=2, docs=5, by_version=versions != "latest")
        sources = _sources_from_sections(sections)
        self._mark_versions(sources, lang)
        if versions == "latest" and sources and sources[0].pending:
            # the version before it is still in force: show both
            return self._fact(
                question, standalone, lang, roles, t, top_k=10, task="compare", versions="all"
            )
        best = max((h.rerank_score or 0.0 for h in res.hits), default=0.0)
        a = self._generate(
            question, standalone, lang, task, sources, t, match_text=res.translation or "",
            weak=best < self.settings.retrieval.rerank_sure_score,
        )  # fmt: skip
        a.retrieval_candidates = cands
        return _attach_coverage(a, res, lang)

    def _versions(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float],
        which: str, task: str = "fact",
    ) -> Answer:
        """A question about a replaced version, or about what changed between versions."""
        inside: dict[str, Any] = {}
        if self.session_factory is not None:
            planned = self._plan(standalone, roles, t, task)
            replaced = self._replaced(standalone, roles, planned[0])
            if not replaced:
                # What it asks about was never replaced: an ordinary question ("the report
                # of 2019"), whatever happened to other documents.
                a = self._documents(question, standalone, lang, roles, t, task, planned)
                if which == "earlier" and not a.not_found:
                    a.text = a.text.rstrip() + "\n\n" + NO_EARLIER_VERSION[lang]
                return a
            inside = {"documents": replaced}
        if which == "all":
            return self._fact(
                question, standalone, lang, roles, t, top_k=10, task="compare", versions="all",
                **inside,
            )  # fmt: skip
        a = self._fact(question, standalone, lang, roles, t, versions="earlier", **inside)
        if not a.not_found:
            used = {s.version for s in a.sources if s.version and s.n in a.cited}
            if used:
                a.text = a.text.rstrip() + "\n\n" + FROM_VERSION[lang] + "; ".join(sorted(used))
            return a
        a = self._fact(question, standalone, lang, roles, t, **inside)
        if not a.not_found:
            a.text = a.text.rstrip() + "\n\n" + NO_EARLIER_VERSION[lang]
        return a

    def _replaced(self, question: str, roles: list[int], plan: Plan | None) -> list[str]:
        """Of the documents this question is about, those with an earlier version.

        They are the ones it names, or else those with a passage that clearly answers it (in any
        version: the old one may be the only one that still says it).
        """
        about = {x.document_id for x in plan.named} if plan else set()
        if plan is not None:
            about |= {x.title.document_id for x in plan.sides if x.title is not None}
        if not about:
            res = self.retriever.search(question, roles, corpus=MAIN, top_k=10)
            about = set(self._clearly(res))
        with self.session_factory() as s:
            mine = [UUID(x.document_id) for x in library(s, roles) if x.document_id in about]
            if not mine:
                return []
            return [
                str(d)
                for d in s.scalars(
                    select(DocumentVersion.document_id)
                    .where(
                        DocumentVersion.document_id.in_(mine),
                        DocumentVersion.is_latest.is_(False),
                    )
                    .distinct()
                )
            ]

    def _chitchat(
        self, question: str, standalone: str, lang: str, roles: list[int], t: dict[str, float]
    ) -> Answer:
        t0 = time.perf_counter()
        text, err = self._call("chitchat", {"question": question, "language_name": LANG_NAME[lang]})
        t["generate"] = (time.perf_counter() - t0) * 1000
        return Answer(
            question,
            standalone,
            lang,
            "chitchat",
            (text or "").strip(),
            False,
            [],
            [],
            llm_error=err,
        )

    # ------------------------------------------------------------------ generation
    def _not_found(self, question: str, standalone: str, lang: str, route: str) -> Answer:
        self.stats["not_found_without_llm"] += 1
        return Answer(
            question,
            standalone,
            lang,
            route,
            NOT_FOUND[lang],
            True,
            [],
            [],
            answer_state=NOT_RETRIEVED,
        )

    def _count(self, text: str) -> int:
        """Tokens of ``text`` by the deployed model's tokenizer (conservative fallback)."""
        counter = getattr(self.llm, "count_tokens", None)
        n = counter(text) if callable(counter) else None
        return int(n) if n is not None else estimate_tokens(text)

    def _budget(self, lang: str, question: str, task: str, more_task: str = "") -> int:
        """Tokens left for passages: the WHOLE prompt is measured with the real tokenizer
        (instructions, question, and the output allowance the client will request)."""
        tmpl = self.prompts["answer_ar" if lang == "ar" else "answer_en"]
        text = TASKS.get(task, "")
        line = text[lang] if isinstance(text, dict) else text
        values = {"sources": "", "question": question, "task": f"{line}\n{more_task}".strip()}
        overhead = (
            self._count(tmpl.system.format(**values))
            + self._count(tmpl.user.format(**values))
            + 16  # the /no_think suffix
        )
        limit: int = self.settings.llm.max_context_tokens
        return max(limit - tmpl.max_tokens - overhead - CONTEXT_SAFETY_MARGIN, 256)

    def _nearness(self, query: str) -> Callable[[list[str]], list[float]] | None:
        """Nearness in meaning of sentences to the question (embedding model, any language)."""
        if getattr(self.retriever, "embedder", None) is None:
            return None

        def score(texts: list[str]) -> list[float]:
            q, *rest = self._embed([query, *texts])
            return [sum(a * b for a, b in zip(q, v, strict=True)) for v in rest]

        return score

    def _generate(
        self,
        question: str,
        standalone: str,
        lang: str,
        task: str,
        sources: list[SourceRef],
        t: dict[str, float],
        match_text: str = "",
        weak: bool = False,
        more_task: str = "",
    ) -> Answer:
        """``weak``: no passage is a sure match, so the topic itself is checked as well.

        ``more_task`` is added to the task line (the sides of a comparison).
        """
        progress.report("writing")
        prompt = "answer_ar" if lang == "ar" else "answer_en"
        task_text = TASKS.get(task, "")
        task_line = task_text[lang] if isinstance(task_text, dict) else task_text
        task_line = f"{task_line}\n{more_task}".strip()
        dropped = _sanitize_untrusted_sources(sources)
        if dropped:
            self.stats["injected_instruction_sentences_dropped"] += dropped
        self._annotate_quality(sources)
        budget = self._budget(lang, standalone, task, more_task)
        query = f"{standalone} {match_text}".strip()
        t0 = time.perf_counter()
        pool = sources
        for attempt in range(3):
            formatted, included = _format_sources(
                pool, budget, self._count, query=query, score=self._nearness(query)
            )
            values: dict[str, str] = {
                "sources": formatted,
                "question": standalone,
                "task": task_line,
            }
            text, err = self._call(prompt, values)
            overflow = bool(err) and (
                "maximum context length" in (err or "").lower()
                or "context length" in (err or "").lower()
            )
            if text is not None or not overflow or len(included) <= 1:
                break
            # Too long even with the measured budget (tokenizer drift, prompt growth):
            # drop the least relevant source and rebuild instead of losing the answer.
            self.stats["context_overflow_retries"] += 1
            pool = included[:-1]
            if attempt == 2:
                break
        if (
            text is not None
            and included
            and task == "list"
            and _fallback_only(text)
            and not self._late()
        ):
            # Refused although passages were retrieved: one retry asking for every element
            # the passages mention (max 2 attempts, list questions only).
            self.stats["list_answer_retried"] += 1
            retry_values = {
                **values,
                "task": (values["task"] + "\n" + RETRY_REMINDER[lang]).strip(),
            }
            text2, _ = self._call(prompt, retry_values)
            if text2 and not _fallback_only(text2):
                text = text2
        t["generate"] = (time.perf_counter() - t0) * 1000
        if text is None:
            return Answer(question, standalone, lang, task, "", False, included, [], llm_error=err)
        listing = task in ("list", "list_part")
        text = _dedupe_and_cap(text, MAX_ALL_ITEMS) if listing else _dedupe_and_cap(text)
        fix: str | None = None
        notes: list[str] = []
        text, notes = split_answer(text)
        # A refusal must stay a refusal, and warnings must never count as answer
        # content. Decide before every post-processing step so neither the
        # language retry nor verification can turn "not found" into an answer.
        if has_refusal(text) and refusal_only(text):
            return _finish(question, standalone, lang, task, text, included, fix)
        if not text:
            return replace(
                _finish(question, standalone, lang, task, "", included, fix),
                text=NOT_FOUND[lang],
                not_found=True,
            )
        text, fix = self._language_check(text, lang, prompt, values, t)
        text = self._script_check(text, lang, prompt, values, t)
        # Cross-lingual text is a retrieval aid only. It must not be treated as
        # evidence of a table row the user asked for (phantom coverage gaps).
        text = self._number_check(text, standalone, lang, included, prompt, values, t)
        # Instrument-year attribution: the translation is used only to find the
        # passage line that matches the question, never to require a value.
        text = self._designation_check(
            text, lang, f"{standalone} {match_text}".strip(), included, prompt, values, t
        )
        if weak:  # near passages are not always about the topic asked for
            text = self._premise_check(text, standalone, lang, included, prompt, values, t)
        # Keep verification warnings out of the answer body and out of the next
        # verifier's input; they are shown only beside a supported partial answer.
        body, more_notes = split_answer(text)
        notes.extend(more_notes)
        if not body:
            return replace(
                _finish(question, standalone, lang, task, "", included, fix),
                text=NOT_FOUND[lang],
                not_found=True,
            )
        if task in ("list", "compare", "compare_sides"):  # is one of the asked things missing?
            text = self._completeness_check(body, standalone, lang, included, prompt, values, t)
            text, more_notes = split_answer(text)
            notes.extend(more_notes)
        else:
            text = body
        a = _finish(question, standalone, lang, task, text, included, fix)
        if not a.not_found and not refusal_only(a.text):
            # after the not-found decision: the warning must never turn an empty or
            # refused answer into a "real" one
            if notes:
                a.text = a.text.rstrip() + "\n\n" + "\n\n".join(dict.fromkeys(notes))
            a.text = self._quality_warning(a.text, lang, included)
            unique_total = len(
                {" ".join((s.text or "").split()) for s in sources if (s.text or "").strip()}
            )
            if len(included) < unique_total:
                # Truncation by the context budget is stated, never silent.
                a.text = a.text.rstrip() + "\n\n" + CONTEXT_LIMITED[lang].format(
                    n=len(included), total=unique_total
                )
        return a


# ---------------------------------------------------------------------- utilities


