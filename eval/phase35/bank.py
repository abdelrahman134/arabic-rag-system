"""Is a question of the SSB question bank understood? (table, ship, record, dates, conditions)

The answers of the bank belong to the real SSB files, which are not in this repository, so the
answers themselves are scored on the user's computer (Part B). Here the reading is checked
against what the bank says about each question. The bank is development data.

    PYTHONPATH=<version>/backend:. python -m eval.phase35.bank --out FILE [--n 200] [--natural]
    python -m eval.phase35.bank --rewrite 60       natural wordings by a second model (API)
    python -m eval.phase35.bank --out FILE --report
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from eval.sampling import stratified

HERE = Path(__file__).parent
BANK = HERE.parent / "ssb/question_bank/SSB_RAG_QA_Evaluation_Question_Bank.jsonl"
NATURAL = HERE / "bank_natural.jsonl"
DOCS = {"document_report_facts", "manifest_sample_counts", "manifest_full_source_counts", "area_sweep_availability"}  # fmt: skip
YES = dict.fromkeys(("1", "true", "yes", "نعم"), "yes")
METRIC = {
    "first": ("time", "min"), "last": ("time", "max"), "days": ("active_days", None),
    "fix_count": ("records", "count"), "max_speed": ("speed", "max"), "mean_speed": ("speed", "avg"),
    "max_gap_h": ("gap", "max"), "gaps_gt6": ("gap", "count"), "gaps_gt24": ("gap", "count"),
}  # fmt: skip


def load() -> list[dict[str, Any]]:
    return [json.loads(x) for x in BANK.read_text("utf-8").splitlines()]


def wants(r: dict[str, Any]) -> list[tuple[str, Callable[[Any], bool]]]:
    """What the reading must hold, as named checks."""
    e, c = r["expected_values"], r["category"]
    q = str(r["question"])

    def table(name: str) -> tuple[str, Callable[[Any], bool]]:
        return "table", lambda m: (m.dataset or "positions") == name

    def metric(name: str, agg: str | None = None) -> tuple[str, Callable[[Any], bool]]:
        return "asked", lambda m: m.metric == name and (agg is None or m.agg == agg)

    def only(*want: tuple[str, str]) -> tuple[str, Callable[[Any], bool]]:
        """Exactly these conditions, no invented one."""

        def ok(m: Any) -> bool:
            got = {(x.field, YES.get(x.value.strip().lower(), x.value.strip().lower())) for x in m.filters}  # fmt: skip
            return got == {(f, v.lower()) for f, v in want}

        return "conditions", ok

    def ship(*ids: Any) -> tuple[str, Callable[[Any], bool]]:
        return "ship", lambda m: len(m.vessels) == len(ids)

    def day(m: Any) -> bool:
        return m.date_from == m.date_to == e["date_utc"]

    if c in DOCS:
        return [("not a table", lambda m: m.domain in ("documents", "library") or m.metric in ("datasets", "completeness"))]  # fmt: skip
    if c == "ais_vessel_metrics":
        name, agg = METRIC[e["metric"]]
        gap = (
            [("gap_hours", str(e["threshold_hours"]))] if "threshold_hours" in e else []
        )
        return [table("positions"), metric(name, agg), only(*gap), ship(e["mmsi"])]
    if c == "ais_track_distance":
        return [table("positions"), metric("distance"), only(), ship(e["mmsi"])]
    if c == "ais_daily_counts":
        return [table("positions"), metric("records", "count"), only(), ("date", day)]
    if c == "ais_vessels_by_day":
        return [table("positions"), ("grouped", lambda m: m.group_by == "vessel"), only(), ("date", day)]  # fmt: skip
    if c == "ais_dataset_overview":
        want = {"fixes": metric("records", "count"), "unique_mmsi": metric("vessels")}
        key = next(iter(e))
        return [table("positions"), want.get(key, metric("time", "range")), only()]
    if c in ("ais_rankings", "ais_relative_window"):
        return [table("positions"), ("grouped", lambda m: m.group_by == "vessel" and m.order == "desc")]  # fmt: skip
    if c == "ais_vessel_comparison":
        return [("ship", lambda m: len(m.vessels) == 2 or len(m.parts) > 1)]
    if c in ("vessel_event_counts", "vessel_event_severity"):
        f = (
            ("kind", e["event_kind"])
            if "event_kind" in e
            else ("severity", e["severity"])
        )
        return [table("events"), metric("records", "count"), only(f)]
    if c == "vessel_events_by_vessel":
        return [table("events"), metric("records", "count"), only(), ship(e["mmsi"])]
    if c == "tracked_vessel_identity":
        f = {"origin_name": "origin"}.get(e["field"], e["field"].lower())
        return [table("tracked"), metric(f), only(), ship(e["vessel"])]
    if c == "tracked_vessel_overview":
        flags = {"inside_egypt_eez": [("inside_eez", "yes")], "egypt_bound": [("dest_is_egypt", "yes")]}  # fmt: skip
        return [
            table("tracked"),
            metric("records", "count"),
            only(*flags.get(next(iter(e)), [])),
        ]
    if c == "screening_state":
        cls = [("class", e["screening_class"])] if "screening_class" in e else []
        return [table("screening"), metric("records", "count"), only(*cls)]
    if c == "collection_counts":
        t = {"area_contact_records": "contacts", "military_ais_contacts": "military"}
        return [
            table(t.get(next(iter(e)), "sightings")),
            metric("records", "count"),
            only(),
        ]
    home = {"vessel_event_record": "events", "area_contact_record": "contacts",
            "military_ais_contact_record": "military", "ship_sighting_record": "sightings"}[c]  # fmt: skip

    def named(m: Any) -> bool:
        if m.record_id:
            return str(m.record_id).lower() == str(e["record_id"]).lower()
        return bool(m.vessels) and e["record_id"] not in q

    return [table(home), ("record", named)]


def index() -> Any:
    """The names and values that the bank shows, as the store would give them."""
    from app.understanding.entities import EntityIndex, Identity

    ids: dict[tuple[str, str, str], Identity] = {}
    values: dict[str, dict[str, set[str]]] = {}

    def add(table: str, name: Any, mmsi: Any = None, imo: Any = None) -> None:
        key = (table, str(name), str(mmsi or ""))
        if name and (key not in ids or (imo and not ids[key].imo)):
            ids[key] = Identity(str(name), str(mmsi) if mmsi else None, str(imo) if imo else None, frozenset({table}))  # fmt: skip

    def value(table: str, field: str, v: Any) -> None:
        if v not in (None, ""):
            values.setdefault(table, {}).setdefault(field, set()).add(str(v))

    for r in load():
        e, c = r["expected_values"], r["category"]
        if c in ("ais_vessel_metrics", "ais_track_distance", "vessel_events_by_vessel", "vessel_event_record"):  # fmt: skip
            add("tracked", e["vessel"], e["mmsi"])
        elif c == "area_contact_record":
            add("contacts", e["name"], e["mmsi"], e["imo"])
            value("contacts", "flag", e["flag"])
        elif c == "military_ais_contact_record":
            add("military", e["name"], e["mmsi"])
            value("military", "navy", e["navy"])
        elif c == "ship_sighting_record":
            add("sightings", e["ship"])
            for f in ("navy", "place", "vessel_type", "confidence"):
                value("sightings", f, e[f])
        elif c == "tracked_vessel_identity" and e["field"] in ("flag", "ship_type", "destination", "origin_name"):  # fmt: skip
            value(
                "tracked",
                {"origin_name": "origin"}.get(e["field"], e["field"]),
                e["value"],
            )
        elif c in ("vessel_event_counts", "vessel_event_severity"):
            value("events", "kind", e.get("event_kind"))
            value("events", "severity", e.get("severity"))
        elif c == "screening_state":
            value("screening", "class", e.get("screening_class"))
    for r in load():
        if r["category"] == "tracked_vessel_identity":
            name = r["expected_values"]["vessel"]
            if not any(k[0] == "tracked" and k[1] == name for k in ids):
                add("tracked", name)
    out = EntityIndex(list(ids.values()))
    out.values = {t: {f: sorted(v) for f, v in x.items()} for t, x in values.items()}
    return out


def sample(n: int, natural: bool) -> list[dict[str, Any]]:
    if not natural:
        return stratified(load(), n)
    by = {r["id"]: r for r in load()}
    out = []
    for x in map(json.loads, NATURAL.read_text("utf-8").splitlines()):
        for lang in ("en", "ar"):
            out.append(by[x["id"]] | {"id": f"{x['id']}-{lang}", "language": lang, "question": x[lang]})  # fmt: skip
    return out


def rewrite(n: int) -> None:
    """Natural wordings of a sample; every name, number and date must survive."""
    from eval.phase35 import draft

    draft.CACHE = HERE / ".bank_rewrites.jsonl"
    rows = [r for r in stratified(load(), 2 * n) if r["language"] == "en"][:n]
    out = []
    for b in range(0, len(rows), 6):
        part = rows[b : b + 6]
        a = draft.ask(
            f"natural:{b}", draft.AUTHOR,
            "You rewrite questions the way a busy officer would say them. Reply with JSON only.",
            "Rewrite each question once in natural English and once in natural Arabic (mix Modern "
            "Standard, Egyptian and Gulf). Keep the meaning exactly. Copy the ship name, MMSI, "
            "record id, numbers and dates (YYYY-MM-DD) unchanged. No technical field names.\n"
            + "\n".join(f"{i}. {r['question']}" for i, r in enumerate(part))
            + '\n{"items": [{"n": 0, "en": "..", "ar": ".."}, ..]}',
            0.7,
        )  # fmt: skip
        for x in a.get("items", []):
            r = part[int(x["n"])]
            keep = re.findall(r"\d{4}-\d\d-\d\d|\d{6,}|\b\w+:[\w:.-]+", r["question"])
            name = r["expected_values"].get("vessel") if isinstance(r["expected_values"], dict) else None  # fmt: skip
            keep += [name] if name else []
            if all(k in x["en"] and k in x["ar"] for k in keep):
                out.append({"id": r["id"], "en": x["en"], "ar": x["ar"]})
    NATURAL.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), "utf-8"
    )
    print(len(out), "of", len(rows), "kept")


def report(rows: list[dict[str, Any]]) -> None:
    for lang in ("en", "ar"):
        rs = [r for r in rows if r["lang"] == lang]
        ok = sum(r["ok"] for r in rs)
        asked = sum(not r["ok"] and r["asked"] for r in rs)
        print(
            f"{lang} n={len(rs)} understood {ok} asked {asked} misread {len(rs) - ok - asked}"
        )
    print(
        "missed:",
        Counter((r["category"], f) for r in rows for f in r["failed"]).most_common(20),
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--natural", action="store_true")
    ap.add_argument("--rewrite", type=int)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--max-seconds", type=float, default=0)
    a = ap.parse_args()
    if a.rewrite:
        rewrite(a.rewrite)
        return 0
    seen = (
        [json.loads(x) for x in a.out.read_text("utf-8").splitlines()]
        if a.out.exists()
        else []
    )
    if a.report:
        report(seen)
        return 0
    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever
    from app.services.storage import LocalStorage
    from sqlalchemy.orm import sessionmaker

    s = get_settings()
    pipe = QueryPipeline(s, build_retriever(s), sessionmaker(bind=get_engine(s), expire_on_commit=False), LocalStorage(s.storage_root))  # fmt: skip
    parser, ix = pipe.understanding().parser, index()
    model = parser.complete

    def must_answer(*x: Any) -> str:
        text = model(*x)
        if text is None:
            raise SystemExit("LLM unavailable; run again to continue from here")
        return str(text)

    parser.complete = must_answer
    done, start = {r["id"] for r in seen}, time.time()
    with a.out.open("a", encoding="utf-8") as f:
        for r in sample(a.n, a.natural):
            if r["id"] in done or (
                a.max_seconds and time.time() - start > a.max_seconds
            ):
                continue
            p = parser.parse(r["question"], ix)
            m = p.meaning
            failed = [n for n, ok in wants(r) if m is None or not ok(m)]
            asked = m is None or bool(p.unmet) or m.missing_info is not None
            row = {"id": r["id"], "lang": r["language"], "category": r["category"],
                   "q": r["question"], "ok": not failed and not asked, "asked": asked,
                   "failed": failed, "unmet": p.unmet, "source": p.source,
                   "m": m.model_dump(exclude_defaults=True, exclude_none=True) if m else None}  # fmt: skip
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            seen.append(row)
    report(seen)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
