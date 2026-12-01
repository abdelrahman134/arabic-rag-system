"""Permission-based RBAC (CLAUDE.md §9): permissions are rows, roles are sets of them.

Adding a role needs no code change. The seed is idempotent: it creates missing permissions
and roles and grants the seeded roles their permissions; it never removes grants that an
administrator added.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Permission, Role, RolePermission, User, UserRole

PERMISSIONS: dict[str, str] = {
    "chat": "Ask questions",
    "upload_document": "Upload documents and new versions",
    "update_document": "Re-process documents, edit titles",
    "delete_document": "Delete documents",
    "set_document_visibility": "Choose which roles can see a document",
    "view_all_documents_admin": "List and manage every document (not only visible ones)",
    "view_own_history": "See own conversations",
    "delete_own_history": "Delete own conversations",
    "view_all_history": "See every user's conversations",
    "manage_users": "Create, edit and lock users",
    "manage_roles": "Create and edit roles and their permissions",
    "view_audit_log": "Read the audit log",
    "view_usage_dashboard": "Read usage metrics and feedback",
    "run_evaluation": "Create evaluation sets and run them",
    "view_evaluation": "Read evaluation results",
    "manage_settings": "Change runtime settings",
}

SEED_ROLES: dict[str, tuple[str, list[str]]] = {
    "super_admin": ("Super admin: everything", list(PERMISSIONS)),
    "admin": (
        "Users, all history, audit log, dashboard",
        [
            "chat",
            "view_own_history",
            "delete_own_history",
            "manage_users",
            "view_all_history",
            "view_audit_log",
            "view_usage_dashboard",
        ],
    ),
    "uploader": (
        "Upload/update/delete documents, set visibility, chat",
        [
            "chat",
            "view_own_history",
            "delete_own_history",
            "upload_document",
            "update_document",
            "delete_document",
            "set_document_visibility",
        ],
    ),
    "chat_user": ("Chat and own history", ["chat", "view_own_history", "delete_own_history"]),
    "auditor": (
        "Read-only: all history, audit log, evaluation results",
        ["view_all_history", "view_audit_log", "view_evaluation", "view_usage_dashboard"],
    ),
}


def seed_rbac(session: Session) -> None:
    """Create missing permissions/roles and the seeded grants (idempotent)."""
    perms = {p.name: p for p in session.scalars(select(Permission))}
    for name, desc in PERMISSIONS.items():
        if name not in perms:
            perms[name] = Permission(name=name, description=desc)
            session.add(perms[name])
    roles = {r.name: r for r in session.scalars(select(Role))}
    for name, (desc, _) in SEED_ROLES.items():
        if name not in roles:
            roles[name] = Role(name=name, description=desc)
            session.add(roles[name])
        elif not roles[name].description:
            roles[name].description = desc
    session.flush()
    have = {(rp.role_id, rp.permission_id) for rp in session.scalars(select(RolePermission))}
    for name, (_, granted) in SEED_ROLES.items():
        for p in granted:
            key = (roles[name].id, perms[p].id)
            if key not in have:
                session.add(RolePermission(role_id=key[0], permission_id=key[1]))
    session.flush()


def user_permissions(session: Session, user_id: uuid.UUID) -> set[str]:
    """Union of the permissions of the user's roles."""
    rows = session.scalars(
        select(Permission.name)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user_id)
    )
    return set(rows)


def role_permissions(session: Session, role_id: int) -> list[str]:
    """Permission names of one role (sorted)."""
    rows = session.scalars(
        select(Permission.name)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role_id)
    )
    return sorted(rows)


def set_role_permissions(session: Session, role: Role, names: list[str]) -> None:
    """Replace a role's permissions (unknown names raise ``ValueError``)."""
    perms = {p.name: p for p in session.scalars(select(Permission))}
    unknown = sorted(set(names) - set(perms))
    if unknown:
        raise ValueError(f"unknown permissions: {unknown}")
    for rp in session.scalars(select(RolePermission).where(RolePermission.role_id == role.id)):
        session.delete(rp)
    session.flush()
    for n in sorted(set(names)):
        session.add(RolePermission(role_id=role.id, permission_id=perms[n].id))
    session.flush()


def user_role_ids(user: User) -> list[int]:
    """Role ids used for document visibility in retrieval."""
    return sorted(r.id for r in user.roles)
