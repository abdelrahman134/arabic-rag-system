"""Build the follow-up and two-part sets: 26 plans per kind, in both languages.

    python -m eval.phase34.conversations      # writes conversations.yaml (frozen afterwards)

Written by hand before the code was measured on them; never used as examples.
``truth`` lists one entry per thing asked; an answer is right when every one is in it.
"""

from __future__ import annotations

import json
from pathlib import Path

# ---- follow-ups: (first en, first ar, then en, then ar, truths)
FOLLOW = [
    ("How far did CEDAR TRADER sail?", "كم المسافة التي أبحرتها CEDAR TRADER؟",
     "And what was its top speed?", "وما أقصى سرعة لها؟", [["max_speed", "CEDAR TRADER"]]),
    ("Average speed of GULF FALCON?", "متوسط سرعة GULF FALCON؟",
     "and GULF FALCONER?", "وGULF FALCONER؟", [["avg_speed", "GULF FALCONER"]]),
    ("Number of AIS reports for ZAYTUNA?", "عدد تقارير AIS للسفينة ZAYTUNA؟",
     "Where was it last seen?", "فين آخر مكان ظهرت فيه؟", [["last_position", "ZAYTUNA"]]),
    ("What is the longest silence of LINA MARINE?", "ما أطول فترة صمت للسفينة LINA MARINE؟",
     "How many gaps over 12 hours did it have?", "وكم فجوة أطول من 12 ساعة عندها؟",
     [["gap_count", "LINA MARINE", 12]]),
    ("Which flag does AMAL 17 sail under?", "تحت أي علم تبحر AMAL 17؟",
     "When was she built?", "وسنة بنائها؟", [["field", "AMAL 17", "built"]]),
    ("Give me the first position date of MERIDIAN LILY", "متى أول ظهور للسفينة MERIDIAN LILY؟",
     "And the last one?", "وآخر ظهور؟", [["last_time", "MERIDIAN LILY"]]),
    ("Events recorded for PEARL KARIM?", "كم حدثًا مسجلًا للسفينة PEARL KARIM؟",
     "How many of them are critical?", "كام واحد منهم حرج؟",
     [["events", {"vessel": "PEARL KARIM", "severity": "critical"}]]),
    ("On how many days was AMAL 7 seen?", "كام يوم ظهرت AMAL 7؟",
     "What distance did it cover?", "كم المسافة التي قطعتها؟", [["distance", "AMAL 7"]]),
    ("Top speed of NOUR ALBAHR?", "أقصى سرعة للسفينة NOUR ALBAHR؟",
     "Same for LINA MARINE please", "ونفس السؤال عن LINA MARINE", [["max_speed", "LINA MARINE"]]),
    ("How many ship sightings are there in Limassol?", "كم مشاهدة سفن في Limassol؟",
     "And in Souda Bay?", "وفي Souda Bay؟", [["sightings_count", {"place": "Souda Bay"}]]),
    ("How many vessel events are critical?", "كم عدد أحداث السفن الحرجة؟",
     "And how many are warnings?", "وكم عدد التحذيرات؟", [["events", {"severity": "warning"}]]),
    ("How many AIS fixes does GULF FALCON have in November 2026?",
     "كم نقطة AIS للسفينة GULF FALCON في نوفمبر 2026؟",
     "And CEDAR TRADER?", "وCEDAR TRADER؟", [["fix_count", "CEDAR TRADER", "2026-11"]]),
    ("Which vessel sailed the farthest?", "أي سفينة قطعت أطول مسافة؟",
     "What is its flag?", "ما علمها؟", [["of_top", "rank_distance", "flag"]]),
    ("Which vessel has the most AIS fixes?", "ما السفينة صاحبة أكبر عدد من نقاط AIS؟",
     "When was it built?", "متى بنيت؟", [["of_top", "rank_fixes", "built"]]),
]  # fmt: skip

