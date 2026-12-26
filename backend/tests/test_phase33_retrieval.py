"""Finding D: Arabic word forms, and exact names and codes staying exact."""

from __future__ import annotations

import pytest

from app.core.arabic import light_stem, normalize_arabic
from app.retrieval.sparse import document_vector, query_vector, token_id


def stem(word: str) -> str:
    return light_stem(normalize_arabic(word))


@pytest.mark.parametrize(
    "forms",
    [
        ("الإجازة", "إجازة", "والإجازة", "للإجازة", "بالإجازة", "إجازات", "الإجازات"),
        ("المسؤول", "مسؤول", "مسوول"),
        ("المركبات", "مركبة", "للمركبات"),
        ("الموظفين", "موظف", "الموظفون", "وموظف"),
    ],
)
def test_word_forms_share_one_stem(forms: tuple[str, ...]) -> None:
    assert len({stem(f) for f in forms}) == 1, [stem(f) for f in forms]


@pytest.mark.parametrize("word", ["C-2026-118", "P-104", "Falcon", "2026", "شركة"])
def test_exact_tokens_are_always_kept(word: str) -> None:
    plain = set(query_vector(word)[0])
    assert plain <= set(query_vector(word, stems=True)[0])
    assert plain <= set(document_vector(word, 10, stems=True)[0])


def test_latin_and_numbers_get_no_extra_terms() -> None:
    assert query_vector("Falcon P-104", stems=True) == query_vector("Falcon P-104")


def test_stems_do_not_collide_with_exact_words() -> None:
    assert token_id("~" + stem("الإجازة")) != token_id(stem("الإجازة"))


def test_short_words_are_not_cut_to_nothing() -> None:
    for w in ("ولد", "بحر", "كل", "في", "وفد", "لجنة"):
        assert len(stem(w)) >= min(3, len(normalize_arabic(w)))


@pytest.mark.parametrize(
    ("query", "translation", "target", "want", "note"),
    [
        ("ما حد الشراء في PO-118 لعام ٢٠٢٦؟", "purchase limit", "en",
         "purchase limit 118 2026 PO-118", "weak"),
        ("What is the VAT rate in 2026?", "ما نسبة ضريبة القيمة المضافة في ٢٠٢٦؟", "ar",
         "ما نسبة ضريبة القيمة المضافة في ٢٠٢٦؟", ""),
        ("ما مدة الإجازة؟", "ما مدة الإجازة السنوية؟", "en", None, "ignored"),
        ("كم حد العهدة؟", "What is the custody limit?", "en",
         "What is the custody limit? petty cash", "glossary"),
    ],
)  # fmt: skip
def test_translated_query_keeps_exact_terms(
    query: str, translation: str, target: str, want: str | None, note: str
) -> None:
    from app.retrieval.translation import check_translation

    got, notes = check_translation(query, translation, target, {"العهدة": "petty cash"})
    assert (sorted(got.split()) if got else got) == (sorted(want.split()) if want else want)
    assert note in " ".join(notes)
