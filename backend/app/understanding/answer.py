"""Word an :class:`~app.understanding.execute.Outcome`: one direct sentence, a small table when
there are several values, one short coverage note. Both languages; stored codes get readable
labels; vessel names and identifiers stay exactly as stored.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.ssb.identity import imo_check_digit
from app.understanding.entities import Identity
from app.understanding.execute import DEFAULT_GAP_HOURS, LIST_LIMIT, Outcome, names_only
from app.understanding.layer import DATASETS, METRICS, UNITS, value_label
from app.understanding.meaning import Meaning
from app.understanding.relations import RELATION_FIELDS, RELATIONS
from app.understanding.store import Store, q

SHIPS_SHOWN = 20  # names of a list of ships in the text; the export has all of them
#: sentence, column heads, rows, caution
_Table = tuple[str, list[str], list[list[str]], str]

DECIMALS = 2  # one display precision for every computed quantity (D-33-2)
_AGG_LABEL = {
    "min": ("lowest", "أدنى"),
    "max": ("highest", "أعلى"),
    "avg": ("average", "متوسط"),
    "median": ("median", "وسيط"),
    "sum": ("total", "مجموع"),
}
_GAP_AGG = {
    "min": ("shortest", "أقصر"),
    "max": ("longest", "أطول"),
    "avg": ("average", "متوسط"),
    "median": ("median", "وسيط"),
    "sum": ("total", "مجموع"),
}
#: singular after 11-99 takes the accusative (36 حدثًا)
_TAMYIZ = {"حدث": "حدثًا"}
#: two of them, as subject and after a preposition
_DUAL = {
    "نقطة AIS": ("نقطتا AIS", "نقطتي AIS"),
    "سفينة متتبعة": ("سفينتان متتبعتان", "سفينتين متتبعتين"),
    "حدث": ("حدثان", "حدثين"),
    "سفينة أخرى في المنطقة": ("سفينتان أخريان في المنطقة", "سفينتين أخريين في المنطقة"),
    "جهة اتصال عسكرية": ("جهتا اتصال عسكريتان", "جهتي اتصال عسكريتين"),
    "مشاهدة": ("مشاهدتان", "مشاهدتين"),
    "سجل فحص": ("سجلا فحص", "سجلي فحص"),
    "سفينة مختلفة": ("سفينتان مختلفتان", "سفينتين مختلفتين"),
}
#: "10 different flags" (the other columns are called by their name)
_MANY = {
    "flag": ("flags", "أعلام"),
    "ship_type": ("ship types", "أنواع سفن"),
    "vessel_type": ("vessel types", "أنواع سفن"),
    "destination": ("destinations", "وجهات"),
    "dest_port": ("destination ports", "موانئ وجهة"),
    "origin": ("origin ports", "موانئ انطلاق"),
    "navy": ("navies", "بحريات"),
    "place": ("places", "أماكن"),
    "kind": ("event types", "أنواع أحداث"),
    "severity": ("severity levels", "مستويات خطورة"),
    "confidence": ("confidence levels", "درجات ثقة"),
    "class": ("classes", "تصنيفات"),
    "theater": ("theatres", "مسارح عمليات"),
}
_OP = {
    ">": ("more than", "أكثر من"),
    ">=": ("at least", "على الأقل"),
    "<": ("fewer than", "أقل من"),
    "<=": ("at most", "على الأكثر"),
    "=": ("exactly", "بالضبط"),
}
_GROUP = {
    "vessel": ("Vessel", "السفينة"),
    "day": ("Day", "اليوم"),
    "month": ("Month", "الشهر"),
}


WHICH_VESSEL = {
    "en": "Which vessel do you mean? Please give its name, MMSI or IMO number.",
    "ar": "أي سفينة تقصد؟ اذكر اسمها أو رقم MMSI أو رقم IMO من فضلك.",
}


def number(v: Any) -> str:
    """1,454 / 10.88: thousands separators, integers without decimals."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return str(v)
    if isinstance(v, int) or float(v).is_integer():
        return f"{int(v):,}"
    return f"{v:,.{DECIMALS}f}"


def when(v: Any) -> str:
    return v.strftime("%Y-%m-%d %H:%M UTC") if isinstance(v, datetime) else str(v)


_DAY = {
    "today": ("today", "اليوم"),
    "yesterday": ("yesterday", "أمس"),
    "since_yesterday": ("since yesterday", "منذ أمس"),
    "this_month": ("this month", "هذا الشهر"),
    "this_year": ("this year", "هذا العام"),
}


def _ships_ar(n: int) -> str:
    return {1: "سفينة واحدة", 2: "سفينتان"}.get(n, f"{n:,} {'سفن' if n <= 10 else 'سفينة'}")


