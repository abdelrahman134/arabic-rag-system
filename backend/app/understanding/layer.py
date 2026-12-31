"""Semantic layer: what the seven SSB tables contain, in words a person would use.

One description drives everything: the parser prompt (names and definitions), the compiler
(columns and types), value lookup (stored codes and their Arabic/English words) and the
answer (labels and units). Adding a column here makes it askable; nothing else decides what a
question means.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Field:
    """One askable column."""

    column: str
    type: str  # text | number | integer | time | flag
    en: str
    ar: str
    unit: str = ""  # knots | km | hours | t | m | gt | ""
    #: words people use for it (extra to en/ar), for the parser prompt and field lookup
    also: tuple[str, ...] = ()
    #: stored value -> (English label, Arabic label, other accepted words...)
    values: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: how the short yes/no check words it: "the EEZ" is enough, nobody has to say "Egypt's"
    asked: str = ""

    @property
    def question(self) -> str:
        return self.asked or self.en


@dataclass(frozen=True)
class Dataset:
    """One table."""

    name: str
    document_key: str
    en: str
    ar: str
    #: singular / plural of one row, for sentences
    row_en: tuple[str, str]
    row_ar: tuple[str, str]
    description: str
    fields: dict[str, Field]
    time: str | None = None  # default time field (semantic name)
    vessel_name: str | None = None
    vessel_id: str | None = "mmsi"
    #: what one row is and what it is not, in contrast to the other tables (for the model)
    definition: str = ""


SEVERITY = {
    "info": ("info", "معلومات", "information", "informational", "معلوماتي", "عادي"),
    "warning": ("warning", "تحذير", "warnings", "تحذيري", "تحذيرات", "تحذيرية"),
    "critical": ("critical", "حرج", "حرجة", "خطير", "خطيرة", "الحرجة"),
}
EVENT_KIND = {
    "ais_gap": ("AIS gap", "فجوة AIS", "signal loss", "انقطاع AIS", "انقطاع الإشارة"),
    "dest_changed": (
        "destination change",
        "تغيير الوجهة",
        "destination changed",
        "تغير الوجهة",
    ),
    "dest_egypt": ("new Egyptian destination", "وجهة جديدة في مصر"),
    "eta_changed": ("ETA change", "تغيير موعد الوصول", "arrival time changed", "تغير موعد الوصول"),
    "risk_alert": ("risk alert", "تنبيه مخاطر", "risk", "تنبيه خطر"),
    "position_jump": ("position jump", "قفزة في الموقع", "jump", "spoofing"),
    "sanctions_hit": ("sanctions hit", "تطابق عقوبات", "sanctions match", "عقوبات"),
    "eez_enter": (
        "entered the EEZ",
        "دخول المنطقة الاقتصادية",
        "EEZ entry",
        "دخول المنطقة الاقتصادية الخالصة",
    ),
    "eez_exit": ("left the EEZ", "الخروج من المنطقة الاقتصادية", "EEZ exit"),
    "canal_enter": ("entered the canal", "دخول القناة", "canal entry"),
    "canal_exit": ("left the canal", "الخروج من القناة", "canal exit"),
}
SCREENING_CLASS = {
    "sanctioned": ("sanctioned", "خاضع للعقوبات", "معاقب", "sanctions", "عقوبات"),
    "zombie": ("zombie", "زومبي", "zombie vessel", "dead identity"),
    "shadow": ("shadow", "أسطول الظل", "shadow fleet", "ظل"),
}
YES_NO = {"1": ("yes", "نعم", "true"), "0": ("no", "لا", "false")}

_ID = {
    "name": Field("name", "text", "name", "الاسم"),
    "mmsi": Field("mmsi", "text", "MMSI", "رقم MMSI"),
    "imo": Field("imo", "text", "IMO number", "رقم IMO"),
    "callsign": Field("callsign", "text", "call sign", "رمز النداء"),
}
_SHIP = {
    "ship_type": Field("ship_type", "text", "ship type", "نوع السفينة"),
    "flag": Field("flag", "text", "flag", "العلم", also=("flag state", "nationality", "جنسية")),
    "destination": Field("destination", "text", "destination", "الوجهة"),
    "eta": Field("eta", "time", "expected arrival (ETA)", "موعد الوصول المتوقع"),
    "built": Field("built", "integer", "year built", "سنة البناء"),
    "gt": Field("gt", "integer", "gross tonnage", "الحمولة الإجمالية", "gt"),
    "dwt": Field("dwt", "integer", "deadweight", "الحمولة الساكنة", "t"),
    "inside_eez": Field(
        "inside_eez",
        "flag",
        "inside Egypt's EEZ",
        "داخل المنطقة الاقتصادية المصرية",
        values=YES_NO,
        asked="inside the exclusive economic zone (EEZ)",
    ),
    "inside_canal": Field(
        "inside_canal",
        "flag",
        "inside the Suez Canal",
        "داخل قناة السويس",
        values=YES_NO,
        asked="inside the canal",
    ),
    "dest_is_egypt": Field(
        "dest_is_egypt", "flag", "bound for Egypt", "متجهة إلى مصر", values=YES_NO
    ),
    "dest_port": Field("dest_port_name", "text", "destination port", "ميناء الوجهة"),
}
_MOTION = {
    "speed": Field("sog", "number", "speed", "السرعة", "knots"),
    "course": Field("cog", "number", "course", "الاتجاه"),
    "nav_status": Field("nav_status", "integer", "navigation status", "حالة الملاحة"),
    "lat": Field("lat", "number", "latitude", "خط العرض"),
    "lon": Field("lon", "number", "longitude", "خط الطول"),
}

DATASETS: dict[str, Dataset] = {
    d.name: d
    for d in (
        Dataset(
            "positions",
            "ssb:table:fixes",
            "AIS positions",
            "مواقع AIS",
            ("AIS fix", "AIS fixes"),
            ("نقطة AIS", "نقاط AIS"),
            "AIS position reports (fixes, pings, signals) of vessels over time",
            {
                "mmsi": _ID["mmsi"],
                "time": Field("at", "time", "time", "الوقت"),
                **_MOTION,
                "source": Field("source", "text", "source", "المصدر"),
            },
            time="time",
            definition="AIS position reports (fixes, pings, signals) that our tracked ships sent "
            "over time: speed, place, movement, distance, gaps. One row is one report, "
            "not one ship",
        ),
        Dataset(
            "tracked",
            "ssb:table:tracked-vessels",
            "tracked vessels",
            "السفن المتتبعة",
            ("tracked vessel", "tracked vessels"),
            ("سفينة متتبعة", "سفن متتبعة"),
            "register of the vessels we track: identity, flag, build year, tonnage, destination",
            {
                **_ID,
                **_SHIP,
                **_MOTION,
                "origin": Field("origin_name", "text", "origin port", "ميناء الانطلاق"),
                "last_seen": Field("last_seen_at", "time", "last seen", "آخر ظهور"),
                "sanctions": Field("sanctions", "text", "sanctions", "العقوبات"),
                "risk": Field("risk", "text", "risk", "المخاطر"),
            },
            time="last_seen",
            vessel_name="name",
            definition="the register of the ships WE TRACK (our ships, tracked vessels, السفن "
            "المتتبعة): one row is one ship with flag, type, build year, tonnage, "
            "origin, destination. Used when a question about ships names no other "
            "table. Holds none of the other ships in the area",
        ),
        Dataset(
            "events",
            "ssb:table:vessel-events",
            "vessel events",
            "أحداث السفن",
            ("vessel event", "vessel events"),
            ("حدث", "أحداث"),
            "events and alerts raised for vessels, each with a kind and a severity",
            {
                "mmsi": _ID["mmsi"],
                "kind": Field("kind", "text", "event type", "نوع الحدث", values=EVENT_KIND),
                "severity": Field("severity", "text", "severity", "مستوى الخطورة", values=SEVERITY),
                "time": Field("occurred_at", "time", "time", "وقت الحدوث"),
                "lat": _MOTION["lat"],
                "lon": _MOTION["lon"],
            },
            time="time",
            definition="events and alerts raised for our tracked ships (AIS gap, destination "
            "change, risk alert, sanctions hit ...), each with a kind and a severity",
        ),
        Dataset(
            "contacts",
            "ssb:table:area-contacts",
            "the other ships in the area (area contacts)",
            "السفن الأخرى في المنطقة",
            ("other ship in the area", "other ships in the area"),
            ("سفينة أخرى في المنطقة", "سفن أخرى في المنطقة"),
            "area AIS contacts: other ships observed in the monitored area (not the tracked ones)",
            {
                **_ID,
                **_SHIP,
                **_MOTION,
                "length": Field("length", "number", "length", "الطول", "m"),
                "beam": Field("beam", "number", "beam", "العرض", "m"),
                "draught": Field("draught", "number", "draught", "الغاطس", "m"),
                "first_seen": Field("first_observed_at", "time", "first observed", "أول رصد"),
                "last_seen": Field("last_observed_at", "time", "last observed", "آخر رصد"),
                "observations": Field(
                    "observed_count", "integer", "times observed", "عدد مرات الرصد"
                ),
            },
            time="last_seen",
            vessel_name="name",
            definition="the OTHER ships in the monitored area, which we do NOT track (area "
            "contacts, other ships around, non-tracked ships, السفن الأخرى في المنطقة, "
            "غير المتتبعة): one row is one ship with flag, destination, size and how "
            "often it was observed",
        ),
        Dataset(
            "military",
            "ssb:table:ais-contacts",
            "military AIS contacts",
            "جهات اتصال AIS العسكرية",
            ("military AIS contact", "military AIS contacts"),
            ("جهة اتصال عسكرية", "جهات اتصال عسكرية"),
            "military / naval ships seen on AIS, with the navy they belong to",
            {
                **_ID,
                "ship_type": _SHIP["ship_type"],
                "navy": Field("navy", "text", "navy", "البحرية", also=("fleet", "أسطول")),
                "destination": _SHIP["destination"],
                **_MOTION,
                "reason": Field(
                    "military_reason", "text", "why it is military", "سبب التصنيف العسكري"
                ),
                "first_seen": Field("first_seen_at", "time", "first seen", "أول ظهور"),
                "last_seen": Field("updated_at", "time", "last update", "آخر تحديث"),
            },
            time="last_seen",
            vessel_name="name",
            definition="military AIS contacts: naval ships picked up by their AIS signal, with "
            "navy, speed and destination. Not reports of people who saw a ship",
        ),
        Dataset(
            "sightings",
            "ssb:table:ship-sightings",
            "ship sightings",
            "مشاهدات السفن",
            ("ship sighting", "ship sightings"),
            ("مشاهدة", "مشاهدات"),
            "reported sightings of (naval) ships at places, from posts and open sources",
            {
                "ship": Field("ship", "text", "ship", "السفينة"),
                "navy": Field("navy", "text", "navy", "البحرية", also=("fleet", "أسطول")),
                "place": Field("place", "text", "place", "المكان"),
                "theater": Field("theater", "text", "theatre", "مسرح العمليات"),
                "vessel_type": Field("vessel_type", "text", "vessel type", "نوع السفينة"),
                "hull": Field("hull", "text", "hull number", "رقم البدن"),
                "confidence": Field("confidence", "text", "confidence", "درجة الثقة"),
                "status": Field("status", "text", "status", "الحالة"),
                "kind": Field("kind", "text", "sighting type", "نوع المشاهدة"),
                "author": Field("author", "text", "source author", "الناشر"),
                "time": Field("seen_at", "time", "time seen", "وقت المشاهدة"),
                "lat": _MOTION["lat"],
                "lon": _MOTION["lon"],
            },
            time="time",
            vessel_name="ship",
            vessel_id=None,
            definition="reports that somebody SAW a naval ship (any warship, "
            "سفينة حربية, سفن حربية) at a "
            "place (sighted, spotted, شوهدت, مشاهدات): ship, navy, place, vessel type, "
            "confidence, date. Not AIS",
        ),
        Dataset(
            "screening",
            "ssb:table:screening-state",
            "screening records",
            "سجلات الفحص",
            ("screening record", "screening records"),
            ("سجل فحص", "سجلات فحص"),
            "sanctions/identity screening state per ship, with a class",
            {
                "mmsi": _ID["mmsi"],
                "class": Field("cls", "text", "class", "التصنيف", values=SCREENING_CLASS),
                "first_seen": Field("first_seen", "time", "first seen", "أول ظهور"),
                "last_sent": Field("last_sent_at", "time", "last alert sent", "آخر تنبيه مرسل"),
                "sent_count": Field(
                    "sent_count", "integer", "alerts sent", "عدد التنبيهات المرسلة"
                ),
            },
            time="first_seen",
            definition="the sanctions and identity screening of ships: one row is one ship with a "
            "class (sanctioned, zombie, shadow)",
        ),
    )
}

#: Computed metrics (everything else a question can ask for is a field of the dataset).
#: Measured numbers that make sense when added up. A speed or a length does not.
ADDITIVE = {"gt", "dwt", "observations", "sent_count"}

METRICS: dict[str, tuple[str, str]] = {
    "records": ("number of records", "عدد السجلات"),
    "vessels": ("number of different vessels", "عدد السفن المختلفة"),
    "time": ("date and time", "التاريخ والوقت"),
    "position": ("position", "الموقع"),
    "speed": ("speed", "السرعة"),
    "distance": ("distance travelled", "المسافة المقطوعة"),
    "gap": ("AIS gap", "فجوة AIS"),
    "active_days": ("days with positions", "أيام الظهور"),
    "movement": ("movement history", "سجل الحركة"),
    "details": ("details", "التفاصيل"),
    # relations between rows (relations.py)
    "nearby": ("vessels near each other", "السفن المتقاربة"),
    "in_area": ("presence in an area", "الوجود داخل منطقة"),
    "shared_names": ("names or MMSI numbers used twice", "الأسماء أو الأرقام المكررة"),
    "gap_cause": ("cause of the AIS gap", "سبب انقطاع AIS"),
    "around_events": ("activity around events", "النشاط حول الأحداث"),
}

UNITS = {
    "knots": ("knots", "عقدة"),
    "km": ("km", "كم"),
    "hours": ("hours", "ساعة"),
    "t": ("t", "طن"),
    "m": ("m", "م"),
    "gt": ("GT", "طن إجمالي"),
    "": ("", ""),
}

#: ISO 3166 code -> (English name, Arabic name, other forms). Flags are stored as a code in
#: one table and as a full name in another; both resolve through this list.
COUNTRIES: dict[str, tuple[str, ...]] = {
    "EG": ("Egypt", "مصر"),
    "SA": ("Saudi Arabia", "السعودية"),
    "KW": ("Kuwait", "الكويت"),
    "AE": ("United Arab Emirates", "الإمارات", "UAE"),
    "QA": ("Qatar", "قطر"),
    "BH": ("Bahrain", "البحرين"),
    "OM": ("Oman", "عمان"),
    "JO": ("Jordan", "الأردن"),
    "LB": ("Lebanon", "لبنان"),
    "SY": ("Syria", "سوريا"),
    "IQ": ("Iraq", "العراق"),
    "YE": ("Yemen", "اليمن"),
    "SD": ("Sudan", "السودان"),
    "LY": ("Libya", "ليبيا"),
    "TN": ("Tunisia", "تونس"),
    "DZ": ("Algeria", "الجزائر"),
    "MA": ("Morocco", "المغرب"),
    "IL": ("Israel", "إسرائيل"),
    "TR": ("Turkey", "تركيا", "Türkiye"),
    "IR": ("Iran", "إيران"),
    "GR": ("Greece", "اليونان"),
    "CY": ("Cyprus", "قبرص"),
    "MT": ("Malta", "مالطا"),
    "IT": ("Italy", "إيطاليا"),
    "FR": ("France", "فرنسا"),
    "ES": ("Spain", "إسبانيا"),
    "PT": ("Portugal", "البرتغال"),
    "GB": ("United Kingdom", "المملكة المتحدة", "UK", "بريطانيا"),
    "GI": ("Gibraltar", "جبل طارق"),
    "DE": ("Germany", "ألمانيا"),
    "NL": ("Netherlands", "هولندا"),
    "BE": ("Belgium", "بلجيكا"),
    "LU": ("Luxembourg", "لوكسمبورغ"),
    "DK": ("Denmark", "الدنمارك"),
    "NO": ("Norway", "النرويج"),
    "SE": ("Sweden", "السويد"),
    "FI": ("Finland", "فنلندا"),
    "RU": ("Russia", "روسيا"),
    "UA": ("Ukraine", "أوكرانيا"),
    "RO": ("Romania", "رومانيا"),
    "BG": ("Bulgaria", "بلغاريا"),
    "HR": ("Croatia", "كرواتيا"),
    "PL": ("Poland", "بولندا"),
    "US": ("United States", "الولايات المتحدة", "USA", "أمريكا"),
    "CA": ("Canada", "كندا"),
    "BR": ("Brazil", "البرازيل"),
    "PA": ("Panama", "بنما"),
    "LR": ("Liberia", "ليبيريا"),
    "MH": ("Marshall Islands", "جزر مارشال"),
    "BS": ("Bahamas", "الباهاما"),
    "BM": ("Bermuda", "برمودا"),
    "BB": ("Barbados", "باربادوس"),
    "BZ": ("Belize", "بليز"),
    "AG": ("Antigua and Barbuda", "أنتيغوا وبربودا"),
    "KN": ("Saint Kitts and Nevis", "سانت كيتس ونيفيس"),
    "VC": ("Saint Vincent and the Grenadines", "سانت فنسنت والغرينادين"),
    "KY": ("Cayman Islands", "جزر كايمان"),
    "SG": ("Singapore", "سنغافورة"),
    "HK": ("Hong Kong", "هونغ كونغ"),
    "CN": ("China", "الصين"),
    "TW": ("Taiwan", "تايوان"),
    "JP": ("Japan", "اليابان"),
    "KR": ("South Korea", "كوريا الجنوبية"),
    "IN": ("India", "الهند"),
    "PK": ("Pakistan", "باكستان"),
    "BD": ("Bangladesh", "بنغلاديش"),
    "LK": ("Sri Lanka", "سريلانكا"),
    "ID": ("Indonesia", "إندونيسيا"),
    "MY": ("Malaysia", "ماليزيا"),
    "TH": ("Thailand", "تايلاند"),
    "VN": ("Vietnam", "فيتنام"),
    "PH": ("Philippines", "الفلبين"),
    "AU": ("Australia", "أستراليا"),
    "TZ": ("Tanzania", "تنزانيا"),
    "KM": ("Comoros", "جزر القمر"),
    "DJ": ("Djibouti", "جيبوتي"),
    "ER": ("Eritrea", "إريتريا"),
    "ET": ("Ethiopia", "إثيوبيا"),
    "KE": ("Kenya", "كينيا"),
    "SO": ("Somalia", "الصومال"),
    "ZA": ("South Africa", "جنوب أفريقيا"),
    "CM": ("Cameroon", "الكاميرون"),
    "GA": ("Gabon", "الغابون"),
    "GN": ("Guinea", "غينيا"),
    "SL": ("Sierra Leone", "سيراليون"),
    "TG": ("Togo", "توغو"),
    "GM": ("Gambia", "غامبيا"),
    "PW": ("Palau", "بالاو"),
    "CK": ("Cook Islands", "جزر كوك"),
    "TV": ("Tuvalu", "توفالو"),
    "VU": ("Vanuatu", "فانواتو"),
    "MN": ("Mongolia", "منغوليا"),
    "SN": ("Senegal", "السنغال"),
    "ST": ("Sao Tome and Principe", "ساو تومي وبرينسيب"),
    "MZ": ("Mozambique", "موزمبيق"),
    "NI": ("Nicaragua", "نيكاراغوا"),
    "VG": ("British Virgin Islands", "جزر العذراء البريطانية"),
    "GW": ("Guinea-Bissau", "غينيا بيساو"),
    "LT": ("Lithuania", "ليتوانيا"),
    "ML": ("Mali", "مالي"),
    "GQ": ("Equatorial Guinea", "غينيا الاستوائية"),
    "CW": ("Curacao", "كوراساو"),
    "MM": ("Myanmar", "ميانمار"),
    "WS": ("Samoa", "ساموا"),
    "TL": ("Timor-Leste", "تيمور الشرقية"),
    "NR": ("Nauru", "ناورو"),
    "CH": ("Switzerland", "سويسرا"),
    "AZ": ("Azerbaijan", "أذربيجان"),
}


def country_label(value: str, lang: str) -> str:
    """``PA`` or ``Panama`` -> the country name in the answer language (else unchanged)."""
    v = value.strip()
    for code, names in COUNTRIES.items():
        if v == code or v.lower() == names[0].lower():
            return names[1] if lang == "ar" else names[0]
    return value


def value_label(dataset: str, field_name: str, value: object, lang: str) -> str:
    """Reader-facing wording of a stored value."""
    s = "" if value is None else str(value)
    f = DATASETS[dataset].fields.get(field_name)
    if field_name == "flag":
        return country_label(s, lang)
    if f and s in f.values:
        return f.values[s][1 if lang == "ar" else 0]
    return s.replace("_", " ") if f and f.values else s
