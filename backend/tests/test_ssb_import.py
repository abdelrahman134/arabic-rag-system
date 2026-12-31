"""The scheduled import: nothing lost, nothing twice, and never a half state."""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Callable, Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from sqlalchemy.types import BigInteger

from app.core.settings import Settings, SsbSettings
from app.db.models import AuditLog, Base, IngestRun, Role
from app.services.storage import LocalStorage
from app.ssb_import import run as runner
from app.ssb_import.history import History, sources
from app.ssb_import.probe import probe
from app.ssb_import.run import Busy, import_ssb
from app.understanding.answer import write
from app.understanding.execute import run
from app.understanding.meaning import Meaning
from app.understanding.store import open_store
from eval.phase36.fake_source import CONFIG, PASSWORD, START, STEP, USER, World, serve


@compiles(BigInteger, "sqlite")
def _numbered(*_: Any, **__: Any) -> str:
    return "INTEGER"  # SQLite numbers rows by itself only for this type


class Rig:
    """An application with an empty store and the made-up source."""

    def __init__(self, tmp: Path, world: World, url: str) -> None:
        self.tmp, self.world = tmp, world
        self.engine: Engine = create_engine(
            f"sqlite:///{tmp / 'app.db'}", poolclass=NullPool, connect_args={"timeout": 30}
        )
        Base.metadata.create_all(self.engine)
        with Session(self.engine) as s:
            s.add(Role(id=1, name="chat_user"))
            s.commit()
        self.config: dict[str, Any] = deepcopy(CONFIG)
        self.settings = Settings(
            storage_root=tmp / "storage",
            ssb=SsbSettings(
                source_url=url,
                source_user=USER,
                source_password=SecretStr(PASSWORD),
                source_folder=tmp / "inbox",
                import_config=tmp / "source.yaml",
                import_threads=1,
            ),
        )
        (tmp / "inbox").mkdir()
        self.history = History(self.settings.storage_root)

    def go(self, **kw: Any) -> dict[str, Any]:
        self.settings.ssb.import_config.write_text(yaml.safe_dump(self.config), "utf-8")
        return import_ssb(self.settings, engine=self.engine, now=self.world.now, **kw)

    def rows(self, table: str = "positions") -> list[dict[str, Any]]:
        files = self.history.current().tables[table].files.values()
        with duckdb.connect() as con:
            cur = con.execute(
                f"SELECT * FROM {sources(self.history.path(p) for p, _ in files)} ORDER BY ALL"
            )
            cols = [d[0] for d in cur.description or []]
            return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]

    def days(self) -> list[tuple[Any, ...]]:
        files = self.history.current().tables["positions"].days.values()
        with duckdb.connect() as con:
            return con.execute(
                "SELECT mmsi, day, n, first, last, lat, lon, speed_max, round(speed_sum, 6), "
                "speed_n, round(km, 6), prev_time, prev_lat, prev_lon, gaps, gap_in, gap_max "
                f"FROM {sources(self.history.path(p) for p in files)} ORDER BY 1, 2"
            ).fetchall()

    def runs(self) -> list[dict[str, Any]]:
        with Session(self.engine) as s:
            return [r.stats for r in s.scalars(select(IngestRun).order_by(IngestRun.started_at))]

    def equals_the_truth(self) -> None:
        truth = self.world.truth()
        got = {r["id"]: r for r in self.rows()}
        assert set(got) == set(truth)
        assert len(self.rows()) == len(truth)
        for i, r in got.items():
            assert (r["speed"], r["lat"], r["mmsi"]) == (
                truth[i]["sog"],
                truth[i]["lat"],
                truth[i]["mmsi"],
            )


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    world = World(ships=6, days=30)
    with serve(world) as url:
        yield Rig(tmp_path, world, url)


