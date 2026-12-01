"""Answer grading shared by the offline evaluation (``eval/answer_eval.py``) and the admin
Evaluation page, so both report the same accuracy for the same answers.

* must-contain items: ``a|b`` alternatives; compared raw, §6-normalised and with thousands
  separators removed; number words count as digits (أربعة = 4, four = 4); an ID that the
  expected answer gives as ``ID (Name)`` is also satisfied by the name alone;
* numbers in an answer must appear in the sources it was given.
"""

from __future__ import annotations

import re

from app.core.arabic import normalize_arabic

NUM = re.compile(r"\d[\d,٬]*(?:\.\d+)?")
CITE = re.compile(r"\[\d+\]")


def _norm(text: str) -> str:
    t = normalize_arabic(text.lower())
    return re.sub(r"(?<=\d)[,٬](?=\d{3})", "", t)


# Number words that answers may use instead of digits (0-20 and tens). Compound numbers
# ("twenty-one", "واحد وعشرون") are not converted; they are rare in short answers.
_EN_UNITS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty"
)
_EN_TENS = "thirty forty fifty sixty seventy eighty ninety"
_NUMBER_WORDS: dict[str, str] = {w: str(i) for i, w in enumerate(_EN_UNITS.split())}
_NUMBER_WORDS |= {w: str(10 * i) for i, w in enumerate(_EN_TENS.split(), start=3)}
for _digit, _forms in {
    "0": "صفر",
    "1": "واحد واحدة",
    "2": "اثنان اثنين اثنتان اثنتين",
    "3": "ثلاث ثلاثة",
    "4": "أربع أربعة",
    "5": "خمس خمسة",
    "6": "ست ستة",
    "7": "سبع سبعة",
    "8": "ثمان ثماني ثمانية",
    "9": "تسع تسعة",
    "10": "عشر عشرة",
    "20": "عشرون عشرين",
    "30": "ثلاثون ثلاثين",
    "40": "أربعون أربعين",
    "50": "خمسون خمسين",
}.items():
    for _w in _forms.split():
        _NUMBER_WORDS[normalize_arabic(_w)] = _digit
_WORD = re.compile(r"[\w\u0600-\u06FF]+")
# "ID (Name)" in an expected answer: the name alone is an acceptable answer for the ID
_ID_NAME = re.compile(r"([A-Za-z]{1,5}-\d[\w-]*)\s*\(([^()]{3,80})\)")


def _digits_for_words(text: str) -> str:
    """Replace standalone number words (optionally with a و/ب/ل prefix) by digits."""

    def sub(m: re.Match[str]) -> str:
        w = m.group(0)
        if w in _NUMBER_WORDS:
            return _NUMBER_WORDS[w]
        if len(w) > 2 and w[0] in "وبل" and w[1:] in _NUMBER_WORDS:
            return _NUMBER_WORDS[w[1:]]
        return w

    return _WORD.sub(sub, text)


def contains(answer: str, item: str, expected_answer: str = "") -> bool:
    """One must-contain item in the answer.

    ``a|b`` items are alternatives. Number words count as their digits (أربعة = 4,
    four = 4). An ID that the expected answer gives as ``ID (Name)`` is also satisfied
    by the name alone.
    """
    a = _norm(answer)
    a_digits = _digits_for_words(a)
    alts = [x for x in item.split("|") if x]
    for code, name in _ID_NAME.findall(expected_answer):
        if any(_norm(code) == _norm(x) for x in alts):
            alts.append(name.strip())
    return any(
        alt in answer or _norm(alt) in a or _digits_for_words(_norm(alt)) in a_digits
        for alt in alts
    )


def numbers_supported(answer: str, sources_text: str) -> tuple[int, int]:
    """(numbers in the answer found in the sources, numbers in the answer)."""
    src = _norm(sources_text)
    nums = {_norm(n).rstrip(".,") for n in NUM.findall(CITE.sub(" ", answer))}
    nums = {n for n in nums if len(n.replace(".", "")) >= 2}  # ignore single digits
    return sum(n in src for n in nums), len(nums)
