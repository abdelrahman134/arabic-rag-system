"""From the model's text to an answer: refusals, citations, claim verification."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from app.core.language import detect_language
from app.core.textutils import is_repeat, line_tokens
from app.generation.answer_state import NOT_RETRIEVED, strip_notes
from app.generation.answer_types import NOT_FOUND, Answer, SourceRef
from app.generation.context import _TOKEN

# A reply that contains the fallback sentence plus at least this much other prose is a
# real answer (Qwen3 sometimes appends the sentence); only a fallback-only reply is refused.
NOT_FOUND_MIN_CONTENT = 40


_CITE = re.compile(r"\[(\d{1,2})\]")


# Looped list answers are capped: real answers rarely exceed this many items.
MAX_LIST_ITEMS = 15


def _dedupe_and_cap(text: str, max_items: int = MAX_LIST_ITEMS) -> str:
    """Drop repeated and bare-number lines and cap numbered list items.

    Qwen3 can loop on long list answers: the same line again and again with only
    the counter changing, ending in a stray "75.". Lines are compared after
    normalisation (list counter, citation markers and punctuation removed, content
    digits kept), so items 16-74 of the maritime-deception answer collapse to one
    while resolutions that differ only in number (2216 vs 2624) stay separate.
    """
    seen: list[set[str]] = []
    out: list[str] = []
    items = 0
    for line in text.splitlines():
        key = line.strip()
        if key:
            if is_repeat(key, seen):
                continue
            toks = line_tokens(key)
            if toks:
                seen.append(toks)
            if re.match(r"^\d+[.)]\s", key):
                items += 1
                if items > max_items:
                    continue
        out.append(line)
    return "\n".join(out).strip()


# Citation recovery: an answer whose citation numbers do not match any passage keeps its
# text only if its key terms appear in the passages; the real numbers are attached then.
SUPPORT_MIN_TOKENS = 3


SUPPORT_MIN_RATIO = 0.5


def _answer_language(text: str) -> str | None:
    """Language of the answer prose (citation markers and digits ignored)."""
    return detect_language(_CITE.sub(" ", text))


def _content_tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text) if len(t) >= 3}


def _fallback_only(text: str) -> bool:
    """True when a reply contains the not-found sentence and (almost) nothing else."""
    rest = (text or "").strip()
    has_fallback = False
    for x in (NOT_FOUND["ar"], NOT_FOUND["en"]):
        if x in rest:
            has_fallback = True
            rest = rest.replace(x, " ")
    if not has_fallback:
        return False
    return len(_CITE.sub(" ", rest).strip()) < NOT_FOUND_MIN_CONTENT


def _supporting_sources(text: str, sources: list[SourceRef]) -> list[int]:
    """Passage numbers whose text contains enough of the answer's key terms."""
    toks = _content_tokens(_CITE.sub(" ", text))
    if len(toks) < SUPPORT_MIN_TOKENS:
        return []
    out = []
    for src in sources:
        src_toks = _content_tokens(src.text)
        if src_toks and len(toks & src_toks) / len(toks) >= SUPPORT_MIN_RATIO:
            out.append(src.n)
    return out


def _finish(
    question: str,
    standalone: str,
    lang: str,
    task: str,
    text: str,
    sources: list[SourceRef],
    fix: str | None,
) -> Answer:
    # Machine warnings are not answer content: a warning-only completion must be
    # treated exactly like an empty one, never as a supported answer.
    text = strip_notes(text).strip()
    if not text:
        # Nothing survived the post-check (e.g. an answer that was only a loop).
        return Answer(
            question, standalone, lang, task, NOT_FOUND[lang], True, sources, [], language_fix=fix
        )
    nf_sentences = (NOT_FOUND["ar"], NOT_FOUND["en"])
    if any(x in text for x in nf_sentences):
        rest = text
        for x in nf_sentences:
            rest = rest.replace(x, " ")
        rest = rest.strip()
        # A real answer that merely appends the fallback sentence must be kept: dropping
        # it loses correct, cited content (seen on the Security Council resolutions q).
        if len(_CITE.sub(" ", rest).strip()) >= NOT_FOUND_MIN_CONTENT:
            text = rest
        else:
            return Answer(
                question,
                standalone,
                lang,
                task,
                NOT_FOUND[lang],
                True,
                sources,
                [],
                language_fix=fix,
            )
    valid = {s.n for s in sources}
    cited: list[int] = []
    invalid = 0

    def keep(m: re.Match[str]) -> str:
        nonlocal invalid
        n = int(m.group(1))
        if n in valid:
            if n not in cited:
                cited.append(n)
            return m.group(0)
        invalid += 1
        return ""

    text = _CITE.sub(keep, text)
    if invalid and not cited and sources:
        # The answer cited numbers that are not passage numbers (e.g. a bibliography's own
        # item numbers). Keep the text only when its key terms are in the passages, and
        # attach the real passage numbers; otherwise the answer is unsupported: refuse.
        support = _supporting_sources(text, sources)
        if not support:
            return Answer(
                question,
                standalone,
                lang,
                task,
                NOT_FOUND[lang],
                True,
                sources,
                [],
                language_fix=fix,
            )
        text = text.rstrip() + " " + "".join(f"[{n}]" for n in support)
    # A sentence that cites a passage which does not support it, while another passage
    # does, is a citation error, not a content error: move the marker to the supporter.
    reattached = 0
    parts = re.split(r"([.!?؟؛]\s+|\n+)", text)
    for i in range(0, len(parts), 2):
        sent = parts[i]
        nums = {int(m) for m in _CITE.findall(sent)}
        if not nums:
            continue
        support = set(_supporting_sources(sent, sources))
        if nums & support or not support:
            continue
        parts[i] = (
            _CITE.sub("", sent).rstrip() + " " + "".join(f"[{n}]" for n in sorted(support)[:2])
        )
        reattached += 1
    text = "".join(parts)
    cited = sorted({int(m) for m in _CITE.findall(text)})
    return Answer(
        question,
        standalone,
        lang,
        task,
        text,
        False,
        sources,
        cited,
        invalid_citations=invalid,
        language_fix=fix,
        citations_reattached=reattached,
    )