def test_many_deliveries_equal_one_full_import(rig: Rig, tmp_path: Path) -> None:
    world = rig.world
    world.now = START
    n = 0
    while world.now < world.end:
        world.now = min(world.end, world.now + STEP)
        n += 1
        if n in (9, 40, 41, 42):  # deliveries that never came
            continue
        world.mode = "error" if n == 20 else ""
        out = rig.go()
        assert out["state"] == ("failed" if n == 20 else "done"), out
    rig.equals_the_truth()
    (tmp_path / "once").mkdir()
    once = Rig(tmp_path / "once", world, rig.settings.ssb.source_url)
    assert once.go()["state"] == "done"
    once.equals_the_truth()
    assert rig.days() == once.days()
    assert rig.rows("tracked") == once.rows("tracked")
    assert rig.rows("events") == once.rows("events")
    # the earlier destinations are still there, with the time at which they were replaced
    old = rig.history.current().tables["tracked"].earlier
    assert len(old) == 3
    assert len(rig.history.names()) <= 11


def test_the_same_delivery_twice_changes_nothing(rig: Rig) -> None:
    first = rig.go()
    before = rig.rows()
    again = rig.go()
    assert first["tables"]["positions"]["added"] == len(before)
    assert (again["tables"]["positions"]["added"], again["tables"]["positions"]["corrected"]) == (
        0,
        0,
    )
    assert rig.rows() == before


def test_bad_rows_are_put_aside_with_a_reason(rig: Rig) -> None:
    out = rig.go()
    assert out["tables"]["positions"]["rejected"] == len(rig.world.broken)
    files = list((rig.history.root / "rejected").rglob("positions.parquet"))
    with duckdb.connect() as con:
        got = con.execute(f"SELECT id, reason FROM '{files[0]}'").fetchall()
    assert {i for i, _ in got} == {x["id"] for x in rig.world.broken}
    assert {r for _, r in got} <= {
        "position out of range", "not a date: time", "no time", "not a number: speed", "MMSI",
        "time out of range",
    }  # fmt: skip


def test_too_many_bad_rows_reject_the_delivery(rig: Rig) -> None:
    rig.world.now = START + timedelta(days=5)
    rig.go()
    before, state = rig.rows(), rig.history.current_name()
    for x in rig.world.tables["positions"][::3]:
        x["lat"] = 500
    rig.world.now = rig.world.end
    out = rig.go()
    assert (out["state"], out["error"]) == ("failed", "too_many_bad")
    assert (rig.rows(), rig.history.current_name()) == (before, state)


@pytest.mark.parametrize(
    ("broken", "code"),
    [
        ("off", "source_off"),
        ("error", "source_error"),
        ("password", "source_login"),
        ("column", "column_missing"),
        ("config", "config_wrong"),
        ("table", "source_error"),
    ],
)
def test_a_failed_import_keeps_the_data_and_tells_no_secret(
    rig: Rig, broken: str, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)  # the libraries say the address when they say everything
    rig.world.now = START + timedelta(days=5)
    rig.go()
    before = rig.rows()
    rig.world.now = rig.world.end
    url = rig.settings.ssb.source_url
    if broken == "off":
        rig.settings.ssb.source_url = "http://127.0.0.1:9"
        rig.config["source"]["retries"] = 0
    elif broken == "password":
        rig.settings.ssb.source_password = SecretStr("wrong-secret")
    elif broken == "column":
        rig.world.renamed = {"sog": "speed_kn"}
    elif broken == "config":
        del rig.config["time_zone"]
    elif broken == "table":
        rig.config["tables"]["positions"]["source"] = "api/nothing"
    else:
        rig.world.mode, rig.config["source"]["retries"] = "error", 0
    out = rig.go()
    assert (out["state"], out["error"]) == ("failed", code)
    assert rig.rows() == before
    if broken == "column":
        assert out["detail"] == "positions: sog"
    with Session(rig.engine) as s:
        told = json.dumps(
            [out, rig.runs(), [a.details for a in s.scalars(select(AuditLog))], caplog.text]
        )
    for secret in ("wrong-secret", PASSWORD, url, "127.0.0.1"):
        assert secret not in told


def test_a_source_that_fails_now_and_then_is_asked_again(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "_wait", lambda s, w: None)
    rig.world.mode = "flaky"
    assert rig.go()["state"] == "done"
    rig.world.mode = ""
    rig.equals_the_truth()


