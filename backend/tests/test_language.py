from __future__ import annotations

import pytest

from app.core.language import detect_language


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("كم عدد أيام الإجازة السنوية؟", "ar"),
        ("How many days of annual leave?", "en"),
        # Letter counting would say "en" (13 Latin vs 11 Arabic letters); words say "ar".
        ("ما موعد إطلاق Project Falcon؟", "ar"),
        ("What is رقم التحويلة for IT helpdesk?", "en"),
        ("ما هو PRC-07؟", "ar"),
        ("لمن تتبع إدارة HSE؟", "ar"),
    ],
)
def test_detect(text: str, expected: str) -> None:
    assert detect_language(text) == expected


@pytest.mark.parametrize("text", ["2026", "؟", "   ", "12/5"])
def test_no_letters_reuses_previous(text: str) -> None:
    assert detect_language(text, previous="en") == "en"
    assert detect_language(text) is None


@pytest.mark.parametrize("text", ["ok", "لا"])
def test_very_short_reuses_previous(text: str) -> None:
    assert detect_language(text, previous="ar") == "ar"
    assert detect_language(text, previous="en") == "en"


def test_presentation_forms_count_as_arabic() -> None:
    assert detect_language("ﺗﻌﻤﻴﻢ ﺑﺸﺄﻥ ﺳﺎﻋﺎﺕ ﺍﻟﻌﻤﻞ") == "ar"
