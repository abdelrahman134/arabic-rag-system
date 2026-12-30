"""How long the data part of an answer takes with 1, 5 and 20 million AIS reports.

    python -m eval.phase36.bench --rows 1 5 20 --old

"before": the way until Phase 36 (every question copies and converts the whole table).
"after": the store of the scheduled import. No language model takes part.
"""

from __future__ import annotations

import argparse
import json
import resource
import shutil
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import yaml
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from sqlalchemy.types import BigInteger

from app.core.settings import Settings, SsbSettings
from app.db.models import Base, Role
from app.services.storage import LocalStorage
from app.ssb_import.config import load
from app.ssb_import.run import import_ssb, low_priority
from app.understanding.answer import write
from app.understanding.execute import run
from app.understanding.meaning import Meaning
from app.understanding.store import _open, open_store

MONTHS = 12
END = datetime(2026, 12, 20, tzinfo=UTC)
CONFIG: dict[str, Any] = {
    "source": {"type": "folder", "settle_s": 0},
    "time_zone": "UTC",
    "tables": {
        "positions": {
            "source": "positions-*.parquet",
            "delivery": "new",
            "columns": {
                "mmsi": "mmsi", "time": "at", "speed": "sog", "course": "cog", "lat": "lat",
                "lon": "lon", "nav_status": "nav_status", "source": "source",
            },
        }
    },
}  # fmt: skip

SHIP = "622000007"
ONE: dict[str, dict[str, Any]] = {
    "highest speed": {"metric": "speed", "agg": "max"},
    "distance": {"metric": "distance", "agg": "sum"},
    "list of gaps": {"metric": "gap", "agg": "list"},
    "distance in one week": {
        "metric": "distance", "agg": "sum", "date_from": "2026-11-02", "date_to": "2026-11-08",
    },
    "last position": {"metric": "position"},
}  # fmt: skip
TOP: dict[str, Any] = {"group_by": "vessel", "order": "desc", "limit": 5}
ALL: dict[str, dict[str, Any]] = {
    "number of reports": {"metric": "records", "agg": "count"},
    "ships with most reports": {"metric": "records", "agg": "count", **TOP},
    "highest speed per ship": {"metric": "speed", "agg": "max", **TOP},
    "distance per ship": {"metric": "distance", "agg": "sum", **TOP},
    "ships with most gaps": {"metric": "gap", "agg": "count", **TOP},
    "longest gap": {"metric": "gap", "agg": "max"},
    "reports faster than 15 kn, per day": {
        "metric": "records", "agg": "count", "group_by": "day",
        "filters": [{"field": "speed", "op": ">", "value": "15"}],
    },
}  # fmt: skip


@compiles(BigInteger, "sqlite")
def _numbered(*_: Any, **__: Any) -> str:
    return "INTEGER"  # SQLite numbers rows by itself only for this type


def make(rows: int, to: Path, *, start: datetime | None = None, name: str = "0") -> Path:
    """``rows`` reports of 1,500 ships in the shape of an export: everything is text."""
    start = start or END - timedelta(days=30 * MONTHS)
    path = to / f"positions-{name}.parquet"
    ships = 1500
    seconds = (END - start).total_seconds()
    per = max(1, rows // ships)
    with duckdb.connect() as con:
        con.execute("SET threads=3")
        con.execute(
            f"COPY (SELECT CAST(622000000 + s AS VARCHAR) AS mmsi, strftime(TIMESTAMP "
            f"'{start:%Y-%m-%d %H:%M:%S}' + to_seconds(CAST((k + hash(s, k) % 100 / 101.0) * "
            f"{seconds / per} AS BIGINT)), '%Y-%m-%dT%H:%M:%SZ') AS at, "
            "CAST(round(20 + s % 12 + sin(k / 50.0 + s), 5) AS VARCHAR) AS lat, "
            "CAST(round(32 + s % 9 + cos(k / 70.0 + s), 5) AS VARCHAR) AS lon, "
            "CAST((hash(k, s) % 180) / 10.0 AS VARCHAR) AS sog, "
            "CAST(hash(s, k, 1) % 360 AS VARCHAR) AS cog, '0' AS nav_status, 'terrestrial' AS source "  # noqa: E501
            f"FROM range({ships}) t(s), range({per}) u(k) "
            # every ship is silent for a day now and then
            f"WHERE (CAST(floor(k * 360.0 / {per}) AS INT) + s) % 25 <> 1 ORDER BY k) "
            f"TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
        )
    return path


def rig(tmp: Path, threads: int = 2) -> tuple[Settings, Any]:
    """An empty application."""
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "inbox").mkdir(exist_ok=True)
    engine = create_engine(f"sqlite:///{tmp / 'app.db'}", poolclass=NullPool)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        if s.get(Role, 1) is None:
            s.add(Role(id=1, name="chat_user"))
            s.commit()
    (tmp / "source.yaml").write_text(yaml.safe_dump(CONFIG), "utf-8")
    settings = Settings(
        storage_root=tmp / "storage",
        ssb=SsbSettings(
            source_folder=tmp / "inbox", import_config=tmp / "source.yaml", import_threads=threads
        ),
    )
    load(settings.ssb.import_config)
    return settings, engine


def _answers(store: Any) -> dict[str, float]:
    out = {}
    for group, vessels in ((ONE, [SHIP]), (ALL, [])):
        for name, m in group.items():
            t = time.perf_counter()
            meaning = Meaning(domain="vessel_data", dataset="positions", vessels=vessels, **m)
            o = run(meaning.canonical(), store)
            write(o, store, "en")
            assert o.status == "ok", (name, o)
            out[("one: " if vessels else "all: ") + name] = time.perf_counter() - t
    return out


