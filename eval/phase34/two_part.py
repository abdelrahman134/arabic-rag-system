"""Two questions in one, second set (the first one, in conversations.yaml, was seen).

    python -m eval.phase34.two_part      # writes two_part.yaml (frozen afterwards)

``dev`` was used while the splitting was built; ``new`` was written and frozen before the
splitting was measured on it. Arabic not yet reviewed by a native speaker.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

Plan = tuple[str, str, list[list[Any]]]
DEV: list[Plan] = [
    ("How many fixes does NOUR ALBAHR have, and what year was it built?",
     "كم نقطة AIS للسفينة NOUR ALBAHR وما سنة بنائها؟",
     [["fix_count", "NOUR ALBAHR"], ["field", "NOUR ALBAHR", "built"]]),
    ("When was DELTA QUEEN built? How many events does it have?",
     "متى بنيت DELTA QUEEN؟ وكم حدث عليها؟",
     [["field", "DELTA QUEEN", "built"], ["events", {"vessel": "DELTA QUEEN"}]]),
    ("Give me the top speed of ZAYTUNA and its longest silence.",
     "عايز أعرف أعلى سرعة ZAYTUNA وأطول فترة سكوت ليها",
     [["max_speed", "ZAYTUNA"], ["longest_gap", "ZAYTUNA"]]),
    ("How many sightings in Piraeus? And how many warning events?",
     "كام مشاهدة في Piraeus؟ وكام حدث بدرجة تحذير؟",
     [["sightings_count", {"place": "Piraeus"}], ["events", {"severity": "warning"}]]),
    ("Average speed of AMAL 17 plus the number of days it was active",
     "متوسط سرعة AMAL 17 وعدد أيام نشاطها",
     [["avg_speed", "AMAL 17"], ["active_days", "AMAL 17"]]),
    ("Compare the top speed of ZAYTUNA and AMAL 17",
     "قارن بين أعلى سرعة للسفينتين ZAYTUNA و AMAL 17",
     [["compare_max_speed", "ZAYTUNA", "AMAL 17"]]),
    ("Longest gap of PEARL KARIM and when it started",
     "أطول انقطاع للسفينة PEARL KARIM وتاريخه", [["longest_gap", "PEARL KARIM"]]),
    ("Which vessel has the most events, and how many?",
     "مين أكتر مركب عليها أحداث وعددهم كام؟", [["rank_events", 1]]),
]  # fmt: skip
NEW: list[Plan] = [
    ("Distance sailed by GULF FALCONER, and its deadweight tonnage?",
     "المسافة التي أبحرتها GULF FALCONER وحمولتها الساكنة؟",
     [["distance", "GULF FALCONER"], ["field", "GULF FALCONER", "dwt"]]),
    ("I need two things: AMAL 7's mean speed and its count of AIS positions.",
     "أحتاج شيئين: متوسط سرعة AMAL 7 وعدد مواقع AIS الخاصة بها.",
     [["avg_speed", "AMAL 7"], ["fix_count", "AMAL 7"]]),
    ("What year was CEDAR TRADER built, and when did we first pick it up?",
     "في أي سنة بنيت CEDAR TRADER ومتى رصدناها لأول مرة؟",
     [["field", "CEDAR TRADER", "built"], ["first_time", "CEDAR TRADER"]]),
    ("How often did MERIDIAN LILY go dark for more than 12 hours, and how fast did it go at most?",
     "كم مرة اختفت MERIDIAN LILY أكثر من 12 ساعة وكم بلغت أقصى سرعة لها؟",
     [["gap_count", "MERIDIAN LILY", 12], ["max_speed", "MERIDIAN LILY"]]),
    ("Total critical events? Total sightings at Souda Bay?",
     "إجمالي الأحداث الحرجة؟ وإجمالي المشاهدات في Souda Bay؟",
     [["events", {"severity": "critical"}], ["sightings_count", {"place": "Souda Bay"}]]),
    ("Which ship covered the most distance, and what year was it built?",
     "مين المركب اللي قطعت أكبر مسافة واتبنت سنة كام؟", [["of_top", "rank_distance", "built"]]),
    ("Name the vessel with the most fixes and tell me its top speed.",
     "ما السفينة صاحبة أكثر نقاط AIS؟ وما أقصى سرعة لها؟",
     [["of_top_value", "rank_fixes", "max_speed"]]),
    ("LINA MARINE: last seen when, and how far did it go in total?",
     "LINA MARINE: آخر ظهور ليها إمتى، ومشيت قد إيه في المجموع؟",
     [["last_time", "LINA MARINE"], ["distance", "LINA MARINE"]]),
    ("Mean speed of PEARL KARIM as well as the longest outage of GULF FALCON",
     "متوسط سرعة PEARL KARIM وكذلك أطول انقطاع للسفينة GULF FALCON",
     [["avg_speed", "PEARL KARIM"], ["longest_gap", "GULF FALCON"]]),
    ("How many days did NOUR ALBAHR show up, and how many events were logged for it?",
     "كم يومًا ظهرت NOUR ALBAHR وكم حدثًا سجل عليها؟",
     [["active_days", "NOUR ALBAHR"], ["events", {"vessel": "NOUR ALBAHR"}]]),
    # one lookup each: must not be harmed
    ("Which vessel moved fastest and what speed did it reach?",
     "أي سفينة كانت الأسرع وما السرعة التي بلغتها؟", [["rank_max_speed", 1]]),
    ("How far did CEDAR TRADER and GULF FALCON each travel?",
     "كم المسافة التي قطعتها كل من CEDAR TRADER و GULF FALCON؟",
     [["compare_distance", "CEDAR TRADER", "GULF FALCON"]]),
    ("What was the longest AIS silence of AMAL 7 and on which date did it begin?",
     "ما أطول صمت AIS للسفينة AMAL 7 وفي أي تاريخ بدأ؟", [["longest_gap", "AMAL 7"]]),
    ("Which tracked vessel is the oldest, and when was it built?",
     "ما أقدم سفينة متتبعة ومتى بنيت؟", [["tracked_extreme", "built", "min"]]),
    ("Where and when was GULF FALCONER last reported?",
     "أين ومتى كان آخر بلاغ عن GULF FALCONER؟", [["last_position", "GULF FALCONER"]]),
]  # fmt: skip


def main() -> None:
    """Write both parts."""
    rows = [
        {"id": f"{split[0]}{i:02d}", "split": split, "lang": lang, "q": q, "truth": truth}
        for split, plans in (("dev", DEV), ("new", NEW))
        for i, (en, ar, truth) in enumerate(plans)
        for lang, q in (("en", en), ("ar", ar))
    ]
    head = "# Two questions in one. Arabic not yet reviewed by a native speaker.\n"
    out = head + "".join("- " + json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    Path(__file__).with_name("two_part.yaml").write_text(out, encoding="utf-8")


if __name__ == "__main__":
    main()