def test_a_crash_before_publishing_changes_nothing(rig: Rig) -> None:
    rig.world.now = START + timedelta(days=5)
    rig.go()
    before = rig.rows()
    rig.world.now = rig.world.end

    class PowerCut(BaseException):
        pass

    def cut() -> None:
        raise PowerCut

    with pytest.raises(PowerCut):
        rig.go(before_publish=cut)
    assert rig.rows() == before
    assert rig.runs()[-1]["state"] == "running"  # nobody could write the end
    out = rig.go()
    assert out["state"] == "done"
    assert [r["state"] for r in rig.runs()] == ["done", "failed", "done"] or sorted(
        r["state"] for r in rig.runs()
    ) == ["done", "done", "failed"]
    rig.equals_the_truth()
    # nothing of the broken run is left among the working files
    used = rig.history.current().paths()
    for n in rig.history.names():
        used |= rig.history.load(n).paths()
    here = {
        p.relative_to(rig.history.root).as_posix()
        for p in (rig.history.root / "data").rglob("*.parquet")
    }
    assert here == used


def test_only_one_import_at_a_time(rig: Rig) -> None:
    def second() -> None:
        with pytest.raises(Busy):
            rig.go()

    assert rig.go(before_publish=second)["state"] == "done"


def test_cancel_leaves_the_old_data(rig: Rig) -> None:
    rig.world.now = START + timedelta(days=5)
    rig.go()
    before = rig.rows()
    rig.world.now = rig.world.end

    def press() -> None:
        import time

        with Session(rig.engine) as s:
            run = s.scalars(select(IngestRun).where(IngestRun.finished_at.is_(None))).one()
            runner.set_value(s, runner.CANCEL_KEY, str(run.id))
            s.commit()
        time.sleep(2.2)

    out = rig.go(before_publish=press)
    assert out["state"] == "cancelled"
    assert rig.rows() == before


def test_undo_goes_back_one_state(rig: Rig) -> None:
    rig.world.now = START + timedelta(days=5)
    rig.go()
    before = rig.rows()
    rig.world.now = rig.world.end
    rig.go()
    rig.history.undo()
    assert rig.rows() == before
    with pytest.raises(LookupError):
        rig.history.undo()
    rig.go()
    rig.equals_the_truth()


def test_dry_run_counts_but_saves_nothing(rig: Rig) -> None:
    out = rig.go(dry_run=True)
    assert out["tables"]["positions"]["added"] == len(rig.world.truth())
    assert rig.history.current_name() == ""
    assert not [p for p in rig.history.root.rglob("*.parquet") if "rejected" not in p.parts]


def test_a_full_copy_updates_closes_and_is_not_believed_when_it_is_cut(rig: Rig) -> None:
    rig.config["tables"] = {"tracked": rig.config["tables"]["tracked"] | {"when_missing": "close"}}
    rig.go()
    gone = rig.world.fleet.pop()
    out = rig.go()
    assert out["tables"]["tracked"]["closed"] == 1
    assert gone[0] not in {r["mmsi"] for r in rig.rows("tracked")}
    rig.world.fleet = rig.world.fleet[:1]
    out = rig.go()
    assert (out["state"], out["error"]) == ("failed", "copy_too_small")
    assert len(rig.rows("tracked")) == 5


def test_an_older_version_never_replaces_a_newer_one(rig: Rig) -> None:
    rig.config["tables"] = {"tracked": rig.config["tables"]["tracked"]}
    rig.go()
    now = rig.rows("tracked")
    rig.world.now = START
    out = rig.go()
    assert out["tables"]["tracked"]["corrected"] == 0
    assert rig.rows("tracked") == now


