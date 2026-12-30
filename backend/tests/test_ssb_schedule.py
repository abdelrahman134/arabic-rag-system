"""The schedule with a fake clock: planned times, catch-up, retries, and the network gateway."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from sqlalchemy.types import BigInteger

from app.db.models import Base, IngestRun
from app.ssb_import import gateway
from app.ssb_import.run import SOURCE, get_value, only_one, set_value
from app.ssb_import.schedule import (
    REQUEST_KEY,
    STATE_KEY,
    Schedule,
    Scheduler,
    change,
    is_late,
    runs,
    schedule,
    usual_seconds,
)

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)


@compiles(BigInteger, "sqlite")
def _numbered(*_: Any, **__: Any) -> str:
    return "INTEGER"


class Machine:
    """A computer with a clock that the test moves, and imports that take two minutes."""

    def __init__(self, tmp: Path) -> None:
        self.engine: Engine = create_engine(f"sqlite:///{tmp / 'a.db'}", poolclass=NullPool)
        Base.metadata.create_all(self.engine)
        self.t, self.root = T0, tmp / "store"
        self.log: list[tuple[str, datetime]] = []
        self.result, self.takes = "done", timedelta(minutes=2)
        self.boot()

    def boot(self) -> None:
        """Start of the service, also after a power cut."""
        self.scheduler = Scheduler(self.engine, self.root, self._start, lambda: self.t)

    def _start(self, kind: str, by: str, dry_run: bool) -> Any:
        self.log.append((kind, self.t))
        end, run = self.t + self.takes, uuid.uuid4()
        with Session(self.engine) as s:
            stats = {"state": "running", "kind": kind, "by": by}
            s.add(IngestRun(id=run, started_at=self.t, source=SOURCE, stats=stats))
            s.commit()
        result = self.result

        class Job:
            def poll(_self) -> int | None:
                if self.t < end:
                    return None
                with Session(self.engine) as s:
                    r = s.get(IngestRun, run)
                    assert r is not None
                    r.finished_at = end
                    r.stats = r.stats | {"state": result, "seconds": self.takes.total_seconds()}
                    s.commit()
                return 0

        return Job()

    def run(self, long: timedelta, step: timedelta = timedelta(minutes=1)) -> list[tuple[str, str]]:
        """Let time pass; returns what was started, with the time."""
        self.log.clear()
        end = self.t + long
        while self.t < end:
            self.t += step
            self.scheduler.tick()
        return [(k, f"{t:%d %H:%M}") for k, t in self.log]

    def set(self, **kw: Any) -> None:
        with Session(self.engine) as s:
            change(s, Schedule(**kw), self.t)
            s.commit()

    def ask(self, key: str, value: Any = None, default: Any = None) -> Any:
        with Session(self.engine) as s:
            if value is not None:
                set_value(s, key, value)
                s.commit()
            return get_value(s, key, default)


@pytest.fixture
def pc(tmp_path: Path) -> Iterator[Machine]:
    yield Machine(tmp_path)


def test_nothing_starts_before_it_is_turned_on(pc: Machine) -> None:
    with Session(pc.engine) as s:
        first = schedule(s)
    assert (first.on, first.every_minutes, first.zone) == (False, 360, "Africa/Cairo")
    assert pc.run(24 * HOUR, timedelta(minutes=10)) == []


def test_from_six_hours_to_one_at_once(pc: Machine) -> None:
    pc.set(on=True)
    assert pc.run(13 * HOUR) == [("schedule", "01 12:00"), ("schedule", "01 18:00")]
    pc.set(on=True, every_minutes=60)
    assert pc.run(3 * HOUR) == [
        ("schedule", "01 20:00"),
        ("schedule", "01 21:00"),
        ("schedule", "01 22:00"),
    ]
    pc.set(on=True, paused=True, every_minutes=60)
    assert pc.run(5 * HOUR) == []


def test_fixed_times_are_local_also_when_the_clock_changes() -> None:
    plan = Schedule(on=True, kind="at", times=["18:00", "02:30"])
    assert plan.times == ["02:30", "18:00"]
    assert plan.after(T0) == datetime(2026, 12, 1, 16, 0, tzinfo=UTC)
    assert plan.after(datetime(2026, 12, 1, 16, 0, tzinfo=UTC)) == datetime(
        2026, 12, 2, 0, 30, tzinfo=UTC
    )
    # summer time in Cairo: 18:00 is an hour earlier in UTC
    assert plan.after(datetime(2026, 7, 1, 9, tzinfo=UTC)).hour == 15
    # 00:30 does not exist in the night of the change (24 April 2026)
    night = Schedule(on=True, kind="at", times=["00:30"])
    t = datetime(2026, 4, 22, 12, tzinfo=UTC)
    got = []
    for _ in range(4):
        t = night.after(t)
        got.append(t)
    assert len({x.date() for x in got}) == 4
    assert (plan.shortest_wait(), plan.longest_wait()) == (
        timedelta(hours=8, minutes=30),
        timedelta(hours=15, minutes=30),
    )


def test_one_catch_up_after_a_day_off(pc: Machine) -> None:
    pc.set(on=True)
    pc.run(7 * HOUR)
    pc.t += 26 * HOUR  # asleep, 4 planned times missed
    pc.boot()
    assert pc.run(4 * HOUR) == [("schedule", "02 15:01"), ("schedule", "02 18:00")]


def test_import_now_does_not_move_the_plan_and_never_runs_twice(pc: Machine) -> None:
    pc.set(on=True)
    pc.run(4 * HOUR)
    pc.ask(REQUEST_KEY, {"by": "sara"})
    assert pc.run(3 * HOUR) == [("manual", "01 10:01"), ("schedule", "01 12:00")]
    pc.takes = timedelta(hours=7)  # longer than the plan: the next one waits, only one follows
    assert pc.run(18 * HOUR) == [
        ("schedule", "01 18:00"),
        ("schedule", "02 01:00"),
    ]


def test_a_failed_import_is_tried_three_times_then_a_warning(pc: Machine) -> None:
    pc.set(on=True)
    pc.result = "failed"
    assert pc.run(11 * HOUR) == [
        ("schedule", "01 12:00"),
        ("retry", "01 12:17"),
        ("retry", "01 12:34"),
        ("retry", "01 12:51"),
    ]
    assert pc.ask(STATE_KEY)["gave_up"] is True
    pc.result = "done"
    assert pc.run(2 * HOUR) == [("schedule", "01 18:00")]
    assert pc.ask(STATE_KEY)["gave_up"] is False
    pc.result = "cancelled"  # somebody wanted that
    assert pc.run(6 * HOUR) == [("schedule", "02 00:00")]


def test_a_power_cut_during_an_import_is_repaired(pc: Machine) -> None:
    pc.set(on=True)
    pc.takes = 2 * HOUR
    pc.run(6 * HOUR)
    pc.boot()  # the import has died with the computer
    assert pc.run(1 * HOUR) == [("retry", "01 12:16")]
    with Session(pc.engine) as s:
        old = s.scalars(select(IngestRun).order_by(IngestRun.started_at)).first()
        assert old is not None and old.stats["error"] == "interrupted"


def test_an_import_from_the_command_line_is_waited_for(pc: Machine) -> None:
    pc.set(on=True)
    with only_one(pc.engine, pc.root):
        assert pc.run(7 * HOUR) == []
    assert pc.run(1 * HOUR) == [("schedule", "01 13:01")]


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "at"},
        {"kind": "at", "times": ["25:00"]},
        {"every_minutes": 1},
        {"zone": "Mars/Base"},
        {"zone": "../etc/passwd"},
    ],
)
def test_wrong_schedules_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Schedule(on=True, **bad)


def test_the_time_that_an_import_takes(pc: Machine) -> None:
    def add(minutes: int, seconds: float, **more: Any) -> None:
        with Session(pc.engine) as s:
            stats = {"state": "done", "seconds": seconds} | more
            t = T0 + timedelta(minutes=minutes)
            s.add(IngestRun(started_at=t, source=SOURCE, stats=stats))
            s.commit()

    def usual() -> float:
        with Session(pc.engine) as s:
            return usual_seconds(s)

    assert usual() == 0
    add(1, 4000, first=True)
    assert usual() == 4000
    add(2, 90)
    add(3, 300)
    add(4, 5, dry_run=True)
    assert usual() == 300


def test_late_only_when_a_schedule_is_on() -> None:
    until = T0.replace(tzinfo=UTC)

    def on(**kw: Any) -> Schedule:
        return Schedule(on=True, **kw)

    assert not is_late(on(), until, until + 8 * HOUR)
    assert is_late(on(), until, until + 8.1 * HOUR)
    assert not is_late(Schedule(), until, until + 900 * HOUR)
    assert not is_late(on(paused=True), until, until + 900 * HOUR)


def test_the_gateway_reaches_the_source_and_nothing_else() -> None:
    assert gateway.address("http://ssb.local:8080/api") == ("ssb.local", 8080)
    assert gateway.address("https://ssb.local/api") == ("ssb.local", 443)
    assert gateway.address("postgresql://10.0.0.5/ais") == ("10.0.0.5", 5432)
    assert gateway.address("") is None and gateway.address("ftp://x") is None

    async def talk() -> bytes:
        async def echo(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            w.write(b"from the source: " + await r.readline())
            await w.drain()
            w.close()

        source = await asyncio.start_server(echo, "127.0.0.1", 0)
        gate = await gateway.serve(source.sockets[0].getsockname()[:2], "127.0.0.1", 0)
        r, w = await asyncio.open_connection(*gate.sockets[0].getsockname()[:2])
        w.write(b"hello\n")
        got = await asyncio.wait_for(r.read(), 5)
        gate.close()
        source.close()
        return got

    assert asyncio.run(talk()) == b"from the source: hello\n"


def test_an_import_that_dies_at_once_is_a_failure_and_not_forgotten(pc: Machine) -> None:
    """The process ended before it could write anything, after an earlier good import."""
    pc.set(on=True, every_minutes=60)
    pc.run(timedelta(minutes=70))
    good = pc._start

    class Dead:
        def poll(self) -> int:
            return 1

    def dies(kind: str, by: str, dry_run: bool) -> Any:
        pc.log.append((kind, pc.t))
        return Dead()

    pc.scheduler.start = dies
    started = pc.run(timedelta(minutes=75))
    assert [k for k, _ in started] == ["schedule", "retry"]
    with Session(pc.engine) as s:
        last = runs(s, 1)[0]
        assert (last.stats["state"], last.stats["error"]) == ("failed", "internal")
        assert last.stats["kind"] == "retry" and last.finished_at is not None
    pc.scheduler.start = good
    assert pc.run(timedelta(minutes=20))[0][0] == "retry"


def test_the_import_process_starts_from_any_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.ssb_import import schedule as plans

    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.chdir(tmp_path)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(plans.subprocess, "Popen", lambda cmd, **kw: seen.update(cmd=cmd, **kw))
    plans.start_process("manual", "root", False)
    import subprocess

    monkeypatch.undo()
    r = subprocess.run([*seen["cmd"][:3], "--help"], cwd=tmp_path, env=seen.get("env"),
                       capture_output=True, text=True)  # fmt: skip
    assert r.returncode == 0, r.stderr