def _median(times: list[dict[str, float]]) -> dict[str, float]:
    return {k: round(statistics.median(t[k] for t in times), 3) for k in times[0]}


def after(settings: Settings, engine: Any, repeat: int = 3) -> dict[str, float]:
    """Open the store and answer, as one question does."""
    times = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        with Session(engine) as s, open_store(s, [1], LocalStorage(settings.storage_root)) as st:
            opened = time.perf_counter() - t0
            times.append({"open": opened} | {k: v + opened for k, v in _answers(st).items()})
    return _median(times) | {"open, first question after an import": round(times[0]["open"], 3)}


def before(file: Path, tmp: Path) -> dict[str, float]:
    """The same with the file of an uploaded table, as until now."""
    db = tmp / "old.duckdb"
    db.unlink(missing_ok=True)
    con = duckdb.connect(db.as_posix())
    con.execute(f"CREATE TABLE t AS SELECT * FROM '{file.as_posix()}'")
    con.close()
    con = duckdb.connect(":memory:")
    t0 = time.perf_counter()
    con.execute(f"ATTACH '{db.as_posix()}' AS v (READ_ONLY)")
    store = _open(con, {"positions": "v.t"}, ("bench",), {"positions": {"file_name": "x"}})
    store = _open_again(con, store, t0)
    got = _answers(store)
    con.close()
    db.unlink()
    return {"open": round(store.opened, 3)} | {k: round(v + store.opened, 3) for k, v in got.items()}  # noqa: E501


def _open_again(con: Any, store: Any, t0: float) -> Any:
    store.opened = time.perf_counter() - t0
    return store


def during(tmp: Path, seconds: float = 25.0) -> dict[str, Any]:
    """The same questions alone, and while one delivery after the other is imported."""
    settings, engine = rig(tmp)

    def ask() -> dict[str, float]:
        times, end = [], time.monotonic() + seconds
        while time.monotonic() < end or len(times) < 5:
            times.append(after(settings, engine, repeat=1))
        return _median(times)

    alone = ask()
    log = tmp / "feed.log"
    with log.open("w") as f:
        feed = subprocess.Popen(
            [sys.executable, "-m", "eval.phase36.bench", "--feed", str(tmp)], stdout=f
        )
    try:
        while not log.read_text() and feed.poll() is None:
            time.sleep(0.1)
        busy = ask()
    finally:
        feed.terminate()
        feed.wait()
    a, b = (sum(v for k, v in x.items() if k[:3] in ("one", "all")) for x in (alone, busy))
    return {
        "data part alone": alone, "data part during imports": busy,
        "imports meanwhile": len(log.read_text().splitlines()),
        "extra seconds per question": round((b - a) / (len(ONE) + len(ALL)), 3),
        "extra percent of the data part": round(100 * (b / a - 1), 1),
    }  # fmt: skip


def feed(tmp: Path) -> None:
    """Import deliveries without a pause, as the scheduler starts them: in a process of its own."""
    low_priority()  # as the import-ssb command does
    settings, engine = rig(tmp)
    now = END
    for n in range(2, 10000):
        # a large delivery: 40,000 rows of the newest day
        start, now = now, now + timedelta(hours=6)
        globals()["END"] = now
        make(40000, tmp / "inbox", start=start, name=str(n))
        r = import_ssb(settings, engine=engine, now=now)
        print(r["state"], r["seconds"], flush=True)


def main() -> None:
    """Print and save one JSON object per size."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rows", type=float, nargs="+", default=[1, 5, 20], help="millions")
    ap.add_argument("--work", type=Path, default=Path("data/bench36"))
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--old", action="store_true", help="measure the way before Phase 36 too")
    ap.add_argument("--during", action="store_true", help="also answer while importing")
    ap.add_argument("--feed", type=Path, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.feed:
        feed(a.feed)
        return
    for millions in a.rows:
        rows = int(millions * 1e6)
        tmp = a.work / f"{millions:g}m"
        shutil.rmtree(tmp, ignore_errors=True)
        settings, engine = rig(tmp)
        file = make(rows, tmp / "inbox")
        t0 = time.perf_counter()
        r = import_ssb(settings, engine=engine, now=END)
        res: dict[str, Any] = {
            "rows": r["tables"]["positions"]["added"], "state": r["state"],
            "history_import_s": round(time.perf_counter() - t0, 1),
        }  # fmt: skip
        shutil.copy(file, tmp / "old.parquet")
        end = globals()["END"]
        globals()["END"] = end + timedelta(hours=6)
        make(max(1500, rows // (MONTHS * 120)), tmp / "inbox", start=end, name="1")
        r = import_ssb(settings, engine=engine, now=globals()["END"])
        globals()["END"] = end
        res |= {"delivery_rows": r["tables"]["positions"]["added"], "delivery_s": r["seconds"]}
        res["store_mb"] = round(
            sum(p.stat().st_size for p in (tmp / "storage").rglob("*") if p.is_file()) / 1e6, 1
        )
        res["after"] = after(settings, engine)
        if a.old:
            res["before"] = before(tmp / "old.parquet", tmp)
        if a.during:
            res["during"] = during(tmp)
        res["max_memory_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
        print(json.dumps(res, indent=1), flush=True)
        if a.out:
            with a.out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(res) + "\n")
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
