"""``import-ssb``: fetch, check, merge and publish one delivery. Safe to run twice."""

from __future__ import annotations

import fcntl
import logging
import os
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import Settings
from app.db.models import AppSetting, Document, IngestRun, Role
from app.db.session import get_engine
from app.services.audit import audit
from app.ssb_import import merge
from app.ssb_import.config import ImportConfig, Table, load
from app.ssb_import.errors import Cancelled, ImportFailed
from app.ssb_import.history import History, TableState, quote
from app.ssb_import.sources import SourceAdapter, source_for
from app.understanding.layer import DATASETS

logger = logging.getLogger(__name__)
SOURCE = "ssb-import"  # marks our rows in ingest_runs
CANCEL_KEY = "ssb_import_cancel"
RETENTION_KEY = "ssb_retention_months"
LOCK_ID = 7_360_001
MIN_FREE_BYTES = 2 * 1024**3


class Busy(Exception):
    """An import is running already."""


# ----------------------------------------------------------------- settings in Postgres
def get_value(s: Session, key: str, default: Any = None) -> Any:
    """A stored value of the import."""
    row = s.get(AppSetting, key)
    return default if row is None else row.value


def set_value(s: Session, key: str, value: Any, by: uuid.UUID | None = None) -> None:
    """Store a value of the import."""
    row = s.get(AppSetting, key)
    if row is None:
        s.add(AppSetting(key=key, value=value, updated_by=by))
    else:
        row.value, row.updated_at, row.updated_by = value, datetime.now(UTC), by


# --------------------------------------------------------------------------- one at a time
@contextmanager
def only_one(engine: Engine, root: Path) -> Iterator[None]:
    """Held by the running import; the system releases it when the process ends in any way."""
    if engine.dialect.name == "postgresql":
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            if not c.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_ID}):
                raise Busy
            try:
                yield
            finally:
                c.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_ID})
        return
    root.mkdir(parents=True, exist_ok=True)
    with (root / "lock").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Busy from e
        yield


def is_running(engine: Engine, root: Path) -> bool:
    """Whether an import holds the lock."""
    try:
        with only_one(engine, root):
            return False
    except Busy:
        return True


def close_interrupted(s: Session, now: datetime) -> list[IngestRun]:
    """Runs that a crash or a power cut ended. Only called while no import is running."""
    lost = [
        r
        for r in s.scalars(
            select(IngestRun).where(IngestRun.source == SOURCE, IngestRun.finished_at.is_(None))
        )
    ]
    for r in lost:
        r.finished_at = now
        r.stats = dict(r.stats) | {"state": "failed", "error": "interrupted", "step": ""}
    return lost


# ------------------------------------------------------------------------------ the run
class _Watch:
    """Progress for the page, and the Cancel button."""

    def __init__(self, make: sessionmaker[Session], run: uuid.UUID, stats: dict[str, Any]) -> None:
        self.make, self.run, self.stats = make, run, stats
        self.con: duckdb.DuckDBPyConnection | None = None
        self.cancelled, self.final = threading.Event(), threading.Event()
        self._last = 0.0
        self._thread = threading.Thread(target=self._poll, daemon=True)
        self._thread.start()

    def _poll(self) -> None:
        while not self.final.wait(1.0):
            try:
                with self.make() as s:
                    if get_value(s, CANCEL_KEY) == str(self.run):
                        self.cancelled.set()
                        if self.con is not None:
                            self.con.interrupt()
            except Exception:  # the database may be away for a moment: the import goes on
                logger.warning("cancel check failed")

    def tick(self, rows: int = 0) -> None:
        if self.cancelled.is_set():
            raise Cancelled
        self.stats["fetched"] = rows
        if time.monotonic() - self._last >= 1:
            self.save()

    def step(self, name: str, table: str = "") -> None:
        self.stats |= {"step": name, "table": table, "fetched": 0}
        self.tick()
        self.save()

    def save(self) -> None:
        self._last = time.monotonic()
        with self.make() as s:
            r = s.get(IngestRun, self.run)
            if r is not None:
                r.stats = dict(self.stats)
            s.commit()


def since(t: Table, ts: TableState, cfg: ImportConfig, now: datetime) -> str | None:
    """Where to read on: the last mark, a little earlier again. None: from the beginning."""
    if t.delivery == "full" or t.cursor is None or not ts.marks:
        return None
    if t.cursor.kind == "time":
        at = datetime.fromisoformat(ts.marks[-1][1]) - timedelta(hours=cfg.overlap_hours)
        if cfg.times == "iso":
            return at.isoformat() + "Z"
        unit = 1000 if cfg.times == "epoch_ms" else 1
        return str(int(at.replace(tzinfo=UTC).timestamp() * unit))
    limit = now - timedelta(hours=cfg.overlap_hours)
    old = [v for at_, v in ts.marks if datetime.fromisoformat(at_) <= limit]
    return old[-1] if old else ts.marks[0][1]


