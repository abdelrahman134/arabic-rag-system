"""Evaluation page API: test sets with expected answers, runs and their metrics."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, require
from app.api.documents import Svc
from app.db.models import EvalItem, EvalRun, EvalSet
from app.services.audit import audit

router = APIRouter(prefix="/eval", tags=["evaluation"])
Runner = Annotated[CurrentUser, Depends(require("run_evaluation"))]
Reader = Annotated[CurrentUser, Depends(require("run_evaluation", "view_evaluation", any_of=True))]


class ItemIn(BaseModel):
    """A test question and what a correct answer must contain."""

    question: str = Field(min_length=1, max_length=4000)
    expected_answer: str = Field(default="", max_length=4000)
    must_contain: list[str] = Field(default_factory=list)
    expected_files: list[str] = Field(default_factory=list)
    expect_not_found: bool = False
    role_names: list[str] = Field(default_factory=list)


class ItemOut(ItemIn):
    """Stored item."""

    id: int


class SetIn(BaseModel):
    """An evaluation set (items replace the existing ones on update)."""

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    items: list[ItemIn] = Field(default_factory=list)


class SetOut(BaseModel):
    """Set summary."""

    id: uuid.UUID
    name: str
    description: str
    created_at: datetime
    items_count: int
    last_run: RunOut | None = None


class SetDetail(SetOut):
    """Set with items."""

    items: list[ItemOut]


class RunOut(BaseModel):
    """A run and its headline metrics."""

    id: uuid.UUID
    set_id: uuid.UUID
    status: str
    model: str | None
    started_at: datetime
    finished_at: datetime | None
    summary: dict[str, Any]
    error: str | None
    progress: int
    total: int


class RunDetail(RunOut):
    """A run with every graded row."""

    rows: list[dict[str, Any]]


def _items_ok(items: list[ItemIn]) -> None:
    for i, it in enumerate(items):
        if it.expect_not_found and (it.must_contain or it.expected_files):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"item {i}: not-found items have no expected values or files",
            )


def _run_out(r: EvalRun, total: int) -> RunOut:
    return RunOut(
        id=r.id,
        set_id=r.set_id,
        status=r.status,
        model=r.model,
        started_at=r.started_at,
        finished_at=r.finished_at,
        summary=dict(r.summary or {}),
        error=r.error,
        progress=len(r.rows or []),
        total=total,
    )


def _set_out(db: DB, s: EvalSet) -> SetOut:
    last = db.scalar(
        select(EvalRun).where(EvalRun.set_id == s.id).order_by(EvalRun.started_at.desc()).limit(1)
    )
    return SetOut(
        id=s.id,
        name=s.name,
        description=s.description,
        created_at=s.created_at,
        items_count=len(s.items),
        last_run=_run_out(last, len(s.items)) if last else None,
    )


def _items(s: EvalSet) -> list[ItemOut]:
    return [
        ItemOut(
            id=i.id,
            question=i.question,
            expected_answer=i.expected_answer,
            must_contain=list(i.must_contain or []),
            expected_files=list(i.expected_files or []),
            expect_not_found=i.expect_not_found,
            role_names=list(i.role_names or []),
        )
        for i in s.items
    ]


def _get_set(db: DB, set_id: uuid.UUID) -> EvalSet:
    s = db.get(EvalSet, set_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="set_not_found")
    return s


@router.get("/sets", response_model=list[SetOut])
def list_sets(db: DB, _: Reader) -> list[SetOut]:
    """All evaluation sets."""
    return [_set_out(db, s) for s in db.scalars(select(EvalSet).order_by(EvalSet.created_at))]


@router.post("/sets", response_model=SetDetail, status_code=status.HTTP_201_CREATED)
def create_set(body: SetIn, db: DB, cu: Runner) -> SetDetail:
    """New set with its items."""
    _items_ok(body.items)
    s = EvalSet(name=body.name, description=body.description, created_by=cu.id)
    s.items = [EvalItem(ordinal=i, **it.model_dump()) for i, it in enumerate(body.items)]
    db.add(s)
    db.flush()
    audit(
        db,
        "eval_set_created",
        user=cu.user,
        target_type="eval_set",
        target_id=s.id,
        details={"name": s.name, "items": len(s.items)},
    )
    return SetDetail(**_set_out(db, s).model_dump(), items=_items(s))


@router.get("/sets/{set_id}", response_model=SetDetail)
def get_set(set_id: uuid.UUID, db: DB, _: Reader) -> SetDetail:
    """A set with its items."""
    s = _get_set(db, set_id)
    return SetDetail(**_set_out(db, s).model_dump(), items=_items(s))


@router.put("/sets/{set_id}", response_model=SetDetail)
def update_set(set_id: uuid.UUID, body: SetIn, db: DB, cu: Runner) -> SetDetail:
    """Replace name, description and items."""
    _items_ok(body.items)
    s = _get_set(db, set_id)
    s.name, s.description = body.name, body.description
    s.items = [EvalItem(ordinal=i, **it.model_dump()) for i, it in enumerate(body.items)]
    db.flush()
    audit(
        db,
        "eval_set_updated",
        user=cu.user,
        target_type="eval_set",
        target_id=s.id,
        details={"items": len(s.items)},
    )
    return SetDetail(**_set_out(db, s).model_dump(), items=_items(s))


@router.delete("/sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_set(set_id: uuid.UUID, db: DB, cu: Runner) -> None:
    """Delete a set and its runs."""
    s = _get_set(db, set_id)
    db.delete(s)
    audit(db, "eval_set_deleted", user=cu.user, target_type="eval_set", target_id=set_id)


@router.post("/sets/{set_id}/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
def start_run(set_id: uuid.UUID, db: DB, svc: Svc, cu: Runner) -> RunOut:
    """Start a run in the background (one question at a time)."""
    s = _get_set(db, set_id)
    if not s.items:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="set_is_empty")
    busy = db.scalar(
        select(EvalRun).where(EvalRun.set_id == set_id, EvalRun.status.in_(["queued", "running"]))
    )
    if busy is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="run_in_progress")
    run = EvalRun(set_id=s.id, started_by=cu.id, status="queued", rows=[], summary={})
    db.add(run)
    db.flush()
    audit(
        db,
        "eval_run_started",
        user=cu.user,
        target_type="eval_run",
        target_id=run.id,
        details={"set": s.name, "items": len(s.items)},
    )
    db.commit()
    svc.start_eval(run.id, cu.role_ids)
    db.refresh(run)
    return _run_out(run, len(s.items))


@router.get("/runs", response_model=list[RunOut])
def list_runs(db: DB, _: Reader, set_id: uuid.UUID | None = None) -> list[RunOut]:
    """Runs, newest first."""
    stmt = select(EvalRun, EvalSet).join(EvalSet, EvalSet.id == EvalRun.set_id)
    if set_id:
        stmt = stmt.where(EvalRun.set_id == set_id)
    rows = db.execute(stmt.order_by(EvalRun.started_at.desc()).limit(100)).all()
    return [_run_out(r, len(s.items)) for r, s in rows]


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: uuid.UUID, db: DB, _: Reader) -> RunDetail:
    """A run with every graded row."""
    r = db.get(EvalRun, run_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run_not_found")
    s = _get_set(db, r.set_id)
    return RunDetail(**_run_out(r, len(s.items)).model_dump(), rows=list(r.rows or []))


SetOut.model_rebuild()
