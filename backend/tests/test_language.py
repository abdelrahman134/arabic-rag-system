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


# --- Mixed-script cases requested in the Phase 1 review --------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "ما هو موعد إطلاق نظام SAP S/4HANA؟",
        "متى يبدأ مشروع Project Falcon ERP؟",
        "ما قيمة العقد C-2026-118 مع Al-Mada Contracting؟",
        "هل النموذج PRC-07 مطلوب لطلبات IT procurement؟",
        "ما معنى KPI و SLA في التقرير؟",
        "كم عدد الـ findings في Internal Audit Summary 2025؟",
    ],
)
def test_arabic_question_with_english_names_and_codes(text: str) -> None:
    assert detect_language(text) == "ar"


@pytest.mark.parametrize(
    "text",
    [
        "Who is Noura Al-Qahtani, head of الموارد البشرية?",
        "What does the policy say about منصة نماء?",
        "When did شركة المدى للمقاولات sign contract C-2026-118?",
        "Where is مكتب الأمن located?",
        "Summarize the document titled التقرير السنوي 2025 please",
    ],
)
def test_english_question_with_arabic_names(text: str) -> None:
    assert detect_language(text) == "en"


@pytest.mark.parametrize("text", ["2026", "1,200", "٣٠", "15/03/2026", "4370.50", "%15", "#?"])
@pytest.mark.parametrize("previous", ["ar", "en"])
def test_numbers_only_follow_conversation(text: str, previous: str) -> None:
    assert detect_language(text, previous=previous) == previous


@pytest.mark.parametrize("text", ["ok", "OK", "لا", "نعم", "yes", "thx", "؟؟"])
def test_very_short_inputs(text: str) -> None:
    for previous in ("ar", "en"):
        result = detect_language(text, previous=previous)
        if len([c for c in text if c.isalpha()]) < 3:
            assert result == previous
        else:  # 3+ letters: decided by script ("نعم" -> ar, "yes"/"thx" -> en)
            assert result == ("ar" if "\u0600" <= text[0] <= "ۿ" else "en")


def test_tie_falls_back_to_previous() -> None:
    assert detect_language("مرحبا hello", previous="en") in ("ar", "en")  # letters decide
    assert detect_language("ab جد", previous="en") == "en"  # 1 word each, 2 letters each


@pytest.mark.parametrize(
    ("question", "lang"),
    [
        ("ما ملخص Information Security Policy Handbook 2024؟", "ar"),
        ("وفقًا للمصادر، ما هو annual leave in version 2 of the leave policy؟", "ar"),
        ("MMSI بتاع MSC LEA II؟", "ar"),
        ("What does سياسة الإجازات السنوية للموظفين say about sick leave?", "en"),
        ("speed of BLUE HERON", "en"),
    ],
)
def test_question_language_ignores_borrowed_names(question: str, lang: str) -> None:
    from app.core.language import question_language

    assert question_language(question) == lang


def test_short_reply_keeps_the_conversation_language() -> None:
    from app.core.language import question_language

    assert question_language("ok", "ar") == "ar"