def test_files_are_read_once_and_not_while_they_are_written(rig: Rig) -> None:
    rig.config["source"] = {"type": "folder", "settle_s": 0}
    rig.config["tables"] = {
        "positions": rig.config["tables"]["positions"] | {"source": "positions-*.csv"}
    }
    inbox = rig.settings.ssb.source_folder
    rig.world.now = START + timedelta(days=5)
    since = rig.world.now.isoformat().replace("+00:00", "Z")
    rig.world.export(inbox, "positions")
    rig.go()
    rig.world.now = rig.world.end
    part = rig.world.export(inbox, "positions", since)
    out = rig.go()
    assert out["tables"]["positions"]["added"] > 0
    rig.equals_the_truth()
    assert rig.go()["tables"]["positions"]["received"] == 0
    rig.config["source"]["settle_s"] = 3600
    part.write_text(part.read_text("utf-8") + "x\n", "utf-8")
    assert rig.go()["tables"]["positions"]["received"] == 0  # still fresh: next time
    rig.config["source"]["settle_s"] = 0
    out = rig.go()
    assert (out["state"], out["error"], out["detail"]) == ("failed", "file_broken", part.name)
    rig.equals_the_truth()


def test_times_without_a_zone_are_read_in_the_given_one(rig: Rig) -> None:
    rig.config["source"] = {"type": "folder", "settle_s": 0}
    t = rig.config["tables"]["positions"]
    del t["cursor"], t["updated"], t["id"]
    t["source"], t["columns"] = "p.csv", {"mmsi": "mmsi", "time": "at", "speed": "sog"}
    rig.config["tables"], rig.config["time_zone"] = {"positions": t}, "Africa/Cairo"
    (rig.settings.ssb.source_folder / "p.csv").write_text(
        "mmsi,at,sog\n622100001,2026-11-05 10:00:00,3\n622100001,2026-11-05 10:00:00,3\n"
        "622100001,2026-11-05T10:00:00Z,102.3\n",
        "utf-8",
    )
    out = rig.go()
    assert out["tables"]["positions"]["repeated"] == 1
    assert [(r["time"].hour, r["speed"]) for r in rig.rows()] == [(8, 3.0), (10, None)]


def test_a_silence_of_all_ships_is_a_missing_delivery(rig: Rig) -> None:
    lo, hi = START + timedelta(days=10), START + timedelta(days=11)
    rows = rig.world.tables["positions"]
    rig.world.tables["positions"] = [
        x for x in rows if not lo.isoformat() <= x["at"] < hi.isoformat()
    ]
    rig.go()
    found = rig.history.current().silences
    assert len(found) == 1
    assert datetime.fromisoformat(found[0][0]).replace(tzinfo=UTC) <= lo
    assert datetime.fromisoformat(found[0][1]).replace(tzinfo=UTC) >= hi


def test_growing_ids_instead_of_times(rig: Rig) -> None:
    rows = rig.world.tables["positions"]
    rows.sort(key=lambda x: x["received_at"])
    for i, x in enumerate(rows):
        x["seq"] = i
    seen: list[str] = []
    rig.config["tables"]["positions"]["cursor"] = {"column": "seq", "kind": "id", "param": "after"}
    rig.config["tables"] = {"positions": rig.config["tables"]["positions"]}
    keep: Callable[..., Any] = runner.since

    def spy(*a: Any) -> Any:
        seen.append(keep(*a))
        return keep(*a)

    runner.since = spy  # type: ignore[assignment]
    try:
        for days in (5, 5.25, 7):
            rig.world.now = START + timedelta(days=days)
            assert rig.go()["state"] == "done"
    finally:
        runner.since = keep
    assert seen[0] is None and int(seen[1]) > 0
    assert int(seen[2]) > int(seen[1])
    rig.equals_the_truth()


def _ask(rig: Rig, roles: list[int], **meaning: Any) -> tuple[Any, Any, str]:
    with Session(rig.engine) as s, open_store(s, roles, LocalStorage(rig.tmp / "storage")) as st:
        m = Meaning(domain="vessel_data", **meaning).canonical()
        out = run(m, st)
        return out, st.until, write(out, st, "en")


