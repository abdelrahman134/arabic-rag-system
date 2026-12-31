"""When to import: the schedule that the admin page changes, and the service that follows it.

The service (``python -m app.cli ssb-scheduler``) keeps nothing in memory that matters: the
schedule, the last planned time that was handled and the retries are in ``app_settings``, so it
goes on correctly after a restart. Every import is its own low-priority process.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.db.models import IngestRun
from app.services.audit import audit
from app.ssb_import.run import SOURCE, close_interrupted, get_value, is_running, set_value

logger = logging.getLogger(__name__)
SCHEDULE_KEY = "ssb_schedule"
STATE_KEY = "ssb_schedule_state"
REQUEST_KEY = "ssb_import_request"
HEARTBEAT_KEY = "ssb_scheduler_seen"
RETRY_AFTER = timedelta(minutes=15)
RETRIES = 3
GRACE = timedelta(hours=2)
ALIVE = timedelta(seconds=60)


class Schedule(BaseModel):
    """What the admin page stores."""

    model_config = ConfigDict(extra="forbid")

    on: bool = False
    paused: bool = False
    kind: Literal["every", "at"] = "every"
    every_minutes: int = Field(default=360, ge=5, le=7 * 24 * 60)
    times: list[str] = Field(default_factory=list, max_length=48)  # "06:30", local
    zone: str = "Africa/Cairo"
    #: planned times of "every" are counted from here
    anchor: datetime = datetime(2026, 1, 1, tzinfo=UTC)

    @field_validator("times")
    @classmethod
    def _clock(cls, v: list[str]) -> list[str]:
        return sorted({clock_time.fromisoformat(t).strftime("%H:%M") for t in v})

    @field_validator("zone")
    @classmethod
    def _zone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError("unknown time zone") from e
        return v

    @model_validator(mode="after")
    def _some_time(self) -> Schedule:
        if self.kind == "at" and not self.times:
            raise ValueError("no time of day given")
        return self

    @property
    def active(self) -> bool:
        """On and not paused."""
        return self.on and not self.paused

    def after(self, t: datetime) -> datetime:
        """The first planned time later than ``t``."""
        if self.kind == "every":
            step = timedelta(minutes=self.every_minutes)
            return self.anchor + step * ((t - self.anchor) // step + 1)
        zone, day = ZoneInfo(self.zone), t.astimezone(ZoneInfo(self.zone)).date()
        for i in range(3):
            for x in self.times:
                at = datetime.combine(day + timedelta(days=i), clock_time.fromisoformat(x), zone)
                # through UTC: an hour that the clock change skips becomes the next real one
                if at.astimezone(UTC) > t:
                    return at.astimezone(UTC)
        raise AssertionError("a day has at least one planned time")

    def longest_wait(self) -> timedelta:
        """The longest time between two planned imports."""
        return max(self._waits())

    def shortest_wait(self) -> timedelta:
        """The shortest time between two planned imports."""
        return min(self._waits())

    def _waits(self) -> list[timedelta]:
        if self.kind == "every":
            return [timedelta(minutes=self.every_minutes)]
        m = [int(t[:2]) * 60 + int(t[3:]) for t in self.times]
        nexts = [*m[1:], m[0] + 24 * 60]
        return [timedelta(minutes=b - a) for a, b in zip(m, nexts, strict=True)]


def schedule(s: Session) -> Schedule:
    """The stored schedule; off until somebody turns it on."""
    return Schedule.model_validate(get_value(s, SCHEDULE_KEY, {}))


def runs(s: Session, limit: int = 20) -> list[IngestRun]:
    """The newest imports first."""
    return list(
        s.scalars(
            select(IngestRun)
            .where(IngestRun.source == SOURCE)
            .order_by(IngestRun.started_at.desc())
            .limit(limit)
        )
    )


def usual_seconds(s: Session) -> float:
    """How long an import really takes: the longest of the last five that ended well. The first
    load of the whole history counts only as long as there is nothing else."""
    done = [r.stats for r in runs(s, 40) if r.stats.get("state") == "done"]
    usual = [x for x in done if not x.get("first") and not x.get("dry_run")] or done
    return max((float(x.get("seconds") or 0) for x in usual[:5]), default=0.0)


def is_late(plan: Schedule, until: datetime | None, now: datetime) -> bool:
    """The data is older than the schedule allows. A schedule that is off allows any age."""
    if not plan.active or until is None:
        return False
    return now - until > plan.longest_wait() + GRACE


class Job(Protocol):
    """A running import."""

    def poll(self) -> int | None:
        """None while it is running."""
        ...


def start_process(kind: str, by: str, dry_run: bool) -> Job:
    """``import-ssb`` as its own process: a crash of it never stops the scheduler."""
    cmd = [sys.executable, "-m", "app.cli", "import-ssb", "--kind", kind, "--by", by]
    code = str(Path(__file__).resolve().parents[2])  # found from any working directory
    paths = [code, *filter(None, [os.environ.get("PYTHONPATH")])]
    env = os.environ | {"PYTHONPATH": os.pathsep.join(paths)}
    return subprocess.Popen(cmd + (["--dry-run"] if dry_run else []), env=env)


class Scheduler:
    """One step at a time; the clock and the start of a job are given from outside."""

    def __init__(
        self,
        engine: Engine,
        root: Path,
        start: Callable[[str, str, bool], Job] = start_process,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``root``: the store (:class:`app.ssb_import.history.History`)."""
        self.engine, self.root, self.start, self.now = engine, root, start, now
        self.job: Job | None = None
        self.kind = self.by = ""
        self.before: Any = None  # the newest run when the job was started

    def tick(self) -> str:
        """Do what is due now; returns the kind of the import that was started."""
        now = self.now()
        with Session(self.engine) as s:
            set_value(s, HEARTBEAT_KEY, now.isoformat())
            s.commit()
            if self.job is not None:
                code = self.job.poll()
                if code is None:
                    return ""
                self.job = None
                self._not_recorded(s, now, code)
                self._ended(s, now)
                s.commit()
            if is_running(self.engine, self.root):  # started by hand on the command line
                return ""
            if close_interrupted(s, now):
                self._failed(s, now)
            s.commit()
            kind, by, dry_run = self._due(s, now)
            newest = next(iter(runs(s, 1)), None)
            self.before = newest.id if newest is not None else None
            s.commit()
        if kind:
            self.kind, self.by = kind, by
            self.job = self.start(kind, by, dry_run)
        return kind

    def _state(self, s: Session) -> dict[str, Any]:
        return dict(get_value(s, STATE_KEY, {}))

    def _due(self, s: Session, now: datetime) -> tuple[str, str, bool]:
        asked = get_value(s, REQUEST_KEY)
        if asked:
            set_value(s, REQUEST_KEY, None)
            return "manual", str(asked.get("by", "")), bool(asked.get("dry_run"))
        plan, state = schedule(s), self._state(s)
        if not plan.active:
            return "", "", False
        # Planned times count from the moment at which the schedule was turned on or changed.
        handled = datetime.fromisoformat(state.get("handled") or plan.anchor.isoformat())
        if plan.after(max(handled, plan.anchor)) <= now:
            # however many times were missed: one import fetches everything since the last one
            set_value(s, STATE_KEY, {"handled": now.isoformat(), "tries": 0})
            return "schedule", "", False
        retry = state.get("retry_at")
        if retry and datetime.fromisoformat(retry) <= now:
            set_value(s, STATE_KEY, state | {"retry_at": None})
            return "retry", "", False
        return "", "", False

    def _not_recorded(self, s: Session, now: datetime, code: int) -> None:
        """An import that died before it wrote anything (3: another one was running)."""
        newest = next(iter(runs(s, 1)), None)
        if code in (0, 3) or (newest is not None and newest.id != self.before):
            return
        said = {"state": "failed", "kind": self.kind, "by": self.by, "error": "internal"}
        s.add(IngestRun(started_at=now, finished_at=now, source=SOURCE, stats=said))
        s.flush()

    def _ended(self, s: Session, now: datetime) -> None:
        last = next(iter(runs(s, 1)), None)
        ok = last is not None and last.stats.get("state") in ("done", "cancelled")
        if ok and last is not None and last.stats.get("dry_run"):
            return
        if ok:
            state = self._state(s)
            set_value(s, STATE_KEY, state | {"tries": 0, "retry_at": None, "gave_up": False})
        elif self.kind != "manual" and last is not None and last.finished_at is not None:
            self._failed(s, now)

    def _failed(self, s: Session, now: datetime) -> None:
        """Try again a little later, at most three times; then the page shows a warning."""
        if not schedule(s).active:
            return
        state = self._state(s)
        tries = int(state.get("tries", 0))
        if tries < RETRIES:
            state |= {"tries": tries + 1, "retry_at": (now + RETRY_AFTER).isoformat()}
        else:
            state |= {"retry_at": None, "gave_up": True}
            audit(s, "ssb_import_gave_up", username="system", target_type="ssb_import")
        set_value(s, STATE_KEY, state)


def change(s: Session, new: Schedule, now: datetime) -> Schedule:
    """Store a schedule. New planned times count from now, so a change never starts at once an
    import for a time before the change."""
    new = new.model_copy(update={"anchor": now})
    set_value(s, SCHEDULE_KEY, new.model_dump(mode="json"))
    set_value(s, STATE_KEY, {"handled": now.isoformat(), "tries": 0})
    return new


def serve(engine: Engine, root: Path, every_s: float = 2.0) -> None:
    """The service. A lost database connection is only a pause."""
    scheduler = Scheduler(engine, root)
    while True:
        try:
            scheduler.tick()
        except Exception as e:
            logger.warning("scheduler step failed: %s", type(e).__name__)
        time.sleep(every_s)


__all__ = ["Schedule", "Scheduler", "change", "is_late", "schedule", "serve", "usual_seconds"]