class Writer:
    """Words one outcome in one language."""

    def __init__(self, out: Outcome, store: Store, lang: str) -> None:
        self.o, self.m, self.store = out, out.meaning, store
        self.ar = lang == "ar"
        self.lang = lang
        self.d = DATASETS[self.m.dataset or "positions"]

    def t(self, en: str, ar: str) -> str:
        return ar if self.ar else en

    # ---------------------------------------------------------------- pieces
    def vessel(self, i: Identity) -> str:
        if i.name and i.mmsi:
            return f"{i.name} (MMSI {i.mmsi})"
        return i.label

    def who(self, key: Any) -> str:
        """A group key (MMSI or stored name) as a reader-facing vessel."""
        hits = self.store.index.by_id.get(str(key), [])
        named = [h for h in hits if h.name]
        mine = [h for h in named if self.d.name in h.datasets or "tracked" in h.datasets]
        if mine or named:
            return self.vessel((mine or named)[0])
        return f"MMSI {key}" if str(key).isdigit() else str(key)

    def vessels(self) -> str:
        return self.t(" and ", " و").join(self.vessel(v) for v in self.o.vessels)

    def rows_word(self, n: int, d: Any = None) -> str:
        one, many = (d or self.d).row_ar if self.ar else (d or self.d).row_en
        if self.ar:
            return many if 3 <= n % 100 <= 10 else _TAMYIZ.get(one, one) if n > 10 else one
        return one if n == 1 else many

    def many(self, n: int, after: bool = False) -> str:
        """ "5 tracked vessels"; two of them have a form of their own in Arabic."""
        word = self.rows_word(n)
        if self.ar and n == 2 and word in _DUAL:
            return _DUAL[word][int(after)]
        return f"{number(n)} {word}"

    def count(self, n: int) -> str:
        """An Arabic count: the figure stays visible, the noun has its own form for two."""
        return f"العدد 2 ({self.many(2)})" if n == 2 else f"العدد {self.many(n)}"

    def metric(self) -> str:
        name = self.m.metric or "records"
        if self.m.agg == "different":
            many = _MANY.get(name) or (f"values of {name}", f"قيم {name}")
            return self.t(f"number of different {many[0]}", f"عدد {many[1]} مختلفة")
        if name in self.d.fields and name not in ("speed",):
            f = self.d.fields[name]
            return f.ar if self.ar else f.en
        if name == "records":
            return self.t(f"number of {self.d.row_en[1]}", f"عدد {self.d.row_ar[1]}")
        base = METRICS.get(name, (name, name))
        return base[1 if self.ar else 0]

    def unit(self) -> str:
        name = self.m.metric or ""
        u = {"distance": "km", "gap": "hours", "speed": "knots"}.get(name)
        if name == "gap" and self.m.agg == "count":
            u = ""
        if u is None and name in self.d.fields:
            u = self.d.fields[name].unit
        return UNITS.get(u or "", ("", ""))[1 if self.ar else 0]

    def amount(self, v: Any) -> str:
        if isinstance(v, datetime):
            return when(v)
        if self.m.metric == "built":
            return str(v)
        text = number(v)
        u = self.unit()
        if self.m.metric == "distance":  # ships are also measured in nautical miles
            u += self.t(
                f" ({number(v / 1.852)} nautical miles)", f" ({number(v / 1.852)} ميل بحري)"
            )
        return f"{text} {u}".strip()

    def filters(self) -> list[str]:
        out = []
        for c in self.m.filters:
            if c.field in RELATION_FIELDS:
                continue  # stated by the relation itself
            if c.field == "gap_hours":
                op = {
                    ">": ("longer than", "أطول من"),
                    ">=": ("at least", "لا تقل عن"),
                    "<": ("shorter than", "أقصر من"),
                    "<=": ("at most", "لا تزيد على"),
                    "=": ("of", "مدتها"),
                    "!=": ("not", "ليست"),
                }[c.op]
                out.append(self.t(f"{op[0]} {c.value} hours", f"{op[1]} {c.value} ساعة"))
                continue
            if c.op == "!=" and c.field in ("mmsi", "imo", "name", "ship"):
                out.append(self.t(f"without {c.value}", f"باستثناء {c.value}"))
                continue
            f = self.d.fields.get(c.field)
            if f is None:
                continue
            label = f.ar if self.ar else f.en
            if f.type == "flag":
                yes = c.value in ("1", "yes")
                neg = (not yes) != (c.op == "!=")
                out.append((self.t("not ", "ليست ") if neg else "") + label)
            else:
                v = value_label(self.d.name, c.field, c.value, self.lang)
                if c.op == "!=":
                    out.append(self.t(f"{label}: not {v}", f"{label}: ليس {v}"))
                    continue
                sep = ": " if c.op == "=" else f" {c.op} "
                out.append(f"{label}{sep}{v}")
        if self.m.having:
            h, op = self.m.having, _OP[self.m.having.op]
            n = number(h.value)
            after = h.op in (">=", "<=", "=")
            out.append(self.t(f"{op[0]} {n} each", f"{n} {op[1]}" if after else f"{op[1]} {n}"))
        return out

    def period(self) -> str:
        m = self.m
        if m.last_days:
            return self.t(
                f"in the last {m.last_days} days of the data",
                f"في آخر {m.last_days} أيام من البيانات",
            )
        if m.hours:
            since = when(self.store.until - timedelta(hours=m.hours)) if self.store.until else ""
            return self.t(
                f"in the last {m.hours} hours of the data (since {since})",
                f"في آخر {m.hours} ساعة من البيانات (منذ {since})",
            )
        if m.clock in _DAY and m.date_from:
            en, ar = _DAY[m.clock]
            days = m.date_from if m.date_from == m.date_to else f"{m.date_from} – {m.date_to}"
            return self.t(f"{en} ({days})", f"{ar} ({days})")
        if m.date_from and m.date_from == m.date_to:
            return self.t(f"on {m.date_from}", f"في {m.date_from}")
        if m.date_from and m.date_to:
            return self.t(f"from {m.date_from} to {m.date_to}", f"من {m.date_from} إلى {m.date_to}")
        if m.date_from:
            return self.t(f"since {m.date_from}", f"منذ {m.date_from}")
        if m.date_to:
            return self.t(f"until {m.date_to}", f"حتى {m.date_to}")
        return ""

    def scope(self) -> str:
        """`` for X, critical, on DATE``: every constraint that was applied."""
        parts = []
        if self.o.vessels:
            parts.append(
                self.t("for ", "للسفينة " if len(self.o.vessels) == 1 else "للسفن ")
                + self.vessels()
            )
        f = self.filters()
        if f:
            parts.append("(" + self.t(", ", "، ").join(f) + ")")
        p = self.period()
        if p:
            parts.append(p)
        return (" " + " ".join(parts)) if parts else ""

    def understood(self) -> str:
        """The question as the system understood it (shown above the answer)."""
        m = self.m
        agg = ""
        if m.agg in _AGG_LABEL and m.metric not in ("distance", "position", "time"):
            pair = (_GAP_AGG if m.metric == "gap" else _AGG_LABEL)[m.agg]
            agg = pair[1 if self.ar else 0] + " "
        if m.metric == "time" and m.agg in ("min", "max"):
            agg = self.t({"min": "first ", "max": "last "}[m.agg], "")
        name = self.metric()
        if m.metric == "gap" and m.agg == "count":
            name = self.t("number of AIS gaps", "عدد فجوات AIS")
        if m.metric == "time" and m.agg in ("min", "max") and self.ar:
            name = "أول ظهور" if m.agg == "min" else "آخر ظهور"
        s = self.with_agg(agg.strip(), name) if agg else name
        if m.group_by:
            s += self.t(f" per {self.group_label().lower()}", f" حسب {self.group_label()}")
        if m.record_id:
            s += f" {m.record_id}"
        return (s + self.scope()).strip()

    def with_agg(self, label: str, name: str) -> str:
        """ "highest speed" / "أعلى سرعة": Arabic superlatives take the indefinite noun."""
        if self.ar and self.m.agg in ("min", "max"):
            name = " ".join(w.removeprefix("ال") for w in name.split())
        return f"{label} {name}".strip()

    def group_label(self) -> str:
        g = self.m.group_by or ""
        if g in _GROUP:
            return _GROUP[g][1 if self.ar else 0]
        f = self.d.fields[g]
        return f.ar if self.ar else f.en[:1].upper() + f.en[1:]

    def group_value(self, v: Any) -> str:
        g = self.m.group_by or ""
        if g == "vessel":
            return self.who(v)
        if v is None:
            return self.t("not recorded", "غير مسجل")
        return v if g in ("day", "month") else value_label(self.d.name, g, v, self.lang)

    def note(self) -> str:
        """One coverage line for data with a clock."""
        c = self.o.coverage
        if (
            not c
            or not c.get("first")
            or self.m.metric in ("time", "details", *RELATIONS)
            or self.m.record_id
        ):
            return ""
        if self.d.name in ("tracked", "contacts", "military"):  # registers, not observations
            return ""
        a, b = c["first"].strftime("%Y-%m-%d"), c["last"].strftime("%Y-%m-%d")
        if self.o.rows and self.o.rows[0].get("value") == 0 and self.period():
            own = c.get("own") or {}
            if own.get("first"):
                a, b = own["first"].strftime("%Y-%m-%d"), own["last"].strftime("%Y-%m-%d")
            return self.t(f"The data covers {a} to {b}.", f"تغطي البيانات الفترة من {a} إلى {b}.")
        n = c["n"]
        what = self.rows_word(n)
        text = self.t(
            f"Based on {n:,} {what}, {a} to {b}.",
            f"استنادًا إلى {self.many(n, after=True)}، من {a} إلى {b}.",
        )
        quiet = [x for x in self.store.silences if x[1] > c["first"] and x[0] < c["last"]]
        if quiet and self.m.metric == "gap":
            hours = number(sum((y - x).total_seconds() for x, y in quiet) / 3600)
            text += self.t(
                f" Times without a report of any ship ({hours} hours in all) are missing data and "
                "are not counted as gaps.",
                f" الأوقات التي لا يوجد فيها بلاغ لأي سفينة ({hours} ساعة إجمالًا) هي بيانات "
                "ناقصة ولا تُحسب فجوات.",
            )
        return text

    def table(self, head: list[str], rows: list[list[str]]) -> str:
        line = "| " + " | ".join(head) + " |\n|" + "---|" * len(head)
        return line + "".join("\n| " + " | ".join(r) + " |" for r in rows)

    # ---------------------------------------------------------------- answers
    def text(self) -> str:
        head, body = getattr(self, "_" + self.o.status)()
        first = (
            f"{head} [1]" if self.o.status in ("ok", "not_recorded", "empty", "last_seen") else head
        )
        return "\n\n".join(
            x for x in (first, body, self.note() if self.o.status == "ok" else "") if x
        )

    def _unavailable(self) -> tuple[str, str]:
        name = (self.o.problem or ("", ""))[1]
        d = DATASETS.get(name)
        label = (d.ar if self.ar else d.en) if d else name
        return self.t(
            f"I can't answer this: the data on {label} is not available to you here.",
            f"لا يمكنني الإجابة: بيانات {label} غير متاحة لك هنا.",
        ), ""

    def _unknown_vessel(self) -> tuple[str, str]:
        name = (self.o.problem or ("", ""))[1]
        if name.isdigit() and not (len(name) == 7 and imo_check_digit(name)) and len(name) != 9:
            return self.t(
                f"{name} is not a valid vessel number: an MMSI has 9 digits and an IMO number has "
                "7 digits with a correct check digit.",
                f"{name} ليس رقم سفينة صالحًا: يتكون رقم MMSI من 9 أرقام، ورقم IMO من 7 أرقام "
                "مع رقم تحقق صحيح.",
            ), ""
        s = self.t(
            f"No vessel named or numbered “{name}” was found in the vessel data available to you.",
            f"لم أجد سفينة بالاسم أو الرقم «{name}» في بيانات السفن المتاحة لك.",
        )
        tables = [DATASETS[n] for n in DATASETS if n in self.store.datasets]
        s += " " + self.t(
            f"I checked these tables: {', '.join(d.row_en[1] for d in tables)}.",
            f"بحثت في هذه الجداول: {'، '.join(d.row_ar[1] for d in tables)}.",
        )
        if self.o.options:
            s += (
                " "
                + self.t("Did you mean: ", "هل تقصد: ")
                + self.t(", ", "، ").join(self.o.options)
                + self.t("?", "؟")
            )
        return s, ""

    def _ambiguous(self) -> tuple[str, str]:
        name = (self.o.problem or ("", ""))[1]
        n = len(self.o.vessels)
        head = self.t(
            f"“{name}” matches {n} different vessels. Which one do you mean?",
            f"«{name}» يطابق {n} سفن مختلفة. أي سفينة تقصد؟",
        )
        lines = []
        for v in self.o.vessels:
            extra = f", IMO {v.imo}" if v.imo else ""
            lines.append(f"- {v.label} (MMSI {v.mmsi}{extra})" if v.mmsi else f"- {v.label}")
        return head, "\n".join(lines)

    def _cannot(self) -> tuple[str, str]:
        kind, detail = self.o.problem or ("", "")
        label = self.d.ar if self.ar else self.d.en
        msg = {
            "value": (
                f"“{detail}” is not a value recorded in the data on {label}, so I did not "
                "guess an answer.",
                f"القيمة «{detail}» غير موجودة في بيانات {label}، لذلك لم أخمّن إجابة.",
            ),
            "vessel": (WHICH_VESSEL["en"], WHICH_VESSEL["ar"]),
            "area": (
                "Which place? Please give valid coordinates (latitude -90 to 90, longitude "
                "-180 to 180), for example 27.5, 33.0, and a radius in km.",
                "أي مكان تقصد؟ اذكر إحداثيات صحيحة (خط العرض من -90 إلى 90 وخط الطول من "
                "-180 إلى 180)، مثل 27.5, 33.0، ونصف القطر بالكيلومتر من فضلك.",
            ),
            "radius": (
                "Within how many kilometres of that point?",
                "ضمن كم كيلومترًا من هذه النقطة؟",
            ),
            "metric": (
                f"The data on {label} does not contain what you asked for.",
                f"بيانات {label} لا تتضمن ما سألت عنه.",
            ),
        }.get(
            kind,
            (
                f"I could not apply this condition to the data on {label}: {detail}. "
                "Please rephrase it or remove it.",
                f"لم أتمكن من تطبيق هذا الشرط على بيانات {label}: {detail}. أعد صياغته أو احذفه.",
            ),
        )
        body = ""
        if self.o.options:
            body = self.t("Recorded values: ", "القيم المسجلة: ") + self.t(", ", "، ").join(
                value_label(
                    self.d.name,
                    "flag"
                    if kind == "value" and all(len(x) == 2 and x.isupper() for x in self.o.options)
                    else "",
                    x,
                    self.lang,
                )
                for x in self.o.options
            )
        return self.t(*msg), body

    def _empty(self) -> tuple[str, str]:
        """Nothing matched: say which table was checked and which period it covers."""
        d = self.d
        if self.o.problem and self.o.problem[0] == "record":
            rid = self.o.problem[1]
            s = self.t(
                f"No record {rid} was found in the data available to you",
                f"لم أجد السجل {rid} في البيانات المتاحة لك",
            )
        else:
            s = self.t(
                f"There are no matching {d.row_en[1]}{self.scope()}",
                f"لا توجد {d.row_ar[1]} مطابقة{self.scope()}",
            )
        c = self.o.coverage or {}
        span = ""
        if c.get("first"):
            a, b = c["first"].strftime("%Y-%m-%d"), c["last"].strftime("%Y-%m-%d")
            span = self.t(f", which covers {a} to {b}", f"، وهو يغطي الفترة من {a} إلى {b}")
        own = c.get("own") or {}
        if own.get("first") and self.o.vessels:
            a, b = own["first"].strftime("%Y-%m-%d"), own["last"].strftime("%Y-%m-%d")
            span += self.t(
                f"; the data for {self.vessels()} covers {a} to {b}",
                f"؛ وبيانات {self.vessels()} تغطي من {a} إلى {b}",
            )
        n = self.store.rows(f"SELECT count(*) AS n FROM {q(d.name)}")[0]["n"]
        return self.t(
            f"{s}. I checked the {d.row_en[1]} table ({number(n)} rows{span}).",
            f"{s}. بحثت في جدول {d.row_ar[1]} ({number(n)} صفًا{span}).",
        ), ""

    def _last_seen(self) -> tuple[str, str]:
        """No AIS reports for the ship, but the area contacts have its last speed."""
        r, who = self.o.rows[0], self.vessels()
        v, at = self.amount(r["value"]), when(r["at"]) if r["at"] else ""
        fixes = DATASETS["positions"]
        return self.t(
            f"There are no {fixes.row_en[1]} for {who}, so I cannot give this from its track. "
            f"Its last observed speed is {v}{f' ({at})' if at else ''}, from {self.d.en}.",
            f"لا توجد {fixes.row_ar[1]} للسفينة {who}، ولذلك لا يمكن حساب ذلك من مسارها. "
            f"آخر سرعة مرصودة لها: {v}{f' ({at})' if at else ''}، والمصدر بيانات {self.d.ar}.",
        ), ""

    def _not_recorded(self) -> tuple[str, str]:
        who = self.vessels()
        return self.t(
            f"The {self.metric()} of {who} is not recorded."
            if who
            else f"The {self.metric()} is not recorded{self.scope()}.",
            f"{self.metric()} للسفينة {who} غير مسجل في البيانات."
            if who
            else f"{self.metric()} غير مسجل{self.scope()}.",
        ) + self.t(
            f" I checked the {self.d.row_en[1]} table.", f" بحثت في جدول {self.d.row_ar[1]}."
        ), ""

    def _ok(self) -> tuple[str, str]:
        m, rows = self.m, self.o.rows
        if m.metric in RELATIONS:
            return self._relation()
        r = rows[0]
        if m.record_id or m.metric == "details":
            return self._details()
        if m.metric == "movement":
            return self._movement()
        if m.metric == "position":
            return self._position()
        if m.metric == "gap" and "from" in r:
            return self._gap_list()
        if "first" in r and "last" in r:
            what = self.metric() if m.metric != "time" else ""
            if m.metric == "time":
                return self.t(
                    f"The {self.d.en} data{self.scope()} covers {when(r['first'])} to "
                    f"{when(r['last'])}.",
                    f"تغطي بيانات {self.d.ar}{self.scope()} الفترة من {when(r['first'])} إلى "
                    f"{when(r['last'])}.",
                ), ""
            return self.t(
                f"{what[:1].upper()}{what[1:]}{self.scope()}: {when(r['first'])} to "
                f"{when(r['last'])}.",
                f"{what}{self.scope()}: من {when(r['first'])} إلى {when(r['last'])}.",
            ), ""
        if "latest" in r:
            return self._speed_overview()
        if "value" not in r and not m.group_by:
            return self._records()
        if m.group_by or len(rows) > 1:
            return self._grouped()
        if (
            "vessel" in r
            and m.vessels
            and m.metric in self.d.fields
            and not isinstance(r["value"], datetime)
        ):
            v = (
                value_label(self.d.name, m.metric or "", r["value"], self.lang)
                if self.d.fields[m.metric or ""].type in ("text", "flag")
                else self.amount(r["value"])
            )
            who = self.o.vessels[0].label if m.metric == "mmsi" else self.vessels()
            return self.t(
                f"The {self.metric()} of {who} is {v}.", f"{self.metric()} للسفينة {who}: {v}."
            ), ""
        return self._single(r)

    def _single(self, r: dict[str, Any]) -> tuple[str, str]:
        m, v = self.m, r["value"]
        scope = self.scope()
        if isinstance(v, datetime):
            first = m.agg == "min"
            who = self.vessels() or (self.who(r["vessel"]) if r.get("vessel") else "")
            if m.metric != "time" and m.metric in self.d.fields:
                return self.t(
                    f"The {self.metric()} of {who} is {when(v)}.",
                    f"{self.metric()} للسفينة {who}: {when(v)}.",
                ), ""
            if self.d.name == "positions" or self.o.vessels:
                one = self.d.row_ar[0] if self.ar else self.d.row_en[0]
                extra = self.filters() + ([self.period()] if self.period() else [])
                tail = (" (" + self.t(", ", "، ").join(extra) + ")") if extra else ""
                return self.t(
                    f"The {'first' if first else 'last'} {one} of {who} was recorded at "
                    f"{when(v)}{tail}.",
                    f"{'أول' if first else 'آخر'} {one} للسفينة {who} كانت في {when(v)}{tail}.",
                ), ""
            return self.t(
                f"The {'first' if first else 'last'} {self.d.row_en[0]}{scope} was at {when(v)}.",
                f"{'أول' if first else 'آخر'} {self.d.row_ar[0]}{scope} في {when(v)}.",
            ), ""
        n = number(v)
        if m.metric == "records":
            return self.t(
                f"There {'is' if v == 1 else 'are'} {n} {self.rows_word(v)}{scope}.",
                f"{self.count(int(v))}{scope}.",
            ), ""
        if m.agg == "different":
            many = _MANY.get(m.metric or "") or (f"values of {m.metric}", f"قيم {m.metric}")
            return self.t(
                f"There are {n} different {many[0]}{scope} in the data on {self.d.en}.",
                f"{self.metric()}{scope} في بيانات {self.d.ar}: {n}.",
            ), ""
        if m.metric == "vessels":
            return self.t(
                f"There are {n} different vessels{scope} in the data on {self.d.en}.",
                (
                    f"العدد 2 ({_DUAL['سفينة مختلفة'][0]}){scope} "
                    if v == 2
                    else f"العدد {n} {'سفن' if 3 <= int(v) % 100 <= 10 else 'سفينة'} مختلفة{scope} "
                )
                + f"في بيانات {self.d.ar}.",
            ), ""
        if m.metric == "active_days":
            return self._days(int(v), scope), ""
        if m.metric == "distance":
            return self.t(
                f"The distance travelled{scope} is {self.amount(v)}, measured along the "
                "recorded positions.",
                f"المسافة المقطوعة{scope} هي {self.amount(v)}، مقيسة على المواقع المسجلة.",
            ), ""
        if m.metric == "gap" and m.agg == "count":
            base = (
                ""
                if any(c.field == "gap_hours" for c in m.filters)
                else self.t(
                    f" (longer than {DEFAULT_GAP_HOURS:g} hours)",
                    f" (أطول من {DEFAULT_GAP_HOURS:g} ساعات)",
                )
            )
            return self.t(
                f"There {'is' if v == 1 else 'are'} {n} AIS gap{'' if v == 1 else 's'}"
                f"{scope}{base}.",
                f"عدد فجوات AIS{scope}{base}: {n}.",
            ), ""
        label = (_GAP_AGG if m.metric == "gap" else _AGG_LABEL).get(m.agg or "avg", ("", ""))
        return self.t(
            f"The {label[0]} {self.metric()}{scope} is {self.amount(v)}.",
            f"{self.with_agg(label[1], self.metric())}{scope}: {self.amount(v)}.",
        ), ""

    def _days(self, n: int, scope: str) -> str:
        """ "AIS fixes were recorded on 5 different days for X"."""
        many = self.d.row_en[1]
        one = "يوم مختلف" if n < 3 or n > 10 else "أيام مختلفة"
        return self.t(
            f"{many[:1].upper()}{many[1:]} were recorded on {n} different "
            f"day{'' if n == 1 else 's'}{scope}.",
            f"سُجلت {self.d.row_ar[1]} في {n} {one}{scope}.",
        )

    def _value_head(self) -> str:
        m = self.m
        if m.metric == "gap":
            return (
                self.t("Number of gaps", "عدد الفجوات")
                if m.agg in ("count", "list", None)
                else (
                    self.t(
                        f"{_GAP_AGG[m.agg or 'max'][0].capitalize()} gap (hours)",
                        f"{_GAP_AGG[m.agg or 'max'][1]} فجوة (ساعة)",
                    )
                )
            )
        if m.metric in ("records", "vessels"):
            return self.t("Count", "العدد")
        name = self.metric()
        if m.metric == "speed" and m.agg in _AGG_LABEL:
            name = self.with_agg(_AGG_LABEL[m.agg][1 if self.ar else 0], name)
        u = self.unit()
        return (name[:1].upper() + name[1:]) + (f" ({u})" if u else "")

    def _more_ships(self) -> str:
        """Under a long list of ships: how many it has and where all of them are."""
        n, all_ = len(self.o.rows), len(self.o.rows) + self.o.truncated
        if n <= SHIPS_SHOWN:
            return ""
        return "\n\n" + self.t(
            f"These are the first {SHIPS_SHOWN} of {number(all_)}. “Export table (CSV)” saves "
            f"{'all of them' if n == all_ else f'the first {number(n)}'}.",
            f"هذه أول {SHIPS_SHOWN} من {number(all_)}. زر «تصدير الجدول (CSV)» يحفظ "
            f"{'القائمة كاملة' if n == all_ else f'أول {number(n)}'}.",
        )

    def _ship_names(self) -> tuple[str, str]:
        rows = self.o.rows
        n = len(rows) + self.o.truncated
        lines = "\n".join(f"- {self.who(r['vessel'])}" for r in rows[:SHIPS_SHOWN])
        return (
            f"{self.many(n)}{self.scope()}:",
            lines + self._more_ships(),
        )

    def _grouped(self) -> tuple[str, str]:
        m, rows = self.m, self.o.rows
        if names_only(m):
            return self._ship_names()
        if not m.group_by:
            m.group_by = "vessel"
        head = [self.group_label(), self._value_head()]
        longest = m.metric == "gap" and "longest" in rows[0]
        if longest:
            head.append(self.t("Longest gap (hours)", "أطول فجوة (ساعة)"))

        def cell(r: dict[str, Any]) -> list[str]:
            v = r["value"]
            text = (
                when(v) if isinstance(v, datetime) else str(v) if m.metric == "built" else number(v)
            )
            return [self.group_value(r.get(m.group_by or "", r.get("vessel"))), text] + (
                [number(r["longest"])] if longest else []
            )

        long_ = m.group_by == "vessel"
        table = self.table(head, [cell(r) for r in (rows[:SHIPS_SHOWN] if long_ else rows)])
        if long_:
            table += self._more_ships()
        elif self.o.truncated:
            table += "\n\n" + self.t(
                f"{self.o.truncated} more rows are not shown.",
                f"لم تُعرض {self.o.truncated} صفوف أخرى.",
            )
        top = rows[0]
        name = self.group_value(top.get(m.group_by or "", top.get("vessel")))
        value = self.amount(top["value"])
        saved, self.o.vessels = self.o.vessels, [] if m.compare else self.o.vessels
        scope = self.scope()
        self.o.vessels = saved
        what = self._value_head().split(" (")[0]
        what_en = what[:1].lower() + what[1:] if what[:3] != "AIS" else what
        if m.metric == "records":
            what = self.t(f"number of {self.d.row_en[1]}", f"عدد {self.d.row_ar[1]}")
            what_en = what
        if m.compare and len(rows) >= 2:
            ranked = sorted(rows, key=lambda r: r["value"], reverse=True)
            a, b = ranked[0], ranked[1]
            ka, kb = (self.group_value(r.get("vessel")) for r in (a, b))
            if a["value"] == b["value"]:
                return self.t(
                    f"{ka} and {kb} have the same {what_en}{scope}: {self.amount(a['value'])}.",
                    f"{ka} و{kb} متساويتان في {what}{scope}: {self.amount(a['value'])}.",
                ), ""
            s = self.t(
                f"{ka} has the higher {what_en}{scope}: {self.amount(a['value'])}, versus "
                f"{self.amount(b['value'])} for {kb}.",
                f"{ka} لديها القيمة الأعلى في {what}{scope}: {self.amount(a['value'])}، مقابل "
                f"{self.amount(b['value'])} للسفينة {kb}.",
            )
            if m.metric == "records" and not m.limit:
                both = number(sum(r["value"] for r in rows))
                s += self.t(f" Together: {both}.", f" المجموع: {both}.")
            if isinstance(a["value"], int | float):
                diff = self.amount(round(a["value"] - b["value"], 6))
                s += self.t(f" The difference is {diff}.", f" الفرق {diff}.")
            return s, table if len(rows) > 2 else ""
        if m.compare and len(self.o.vessels) > len(rows):
            pass  # one of the vessels has no value: the table shows which one has
        if m.group_by == "vessel" and m.limit == 1:
            super_en = "lowest" if m.order == "asc" else "highest"
            super_ar = "الأقل" if m.order == "asc" else "الأعلى"
            if m.metric == "built":
                super_en, super_ar = (
                    ("earliest", "الأقدم") if m.order == "asc" else ("latest", "الأحدث")
                )
            return self.t(
                f"{name} has the {super_en} {what_en}{scope}: {value}.",
                f"{name} هي {super_ar} في {what}{scope}: {value}.",
            ), ""
        n = len(rows)
        if m.group_by == "vessel":
            if m.metric == "gap" and m.agg == "count":
                total = n + self.o.truncated
                return self.t(
                    f"{total} vessels had AIS gaps{scope}.",
                    f"عدد السفن التي لديها فجوات AIS{scope}: {total}.",
                ), table
            if m.order and m.limit:
                return self.t(
                    f"Top {n} vessels by {what_en}{scope}:", f"أعلى {n} سفن من حيث {what}{scope}:"
                ), table
            total = n + self.o.truncated
            return self.t(
                f"{total} vessel{'' if total == 1 else 's'}, by {what_en}{scope}:",
                f"{_ships_ar(total)}، حسب {what}{scope}:",
            ), table
        if m.group_by == "day" and m.metric == "records" and not self.o.truncated and not m.limit:
            return self._days(n, scope), table  # "how many days" is answered as well
        g = self.group_label()
        if m.limit == 1 and m.group_by != "month":
            least = m.order == "asc"
            return self.t(
                f"{name} has the {'lowest' if least else 'highest'} {what_en}{scope}: {value}.",
                f"{what}{scope}: {'الأقل' if least else 'الأعلى'} {name} ({value}).",
            ), table if n > 1 else ""
        in_all = ("", "")
        if m.metric == "records" and n > 1 and not self.o.truncated and not m.limit:
            whole = number(sum(r["value"] for r in rows))
            in_all = (f" ({whole} in total)", f" (المجموع {whole})")
            many = _MANY.get(m.group_by or "")
            if many:  # "how many different destinations" is answered as well
                in_all = (
                    f" ({whole} in total, {n} different {many[0]})",
                    f" (المجموع {whole}، عدد {many[1]} مختلفة: {n})",
                )
        return self.t(
            f"{what[:1].upper() + what[1:]} by {g.lower()}{scope}{in_all[0]}:",
            f"{what} حسب {g}{scope}{in_all[1]}:",
        ), table

    def _gap_list(self) -> tuple[str, str]:
        rows = self.o.rows
        n = len(rows) + self.o.truncated
        base = (
            ""
            if any(c.field == "gap_hours" for c in self.m.filters)
            else self.t(
                f" longer than {DEFAULT_GAP_HOURS:g} hours", f" أطول من {DEFAULT_GAP_HOURS:g} ساعات"
            )
        )
        many = len({r["mmsi"] for r in rows}) > 1
        head = ([self.t("Vessel", "السفينة")] if many else []) + [
            self.t("From", "من"),
            self.t("To", "إلى"),
            self.t("Hours", "ساعات"),
        ]
        table = self.table(
            head,
            [
                ([self.who(r["mmsi"])] if many else [])
                + [when(r["from"]), when(r["to"]), number(r["gap_hours"])]
                for r in rows
            ],
        )
        cause = self.t(
            "A gap means no position was recorded; the data does not say why.",
            "الفجوة تعني عدم تسجيل موقع؛ ولا توضح البيانات السبب.",
        )
        return self.t(
            f"There {'is' if n == 1 else 'are'} {n} AIS gap{'' if n == 1 else 's'}{base}"
            f"{self.scope()}.",
            f"عدد فجوات AIS{base}{self.scope()}: {n}.",
        ), f"{table}\n\n{cause}"

    def _position(self) -> tuple[str, str]:
        first = self.m.agg == "min"
        if len(self.o.rows) == 1:
            r = self.o.rows[0]
            return self.t(
                f"The {'first' if first else 'last'} recorded position of {self.who(r['mmsi'])} is "
                f"{r['lat']:.4f}, {r['lon']:.4f} at {when(r['time'])}.",
                f"{'أول' if first else 'آخر'} موقع مسجل للسفينة {self.who(r['mmsi'])} هو "
                f"{r['lat']:.4f}, {r['lon']:.4f} في {when(r['time'])}.",
            ), ""
        head = [
            self.t("Vessel", "السفينة"),
            self.t("Latitude", "خط العرض"),
            self.t("Longitude", "خط الطول"),
            self.t("Time", "الوقت"),
        ]
        rows = [
            [self.who(r["mmsi"]), f"{r['lat']:.4f}", f"{r['lon']:.4f}", when(r["time"])]
            for r in self.o.rows
        ]
        return self.t(
            f"{'First' if first else 'Last'} recorded positions{self.scope()}:",
            f"{'أول' if first else 'آخر'} المواقع المسجلة{self.scope()}:",
        ), self.table(head, rows)

    def _movement(self) -> tuple[str, str]:
        def line(r: dict[str, Any]) -> str:
            n = r["records"]
            return self.t(
                f"{self.who(r['mmsi'])} was observed {n:,} times from {when(r['first'])} to "
                f"{when(r['last'])} on {r['active_days']} days, over "
                f"{number(r['distance'] or 0.0)} km; last position {r['lat']:.4f}, {r['lon']:.4f}.",
                f"رُصدت السفينة {self.who(r['mmsi'])} {n:,} مرة من {when(r['first'])} إلى "
                f"{when(r['last'])} خلال {r['active_days']} أيام، وقطعت "
                f"{number(r['distance'] or 0.0)} كم؛ وآخر موقع {r['lat']:.4f}, {r['lon']:.4f}.",
            )

        lines = [line(r) for r in self.o.rows]
        return lines[0], "\n\n".join(lines[1:])

    def _speed_overview(self) -> tuple[str, str]:
        k = UNITS["knots"][1 if self.ar else 0]
        lines = [
            self.t(
                f"The latest recorded speed of {self.who(r['mmsi'])} is {number(r['latest'])} {k}; "
                f"average {number(r['avg'])} {k}, highest {number(r['max'])} {k}.",
                f"آخر سرعة مسجلة للسفينة {self.who(r['mmsi'])} هي {number(r['latest'])} {k}؛ "
                f"والمتوسط {number(r['avg'])} {k}، والأعلى {number(r['max'])} {k}.",
            )
            for r in self.o.rows
            if r["n"]
        ]
        return (lines[0], "\n\n".join(lines[1:])) if lines else self._not_recorded()

    def _details(self) -> tuple[str, str]:
        def fields(r: dict[str, Any]) -> list[list[str]]:
            out = []
            for name, f in self.d.fields.items():
                v = r.get(name)
                if v is None or name in ("nav_status", "course"):
                    continue
                if f.type == "time":
                    text = when(v)
                elif f.type in ("text", "flag"):
                    text = value_label(self.d.name, name, v, self.lang)
                elif name in ("lat", "lon"):
                    text = f"{v:.4f}"
                else:
                    text = str(v) if name == "built" else number(v)
                    text = f"{text} {UNITS[f.unit][1 if self.ar else 0]}".strip()
                out.append([f.ar if self.ar else f.en[:1].upper() + f.en[1:], text])
            return out

        r = self.o.rows[0]
        who = r.get("name") or r.get("ship") or (self.who(r["mmsi"]) if r.get("mmsi") else "")
        if r.get("mmsi") and "MMSI" not in who:
            who = f"{who} (MMSI {r['mmsi']})".strip()
        cols = [self.t("Item", "البند"), self.t("Value", "القيمة")]
        if self.d.name == "events" and self.m.record_id:
            kind = value_label("events", "kind", r["kind"], self.lang)
            sev = value_label("events", "severity", r["severity"], self.lang)
            return self.t(
                f"{r['id']}: {kind}, severity {sev}, for {who} at {when(r['time'])}.",
                f"{r['id']}: {kind}، مستوى الخطورة {sev}، للسفينة {who} في {when(r['time'])}.",
            ), ""
        n = len(self.o.rows)
        ships = {(x.get("name") or x.get("ship"), x.get("mmsi")) for x in self.o.rows}
        if len(ships) > 1:
            return self._subjects(ships)
        one = self.d.row_ar[0] if self.ar else self.d.row_en[0]
        head = self.t(f"Recorded details of {who} ({one}):", f"البيانات المسجلة عن {who} ({one}):")
        if n > 1:
            head = self.t(
                f"{n} records{self.scope()}; the most recent:", f"{n} سجلات{self.scope()}؛ أحدثها:"
            )
        return head, self.table(cols, fields(r))

    def _records(self) -> tuple[str, str]:
        """The rows themselves: vessel, time and the texts recorded in them."""
        rows, total = self.o.rows, len(self.o.rows) + self.o.truncated
        shown = [
            n
            for n, f in self.d.fields.items()
            if f.type in ("text", "flag")
            and n not in ("id", "mmsi", "imo", "name", "ship", "nav_status", "callsign")
            and any(r.get(n) not in (None, "") for r in rows)
        ][:4]
        clock = self.d.time if self.d.time and self.d.time in rows[0] else None

        def line(r: dict[str, Any]) -> list[str]:
            who = (
                self.who(r["mmsi"]) if r.get("mmsi") else str(r.get("name") or r.get("ship") or "")
            )
            return (
                [who]
                + ([when(r[clock]) if r[clock] else ""] if clock else [])
                + [
                    value_label(self.d.name, n, r[n], self.lang)
                    if r.get(n) not in (None, "")
                    else ""
                    for n in shown
                ]
            )

        head = [self.t("Vessel", "السفينة")] + ([self.t("Time", "الوقت")] if clock else [])
        head += [
            f.ar if self.ar else f.en[:1].upper() + f.en[1:]
            for f in map(self.d.fields.get, shown)
            if f
        ]
        one = self.t(
            f"There {'is' if total == 1 else 'are'} {total} {self.rows_word(total)}{self.scope()}",
            f"{self.count(total)}{self.scope()}",
        )
        if self.m.limit:  # "the last 5 events": how many there are in all was not asked
            last = self.t("Most recent", "أحدث") if self.d.time else self.t("First", "أول")
            one = f"{last} {self.many(total)}{self.scope()}"
        if self.o.truncated:
            one += self.t(f"; the first {len(rows)}:", f"؛ أول {len(rows)}:")
        return one + ("" if self.o.truncated else ":"), self.table(head, [line(r) for r in rows])

    def _subjects(self, ships: set[tuple[Any, Any]]) -> tuple[str, str]:
        """Several vessels fit the conditions: name each one instead of showing one record."""
        rows = []
        for name, mmsi in sorted(ships, key=lambda x: (str(x[0]), str(x[1]))):
            mine = [
                x
                for x in self.o.rows
                if ((x.get("name") or x.get("ship")), x.get("mmsi")) == (name, mmsi)
            ]
            seen = max((x["time"] for x in mine if x.get("time")), default=None)
            rows.append(
                [str(name or "—"), str(mmsi or "—"), str(len(mine)), when(seen) if seen else "—"]
            )
        cols = self.t("Vessel|MMSI|Records|Most recent", "السفينة|MMSI|عدد السجلات|أحدث سجل").split(
            "|"
        )
        n = len(rows)
        return self.t(f"{n} vessels{self.scope()}:", f"عدد السفن{self.scope()}: {n}"), self.table(
            cols, rows[:LIST_LIMIT]
        ) + (
            self.t(f"\n\nThe first {LIST_LIMIT} are shown.", f"\n\nيظهر أول {LIST_LIMIT} فقط.")
            if n > LIST_LIMIT
            else ""
        )

    def _relation(self) -> tuple[str, str]:
        head, cols, rows, caution = getattr(self, "_rel_" + (self.m.metric or ""))()
        body = self.table(cols, rows[:LIST_LIMIT]) if rows else ""
        if len(rows) > LIST_LIMIT:
            body += self.t(
                f"\n\nThe first {LIST_LIMIT} are shown.", f"\n\nيظهر أول {LIST_LIMIT} فقط."
            )
        return head, "\n\n".join(x for x in (body, caution) if x)

    def _limits(self) -> str:
        km, mins = self.o.limits.get("radius_km"), self.o.limits.get("minutes")
        parts = []
        if km is not None:
            parts.append(self.t(f"within {number(km)} km", f"ضمن {number(km)} كم"))
        if mins is not None:
            parts.append(self.t(f"within {number(mins)} minutes", f"خلال {number(mins)} دقيقة"))
        return self.t(" and ", " و").join(parts)

    def _rel_nearby(self) -> _Table:
        rows, near = self.o.rows, self._limits()
        when_near = self.t("Time of closest point", "وقت أقرب نقطة")
        km = self.t("Closest distance (km)", "أقرب مسافة (كم)")
        fixes = self.t("Position pairs", "أزواج المواقع")
        caution = self.t(
            "Being close in time and place does not prove contact.",
            "التقارب في الزمان والمكان لا يثبت حدوث اتصال.",
        )
        if self.m.record_id:
            rid = self.m.record_id
            head = self.t(
                f"{len(rows)} vessels had positions {near} of {rid}{self.scope()}.",
                f"عدد السفن التي لها مواقع {near} من {rid}{self.scope()}: {len(rows)}.",
            )
            body = [[self.who(r["mmsi"]), number(r["km"]), when(r["time"])] for r in rows]
            return head, [self.t("Vessel", "السفينة"), km, when_near], body, ""
        head = self.t(
            f"{len(rows)} pairs of vessels were {near} of each other{self.scope()}.",
            f"عدد أزواج السفن المتقاربة {near}{self.scope()}: {len(rows)}.",
        )
        cols = [self.t("Vessels", "السفينتان"), km, when_near, fixes]
        body = [
            [
                f"{self.who(r['a_mmsi'])} / {self.who(r['b_mmsi'])}",
                number(r["km"]),
                when(r["time"]),
                number(r["pairs"]),
            ]
            for r in rows
        ]
        return head, cols, body, caution if rows else ""

    def _rel_in_area(self) -> _Table:
        rows, a = self.o.rows, self.m.area
        n = sum(r["n"] for r in rows)
        if len(a) == 2:
            km = number(self.o.limits["radius_km"])
            place = self.t(
                f"within {km} km of {a[0]:g}, {a[1]:g}", f"ضمن {km} كم من {a[0]:g}, {a[1]:g}"
            )
        else:
            box = f"{a[0]:g}, {a[1]:g} / {a[2]:g}, {a[3]:g}"
            place = self.t(f"in the box {box}", f"داخل المستطيل {box}")
        word = self.rows_word(n)
        ships = [r for r in rows if r["mmsi"] is not None]
        head = self.t(
            f"{number(n)} {word} {place}{self.scope()}", f"{number(n)} {word} {place}{self.scope()}"
        )
        if not self.d.vessel_id or not ships:
            return head + ".", [], [], ""
        head += self.t(f", from {len(ships)} vessels.", f"، لعدد {len(ships)} من السفن.")
        cols = [
            self.t("Vessel", "السفينة"),
            self.t("Count", "العدد"),
            self.t("First", "الأول"),
            self.t("Last", "الأخير"),
        ]
        return (
            head,
            cols,
            [
                [self.who(r["mmsi"]), number(r["n"]), when(r["first"]), when(r["last"])]
                for r in ships
            ],
            "",
        )

    def _rel_shared_names(self) -> _Table:
        rows = self.o.rows
        names = sum(r["shared"] == "name" for r in rows)
        nums = len(rows) - names
        head = self.t(
            f"{names} names are used with more than one MMSI, and {nums} MMSI numbers with more "
            f"than one name{self.scope()}.",
            f"أسماء مستخدمة مع أكثر من رقم MMSI: {names}، وأرقام MMSI مستخدمة مع أكثر من اسم: "
            f"{nums}{self.scope()}.",
        )
        cols = [self.t("Name or MMSI", "الاسم أو MMSI"), self.t("Appears with", "يظهر مع")]
        note = self.t(
            "The same name does not prove that it is the same vessel.",
            "تطابق الاسم لا يثبت أنها السفينة نفسها.",
        )
        return head, cols, [[r["value"], r["others"]] for r in rows], note if rows else ""

    def _rel_gap_cause(self) -> _Table:
        who, rows = self.vessels(), self.o.rows
        if not rows:
            return (
                self.t(
                    f"No AIS gap can be measured for {who}: there are fewer than two positions.",
                    f"لا يمكن قياس أي فجوة AIS للسفينة {who}: يوجد أقل من موقعين.",
                ),
                [],
                [],
                "",
            )
        r = rows[0]
        return (
            self.t(
                f"The data does not record why {who} was silent. Its longest gap was "
                f"{number(r['gap_hours'])} hours, {when(r['from'])} to {when(r['to'])}.",
                f"لا تسجل البيانات سبب انقطاع السفينة {who}. أطول فجوة كانت "
                f"{number(r['gap_hours'])} ساعة، من {when(r['from'])} إلى {when(r['to'])}.",
            ),
            [],
            [],
            self.t(
                "A gap can come from weak reception, equipment, or a transmitter switched off; "
                "the positions alone cannot tell which.",
                "قد تنتج الفجوة عن ضعف الاستقبال أو عطل في الجهاز أو إيقاف الإرسال، ولا يمكن تحديد "
                "السبب من المواقع وحدها.",
            ),
        )

    def _rel_around_events(self) -> _Table:
        rows = self.o.rows
        head = self.t(
            f"{len(rows)} events are recorded for {self.vessels()}. AIS fixes {self._limits()} "
            "before or after each:",
            f"عدد الأحداث المسجلة للسفينة {self.vessels()}: {len(rows)}. نقاط AIS {self._limits()} "
            "قبل كل حدث أو بعده:",
        )
        cols = [
            self.t("Event", "الحدث"),
            self.t("Time", "الوقت"),
            self.t("AIS fixes", "نقاط AIS"),
            self.t("Average speed (knots)", "متوسط السرعة (عقدة)"),
        ]
        body = [
            [
                value_label("events", "kind", r["kind"], self.lang),
                when(r["time"]),
                number(r["n"]),
                number(r["speed"]) if r["speed"] is not None else "—",
            ]
            for r in rows
        ]
        return head, cols, body, ""