def apply_verification(ans: Answer, question: str, mode: str) -> Answer:
    """Deterministic claim verification with an explicit rollout mode.

    ``off`` does nothing. ``observe`` records the result only - no text, state,
    source, cache or SSE change. ``enforce`` removes sentences with unsupported
    claims when the verifier has a reliable basis, or abstains if nothing is
    left. The verifier never turns an unsupported answer into a supported one.
    """
    if mode == "off" or ans.not_found or not ans.text:
        return ans
    from app.evidence.model import EvidenceLedger, FactType, Provenance
    from app.evidence.verify import (
        supported_only,
        verification_summary,
        verify_answer,
    )

    ledger = EvidenceLedger()
    for src in ans.sources or []:
        ledger.add(
            FactType.OBSERVED,
            src.file_name or "source",
            "passage",
            src.text or "",
            provenance=Provenance(
                dataset=src.kind,
                document_id=src.document_id,
                source_record_id=",".join(src.chunk_ids or []),
                file_name=src.file_name,
                page=src.page,
                table=src.sheet or "",
            ),
        )
    if ans.sql:
        ledger.add(
            FactType.CALCULATED,
            "sql result",
            "query",
            ans.sql,
            provenance=Provenance(dataset="structured", extraction_method="sql"),
        )
    result = verify_answer(ans.text, ledger, question=question, source_count=len(ans.sources or []))
    ans.verification = verification_summary(result)
    if mode != "enforce" or result.ok:
        return ans
    kept = supported_only(ans.text, result)
    note = result.report(ans.language)
    if kept:
        ans.text = kept + ("\n\n" + note if note else "")
    else:
        ans.text = NOT_FOUND[ans.language]
        ans.not_found = True
        ans.answer_state = NOT_RETRIEVED
    return ans


def _attach_coverage(a: Answer, res: Any, lang: str) -> Answer:
    """Copy the authorization-safe coverage statements from a search result."""
    cov = getattr(res, "coverage", None)
    if cov is not None:
        a.coverage = cov.statements(lang)
    return a


def merge_answers(
    question: str, lang: str, parts: list[str], done: list[Answer], timings: dict[str, float]
) -> Answer:
    """One answer from the answers to its parts, with the citations numbered through.

    Two parts that led to the same query and the same answer were one question in two
    wordings: it is answered once.
    """
    for a in done:
        for k, v in a.timings_ms.items():
            timings[k] = timings.get(k, 0.0) + v
    same: dict[Any, int] = {}
    for i, a in enumerate(done):
        same.setdefault((a.text, a.sql) if a.answer_state is None and a.sql else i, i)
    parts, done = [parts[i] for i in same.values()], [done[i] for i in same.values()]
    if len(done) == 1:
        return replace(done[0], question=question, timings_ms=timings)
    texts: list[str] = []
    fresh = {a.freshness for a in done if a.freshness}
    sources: list[SourceRef] = []
    cited: list[int] = []
    for part, a in zip(parts, done, strict=True):
        shift = len(sources)
        number = {s.n: shift + i + 1 for i, s in enumerate(a.sources)}
        text = _CITE.sub(lambda m, n=number: f"[{n.get(int(m.group(1)), int(m.group(1)))}]", a.text)
        if len(fresh) > 1 and a.freshness:  # two tables: each part says how new its own is
            text = f"{text}\n\n{a.freshness}"
        texts.append(f"**{part}**\n{text}")
        sources += [replace(s, n=number[s.n]) for s in a.sources]
        cited += [number[c] for c in a.cited if c in number]
    states = [a.answer_state for a in done]
    return Answer(
        question, question, lang, "parts", "\n\n".join(texts),
        all(a.not_found for a in done), sources, cited,
        sql="\n\n".join(a.sql for a in done if a.sql) or None,
        answer_state=states[0] if len(set(states)) == 1 else None,
        meaning={"parts": [a.meaning for a in done]},
        choices=[c for a in done for c in a.choices][:4],
        timings_ms=timings,
        llm_error=next((a.llm_error for a in done if a.llm_error), None),
        freshness=fresh.pop() if len(fresh) == 1 else "",
    )  # fmt: skip