def test_questions_read_the_store_in_place_and_only_with_permission(rig: Rig) -> None:
    rig.go()
    ship = rig.world.fleet[2][0]
    truth = [x for x in rig.world.truth().values() if x["mmsi"] == ship]
    q: dict[str, Any] = {"dataset": "positions", "metric": "speed", "agg": "max"}
    out, until, _ = _ask(rig, [1], vessels=[ship], **q)
    assert out.rows == [{"value": max(x["sog"] for x in truth)}]
    assert until.isoformat() + "Z" == max(x["at"] for x in rig.world.truth().values())
    named, _, text = _ask(rig, [1], vessels=[rig.world.fleet[2][1]], **q)
    assert named.rows == out.rows and "FAKE STAR 002" in text
    nobody, _, text = _ask(rig, [2], vessels=[ship], **q)
    assert nobody.status == "unavailable" and ship not in text
    with (
        Session(rig.engine) as s,
        open_store(s, [1], LocalStorage(rig.tmp / "storage")) as st,
    ):
        with pytest.raises(duckdb.Error):
            st.con.execute("SELECT * FROM read_csv('/etc/passwd')")
        with pytest.raises(duckdb.Error):
            st.con.execute("DELETE FROM positions")


def test_the_new_data_is_used_at_once_also_new_names_and_values(rig: Rig) -> None:
    rig.go()
    q: dict[str, Any] = {"dataset": "tracked", "metric": "destination"}
    before, _, _ = _ask(rig, [1], vessels=["FAKE STAR 001"], **q)
    rig.world.fleet[1] = (rig.world.fleet[1][0], "RENAMED ONE")
    rig.world.now += timedelta(days=10)
    rig.go()
    assert _ask(rig, [1], vessels=["FAKE STAR 001"], **q)[0].status != "ok"
    after, _, _ = _ask(rig, [1], vessels=["RENAMED ONE"], **q)
    assert after.rows[0]["value"] != before.rows[0]["value"]


def test_a_question_that_runs_during_the_publish_sees_one_state(rig: Rig) -> None:
    rig.world.now = START + timedelta(days=5)
    rig.go()
    with Session(rig.engine) as s, open_store(s, [1], LocalStorage(rig.tmp / "storage")) as st:
        n = st.rows("SELECT count(*) n FROM positions")
        rig.world.now = rig.world.end
        rig.go()
        assert st.rows("SELECT count(*) n FROM positions") == n


def test_a_database_is_read_and_never_written(rig: Rig, pg_env: dict[str, str]) -> None:
    import psycopg

    from app.ssb_import.config import ImportConfig
    from app.ssb_import.errors import ImportFailed
    from app.ssb_import.sources import DatabaseSource

    where = (
        f"{pg_env.get('POSTGRES_HOST', 'localhost')}:{pg_env.get('POSTGRES_PORT', '5432')}"
        f"/{pg_env['POSTGRES_DB']}"
    )
    user, password = pg_env.get("POSTGRES_USER", "rag"), pg_env.get("POSTGRES_PASSWORD", "")
    rows = rig.world.rows("positions")
    for i, x in enumerate(rows):
        x["seq"] = i
    with psycopg.connect(f"postgresql://{where}", user=user, password=password) as con:
        cols = [c for c in rows[0] if c not in ("lat", "lon", "sog")]
        con.execute("CREATE SCHEMA IF NOT EXISTS ais")
        con.execute(
            "CREATE TABLE ais.fixes (id text, mmsi text, at text, lat text, lon text, sog text, "
            "cog int, nav_status int, source text, received_at timestamptz, "
            "updated_at timestamptz, seq bigint)"
        )
        assert "seq" in cols
        with con.cursor().copy("COPY ais.fixes FROM STDIN") as copy:
            for x in rows:
                copy.write_row(list(x.values()))
    rig.settings.ssb.source_url = f"postgresql://{where}"
    rig.settings.ssb.source_user = user
    rig.settings.ssb.source_password = SecretStr(password)
    rig.config["source"] = {"type": "database", "retries": 0}
    t = rig.config["tables"]["positions"] | {"source": "ais.fixes"}
    rig.config["tables"] = {"positions": t}
    assert rig.go()["state"] == "done"
    rig.equals_the_truth()
    out = rig.go()  # only the last hours again
    assert 0 < out["tables"]["positions"]["received"] < len(rows) / 5
    assert out["tables"]["positions"]["added"] == 0
    t["source"] = "SELECT * FROM ais.fixes WHERE mmsi <> 'nobody'"
    assert rig.go()["state"] == "done"
    src = DatabaseSource(ImportConfig.model_validate(rig.config), rig.settings.ssb, lambda s: None)
    table = ImportConfig.model_validate(rig.config).tables["positions"]
    found, ten = src.sample("positions", table, 10)
    assert len(ten) == 10 and found[0] == "id"
    for code, change in (
        ("source_table", {"source": "ais.nothing"}),
        ("source_error", {"source": "SELECT 1/0 AS received_at"}),
        ("column_missing", {"cursor": t["cursor"] | {"column": "nothing"}}),
    ):
        bad = table.model_validate(t | change)
        with pytest.raises(ImportFailed) as e:
            src.fetch("positions", bad, None, {}, rig.tmp, lambda n: None)
        assert e.value.code == code
    with pytest.raises(ImportFailed):
        write = "WITH x AS (DELETE FROM ais.fixes RETURNING *) SELECT * FROM x"
        src.sample(
            "positions", table.model_validate(t | {"source": f"SELECT * FROM ({write}) y"}), 1
        )
    rig.settings.ssb.source_password = SecretStr("wrong-secret")
    out = rig.go()
    assert (out["state"], out["error"]) == ("failed", "source_login")


