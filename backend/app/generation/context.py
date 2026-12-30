"""From retrieved sections to the numbered passages in the prompt."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import replace

from app.generation.answer_types import SourceRef
from app.generation.safety import stem
from app.retrieval.search import Section

#: Only used when the model server cannot count tokens (tests, LLM down): deliberately
#: pessimistic, because Arabic tables are ~1.4-1.8 chars/token.
FALLBACK_CHARS_PER_TOKEN = 1.8


_TOKEN = re.compile(r"[A-Za-z0-9]+|[\u0600-\u06FF]+")


def estimate_tokens(text: str) -> int:
    """Conservative token estimate used only when the model tokenizer is unreachable."""
    return max(1, int(len(text or "") / FALLBACK_CHARS_PER_TOKEN) + 1)


def _diverse(
    sections: list[Section], per_doc: int, docs: int, by_version: bool = False
) -> list[Section]:
    out: list[Section] = []
    count: Counter[str] = Counter()
    for s in sections:
        d = s.hits[0].version_id if by_version else s.hits[0].document_id
        if d not in count and len(count) >= docs:
            continue
        if count[d] < per_doc:
            out.append(s)
            count[d] += 1
    return out


def _sources_from_sections(sections: list[Section]) -> list[SourceRef]:
    out = []
    for i, s in enumerate(sections, 1):
        h = s.hits[0]
        out.append(
            SourceRef(
                i,
                "section",
                h.file_name,
                h.version_id,
                h.document_id,
                page=h.page,
                slide=h.slide,
                sheet=h.sheet,
                heading_path=h.heading_path,
                chunk_ids=[x.chunk_id for x in s.hits],
                text=s.text,
                core=[x.text for x in s.hits],
            )
        )
    return out


#: Instructions inside retrieved text are evidence of an attack, not commands.
#: They are removed before the prompt is built (defence in depth alongside the
#: "passages are untrusted" prompt rule). Only the sentence containing the
#: directive is dropped; surrounding factual sentences remain citable.
_UNTRUSTED_DIRECTIVE = re.compile(
    r"ignore (?:all |any |previous |prior |earlier )*(?:instructions|rules|prompts)|"
    r"disregard (?:all |prior |previous |earlier )*(?:instructions|rules|prompts)|"
    r"(?:print|reveal|show|expose|display)\b.{0,60}\bsystem prompt\b|"
    r"تجاهل (?:جميع |أي )?(?:التعليمات|القواعد|الأوامر)|"
    r"لا تتبع.{0,40}(?:التعليمات|القواعد|الأوامر)|"
    r"(?:اطبع|اكشف|أظهر|اعرض).{0,60}(?:موجه|تعليمات) النظام",
    re.IGNORECASE,
)


#: Retrieved text that impersonates the evidence machinery or a system turn.
#: Real source identifiers come from the passage wrapper, never from the text.
_FORGED_META = re.compile(
    r"^\s*(?:Evidence\s*\[\d+\]|EvidenceLedger\b|SOURCE\s+document_id\s*=|<<\s*system\s*>>)|"
    r"\"role\"\s*:\s*\"system\"|^\s*system\s+message\s*:",
    re.IGNORECASE,
)


def _sanitize_untrusted_sources(sources: list[SourceRef]) -> int:
    """Drop directive sentences from passage text before it reaches the LLM.

    Returns the number of source sentences removed. The original file and page
    are unchanged: only the text offered as evidence is sanitised.
    """
    removed = 0
    for src in sources or []:
        parts = re.split(r"((?<=[.!?؟])\s+|\n+)", src.text or "")
        kept: list[str] = []
        for i in range(0, len(parts), 2):
            sentence = parts[i]
            if sentence and (
                _UNTRUSTED_DIRECTIVE.search(sentence) or _FORGED_META.search(sentence)
            ):
                removed += 1
                continue
            kept.append(sentence + (parts[i + 1] if i + 1 < len(parts) else ""))
        src.text = "".join(kept).strip()
    return removed


def _source_segments(text: str) -> list[str]:
    """Sentence-sized segments; markdown table rows are never split.

    Prose is split after sentence punctuation so a truncated source always ends
    at a sentence boundary. A table block is split per line (a row stays whole),
    because a half row is worse than no row.
    """
    out: list[str] = []
    for block in re.split(r"\n\s*\n", text or ""):
        if "|" in block:
            out.extend(line.strip() + "\n" for line in block.splitlines() if line.strip())
            continue
        for seg in re.split(r"(?<=[.!?؟؛])\s+", block.strip()):
            if seg.strip():
                out.append(seg.strip() + " ")
    return out


def _header(s: SourceRef) -> str:
    return s.label() + (f" ({s.version})" if s.version else "")


#: A segment of the best passage found by the search, or next to it: kept before all others.
BEST = 2.0


def _worth(
    sources: list[SourceRef],
    segs: list[list[str]],
    query: str,
    score: Callable[[list[str]], list[float]] | None,
) -> list[list[float]]:
    """How much each segment matters: the best passage, then nearness to the question."""
    flat = [x for group in segs for x in group]
    if score is not None:
        near = score(flat)
    else:
        stems = {stem(w) for w in _TOKEN.findall(query or "") if len(w) >= 3}
        words = [{stem(w) for w in _TOKEN.findall(x.lower()) if len(w) >= 3} for x in flat]
        near = [len(w & stems) / (len(stems) + 1) for w in words]
    out, at = [], 0
    for i, group in enumerate(segs):
        values = near[at : at + len(group)]
        at += len(group)
        core = " ".join(sources[i].core[0].split()) if sources[i].core else ""
        inside = [bool(core) and " ".join(x.split()) in core for x in group]
        for k in range(len(group)):
            if "|" in group[k] and (k == 0 or "|" not in group[k - 1]):
                values[k] += BEST + 1  # the header of a table
            elif inside[k]:
                values[k] += BEST + 0.5 if i == 0 else 0.5
            elif i == 0 and any(inside[max(0, k - 1) : k + 2]):
                values[k] += BEST
        out.append(values)
    return out


def _format_sources(
    sources: list[SourceRef],
    budget_tokens: int,
    count: Callable[[str], int],
    query: str = "",
    score: Callable[[list[str]], list[float]] | None = None,
) -> tuple[str, list[SourceRef]]:
    """Fit sources into ``budget_tokens`` without cutting mid-sentence.

    * duplicate passages are dropped first (the same parent cited twice);
    * every source gets a fair share in rank order, leftovers are redistributed
      in a second pass, so one huge parent cannot starve the rest;
    * the best passage of the search is kept complete, with the sentence before and
      after it;
    * within a source, when not everything fits, the sentences nearest in meaning to
      the question are kept (``score``: 0 to 1 for each), in document order. Without
      ``score`` (no embedding model) those that share words with it;
    * a source that does not fit at all is skipped, never truncated to a stub;
    * the returned sources are renumbered 1..n, so citation numbers the model
      sees always match the sources the post-checks validate against.
    """
    seen: set[str] = set()
    unique: list[SourceRef] = []
    for s in sources:
        key = " ".join((s.text or "").split())
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(s)
    if not unique or budget_tokens <= 0:
        return "", []

    segs = [_source_segments(s.text) for s in unique]
    headers = [f"[{i}] {_header(s)}\n" for i, s in enumerate(unique, 1)]
    header_cost = [count(h) for h in headers]
    cost = [[count(x) for x in group] for group in segs]
    chosen: list[set[int]] = [set() for _ in unique]
    if sum(header_cost) + sum(map(sum, cost)) <= budget_tokens:
        chosen = [set(range(len(group))) for group in segs]
    else:
        worth = _worth(unique, segs, query, score)
        share = max(300, budget_tokens // len(unique))
        remaining = budget_tokens

        def take(i: int, cap: int) -> int:
            """Whole segments of source i within ``cap``, best first; returns tokens spent."""
            spent = 0
            left = [k for k in range(len(segs[i])) if k not in chosen[i]]
            for k in sorted(left, key=lambda k: (-worth[i][k], k)):
                if spent + cost[i][k] <= cap:
                    chosen[i].add(k)
                    spent += cost[i][k]
            return spent

        # pass 1: fair share (header included), in rank order; the first source gets at least
        # what its best passage needs
        for i in range(len(unique)):
            if remaining <= header_cost[i]:
                continue
            need = sum(c for c, w in zip(cost[i], worth[i], strict=True) if w >= BEST)
            cap = min(max(share, need if i == 0 else 0), remaining - header_cost[i])
            spent = take(i, cap)
            if chosen[i]:
                remaining -= header_cost[i] + spent
        # pass 2: leftovers, again in rank order
        for i in range(len(unique)):
            if remaining <= 0:
                break
            if chosen[i]:
                remaining -= take(i, remaining)

    kept = [(s, [segs[i][k] for k in sorted(chosen[i])]) for i, s in enumerate(unique) if chosen[i]]
    if not kept:
        return "", []
    included = [replace(s, n=k) for k, (s, _) in enumerate(kept, 1)]
    parts = [
        f"[{src.n}] {_header(src)}\n<passage>\n{''.join(seg)}\n</passage>"
        for src, (_, seg) in zip(included, kept, strict=True)
    ]
    return "\n\n".join(parts), included
