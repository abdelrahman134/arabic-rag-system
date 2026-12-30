"""The structured SSB tables a user may read. Permission is part of the SQL."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentRole, DocumentVersion, TableRecord
from app.ingestion.stages.tables import duckdb_key
from app.services.storage import LocalStorage
from app.ssb import structured as S

_SSB_TABLE_KEYS = {
    "ssb:table:fixes": "fixes",
    "ssb:table:tracked-vessels": "vessels",
    "ssb:table:vessel-events": "events",
    "ssb:table:ship-sightings": "sightings",
    "ssb:table:area-contacts": "area_contacts",
    "ssb:table:ais-contacts": "ais_contacts",
    "ssb:table:screening-state": "screening",
}


@dataclass(frozen=True)
class SsbTableFile:
    """One SSB table the caller may read."""

    document_key: str
    path: Path
    local_table: str
    file_name: str
    version_id: str
    document_id: str
    duckdb_table: str
    sheet: str | None


def permitted_ssb_documents(session: Session, roles: list[int]) -> dict[str, str]:
    """Key -> ID of the SSB table documents that ``roles`` may read (the filter is in the SQL)."""
    rows = session.execute(
        select(Document.document_key, Document.id)
        .join(DocumentRole, DocumentRole.document_id == Document.id)
        .where(
            Document.document_key.in_(_SSB_TABLE_KEYS),
            DocumentRole.role_id.in_(roles),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.document_key)
    ).all()
    return {key: str(i) for key, i in rows}


def permitted_ssb_tables(
    session: Session, roles: list[int], storage: LocalStorage
) -> list[SsbTableFile]:
    """SSB tables readable by ``roles``: the role filter is part of the SQL."""
    rows = session.execute(
        select(TableRecord, DocumentVersion, Document)
        .join(DocumentVersion, DocumentVersion.id == TableRecord.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .join(DocumentRole, DocumentRole.document_id == Document.id)
        .where(
            Document.document_key.like("ssb:%"),
            DocumentVersion.is_latest.is_(True),
            DocumentRole.role_id.in_(roles),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.document_key, TableRecord.duckdb_table)
    ).all()
    out: list[SsbTableFile] = []
    seen: set[str] = set()
    for record, version, document in rows:
        if record.duckdb_table in seen:  # one row per matching role
            continue
        seen.add(record.duckdb_table)
        path = storage.local_path(duckdb_key(version.id))
        if path.exists():
            out.append(
                SsbTableFile(
                    document.document_key,
                    path,
                    # the DuckDB file holds the local name (u1_t1); the registry adds the version
                    record.duckdb_table.split("_", 1)[1],
                    version.file_name,
                    str(version.id),
                    str(document.id),
                    record.duckdb_table,
                    record.sheet,
                )
            )
    return out


def load_ssb_tables(
    session: Session, roles: list[int], storage: LocalStorage
) -> dict[str, dict[str, Any]]:
    """Readable SSB structured tables: name -> {rows, columns, provenance}."""
    import duckdb

    out: dict[str, dict[str, Any]] = {}
    for t in permitted_ssb_tables(session, roles, storage):
        role = _SSB_TABLE_KEYS.get(t.document_key)
        if role is None or role in out:
            continue
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{t.path.as_posix()}' AS v (READ_ONLY)")
            cur = con.execute(f'SELECT * FROM v."{t.local_table.replace(chr(34), chr(34) * 2)}"')
            columns = [d[0] for d in cur.description or []]
            data = [dict(zip(columns, r, strict=True)) for r in cur.fetchall()]
        finally:
            con.close()
        out[role] = {
            "rows": data,
            "columns": columns,
            "file_name": t.file_name,
            "version_id": t.version_id,
            "document_id": t.document_id,
            "duckdb_table": t.duckdb_table,
            "sheet": t.sheet,
        }
    return out


def vessels(tables: dict[str, dict[str, Any]]) -> list[S.Vessel]:
    out = []
    for r in (tables.get("vessels") or {}).get("rows", []):
        out.append(
            S.Vessel(
                key=str(r.get("key") or r.get("vessel_key") or ""),
                mmsi=str(r["mmsi"]) if r.get("mmsi") else None,
                imo=str(r["imo"]) if r.get("imo") else None,
                name=str(r["name"]) if r.get("name") else None,
                flag=str(r["flag"]) if r.get("flag") else None,
                ship_type=str(r["ship_type"]) if r.get("ship_type") else None,
            )
        )
    return out