# ---- two parts in one question: (en, ar, truths)
PARTS = [
    ("What is the top speed of CEDAR TRADER and how far did it travel?",
     "ما أقصى سرعة للسفينة CEDAR TRADER وكم المسافة التي قطعتها؟",
     [["max_speed", "CEDAR TRADER"], ["distance", "CEDAR TRADER"]]),
    ("How many AIS fixes does GULF FALCON have, and when was it last seen?",
     "كم نقطة AIS للسفينة GULF FALCON ومتى شوهدت آخر مرة؟",
     [["fix_count", "GULF FALCON"], ["last_time", "GULF FALCON"]]),
    ("Tell me the flag of ZAYTUNA and the year it was built.",
     "قل لي علم ZAYTUNA وسنة بنائها.",
     [["field", "ZAYTUNA", "flag"], ["field", "ZAYTUNA", "built"]]),
    ("Which vessel was the fastest, and what is its longest AIS gap?",
     "ما أسرع سفينة وما أطول انقطاع لها؟", [["of_top_value", "rank_max_speed", "longest_gap"]]),
    ("Which vessel sailed the farthest and what is its average speed?",
     "أي سفينة قطعت أطول مسافة وما متوسط سرعتها؟",
     [["of_top_value", "rank_distance", "avg_speed"]]),
    ("Average speed of LINA MARINE? Also the top speed of AMAL 17?",
     "متوسط سرعة LINA MARINE؟ وكمان أقصى سرعة AMAL 17؟",
     [["avg_speed", "LINA MARINE"], ["max_speed", "AMAL 17"]]),
    ("How many events does PEARL KARIM have and what is its longest silence?",
     "كم حدثًا للسفينة PEARL KARIM وما أطول فترة صمت لها؟",
     [["events", {"vessel": "PEARL KARIM"}], ["longest_gap", "PEARL KARIM"]]),
    ("On how many days was MERIDIAN LILY seen, and what distance did she cover?",
     "كام يوم ظهرت MERIDIAN LILY وقطعت مسافة قد إيه؟",
     [["active_days", "MERIDIAN LILY"], ["distance", "MERIDIAN LILY"]]),
    ("How many gaps over 12 hours does AMAL 7 have and how many AIS fixes in total?",
     "كم فجوة أطول من 12 ساعة للسفينة AMAL 7 وكم عدد نقاط AIS لها إجمالًا؟",
     [["gap_count", "AMAL 7", 12], ["fix_count", "AMAL 7"]]),
    ("How many critical vessel events are there, and how many sightings in Limassol?",
     "كم حدثًا حرجًا للسفن وكم مشاهدة في Limassol؟",
     [["events", {"severity": "critical"}], ["sightings_count", {"place": "Limassol"}]]),
    ("Which vessel has the most events, and under which flag does it sail?",
     "ما السفينة الأكثر أحداثًا وتحت أي علم تبحر؟", [["of_top", "rank_events", "flag"]]),
    ("What was CEDAR TRADER's highest speed, and on which date was it first seen?",
     "أعلى سرعة سجلتها CEDAR TRADER وأول تاريخ ظهرت فيه؟",
     [["max_speed", "CEDAR TRADER"], ["first_time", "CEDAR TRADER"]]),
]  # fmt: skip


def main() -> None:
    """Write both kinds."""
    rows = []
    for i, (fe, fa, te, ta, truth) in enumerate(FOLLOW):
        for lang, first, then in (("en", fe, te), ("ar", fa, ta)):
            rows.append({"id": f"t{i:02d}", "kind": "followup", "lang": lang, "first": first,
                         "then": then, "truth": truth})  # fmt: skip
    for i, (en, ar, truth) in enumerate(PARTS):
        for lang, q in (("en", en), ("ar", ar)):
            rows.append({"id": f"p{i:02d}", "kind": "parts", "lang": lang, "first": q,
                         "truth": truth})  # fmt: skip
    head = "# Follow-ups and two-part questions. Arabic not yet reviewed by a native speaker.\n"
    out = head + "".join("- " + json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    Path(__file__).with_name("conversations.yaml").write_text(out, encoding="utf-8")
    print(len(rows))


if __name__ == "__main__":
    main()
