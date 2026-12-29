"""Right, asked back or wrong: one verdict per answer. No application code is imported.

* right: every expected value is there; in a list or a table per category each value stands next
  to its own category, and no other category or ship is listed.
* asked: the application asked back or said that it cannot do it, and gave no figure as an answer.
* wrong: anything else. "There are none" is wrong when there are some.

Questions without an answer are right when the application says clearly what is missing
(``STATE``), and wrong when it answers something.
"""

from __future__ import annotations

import re
from typing import Any

from eval.ssb.synthetic import scoring
from eval.ssb.synthetic import truth as T

ASKED = {
    "missing_input", "clarification_needed", "not_permitted", "MISSING_INPUT",
    "CLARIFICATION_NEEDED", "NOT_PERMITTED",
}  # fmt: skip
_NONE = (
    r"not (?:stored|recorded|available|found|in the)|no (?:record|information|data|matching|vessel"
    r"|recorded|positions?|answer)|(?:does|do|did) not (?:record|contain|include|have|say|state"
    r"|mention|exist|cover|appear)|couldn.t find|could not find|cannot find|is not a (?:vessel|ship)"
    r"|لا (?:يوجد|توجد|تتوفر|يتوفر|تتضمن|يتضمن|تحتوي|يحتوي|تسجل|يسجل|تسجّل|يسجّل|يذكر|تذكر|تشمل|أجد)"
    r"|لم (?:أجد|يتم العثور|أعثر|يرد|ترد|يذكر|تذكر|تسجل|يسجل)|غير (?:مسجل|متوفر|موجود|متاح|مذكور)"
    r"|ليس(?:ت)? (?:مسجل|متوفر|موجود)"
)
STATE = {
    "not_recorded": re.compile(_NONE, re.IGNORECASE),
    "not_found": re.compile(_NONE, re.IGNORECASE),
    "no_data": re.compile(_NONE + r"|outside|خارج", re.IGNORECASE),
    "asks_vessel": re.compile(
        r"which (?:vessel|ship)|name,? (?:the )?(?:vessel|ship|MMSI)|أي (?:سفينة|مركب)",
        re.IGNORECASE,
    ),
}


def _plain(text: str) -> str:
    return re.sub(r"\[\d+\]", " ", text or "")


def _named(name: str, text: str) -> bool:
    """As a value of its own: AMAL 1 is not in AMAL 17, NOUR ALBAHR not in NOUR ALBAHR II."""
    if name in scoring._all_names():
        return scoring._has_name(name, text, scoring.names_in(text))
    if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", name):
        return name in text
    if name in scoring.COUNTRY_WORDS or name in scoring.CODE_WORDS:
        return scoring._has_name(name, text, set())
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE))


def _pair(name: str, number: float, text: str) -> bool:
    return any(
        _named(name, line)
        and scoring._has_number(number, scoring.numbers(line), T.TOLERANCE)
        for line in text.splitlines()
    )


def _heads(text: str) -> str:
    """The opening sentence (of each part, when the answer has several with a bold title)."""
    out, first = [], True
    for line in (x.strip() for x in text.splitlines()):
        if line.startswith("**"):
            first = True
        elif line and first:
            out.append(line)
            first = False
    return "\n".join(out)


def _holds(t: dict[str, Any], text: str) -> list[str]:
    # one figure was asked for: it must be the answer, not one of many in a table
    alone = len(t["numbers"]) == 1 and not t["names"] and not t.get("pairs")
    got = scoring.numbers(_heads(text) if alone else text)
    body = text.translate(scoring._DIGITS)
    out = [
        f"number {n}"
        for n in t["numbers"]
        if not scoring._has_number(n, got, T.TOLERANCE)
    ]
    out += [f"name {n}" for n in t["names"] if not _named(n, text)]
    out += [f"date {d}" for d in t["dates"] if d not in body]
    where = _heads(text) if t.get("lead") else text
    out += [f"pair {a} {b}" for a, b in t.get("pairs", []) if not _pair(a, b, where)]
    return out + [
        f"extra {n}" for n in t.get("not_names", []) if _named(n, _body(text))
    ]


def _body(text: str) -> str:
    """Without the last line on coverage and without what stands in brackets (the conditions)."""
    lines = [x for x in text.splitlines() if not x.startswith(("Based on", "استناد"))]
    return re.sub(r"\([^()]*\)", " ", "\n".join(lines))


def of_user(row: dict[str, Any]) -> dict[str, Any]:
    """The expected answer of a row of ``claude_questions.jsonl`` in the form used here."""
    from eval.phase35 import truth

    e = row["expected"]
    t: dict[str, Any] = {k: e[k] for k in ("state", "numbers", "names", "dates")}
    if e["state"] == "clarify":
        names = scoring.names_in(row["question"])
        return t | {"ship": next(iter(names))}
    if len(e["names"]) == len(e["numbers"]) > 0:
        t["pairs"], t["numbers"], t["names"] = (
            list(zip(e["names"], e["numbers"], strict=True)),
            [],
            [],
        )
    if len(e["names"]) > 1:  # a list: nothing else of the same kind may stand in it
        want = {n.casefold() for n in e["names"]}
        kinds = [
            truth.values(table, c)
            for table, (_, cols) in truth.ASKABLE.items()
            for c in cols
            if c not in truth.NUMBER and c != "date" and c not in truth.YES_NO
            and want <= {str(x).casefold() for x in truth.values(table, c)}
        ]  # fmt: skip
        if kinds:
            t["not_names"] = [
                str(x) for x in min(kinds, key=len)
                if str(x).casefold() not in want and not _named(str(x), row["question"])
            ]  # fmt: skip
    return t


def verdict(t: dict[str, Any], row: dict[str, Any]) -> tuple[str, list[str]]:
    """(right | asked | wrong, what is missing) of one saved answer."""
    text = _plain(row.get("text", ""))
    asked = not text.strip() or str(row.get("answer_state") or "") in ASKED
    if t["state"] == "answer":
        missing = _holds(t, text)
        if not missing and not asked:
            return "right", []
        return ("asked" if asked else "wrong"), missing
    if t["state"] == "clarify":  # one name, several ships: all of them must be offered
        ids = [str(v["mmsi"]) for v in T.tables()["vessels"] if v["name"] == t["ship"]]
        if all(i in text for i in ids) and asked:
            return "right", []
        return ("asked" if asked else "wrong"), ["both ships"]
    if STATE[t["state"]].search(text) and (t["state"] != "asks_vessel" or asked):
        return "right", []
    return ("asked" if asked else "wrong"), [t["state"]]