def _mark(ts: TableState, value: str | None, t: Table, cfg: ImportConfig, now: datetime) -> None:
    """Remember the highest value; it never moves back."""
    if value is None or t.cursor is None:
        return
    as_time = t.cursor.kind == "time"
    if as_time:
        value = datetime.fromisoformat(value).isoformat()
    if ts.marks:
        last = ts.marks[-1][1]
        value = max(value, last) if as_time else str(max(int(value), int(last)))
    ts.marks.append([now.isoformat(), value])
    limit = now - timedelta(hours=cfg.overlap_hours)
    older = [m for m in ts.marks if datetime.fromisoformat(m[0]) <= limit]
    ts.marks = older[-1:] + [m for m in ts.marks if datetime.fromisoformat(m[0]) > limit]


def ensure_documents(s: Session, settings: Settings, names: list[str]) -> None:
    """Who may read a table is decided by its document. One that exists is never changed."""
    for name in names:
        d = DATASETS[name]
        if s.scalar(select(Document.id).where(Document.document_key == d.document_key)):
            continue
        roles = list(s.scalars(select(Role).where(Role.name.in_(settings.default_document_roles))))
        s.add(Document(document_key=d.document_key, title=f"SSB: {d.en}", roles=roles))


def _connect(settings: Settings, work: Path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect((work / "work.duckdb").as_posix())
    con.execute(f"SET threads={settings.ssb.import_threads}")
    con.execute(f"SET memory_limit='{settings.ssb.import_memory_gb}GB'")
    con.execute(f"SET temp_directory='{work.as_posix()}'")
    return con


def _drop_run(h: History, run: str) -> None:
    """Remove what an unpublished run has written."""
    for p in (h.root / "data").rglob(f"{run}-*.parquet"):
        p.unlink()
    shutil.rmtree(h.root / "archive" / run, ignore_errors=True)


def import_ssb(
    settings: Settings,
    *,
    by: str = "",
    kind: str = "manual",
    dry_run: bool = False,
    compare: bool = False,
    now: datetime | None = None,
    engine: Engine | None = None,
    source: SourceAdapter | None = None,
    before_publish: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """One delivery. Returns what the page shows; raises only :class:`Busy`.

    ``compare``: read everything from the source again and save nothing. ``added`` is then what is
    missing here and ``corrected`` what differs; both must be 0."""
    dry_run = dry_run or compare
    now = now or datetime.now(UTC)
    engine = engine or get_engine(settings)
    make = sessionmaker(bind=engine, expire_on_commit=False)
    h = History(settings.storage_root)
    with only_one(engine, h.root):
        run = uuid.uuid4()
        stats: dict[str, Any] = {
            "state": "running", "kind": kind, "by": by, "dry_run": dry_run, "step": "connect",
            "table": "", "fetched": 0, "tables": {}, "first": not h.current_name(),
        }  # fmt: skip
        with make() as s:
            close_interrupted(s, now)
            s.add(IngestRun(id=run, started_at=now, source=SOURCE, stats=dict(stats)))
            audit(s, "ssb_import_started", username=by or "system", target_type="ssb_import",
                  target_id=run, details={"kind": kind, "dry_run": dry_run})  # fmt: skip
            s.commit()
        watch = _Watch(make, run, stats)
        t0 = time.monotonic()
        try:
            _import(
                settings, h, watch, run.hex, dry_run, compare, now, make, source, before_publish
            )
            stats["state"] = "done"
        except ImportFailed as e:
            stats |= {"state": "cancelled" if isinstance(e, Cancelled) else "failed",
                      "error": e.code, "detail": e.detail}  # fmt: skip
        except duckdb.InterruptException:
            stats |= {"state": "cancelled", "error": "cancelled", "detail": ""}
        except Exception as e:
            # the text can hold paths or data: only the kind of error is kept
            logger.exception("ssb import failed")
            full = isinstance(e, OSError) and e.errno == 28
            stats |= {"state": "failed", "error": "disk_full" if full else "internal",
                      "detail": type(e).__name__}  # fmt: skip
        finally:
            watch.final.set()
        if stats["state"] != "done" or dry_run:
            _drop_run(h, run.hex)
        shutil.rmtree(h.root / "work" / run.hex, ignore_errors=True)
        stats |= {"seconds": round(time.monotonic() - t0, 1), "step": "", "table": ""}
        with make() as s:
            r = s.get(IngestRun, run)
            if r is not None:
                r.stats = dict(stats)
                r.finished_at = now + timedelta(seconds=stats["seconds"])
            told: dict[str, Any] = {
                k: stats[k] for k in ("error", "detail", "seconds") if k in stats
            }
            audit(s, f"ssb_import_{stats['state']}", username=by or "system",
                  target_type="ssb_import", target_id=run, details=told)  # fmt: skip
            s.commit()
    return stats | {"run": str(run)}


def _import(
    settings: Settings,
    h: History,
    watch: _Watch,
    run: str,
    dry_run: bool,
    compare: bool,
    now: datetime,
    make: sessionmaker[Session],
    source: SourceAdapter | None,
    before_publish: Callable[[], None] | None,
) -> None:
    stats = watch.stats
    cfg = load(settings.ssb.import_config)
    h.root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(h.root).free < MIN_FREE_BYTES:
        raise ImportFailed("disk_full")
    source = source or source_for(cfg, settings.ssb, lambda x: _wait(x, watch))
    h.tidy()  # what a crash left behind
    old = h.current()
    state = old.next(run, now)
    work = h.root / "work" / run
    work.mkdir(parents=True)
    con = _connect(settings, work)
    watch.con = con
    try:
        con.execute("SET TimeZone=?", [cfg.time_zone])
        m = merge.Merger(con, h, state, run)
        months: set[str] = set()
        for name, t in cfg.tables.items():
            ts = state.tables.setdefault(name, TableState())
            watch.step("fetch", name)
            start, seen = since(t, ts, cfg, now), ts.files_done
            if compare:
                start, seen = None, {}
            got = source.fetch(name, t, start, seen, work, watch.tick)
            if not got.files or not got.columns:
                if t.delivery == "full" and cfg.source.type != "folder" and ts.rows:
                    raise ImportFailed("copy_too_small", name)  # an empty copy deletes nothing
                stats["tables"][name] = asdict(merge.Counts()) | {"rows": ts.rows}
                continue
            watch.step("check", name)
            n = merge.stage(con, name, t, cfg, got, now)
            if n.rejected:
                to = h.root / "rejected" / run / f"{name}.parquet"
                merge.set_aside(con, name, to)
                stats.setdefault("reasons", {})[name] = {
                    str(k): int(v)
                    for k, v in con.execute(
                        f"SELECT _why, count(*) FROM {quote('s_' + name)} "
                        "WHERE _why IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 5"
                    ).fetchall()
                }
            stats["tables"][name] = asdict(n) | {"rows": ts.rows}
            if merge.too_bad(n, cfg):
                raise ImportFailed("too_many_bad", name)
            watch.step("merge", name)
            changed = m.table(name, t, cfg, n, now)
            stats["tables"][name] = asdict(n) | {"rows": ts.rows}
            if name == "positions":
                months = changed
            _mark(ts, merge.highest(con, name, t, cfg), t, cfg, now)
            ts.files_done |= got.seen
            for f in got.files:
                f.unlink()
        watch.step("summaries")
        m.days(months)
        if months:
            m.silences()
        with make() as s:
            keep = get_value(s, RETENTION_KEY)
        if keep:
            for ts in state.tables.values():
                ts.files = {
                    m: f
                    for m, f in ts.files.items()
                    if m in ("now", "none") or m >= f"{_limit(now, int(keep)):%Y-%m}"
                }
        stats["until"] = state.until.isoformat() if state.until else ""
        stats["state_name"] = state.name
        watch.step("publish")
    finally:
        con.close()
    if dry_run:
        return
    if before_publish:
        before_publish()
    with make() as s:
        ensure_documents(s, settings, [k for k, t in state.tables.items() if t.files])
        s.commit()
    watch.final.set()  # from here on it is too late to cancel
    if watch.cancelled.is_set():
        raise Cancelled
    h.publish(state)
    if keep:
        h.expire(_limit(now, int(keep)))


def _limit(now: datetime, months: int) -> datetime:
    """Retention, only after somebody chose it: full detail before this month goes, the daily
    summaries and the earlier values of the ship registers stay."""
    first = now.year * 12 + now.month - 1 - months
    return datetime(first // 12, first % 12 + 1, 1, tzinfo=UTC)


def _wait(seconds: float, watch: _Watch) -> None:
    """Sleep that Cancel can end."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        watch.tick(int(watch.stats.get("fetched", 0)))
        time.sleep(min(0.5, seconds))


def low_priority() -> None:
    """Chat comes first."""
    try:
        os.nice(19)
    except OSError:
        logger.warning("could not lower the priority")


__all__ = ["Busy", "import_ssb", "is_running", "low_priority"]
