"""Admin page of the scheduled SSB import. Every action needs ``manage_settings`` and is audited.

The buttons only write requests; the scheduler service does the work, so an import never slows a
chat process and never starts twice.
"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.api.admin import SettingsAdmin
from app.api.deps import DB, AppSettings
from app.core.settings import Settings
from app.db.models import IngestRun
from app.db.session import get_engine
from app.services.audit import audit
from app.ssb_import import schedule as plans
from app.ssb_import.history import History
from app.ssb_import.probe import probe
from app.ssb_import.run import CANCEL_KEY, RETENTION_KEY, Busy, get_value, only_one, set_value

router = APIRouter(prefix="/admin/ssb-import", tags=["ssb import"])


class RunOut(BaseModel):
    """One import."""

    id: str
    started_at: datetime
    finished_at: datetime | None
    kind: str
    by: str
    dry_run: bool
    state: str
    step: str
    table: str
    fetched: int
    error: str
    detail: str
    seconds: float
    tables: dict[str, dict[str, int]]
    reasons: dict[str, dict[str, int]]
    until: str


class StatusOut(BaseModel):
    """Everything that the page shows."""

    schedule: dict[str, Any]
    next_planned: datetime | None
    retry_at: datetime | None
    scheduler_alive: bool
    running: bool
    requested: bool
    runs: list[RunOut]
    #: none, late, failed: what the page warns about
    warnings: list[Literal["late", "failed", "scheduler_off", "disk"]]
    data_until: datetime | None
    rows: dict[str, int]
    data_bytes: int
    free_bytes: int
    can_undo: bool
    usual_seconds: float
    retention_months: int | None


class ScheduleIn(BaseModel):
    """A new schedule."""

    on: bool
    kind: Literal["every", "at"] = "every"
    every_minutes: int = 360
    times: list[str] = Field(default_factory=list)
    zone: str = "Africa/Cairo"


class RetentionIn(BaseModel):
    """Months of full detail; None keeps everything."""

    months: int | None = Field(default=None, ge=1, le=240)


def _run(r: IngestRun) -> RunOut:
    s = r.stats
    counts = {t: {k: int(v) for k, v in n.items()} for t, n in dict(s.get("tables") or {}).items()}
    return RunOut(
        id=str(r.id),
        started_at=_utc(r.started_at),
        finished_at=_utc(r.finished_at) if r.finished_at else None,
        kind=s.get("kind", ""),
        by=s.get("by", ""),
        dry_run=bool(s.get("dry_run")),
        state=s.get("state", ""),
        step=s.get("step", ""),
        table=s.get("table", ""),
        fetched=int(s.get("fetched") or 0),
        error=s.get("error", ""),
        detail=s.get("detail", ""),
        seconds=float(s.get("seconds") or 0),
        tables=counts,
        reasons=dict(s.get("reasons") or {}),
        until=s.get("until", ""),
    )


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _alive(db: Session, now: datetime) -> bool:
    seen = get_value(db, plans.HEARTBEAT_KEY)
    return bool(seen) and now - datetime.fromisoformat(seen) < plans.ALIVE


def _status(db: Session, settings: Settings) -> StatusOut:
    now = datetime.now(UTC)
    history = History(settings.storage_root)
    data, plan, last = history.current(), plans.schedule(db), plans.runs(db)
    state = get_value(db, plans.STATE_KEY, {}) or {}
    until = data.until.replace(tzinfo=UTC) if data.until else None
    alive = _alive(db, now)
    free = shutil.disk_usage(settings.storage_root).free if settings.storage_root.exists() else 0
    running = bool(last) and last[0].finished_at is None
    warnings: list[Any] = []
    if plans.is_late(plan, until, now):
        warnings.append("late")
    real = next((r for r in last if r.finished_at and not r.stats.get("dry_run")), None)
    if state.get("gave_up") or (real is not None and real.stats.get("state") == "failed"):
        warnings.append("failed")
    if plan.active and not alive:
        warnings.append("scheduler_off")
    size = history.size() if history.root.exists() else 0
    if free < max(5 * 1024**3, 2 * size):
        warnings.append("disk")
    retry = state.get("retry_at") if plan.active else None
    return StatusOut(
        schedule=plan.model_dump(mode="json", exclude={"anchor"}),
        next_planned=plan.after(now) if plan.active else None,
        retry_at=datetime.fromisoformat(retry) if retry else None,
        scheduler_alive=alive,
        running=running,
        requested=bool(get_value(db, plans.REQUEST_KEY)),
        runs=[_run(r) for r in last],
        warnings=warnings,
        data_until=until,
        rows={k: t.rows for k, t in data.tables.items()},
        data_bytes=size,
        free_bytes=free,
        can_undo=bool(data.parent) and data.parent in history.names(),
        usual_seconds=plans.usual_seconds(db),
        retention_months=get_value(db, RETENTION_KEY),
    )


@router.get("")
def show(cu: SettingsAdmin, db: DB, settings: AppSettings) -> StatusOut:
    """The state of the import."""
    return _status(db, settings)


def _refuse(code: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(http, code)


@router.put("/schedule")
def set_schedule(
    body: ScheduleIn, cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request
) -> StatusOut:
    """Change the schedule; it counts at once."""
    old = plans.schedule(db)
    try:
        new = plans.Schedule(**body.model_dump(), paused=old.paused and body.on)
    except ValidationError as e:
        what = e.errors()[0]
        field = str(what["loc"][0]) if what["loc"] else "times"
        raise _refuse(f"schedule_wrong:{field}", status.HTTP_422_UNPROCESSABLE_CONTENT) from e
    takes = plans.usual_seconds(db)
    if new.on and new.shortest_wait() < timedelta(seconds=takes):
        code = f"schedule_too_short:{round(takes)}"
        raise _refuse(code, status.HTTP_422_UNPROCESSABLE_CONTENT)
    plans.change(db, new, datetime.now(UTC))
    was = old.model_dump(mode="json", exclude={"anchor"})
    now = new.model_dump(mode="json", exclude={"anchor"})
    _log(db, cu, request, "ssb_import_schedule_changed", {"from": was, "to": now})
    db.commit()
    return _status(db, settings)


@router.post("/pause")
def pause(cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request) -> StatusOut:
    """No planned imports until Resume."""
    return _pause(True, cu, db, settings, request)


@router.post("/resume")
def resume(cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request) -> StatusOut:
    """Go on with the schedule."""
    return _pause(False, cu, db, settings, request)


def _pause(on: bool, cu: Any, db: Session, settings: Settings, request: Request) -> StatusOut:
    plan = plans.schedule(db)
    if not plan.on:
        raise _refuse("schedule_off")
    if plan.paused != on:
        # the planned times stay the same ones: only the times during the pause are left out
        set_value(
            db, plans.SCHEDULE_KEY, plan.model_copy(update={"paused": on}).model_dump(mode="json")
        )
        set_value(db, plans.STATE_KEY, {"handled": datetime.now(UTC).isoformat(), "tries": 0})
        _log(db, cu, request, "ssb_import_paused" if on else "ssb_import_resumed", {})
        db.commit()
    return _status(db, settings)


@router.post("/start", status_code=status.HTTP_202_ACCEPTED)
def start(
    cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request, dry_run: bool = False
) -> StatusOut:
    """Import now, also when the schedule is off. Refused while an import is running."""
    now = datetime.now(UTC)
    last = plans.runs(db, 1)
    if (last and last[0].finished_at is None) or get_value(db, plans.REQUEST_KEY):
        raise _refuse("already_running")
    if not _alive(db, now):
        raise _refuse("scheduler_off", status.HTTP_503_SERVICE_UNAVAILABLE)
    asked = {"by": cu.user.username, "at": now.isoformat(), "dry_run": dry_run}
    set_value(db, plans.REQUEST_KEY, asked, cu.user.id)
    _log(db, cu, request, "ssb_import_requested", {"dry_run": dry_run})
    db.commit()
    return _status(db, settings)


@router.post("/cancel")
def cancel(cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request) -> StatusOut:
    """Stop the running import; the data in use stays as it is."""
    last = plans.runs(db, 1)
    if get_value(db, plans.REQUEST_KEY):
        set_value(db, plans.REQUEST_KEY, None)
    elif last and last[0].finished_at is None:
        set_value(db, CANCEL_KEY, str(last[0].id), cu.user.id)
    else:
        raise _refuse("not_running")
    _log(db, cu, request, "ssb_import_cancel_requested", {})
    db.commit()
    return _status(db, settings)


@router.post("/test")
def test_source(cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request) -> Any:
    """Columns and ten rows of the source. Saves nothing."""
    _log(db, cu, request, "ssb_import_source_tested", {})
    db.commit()
    return probe(settings)


@router.post("/undo")
def undo(cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request) -> StatusOut:
    """Back to the data before the last import. The schedule pauses, or the next import would
    bring the same data again."""
    history = History(settings.storage_root)
    try:
        with only_one(get_engine(settings), history.root):
            old = history.current_name()
            new = history.undo().name
    except Busy as e:
        raise _refuse("already_running") from e
    except LookupError as e:
        raise _refuse("nothing_to_undo") from e
    plan = plans.schedule(db)
    if plan.active:
        set_value(
            db, plans.SCHEDULE_KEY, plan.model_copy(update={"paused": True}).model_dump(mode="json")
        )
    _log(db, cu, request, "ssb_import_undone", {"from": old, "to": new})
    db.commit()
    return _status(db, settings)


@router.put("/retention")
def retention(
    body: RetentionIn, cu: SettingsAdmin, db: DB, settings: AppSettings, request: Request
) -> StatusOut:
    """How long full detail is kept. Applied by the next import."""
    old = get_value(db, RETENTION_KEY)
    set_value(db, RETENTION_KEY, body.months, cu.user.id)
    _log(db, cu, request, "ssb_import_retention_changed", {"from": old, "to": body.months})
    db.commit()
    return _status(db, settings)


def _log(db: Session, cu: Any, request: Request, action: str, details: dict[str, Any]) -> None:
    ip = request.client.host if request.client else None
    audit(db, action, user=cu.user, target_type="ssb_import", details=details, ip=ip)
