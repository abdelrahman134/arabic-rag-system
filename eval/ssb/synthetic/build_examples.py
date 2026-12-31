"""Build the application's example bank from the DEVELOPMENT split only.

PYTHONPATH=backend:. python -m eval.ssb.synthetic.build_examples
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from app.understanding.entities import EntityIndex, Identity
from app.understanding.examples import BANK
from app.understanding.meaning import Meaning
from app.understanding.slots import extract

from eval.ssb.synthetic.generate import build

HERE = Path(__file__).parent
_COPIED = ("domain", "task", "version", "dataset", "metric", "agg", "order", "limit", "compare",
           "record_id", "missing_info", "page", "parts", "not_stored")  # fmt: skip
_FILTER = re.compile(r"^(\w+)(>=|<=|!=|=|>|<)(.*)$")


def expected(m: dict[str, Any]) -> Meaning:
    """The ``m:`` shorthand of the question files as a canonical Meaning."""
    if unknown := set(m) - set(_COPIED) - {"vessels", "group", "time", "filters"}:
        raise ValueError(f"unknown keys: {sorted(unknown)}")  # never dropped silently
    d: dict[str, Any] = {k: m[k] for k in _COPIED if k in m}
    d.setdefault("domain", "vessel_data")
    d["vessels"] = [str(v) for v in m.get("vessels", [])]
    if m.get("group"):
        d["group_by"] = m["group"]
    t = m.get("time")
    if isinstance(t, dict):
        d["last_days"] = t["last_days"]
    elif t:
        d["date_from"], d["date_to"] = t
    d["filters"] = [
        dict(zip(("field", "op", "value"), g.groups(), strict=True))
        for f in m.get("filters", [])
        if (g := _FILTER.match(f))
    ]
    return Meaning.model_validate(d).canonical()


def fixture_index() -> EntityIndex:
    """Entity index over the synthetic tables."""
    t = build()
    ids = [
        Identity(
            v["name"], str(v["mmsi"]), str(v["imo"]) if v["imo"] else None, frozenset({"tracked"})
        )
        for v in t["vessels"]
    ]
    ids += [
        Identity(v["name"], str(v["mmsi"]), None, frozenset({"contacts"}))
        for v in t["area_contacts"]
    ]
    ids += [
        Identity(v["name"], str(v["mmsi"]), None, frozenset({"military"}))
        for v in t["ais_contacts"]
    ]
    ids += [
        Identity(n, None, None, frozenset({"sightings"}))
        for n in sorted({v["ship"] for v in t["sightings"]})
    ]
    return EntityIndex(ids)


def main() -> int:
    """Write the bank."""
    index = fixture_index()
    # the held-out set of Phase 33 has been read since: it is development data now
    rows = [
        r
        for name in ("meanings_dev.yaml", "meanings_heldout.yaml")
        for r in yaml.safe_load((HERE / name).read_text(encoding="utf-8"))
    ]
    extra = yaml.safe_load((HERE / "examples_extra.yaml").read_text(encoding="utf-8"))
    out = []
    for r in [*rows, *({"id": x["group"], **x} for x in extra)]:
        want = expected(r["m"])
        for lang in ("en", "ar"):
            for q in r[lang]:
                m = want.model_copy(deep=True)
                if m.not_stored:  # the marked words name the fact, as this wording says it
                    m.not_stored = " ".join(re.findall(r"\{([^}]*)\}", q))
                    q = re.sub(r"[{}]", "", q)
                linked = index.link(extract(q))
                if m.vessels and len(linked.mentions) == len(m.vessels):
                    # as written in this wording, so the prompt teaches copying, not translating
                    m.vessels = [x.text for x in linked.mentions]
                out.append(
                    {
                        "q": q,
                        "masked": linked.masked,
                        "lang": lang,
                        "group": r["id"],
                        "numbers": linked.numbers,
                        "m": m.model_dump(exclude_defaults=True, exclude_none=True),
                    }
                )
    BANK.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), encoding="utf-8"
    )
    print(f"{len(out)} examples -> {BANK}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
