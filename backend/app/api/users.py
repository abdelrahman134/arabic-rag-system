"""Users, roles and permissions administration."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, AppSettings, CurrentUser, require
from app.core.security import hash_password, password_problems
from app.db.models import DocumentRole, Permission, Role, User, UserRole
from app.services.audit import audit
from app.services.rbac import SEED_ROLES, role_permissions, set_role_permissions
from app.services.sessions import revoke_all

router = APIRouter(tags=["users"])
Users = Annotated[CurrentUser, Depends(require("manage_users"))]
Roles = Annotated[CurrentUser, Depends(require("manage_roles"))]
RoleReaders = Annotated[
    CurrentUser,
    Depends(require("manage_users", "manage_roles", "set_document_visibility", any_of=True)),
]


class UserOut(BaseModel):
    """A user as listed for administrators."""

    id: uuid.UUID
    username: str
    display_name: str
    roles: list[str]
    is_active: bool
    locked_until: datetime | None
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None


class UserIn(BaseModel):
    """New user (the password is temporary: it must be changed at first login)."""

    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    display_name: str = Field(default="", max_length=200)
    password: str = Field(min_length=1, max_length=256)
    roles: list[str] = Field(min_length=1)


class UserPatch(BaseModel):
    """Editable fields; ``unlock`` clears a lockout."""

    display_name: str | None = Field(default=None, max_length=200)
    roles: list[str] | None = None
    is_active: bool | None = None
    unlock: bool = False


class ResetIn(BaseModel):
    """Administrator password reset (temporary password)."""

    password: str = Field(min_length=1, max_length=256)


class RoleOut(BaseModel):
    """A role with its permissions and usage counts."""

    id: int
    name: str
    description: str
    permissions: list[str]
    users: int
    documents: int
    seeded: bool


class RoleIn(BaseModel):
    """New role."""

    name: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    description: str = Field(default="", max_length=500)
    permissions: list[str] = Field(default_factory=list)


class RolePatch(BaseModel):
    """Editable role fields."""

    description: str | None = Field(default=None, max_length=500)
    permissions: list[str] | None = None


class PermissionOut(BaseModel):
    """A permission."""

    name: str
    description: str


def _user_out(u: User) -> UserOut:
    return UserOut(
        id=u.id,
        username=u.username,
        display_name=u.display_name,
        roles=sorted(r.name for r in u.roles),
        is_active=u.is_active,
        locked_until=u.locked_until,
        must_change_password=u.must_change_password,
        created_at=u.created_at,
        last_login_at=u.last_login_at,
    )


def _roles(db: DB, names: list[str]) -> list[Role]:
    found = {r.name: r for r in db.scalars(select(Role).where(Role.name.in_(names)))}
    missing = sorted(set(names) - set(found))
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"unknown_roles:{missing}"
        )
    return [found[n] for n in dict.fromkeys(names)]


# --------------------------------------------------------------------------- users
@router.get("/users", response_model=list[UserOut])
def list_users(db: DB, _: Users) -> list[UserOut]:
    """All users."""
    return [_user_out(u) for u in db.scalars(select(User).order_by(User.username))]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserIn, db: DB, settings: AppSettings, cu: Users) -> UserOut:
    """Create a user with a temporary password."""
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="username_taken")
    problems = password_problems(body.password, settings, body.username)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=problems)
    u = User(
        username=body.username,
        display_name=body.display_name,
        password_hash=hash_password(body.password),
        must_change_password=True,
        roles=_roles(db, body.roles),
    )
    db.add(u)
    db.flush()
    audit(
        db,
        "user_created",
        user=cu.user,
        target_type="user",
        target_id=u.id,
        details={"username": u.username, "roles": body.roles},
    )
    return _user_out(u)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserPatch, db: DB, cu: Users) -> UserOut:
    """Change roles, activation, display name; unlock."""
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="user_not_found")
    if u.id == cu.id and (body.is_active is False or body.roles is not None):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="cannot_change_own_access")
    if body.display_name is not None:
        u.display_name = body.display_name
    if body.roles is not None:
        before = sorted(r.name for r in u.roles)
        u.roles = _roles(db, body.roles)
        audit(
            db,
            "user_roles_changed",
            user=cu.user,
            target_type="user",
            target_id=u.id,
            details={"before": before, "after": sorted(body.roles)},
        )
    if body.is_active is not None and body.is_active != u.is_active:
        u.is_active = body.is_active
        if not body.is_active:
            revoke_all(db, u.id, "deactivated")
        audit(
            db,
            "user_activated" if body.is_active else "user_deactivated",
            user=cu.user,
            target_type="user",
            target_id=u.id,
        )
    if body.unlock:
        u.locked_until = None
        u.failed_logins = 0
        audit(db, "user_unlocked", user=cu.user, target_type="user", target_id=u.id)
    db.flush()
    return _user_out(u)


@router.post("/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    user_id: uuid.UUID, body: ResetIn, db: DB, settings: AppSettings, cu: Users
) -> None:
    """Set a temporary password (the user must change it at next login)."""
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="user_not_found")
    problems = password_problems(body.password, settings, u.username)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=problems)
    u.password_hash = hash_password(body.password)
    u.must_change_password = True
    revoke_all(db, u.id, "password_reset")
    audit(db, "password_reset", user=cu.user, target_type="user", target_id=u.id)


# --------------------------------------------------------------------------- roles
def _role_out(db: DB, r: Role) -> RoleOut:
    users = db.scalar(select(func.count()).where(UserRole.role_id == r.id)) or 0
    docs = db.scalar(select(func.count()).where(DocumentRole.role_id == r.id)) or 0
    return RoleOut(
        id=r.id,
        name=r.name,
        description=r.description,
        permissions=role_permissions(db, r.id),
        users=users,
        documents=docs,
        seeded=r.name in SEED_ROLES,
    )


@router.get("/roles", response_model=list[RoleOut])
def list_roles(db: DB, _: RoleReaders) -> list[RoleOut]:
    """All roles (also used to pick document visibility)."""
    return [_role_out(db, r) for r in db.scalars(select(Role).order_by(Role.name))]


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
def create_role(body: RoleIn, db: DB, cu: Roles) -> RoleOut:
    """New role (no code change needed)."""
    if db.scalar(select(Role).where(Role.name == body.name)):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="role_exists")
    r = Role(name=body.name, description=body.description)
    db.add(r)
    db.flush()
    try:
        set_role_permissions(db, r, body.permissions)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    audit(
        db,
        "role_created",
        user=cu.user,
        target_type="role",
        target_id=r.id,
        details={"name": r.name, "permissions": sorted(body.permissions)},
    )
    return _role_out(db, r)


@router.patch("/roles/{role_id}", response_model=RoleOut)
def update_role(role_id: int, body: RolePatch, db: DB, cu: Roles) -> RoleOut:
    """Edit description and permissions."""
    r = db.get(Role, role_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="role_not_found")
    if body.description is not None:
        r.description = body.description
    if body.permissions is not None:
        if r.name == "super_admin":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="super_admin_is_fixed")
        before = role_permissions(db, r.id)
        try:
            set_role_permissions(db, r, body.permissions)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        audit(
            db,
            "role_permissions_changed",
            user=cu.user,
            target_type="role",
            target_id=r.id,
            details={"before": before, "after": sorted(set(body.permissions))},
        )
    return _role_out(db, r)


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(role_id: int, db: DB, cu: Roles) -> None:
    """Delete an unused, non-seeded role (in use -> 409)."""
    r = db.get(Role, role_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="role_not_found")
    out = _role_out(db, r)
    if out.seeded or out.users or out.documents:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="role_in_use_or_seeded")
    db.delete(r)
    audit(
        db,
        "role_deleted",
        user=cu.user,
        target_type="role",
        target_id=role_id,
        details={"name": out.name},
    )


@router.get("/permissions", response_model=list[PermissionOut])
def list_permissions(db: DB, _: Roles) -> list[PermissionOut]:
    """The permission catalogue."""
    return [
        PermissionOut(name=p.name, description=p.description)
        for p in db.scalars(select(Permission).order_by(Permission.name))
    ]