def test_the_ship_register_counts_every_report_without_loading_it(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.ssb import inventory

    rig.go()
    n = Counter(x["mmsi"] for x in rig.world.truth().values())
    storage = LocalStorage(rig.tmp / "storage")
    with Session(rig.engine) as s:
        rows = inventory.load_source_rows(s, [1], storage, datasets={"fixes"})
        assert len(rows) == len(n)
        inv = inventory.build_inventory(s, [1], storage)
        assert inv.datasets_seen["fixes"] == sum(n.values())
        ship = rig.world.fleet[0]
        assert inv.identities[f"mmsi:{ship[0]}"].records["fixes"] == n[ship[0]]
        assert inventory.build_inventory(s, [2], storage).observations == []
        # a new name is known right after the next import, also where the index is cached
        assert "fake star 000" in inventory.name_identity_index(s, [1], storage).name_index
        rig.world.fleet[0] = (ship[0], "NEW NAME")
        rig.world.now += timedelta(days=10)
        rig.go()
        assert "new name" in inventory.name_identity_index(s, [1], storage).name_index


def _close(r: dict[str, Any]) -> dict[str, Any]:
    return {k: round(v, 6) if isinstance(v, float) else v for k, v in r.items()}


def test_daily_summaries_say_the_same_as_the_reports(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    lo, hi = START + timedelta(days=10), START + timedelta(days=10, hours=9)
    rig.world.tables["positions"] = [
        x for x in rig.world.tables["positions"] if not lo.isoformat() <= x["at"] < hi.isoformat()
    ]
    for days in (4, 12, 30):
        rig.world.now = START + timedelta(days=days)
        rig.go()
    ship = rig.world.fleet[2][0]
    metrics: list[dict[str, Any]] = [
        {"metric": "distance", "agg": "sum"},
        {"metric": "gap", "agg": "count"},
        {"metric": "gap", "agg": "max"},
        {"metric": "gap", "agg": "list"},
        {"metric": "gap", "agg": "avg"},
        {
            "metric": "gap",
            "agg": "count",
            "filters": [{"field": "gap_hours", "op": ">", "value": "12"}],
        },
        {
            "metric": "gap",
            "agg": "count",
            "filters": [{"field": "gap_hours", "op": ">", "value": "1"}],
        },
    ]
    periods: list[dict[str, Any]] = [
        {},
        {"date_from": "2026-11-05", "date_to": "2026-11-16"},
        {"date_from": "2026-11-11", "date_to": "2026-11-11"},
        {"last_days": 9},
    ]
    groups: list[dict[str, Any]] = [
        {},
        {"group_by": "vessel", "order": "desc", "limit": 3},
        {"group_by": "vessel"},
        {"group_by": "day"},
    ]
    n = used = 0
    storage = LocalStorage(rig.tmp / "storage")
    with Session(rig.engine) as s, open_store(s, [1], storage) as st:
        assert len(st.silences) == 1 and st.has_days
        for m in metrics:
            for p in periods:
                for g in groups:
                    for who in ([], [ship]):
                        made = Meaning(
                            domain="vessel_data", dataset="positions", vessels=who, **m, **p, **g
                        ).canonical()
                        st.has_days = True
                        fast = run(made.model_copy(deep=True), st)
                        st.has_days = False
                        full = run(made.model_copy(deep=True), st)
                        assert fast.status == full.status, made
                        used += "days" in fast.sql or "gaps" in fast.sql
                        n += 1
                        assert len(fast.rows) == len(full.rows), made
                        for a, b in zip(fast.rows, full.rows, strict=True):
                            assert _close(a) == _close(b), made
        gaps = st.rows("SELECT * FROM gaps")
        assert used > n / 3
    assert gaps


def test_through_the_gateway_the_source_still_sees_its_own_name(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The closed network resolves no outside name: only the gateway is contacted."""
    rig.settings.ssb.source_via = rig.settings.ssb.source_url.removeprefix("http://")
    rig.settings.ssb.source_url = "http://ssb.outside.invalid:8080"
    assert rig.go()["state"] == "done"
    rig.equals_the_truth()
    assert rig.world.hosts == {"ssb.outside.invalid:8080"}


def test_test_connection_shows_ten_rows_and_saves_nothing(rig: Rig) -> None:
    rig.settings.ssb.import_config.write_text(yaml.safe_dump(rig.config), "utf-8")
    out = probe(rig.settings)
    rows = {t["table"]: len(t["rows"]) for t in out["tables"]}
    assert out["ok"] and rows == {"positions": 10, "events": 10, "sightings": 6, "tracked": 6}
    assert not rig.history.root.exists()
    rig.world.renamed = {"sog": "speed_kn"}
    out = probe(rig.settings)
    assert out["ok"] is False
    assert [t["missing"] for t in out["tables"] if t["missing"]] == [["sog"]]


def test_backup_copies_only_what_changed_and_restores_it(rig: Rig) -> None:
    from scripts.ssb_store_backup import restore, save

    store, pool = rig.history.root, rig.tmp / "backups" / "ssb-files"
    rig.world.now = START + timedelta(days=9)
    rig.go()
    first = rig.rows()
    n, copied = save(store, pool, rig.tmp / "one.json")
    assert n == copied
    rig.world.now += STEP
    rig.go()
    second = rig.rows()
    n, copied = save(store, pool, rig.tmp / "two.json")
    assert 0 < copied < n
    assert save(store, pool, rig.tmp / "two.json") == (n, 0)
    rig.world.now = rig.world.end
    rig.go()
    restore(rig.tmp / "one.json", pool, store)
    assert rig.rows() == first
    restore(rig.tmp / "two.json", pool, store)
    assert rig.rows() == second
    rig.go()  # and the import goes on from there
    rig.equals_the_truth()
    broken = next((pool / "data").rglob("*.parquet"))
    broken.write_bytes(broken.read_bytes()[:-5])
    before = rig.rows()
    with pytest.raises(SystemExit, match="damaged"):
        restore(rig.tmp / "two.json", pool, store)
    assert rig.rows() == before


def test_retention_keeps_the_daily_summaries_for_ever(rig: Rig) -> None:
    # the made-up data lies in November; pretend that three months have passed
    rig.go()
    # (late rows of the last days still arrive with the next import)
    days = [d for d in rig.days() if d[1].isoformat() < "2026-11-28"]
    rows = rig.rows("tracked")
    q: dict[str, Any] = {"dataset": "positions", "metric": "distance", "agg": "sum"}
    ship = rig.world.fleet[0][0]
    before = _ask(rig, [1], vessels=[ship], **q)[0].rows
    with Session(rig.engine) as s:
        runner.set_value(s, runner.RETENTION_KEY, 1)
        s.commit()
    rig.world.now = START + timedelta(days=100)
    rig.config["tables"]["tracked"]["when_missing"] = "keep"
    late = rig.world.tables["positions"][5] | {
        "id": "late1", "received_at": "2027-02-08T00:00:00Z", "updated_at": "2027-02-08T00:00:00Z",
    }  # fmt: skip
    new = late | {"id": "new1", "at": "2027-02-08T00:00:00Z"}
    rig.world.tables["positions"].append(new)
    out = rig.go()
    assert out["state"] == "done" and rig.history.current().tables["positions"].rows == 1
    assert set(days) <= set(rig.days())
    assert len(rig.rows("tracked")) == len(rows)
    rig.world.tables["positions"].append(late)
    assert rig.go()["tables"]["positions"]["too_old"] == 1
    assert set(days) <= set(rig.days())
    after = _ask(rig, [1], vessels=[ship], **q)[0]
    assert after.rows[0]["value"] >= before[0]["value"]
    # and the answer says that older reports are gone
    from app.understanding.answer import freshness
    from app.understanding.meaning import Meaning

    with Session(rig.engine) as s, open_store(s, [1], LocalStorage(rig.tmp / "storage")) as st:
        m = Meaning(domain="vessel_data", **q)
        assert "kept in full since 2027-02-01" in freshness(m, st, "en")
        assert "2027-02-01" in freshness(m, st, "ar")


def test_questions_during_imports_never_see_half_of_one(rig: Rig) -> None:
    import threading

    rig.world.now = START + timedelta(days=5)
    rig.go()
    errors: list[str] = []
    seen: set[int] = set()
    stop = threading.Event()

    def ask() -> None:
        while not stop.is_set():
            try:
                with (
                    Session(rig.engine) as s,
                    open_store(s, [1], LocalStorage(rig.tmp / "storage")) as st,
                ):
                    a = st.rows("SELECT count(*) n, count(DISTINCT id) i FROM positions")[0]
                    b = st.rows("SELECT CAST(sum(n) AS BIGINT) n FROM days")[0]
                    if not a["n"] == a["i"] == b["n"]:
                        errors.append(f"{a} {b}")
                    seen.add(a["n"])
            except Exception as e:
                errors.append(repr(e))

    threads = [threading.Thread(target=ask) for _ in range(3)]
    for t in threads:
        t.start()
    allowed = {rig.history.current().tables["positions"].rows}
    for _ in range(14):
        rig.world.now += STEP
        assert rig.go()["state"] == "done"
        allowed.add(rig.history.current().tables["positions"].rows)
    stop.set()
    for t in threads:
        t.join()
    assert errors == [] and len(seen) > 3 and seen <= allowed


def test_the_example_configuration_is_valid() -> None:
    from app.ssb_import.config import load

    cfg = load(Path(__file__).parents[2] / "configs" / "ssb_source.example.yaml")
    assert set(cfg.tables) == {"positions", "events", "tracked"}


def test_compare_reads_everything_again_and_finds_what_is_missing(rig: Rig) -> None:
    rig.go()
    before = rig.history.current_name()
    n = len({r["id"] for r in rig.world.tables["positions"] if r["received_at"] <= _iso(rig)})
    same = import_ssb(rig.settings, engine=rig.engine, now=rig.world.now, compare=True)
    p = same["tables"]["positions"]
    assert (p["added"], p["corrected"], same["dry_run"]) == (0, 0, True) and p["received"] >= n
    old = dict(rig.world.tables["positions"][0]) | {"id": "lost", "at": "2026-11-02T00:00:30Z"}
    rig.world.tables["positions"].insert(0, old)  # too old for the usual overlap
    again = import_ssb(rig.settings, engine=rig.engine, now=rig.world.now, compare=True)
    assert again["tables"]["positions"]["added"] == 1
    assert rig.history.current_name() == before


def _iso(rig: Rig) -> str:
    return rig.world.now.strftime("%Y-%m-%dT%H:%M:%SZ")
