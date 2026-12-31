"""Score an answer text against a known answer; no application code is imported.

* ``correct``: every expected number, name, date and state is in the answer, and (rankings)
  no vessel that must not be listed is listed. A number printed with d decimals is right when
  it equals the truth to within the larger of half a unit of its last decimal and
  :data:`truth.TOLERANCE`; a fractional truth needs at least one printed decimal.
* ``direct``: ``correct`` and the asked value is in the first line, so a raw history dump
  that happens to contain the number is not a direct answer.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from functools import lru_cache
from typing import Any

from eval.stats import interval

from eval.ssb.synthetic import truth as T

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")

#: Accepted wordings of stored codes (reader-facing labels), independent of the app.
CODE_WORDS = {
    "ais_gap": ["ais gap", "فجوة ais", "انقطاع ais", "فجوة في إشارة ais"],
    "dest_changed": ["destination change", "تغيير الوجهة", "تغير الوجهة"],
    "eta_changed": ["eta change", "تغيير موعد الوصول", "تغير موعد الوصول"],
    "risk_alert": ["risk alert", "تنبيه مخاطر", "تنبيه خطر"],
    "position_jump": ["position jump", "قفزة في الموقع", "قفزة موقع"],
    "sanctions_hit": ["sanctions hit", "sanctions match", "تطابق عقوبات", "تطابق مع العقوبات"],
    "eez_enter": ["entered the eez", "eez entry", "دخول المنطقة الاقتصادية"],
    "warning": ["تحذير"],
    "critical": ["حرج"],
    "info": ["information", "معلومات", "معلوماتي"],
    "zombie": ["زومبي", "هوية ميتة"],
    "sanctioned": ["معاقب", "خاضع للعقوبات", "خاضعة للعقوبات"],
    "shadow": ["أسطول الظل", "ظل"],
}
#: Country names as an Arabic answer writes them (own list, not the one of the application).
COUNTRY_WORDS = {
    "Egypt": ["مصر"],
    "United Arab Emirates": ["الإمارات", "الامارات", "الإمارات العربية المتحدة", "UAE"],
    "Bahrain": ["البحرين"],
    "Saudi Arabia": ["السعودية", "المملكة العربية السعودية"],
    "Lebanon": ["لبنان"],
    "Panama": ["بنما", "باناما"],
    "Marshall Islands": ["جزر مارشال", "جزر المارشال"],
    "Tunisia": ["تونس"],
    "Liberia": ["ليبيريا"],
    "Malta": ["مالطا", "مالطة"],
    "Cyprus": ["قبرص"],
    "Cameroon": ["الكاميرون", "الكامرون"],
    "Turkey": ["تركيا", "Türkiye"],
    "India": ["الهند"],
    "Greece": ["اليونان"],
}
_NOT_FOUND = re.compile(
    r"not found|no vessel|couldn.t find|could not find|no match|does not (?:exist|appear)|"
    r"لم أجد|لم يتم العثور|لا توجد سفينة|غير موجود|لا يوجد",
    re.IGNORECASE,
)
ASKS_VESSEL = re.compile(r"which vessel do you mean|أي سفينة تقصد", re.IGNORECASE)
_NOT_RECORDED = re.compile(
    r"not recorded|no imo|is not available|has no|missing|غير مسجل|لا يوجد|غير متوفر|ليس مسجل",
    re.IGNORECASE,
)


def numbers(text: str) -> list[tuple[float, int]]:
    """(value, printed decimals) of every number in the text."""
    t = re.sub(r"\[\d+\]", " ", text.translate(_DIGITS))
    out = []
    for m in re.finditer(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", t):
        s = m.group(0).replace(",", "")
        out.append((float(s), len(s.partition(".")[2])))
    return out


def _has_number(want: float, got: Iterable[tuple[float, int]], tol: float) -> bool:
    fractional = abs(want - round(want)) > 1e-9
    for v, d in got:
        if fractional and d == 0:
            continue
        limit = max(tol, 0.5 * 10**-d + 1e-9) if fractional else 1e-6
        if abs(v - want) <= limit:
            return True
    return False


@lru_cache(maxsize=1)
def _all_names() -> list[str]:
    names = {v["name"] for v in T.tables()["vessels"]}
    return sorted(names, key=len, reverse=True)


def names_in(text: str) -> set[str]:
    """Fixture vessel names in the text, longest first (AMAL 17 never counts as AMAL 1)."""
    found = set()
    for n in _all_names():
        text, k = re.subn(rf"(?<![A-Z0-9]){re.escape(n)}(?![A-Z0-9])", "\u0000", text)
        if k:
            found.add(n)
    return found


def _has_name(name: str, text: str, found: set[str]) -> bool:
    if name in _all_names():
        if name in found:
            return True
        ids = [str(v["mmsi"]) for v in T.tables()["vessels"] if v["name"] == name]
        return any(i in text for i in ids)
    if name in COUNTRY_WORDS:  # as a word of its own: "المنطقة المصرية" does not name Egypt
        words = "|".join(map(re.escape, [name, *COUNTRY_WORDS[name]]))
        return bool(re.search(rf"(?<!\w)[وفبل]?(?:{words})(?!\w)", text, re.IGNORECASE))
    low = text.lower().replace("_", " ")
    options = [name, *CODE_WORDS.get(name, [])]
    return any(o.lower().replace("_", " ") in low for o in options)


def score(t: dict[str, Any], text: str, *, files: Iterable[str] = ()) -> dict[str, Any]:
    """``{correct, direct, missing}`` for one answer."""
    text = text or ""
    first = next((x for x in text.splitlines() if x.strip()), "")
    missing: list[str] = []
    state = t["state"]
    if state == "document":
        body = text.translate(_DIGITS).lower()
        for c in t["contains"]:
            if not any(
                re.search(rf"(?<!\d){re.escape(o.lower())}(?!\d)", body) for o in c.split("|")
            ):
                missing.append(f"text:{c}")
        if t["file"].rsplit("/", 1)[-1] not in {f.rsplit("/", 1)[-1] for f in files}:
            missing.append("source")
        return {"correct": not missing, "direct": not missing, "missing": missing}
    if state == "not_found":
        ok = bool(_NOT_FOUND.search(text))
        return {"correct": ok, "direct": ok, "missing": [] if ok else ["not-found statement"]}
    if state == "asks":
        ok = bool(ASKS_VESSEL.search(text))
        return {"correct": ok, "direct": ok, "missing": [] if ok else ["question back"]}
    if state == "not_recorded" and not _NOT_RECORDED.search(text):
        missing.append("not-recorded statement")
    tol = float(t.get("tolerance", T.TOLERANCE))
    got = numbers(text)
    missing += [f"number:{n}" for n in t["numbers"] if not _has_number(n, got, tol)]
    found = names_in(text)
    missing += [f"name:{n}" for n in t["names"] if not _has_name(n, text, found)]
    missing += [f"extra:{n}" for n in t.get("not_names", []) if n in found]
    body = text.translate(_DIGITS)
    missing += [f"date:{d}" for d in t["dates"] if "{:04d}-{:02d}-{:02d}".format(*d) not in body]
    if t.get("clock") and t["clock"] not in body:
        missing.append("clock")
    correct = not missing
    direct = correct
    if correct and len(t["numbers"]) == 1:
        direct = _has_number(t["numbers"][0], numbers(first), tol)
    elif correct and t.get("clock"):
        direct = t["clock"] in first.translate(_DIGITS)
    return {"correct": correct, "direct": direct, "missing": missing}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\[\d+\]", "", text)).strip().lower()


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-language metrics.

    * ``consistency``: mean over meanings of the share of wordings that got the most common
      answer for that meaning (stability; says nothing about correctness).
    * ``all_wordings_correct``: share of meanings answered correctly in every wording.
    * ``wrong_same_answer``: share of answers that are not direct-correct and are identical to
      the answer given to a question with another meaning.
    * ``false_not_found``: share of answerable questions answered "not found"/asked back.
    """
    out: dict[str, Any] = {}
    for lang in ("en", "ar"):
        rs = [r for r in rows if r["lang"] == lang]
        if not rs:
            continue
        by_text: dict[str, set[str]] = defaultdict(set)
        by_id: dict[str, list[bool]] = defaultdict(list)
        texts: dict[str, Counter[str]] = defaultdict(Counter)
        for r in rs:
            by_text[_norm(r["text"])].add(r["id"])
            by_id[r["id"]].append(r["correct"])
            texts[r["id"]][_norm(r["text"])] += 1
        answerable = [r for r in rs if r["state"] in ("answer", "document")]
        n = len(rs)
        ms = sorted(r["ms"] for r in rs)
        out[lang] = {
            "n": n,
            "correct": sum(r["correct"] for r in rs) / n,
            "direct": sum(r["direct"] for r in rs) / n,
            "consistency": sum(max(c.values()) / c.total() for c in texts.values()) / len(texts),
            "all_wordings_correct": sum(all(v) for v in by_id.values()) / len(by_id),
            "wrong_same_answer": sum(
                not r["direct"] and bool(_norm(r["text"])) and len(by_text[_norm(r["text"])]) > 1
                for r in rs
            )
            / n,
            "false_not_found": sum(bool(r.get("refused")) for r in answerable)
            / max(1, len(answerable)),
            "language_match": sum(r["answer_lang"] == lang for r in rs if r["text"])
            / max(1, sum(bool(r["text"]) for r in rs)),
            "median_ms": ms[n // 2],
            "correct_ci95": [
                round(x, 3) for x in interval((r["id"], r["correct"]) for r in rs)[1:]
            ],
        }
        if any("meaning_ok" in r for r in rs):
            m = [r["meaning_ok"] for r in rs if "meaning_ok" in r]
            out[lang]["meaning"] = sum(m) / len(m)
    if len(out) == 2:
        out["gap_points"] = round(100 * (out["en"]["correct"] - out["ar"]["correct"]), 1)
    return out