def write(out: Outcome, store: Store, lang: str) -> str:
    """The answer text."""
    return Writer(out, store, lang).text()


def freshness(m: Meaning | None, store: Store, lang: str, late: bool = False) -> str:
    """How new the table that was used is. "Now" is never the clock of the computer but the
    newest position report, and is named when it is another time."""
    at, now = store.newest(m.dataset if m else None), store.until
    if at is None or now is None:
        return ""
    ar, shown = lang == "ar", [f"{t:%Y-%m-%d %H:%M} (UTC)" for t in (at, now)]
    out = f"البيانات حتى {shown[0]}" if ar else f"Data up to {shown[0]}"
    if m is not None and (m.clock or m.hours or m.last_days):
        if shown[0] == shown[1]:
            out += "، وهو ما يُحسب «الآن» و«اليوم»" if ar else ', which counts as "now" and "today"'
        else:
            out += (
                f". «الآن» و«اليوم» محسوبان من {shown[1]}"
                if ar
                else f'. "Now" and "today" count as {shown[1]}'
            )
    out += "."
    if store.detail_from and m is not None and m.dataset in (None, "positions"):
        since = f"{store.detail_from[:7]}-01"  # older reports were deleted by the retention period
        out += (
            f" التفاصيل الكاملة للمواقع محفوظة منذ {since} فقط، وما قبله ملخصات يومية."
            if ar
            else f" Position reports are kept in full since {since}; before that, only as daily"
            " summaries."
        )
    if late:
        out += (
            " تنبيه: البيانات أقدم مما يسمح به جدول الاستيراد، فقد تأخر وصول دفعة جديدة."
            if ar
            else " Warning: the data is older than the import schedule allows, a delivery is late."
        )
    return out


def understood(out: Outcome, store: Store, lang: str) -> str:
    """How the question was understood, in the user's language."""
    return Writer(out, store, lang).understood()


def describe(m: Meaning) -> dict[str, Any]:
    """Compact public form of a meaning (no internal SQL or ids)."""
    return m.model_dump(exclude_none=True, exclude_defaults=True)
