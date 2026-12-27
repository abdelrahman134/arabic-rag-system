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


def _format_sources(
    sources: list[SourceRef],
    budget_tokens: int,
    count: Callable[[str], int],
    query: str = "",
) -> tuple[str, list[SourceRef]]:
    """Fit sources into ``budget_tokens`` without cutting mid-sentence.

    * duplicate passages are dropped first (the same parent cited twice);
    * every source gets a fair share in rank order, leftovers are redistributed
      in a second pass, so one huge parent cannot starve the rest;
    * within a source, when not everything fits, the segments that share terms
      with the question are kept (in document order) instead of only the head -
      the answering sentence is often deep inside a long parent;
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

    q_stems = {stem(w) for w in _TOKEN.findall(query or "") if len(w) >= 3}
    segs = [_source_segments(s.text) for s in unique]
    headers = [f"[{i}] {_header(s)}\n" for i, s in enumerate(unique, 1)]
    header_cost = [count(h) for h in headers]
    share = max(300, budget_tokens // len(unique))
    pos = [0] * len(unique)
    chosen: list[set[int]] = [set() for _ in unique]
    remaining = budget_tokens

    def take(i: int, cap: int) -> int:
        """Choose whole segments of source i within ``cap``; returns tokens spent.

        Segments sharing terms with the question are preferred; ties and the rest
        keep document order. A table's first line (its header) is always kept.
        """
        cand = list(range(pos[i], len(segs[i])))
        if not cand:
            return 0

        def score(k: int) -> tuple[int, int]:
            toks = {stem(w) for w in _TOKEN.findall(segs[i][k].lower()) if len(w) >= 3}
            rel = len(toks & q_stems)
            if k == 0 and "|" in segs[i][k]:
                rel += 3  # table header
            return rel, -k

        spent = 0
        for k in sorted(cand, key=score, reverse=True):
            c = count(segs[i][k])
            if spent + c > cap:
                continue
            chosen[i].add(k)
            spent += c
        if chosen[i]:
            pos[i] = max(chosen[i]) + 1
        return spent

    # pass 1: fair share (header included), in rank order
    for i in range(len(unique)):
        if remaining <= header_cost[i]:
            continue
        cap = min(share, remaining - header_cost[i])
        spent = take(i, cap)
        if chosen[i]:
            remaining -= header_cost[i] + spent
    # pass 2: leftovers, again in rank order
    for i in range(len(unique)):
        if remaining <= 0:
            break
        spent = take(i, remaining)
        remaining -= spent

    kept = [(s, [segs[i][k] for k in sorted(chosen[i])]) for i, s in enumerate(unique) if chosen[i]]
    if not kept:
        return "", []
    included = [replace(s, n=k) for k, (s, _) in enumerate(kept, 1)]
    parts = [
        f"[{src.n}] {_header(src)}\n<passage>\n{''.join(seg)}\n</passage>"
        for src, (_, seg) in zip(included, kept, strict=True)
    ]
    return "\n\n".join(parts), included
