"""Synthetic SSB sample: the seven structured tables, invented vessels, known answers.

Same directory layout and column names as the real SSB sample (taken from the schema, not
from its rows), so the normal ``ingest-ssb`` path can read it. Every vessel, contact,
sighting and event is invented. Deterministic for a given seed.

    python -m eval.ssb.synthetic.generate --out eval/corpus/ssb_synthetic

Deliberate traps: near-identical names (NOUR ALBAHR / NOUR ALBAHR II, AMAL 7 / AMAL 17),
one name on two hulls (BLUE HERON), missing IMO, a tracked vessel with no AIS fixes, long
gaps, three severities, codes vs names for flags and ship types, contacts without a name.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SEED = 33
START = datetime(2026, 11, 5, 6, 0, tzinfo=UTC)

# name, mmsi, imo-prefix (6 digits; None = missing), flag, type, built, dwt, gt, dest, origin,
# fixes, start offset (days), step (minutes), long gaps in hours {after fix index: hours}
VESSELS: list[tuple[Any, ...]] = [
    (
        "NOUR ALBAHR",
        622110001,
        "941001",
        "Egypt",
        "Crude Oil Tanker",
        2009,
        158200,
        81300,
        "PORT SAID",
        "Yanbu",
        260,
        2,
        31,
        {40: 30.5, 120: 9.0, 200: 52.25},
    ),
    (
        "NOUR ALBAHR II",
        622110002,
        "941002",
        "Egypt",
        "Container Ship",
        2014,
        64100,
        52400,
        "JEDDAH",
        "Alexandria",
        143,
        6,
        47,
        {60: 13.0, 100: 27.0},
    ),
    (
        "GULF FALCON",
        470220003,
        "928113",
        "United Arab Emirates",
        "LNG Tanker",
        2011,
        93400,
        115200,
        "ROTTERDAM",
        "Ras Laffan",
        97,
        0,
        63,
        {20: 75.5},
    ),
    (
        "GULF FALCONER",
        470220004,
        "928114",
        "Bahrain",
        "Bulk Carrier",
        2003,
        74500,
        39800,
        "MUMBAI",
        "Fujairah",
        58,
        10,
        88,
        {30: 8.0},
    ),
    (
        "AMAL 7",
        403330005,
        "915224",
        "Saudi Arabia",
        "General Cargo",
        1998,
        12750,
        8900,
        "SUEZ",
        "Duba",
        71,
        3,
        52,
        {10: 7.0, 35: 25.0, 50: 6.5},
    ),
    (
        "AMAL 17",
        403330006,
        "915225",
        "Saudi Arabia",
        "General Cargo",
        2001,
        13900,
        9450,
        "AQABA",
        "Jeddah",
        34,
        12,
        71,
        {},
    ),
    (
        "CEDAR TRADER",
        450440007,
        "933335",
        "Lebanon",
        "Bulk Carrier",
        2007,
        56800,
        32100,
        "ALEXANDRIA",
        "Beirut",
        189,
        5,
        39,
        {70: 18.0, 150: 41.0},
    ),
    (
        "LINA MARINE",
        355550008,
        "920446",
        "Panama",
        "Chemical Tanker",
        2016,
        37600,
        24300,
        "SINGAPORE",
        "Sohar",
        122,
        8,
        44,
        {15: 11.5},
    ),
    (
        "PEARL KARIM",
        538660009,
        "945557",
        "Marshall Islands",
        "Container Ship",
        2018,
        110300,
        98700,
        "HAMBURG",
        "Salalah",
        305,
        1,
        26,
        {250: 96.0},
    ),
    (
        "ZAYTUNA",
        672770010,
        "910668",
        "Tunisia",
        "Ro-Ro Cargo",
        1995,
        9800,
        21500,
        "TUNIS",
        "Marseille",
        19,
        15,
        140,
        {9: 33.0},
    ),
    (
        "MERIDIAN LILY",
        636880011,
        None,
        "Liberia",
        "Crude Oil Tanker",
        2005,
        149900,
        79900,
        "SUEZ",
        "Basrah",
        83,
        9,
        58,
        {42: 14.0},
    ),
    (
        "BLUE HERON",
        249990012,
        "938779",
        "Malta",
        "Container Ship",
        2012,
        85600,
        73200,
        "PIRAEUS",
        "Haifa",
        46,
        4,
        66,
        {},
    ),
    (
        "BLUE HERON",
        371100013,
        "938780",
        "Panama",
        "Bulk Carrier",
        2006,
        61200,
        34700,
        "DAMIETTA",
        "Odessa",
        27,
        14,
        95,
        {12: 21.0},
    ),
    (
        "DELTA QUEEN",
        209110014,
        "926891",
        "Cyprus",
        "Ro-Ro Cargo",
        2010,
        15400,
        27800,
        "LIMASSOL",
        "Mersin",
        0,
        0,
        0,
        {},
    ),
]
EVENT_KINDS = (
    "ais_gap",
    "dest_changed",
    "eta_changed",
    "risk_alert",
    "position_jump",
    "sanctions_hit",
    "eez_enter",
)
CONTACT_WORDS = (
    "OCEAN",
    "STAR",
    "HARBOR",
    "PIONEER",
    "CORAL",
    "LOTUS",
    "ATLAS",
    "RAYAN",
    "SILVER",
    "JASMINE",
    "ORION",
    "TULIP",
)
CONTACT_TAILS = ("WAVE", "BREEZE", "SPIRIT", "EXPRESS", "GLORY", "TIDE", "HOPE", "VOYAGER")
CODES = ("PA", "LR", "MH", "EG", "SA", "MT", "GR", "CM", "TR", "IN")
PORTS = (("EGPSD", "Port Said"), ("EGSUZ", "Suez"), ("EGALY", "Alexandria"), ("EGDAM", "Damietta"))
SHIPS = (
    ("Hellenic Navy", "HS Triton", "F901", "Frigate"),
    ("Hellenic Navy", "HS Nereus", "F902", "Frigate"),
    ("Royal Meridian Navy", "RMS Valiant", "D11", "Destroyer"),
    ("Royal Meridian Navy", "RMS Endeavour", "D12", "Destroyer"),
    ("Royal Meridian Navy", "RMS Heron", "P31", "Patrol Vessel"),
    ("Azure Coast Guard", "ACG Dolphin", "C7", "Patrol Vessel"),
    ("Azure Coast Guard", "ACG Marlin", "C8", "Corvette"),
)
PLACES = (
    ("Souda Bay", 35.49, 24.14),
    ("Piraeus", 37.94, 23.64),
    ("Limassol", 34.67, 33.04),
    ("Djibouti", 11.6, 43.14),
    ("Aqaba", 29.52, 35.0),
)
MILITARY = (
    ("HS TRITON", 237900101, "Hellenic Navy"),
    ("HS NEREUS", 237900102, "Hellenic Navy"),
    ("RMS VALIANT", 232900103, "Royal Meridian Navy"),
    ("WARSHIP D12", 232900104, None),
    ("ACG DOLPHIN", 503900105, "Azure Coast Guard"),
    ("ACG MARLIN", 503900106, "Azure Coast Guard"),
    ("NAVAL UNIT 88", 272900107, None),
    ("WARSHIP P31", 232900108, "Royal Meridian Navy"),
)


def imo(prefix: str | None) -> int | None:
    """Seven digits with a valid check digit."""
    if prefix is None:
        return None
    return int(
        prefix + str(sum(int(d) * w for d, w in zip(prefix, range(7, 1, -1), strict=True)) % 10)
    )


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def build(seed: int = SEED) -> dict[str, list[dict[str, Any]]]:
    """All seven tables as rows (keys = the real column names)."""
    rng = random.Random(seed)
    fixes: list[dict[str, Any]] = []
    tracked: list[dict[str, Any]] = []
    for name, mmsi, pre, flag, typ, built, dwt, gt, dest, origin, n, day0, step, gaps in VESSELS:
        at = START + timedelta(days=day0, minutes=rng.randrange(0, 600))
        lat, lon = 27.0 + rng.random() * 8, 28.0 + rng.random() * 8
        last: dict[str, Any] = {}
        for i in range(n):
            if i:
                at += (
                    timedelta(hours=gaps[i])
                    if i in gaps
                    else timedelta(minutes=step + rng.randrange(-5, 6), seconds=rng.randrange(60))
                )
            lat += (rng.random() - 0.45) * 0.06
            lon += (rng.random() - 0.48) * 0.06
            sog = (
                None if rng.random() < 0.06 else round(max(0.0, rng.gauss(9 + (mmsi % 7), 2.5)), 1)
            )
            last = {
                "vessel_key": f"mmsi:{mmsi}",
                "mmsi": mmsi,
                "at": iso(at),
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "sog": sog,
                "cog": round(rng.random() * 359, 1),
                "heading": rng.randrange(360),
                "nav_status": rng.choice((0, 0, 0, 5)),
                "source": rng.choice(("aisstream", "provider")),
            }
            fixes.append(last)
        egypt = dest in {"PORT SAID", "SUEZ", "ALEXANDRIA", "DAMIETTA"}
        port = next((p for p in PORTS if p[1].upper() == dest), (None, None))
        tracked.append(
            {
                "id": f"vessel:mmsi:{mmsi}",
                "collection": "vessels",
                "key": f"mmsi:{mmsi}",
                "name": name,
                "imo": imo(pre),
                "mmsi": mmsi,
                "callsign": f"SY{mmsi % 1000:03d}",
                "ship_type": typ,
                "flag": flag,
                "lat": last.get("lat"),
                "lon": last.get("lon"),
                "sog": last.get("sog"),
                "cog": last.get("cog"),
                "heading": last.get("heading"),
                "nav_status": last.get("nav_status"),
                "destination": dest,
                "dest_port_code": port[0],
                "dest_port_name": port[1],
                "dest_is_egypt": int(egypt),
                "inside_eez": int(name in {"NOUR ALBAHR", "AMAL 7", "CEDAR TRADER"}),
                "inside_canal": 0,
                "origin_name": origin,
                "origin_code": origin[:3].upper(),
                "eta": iso(START + timedelta(days=45 + mmsi % 9)),
                "built": built,
                "gt": gt,
                "dwt": dwt,
                "position_at": last.get("at"),
                "last_seen_at": last.get("at"),
                "provider": "synthetic",
                "sanctions": None,
                "weather": None,
                "risk": None,
            }
        )
    fixes.sort(key=lambda r: (r["at"], r["mmsi"]))

    events: list[dict[str, Any]] = []
    texts: dict[str, str] = {}
    n_events = {
        "ais_gap": 41,
        "dest_changed": 17,
        "eta_changed": 13,
        "risk_alert": 22,
        "position_jump": 9,
        "sanctions_hit": 3,
        "eez_enter": 6,
    }
    eid = 0
    weights = [9, 3, 5, 2, 7, 1, 8, 4, 10, 2, 5, 2, 1, 1]
    for kind in EVENT_KINDS:
        for _ in range(n_events[kind]):
            eid += 1
            v = rng.choices(VESSELS, weights)[0]
            when = START + timedelta(days=rng.randrange(1, 38), minutes=rng.randrange(1440))
            sev = {
                "ais_gap": ("critical", "critical", "warning"),
                "risk_alert": ("warning", "critical"),
                "sanctions_hit": ("critical",),
                "eez_enter": ("warning",),
                "position_jump": ("warning", "info"),
            }.get(kind, ("info",))
            rid = f"vessel_event:{eid}"
            events.append(
                {
                    "id": rid,
                    "collection": "vessel_events",
                    "vessel_key": f"mmsi:{v[1]}",
                    "kind": kind,
                    "severity": rng.choice(sev),
                    "lat": round(27 + rng.random() * 8, 4)
                    if kind in {"position_jump", "eez_enter"}
                    else None,
                    "lon": round(28 + rng.random() * 8, 4)
                    if kind in {"position_jump", "eez_enter"}
                    else None,
                    "occurred_at": iso(when),
                    "sent_at": iso(when + timedelta(seconds=40)),
                    "send_error": None,
                    "meta": None,
                    "dedupe_key": f"{kind}:{eid}",
                }
            )
            texts[rid] = (
                f"{v[0]}: {kind.replace('_', ' ')}\nEvent: {kind} - Severity: {events[-1]['severity']}\nVessel: {v[0]}\nOccurred: {iso(when)}"
            )

    contacts: list[dict[str, Any]] = []
    names = [f"{a} {b}" for a in CONTACT_WORDS for b in CONTACT_TAILS]
    rng.shuffle(names)
    for i in range(90):
        m = 610000100 + i * 137
        name = None if i % 15 == 14 else names[i]
        egypt_bound = rng.random() < 0.4
        port = rng.choice(PORTS) if egypt_bound else (None, None)
        seen = START + timedelta(days=rng.randrange(0, 38), minutes=rng.randrange(1440))
        contacts.append(
            {
                "id": f"area_contact:{m}:{iso(START + timedelta(days=39))}",
                "collection": "area_contacts",
                "mmsi": m,
                "name": name,
                "imo": imo(f"{950000 + i}") if i % 3 else None,
                "callsign": f"AC{i:03d}",
                "ship_type": rng.choice((70, 71, 79, 80, 82, 30, 52)),
                "flag": rng.choice(CODES),
                "length": rng.randrange(60, 330),
                "beam": rng.randrange(12, 50),
                "draught": round(4 + rng.random() * 12, 1),
                "destination": port[1].upper()
                if port[1]
                else rng.choice(("JEDDAH", "PIRAEUS", "MERSIN")),
                "eta": iso(seen + timedelta(days=4)),
                "lat": round(20 + rng.random() * 12, 5),
                "lon": round(31 + rng.random() * 7, 5),
                "sog": round(rng.random() * 17, 1),
                "cog": round(rng.random() * 359, 1),
                "heading": rng.randrange(360),
                "nav_status": rng.choice((0, 1, 5)),
                "seen": iso(seen),
                "first_seen": None,
                "source": "synthetic",
                "inside_eez": int(rng.random() < 0.55),
                "inside_canal": int(rng.random() < 0.12),
                "dest_is_egypt": int(egypt_bound),
                "dest_port_code": port[0],
                "dest_port_name": port[1],
                "built": rng.randrange(1988, 2024),
                "gt": rng.randrange(2000, 120000),
                "dwt": rng.randrange(3000, 180000),
                "first_observed_at": iso(seen - timedelta(days=1)),
                "last_observed_at": iso(START + timedelta(days=39, seconds=i)),
                "observed_count": rng.randrange(1, 75),
            }
        )
    military = [
        {
            "id": f"ais_contact:{m}",
            "collection": "ais_contacts",
            "mmsi": m,
            "name": name,
            "callsign": f"NV{i:02d}",
            "imo": None,
            "ship_type": 35,
            "navy": navy,
            "lat": round(33 + rng.random() * 4, 5),
            "lon": round(23 + rng.random() * 9, 5),
            "sog": round(rng.random() * 18, 1),
            "cog": round(rng.random() * 359, 1),
            "heading": rng.randrange(360),
            "nav_status": 0,
            "destination": rng.choice((None, "SOUDA", "LIMASSOL")),
            "military_reason": "type35",
            "first_seen_at": iso(START + timedelta(days=13 + i)),
            "updated_at": iso(START + timedelta(days=13 + i, hours=2)),
        }
        for i, (name, m, navy) in enumerate(MILITARY)
    ]
    sightings = []
    for _ in range(48):
        navy, ship, hull, typ = SHIPS[rng.choices(range(7), [9, 4, 11, 3, 2, 6, 5])[0]]
        place, la, lo = rng.choice(PLACES)
        posted = START - timedelta(days=rng.randrange(20, 500))
        sightings.append(
            {
                "id": f"ship_sighting:{rng.getrandbits(64):016x}",
                "collection": "ship_sightings",
                "theater": "global",
                "navy": navy,
                "ship": ship,
                "hull": hull,
                "vessel_type": typ,
                "place": place,
                "lat": la,
                "lon": lo,
                "precision": "point",
                "confidence": rng.choice(("high", "high", "medium")),
                "status": "applied",
                "kind": "discovered",
                "author": "synthetic",
                "url": None,
                "posted_at": iso(posted),
                "collected_at": iso(posted + timedelta(days=1)),
                "seen_at": iso(posted),
                "date_source": "post",
            }
        )
    screening = [
        {
            "id": f"screening:{c['mmsi']}",
            "collection": "screening_alert_state",
            "mmsi": c["mmsi"],
            "cls": rng.choices(("sanctioned", "zombie", "shadow"), (6, 3, 1))[0],
            "signature": f"s{i % 5}",
            "first_seen": iso(START + timedelta(days=39)),
            "last_sent_at": iso(START + timedelta(days=39)),
            "sent_count": 1,
        }
        for i, c in enumerate(contacts[:25])
    ]
    return {
        "fixes": fixes,
        "vessels": tracked,
        "events": events,
        "area_contacts": contacts,
        "ais_contacts": military,
        "sightings": sightings,
        "screening": screening,
        "_texts": [texts],
    }


FILES = {
    "vessels": "vessels/tracked-vessels.jsonl",
    "events": "vessels/events.jsonl",
    "screening": "vessels/screening-state.jsonl",
    "ais_contacts": "naval/ais-contacts.jsonl",
    "area_contacts": "vessels/area-contacts.jsonl",
    "sightings": "naval/ship-sightings.jsonl",
}


def as_loaded(tables: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """The structure ``load_ssb_tables`` returns, for tests without a database."""
    return {
        k: {
            "rows": rows,
            "columns": list(rows[0]),
            "file_name": f"{k}.csv",
            "version_id": f"synthetic-{k}",
            "document_id": f"synthetic-{k}",
            "duckdb_table": f"synthetic_{k}",
            "sheet": "",
        }
        for k, rows in tables.items()
        if k != "_texts"
    }


def write(out: Path, seed: int = SEED) -> dict[str, int]:
    """Write the sample directory read by ``ingest-ssb --root``."""
    tables = build(seed)
    texts = tables.pop("_texts")[0]
    for sub in ("vessels", "naval", "maps", "reports"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    with (out / "vessels" / "fixes.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(tables["fixes"][0]))
        w.writeheader()
        w.writerows(tables["fixes"])
    docs = []
    for key, rel in FILES.items():
        lines = []
        for r in tables[key]:
            meta = {k: v for k, v in r.items() if k != "id" and v is not None}
            text = texts.get(r["id"]) or "; ".join(
                f"{k}: {v}" for k, v in meta.items() if k != "collection"
            )
            lines.append(
                json.dumps({"id": r["id"], "text": text, "metadata": meta}, ensure_ascii=False)
            )
        (out / rel).write_text("\n".join(lines) + "\n", encoding="utf-8")
        docs += lines
    (out / "maps" / "map-events.jsonl").write_text("", encoding="utf-8")
    (out / "documents.jsonl").write_text("\n".join(docs) + "\n", encoding="utf-8")
    (out / "README.md").write_text(
        "# Synthetic SSB sample\n\nInvented data for tests. No real vessel appears here.\n",
        encoding="utf-8",
    )
    (out / "reports" / "README.md").write_text(
        "# Reports\n\nNone in the synthetic sample.\n", encoding="utf-8"
    )
    counts = {k: len(v) for k, v in tables.items()}
    (out / "manifest.json").write_text(
        json.dumps({"synthetic": True, "counts": counts}, indent=1), encoding="utf-8"
    )
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="eval/corpus/ssb_synthetic")
    ap.add_argument("--seed", type=int, default=SEED)
    a = ap.parse_args()
    print(write(Path(a.out), a.seed))
