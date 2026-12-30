"""Deterministic SSB vessel and identifier inventory.

Reads the SSB structured tables the caller may access (via the existing
document-role permissions), extracts vessel names, MMSI, IMO and callsigns with
their source provenance, validates them conservatively, and separates:

* confirmed identifier evidence (a valid MMSI/IMO, or an explicit source key),
* name-only mentions (a name never establishes identity),
* possible matches (an exact name shared with one confirmed identity, labelled
  as a lead, never merged),
* identity conflicts (one component with several MMSI or IMO),
* invalid identifier observations (kept, never merged),
* unresolved observations.

No semantic search, no LLM, no new database table: every count comes from the
stored records. The LLM may only phrase these results.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from typing import Any

import duckdb
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentRole, DocumentVersion, TableRecord
from app.ingestion.stages.tables import duckdb_key
from app.services.rbac import ssb_role_ids
from app.services.storage import LocalStorage
from app.ssb.identity import (
    _COL_CALLSIGN,
    _COL_HULL,
    _COL_IMO,
    _COL_KEY,
    _COL_MMSI,
    _COL_NAME,
    _COL_TIME,
    TABLE_DATASETS,
    Identity,
    Inventory,
    Observation,
    UnionFind,
    _text,
    normalize_callsign,
    normalize_imo,
    normalize_mmsi,
    normalize_name,
    parse_vessel_key,
)
from app.ssb.structured import parse_time

# ------------------------------------------------------------------------ load
#: Datasets that carry vessel names or identifiers (a cheap identity index).
NAME_INDEX_DATASETS = frozenset(
    {"tracked-vessels", "ais-contacts", "area-contacts", "ship-sightings"}
)


def load_source_rows(
    session: Session,
    roles: list[int],
    storage: LocalStorage,
    *,
    datasets: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Every row of the SSB structured tables the roles may read.

    One entry per row: ``dataset``, ``record_id``, document/file/sheet/table
    provenance and the raw ``row``. No rows for roles without grants.
    """
    if not roles:
        return []
    # SSB administrators (Phase 2.7 permission) see every SSB document; the
    # document-role filter below still applies to the resulting role set.
    roles = ssb_role_ids(session, roles)
    wanted = [key for key, name in TABLE_DATASETS.items() if datasets is None or name in datasets]
    stmt = (
        select(TableRecord, DocumentVersion, Document)
        .join(DocumentVersion, DocumentVersion.id == TableRecord.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(
            Document.document_key.in_(wanted),
            DocumentVersion.is_latest.is_(True),
            # subquery: a document shared with several roles is read once
            Document.id.in_(
                select(DocumentRole.document_id).where(DocumentRole.role_id.in_(roles))
            ),
            Document.deleted_at.is_(None),
        )
        .order_by(Document.document_key, TableRecord.id)
    )
    out = _stored_rows(session, roles, storage, wanted)
    ready = {r["document_key"] for r in out}
    for record, version, document in session.execute(stmt).all():
        if document.document_key in ready:
            continue
        path = storage.local_path(duckdb_key(version.id))
        if not path.exists():
            continue
        dataset = TABLE_DATASETS[document.document_key]
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"ATTACH '{path.as_posix()}' AS v (READ_ONLY)")
            local = record.duckdb_table.split("_", 1)[1]
            cur = con.execute(f'SELECT * FROM v."{local}"')
            columns = [d[0] for d in cur.description or []]
            for i, r in enumerate(cur.fetchall(), 1):
                row = dict(zip(columns, r, strict=True))
                if str(row.get("is_total_row")).lower() == "true":
                    continue
                rid = _text(row.get("id")) or f"{dataset}:row:{i}"
                out.append(
                    {
                        "dataset": dataset,
                        "record_id": rid,
                        "document_key": document.document_key,
                        "document_id": str(document.id),
                        "version_id": str(version.id),
                        "file_name": version.file_name,
                        "sheet": record.sheet or "",
                        "table": record.duckdb_table,
                        "row": row,
                    }
                )
        finally:
            con.close()
    return out


def _stored_rows(
    session: Session, roles: list[int], storage: LocalStorage, wanted: list[str]
) -> list[dict[str, Any]]:
    """The same for tables with scheduled imports. The AIS reports of a ship are one row with
    their number: there can be millions of them."""
    from app.ssb.tables import permitted_ssb_documents
    from app.ssb_import.history import History, sources
    from app.understanding.layer import DATASETS

    history = History(storage.root)
    state = history.current()
    if not state.name:
        return []
    names = {d.document_key: d for d in DATASETS.values()}
    out: list[dict[str, Any]] = []
    for key, document_id in permitted_ssb_documents(session, roles).items():
        d = names.get(key)
        if d is None or key not in wanted or d.name not in state.tables:
            continue
        files = [history.path(p) for p, _ in state.tables[d.name].files.values()]
        if not files:
            continue
        rel = sources(files)
        if d.name == "positions":
            rel = (
                'SELECT mmsi, mmsi || \' @ \' || max("time") AS id, count(*) AS _n, '
                f'min("time") AS _first, max("time") AS at FROM {rel} GROUP BY mmsi ORDER BY mmsi'
            )
        else:
            at = f', "{d.time}" AS at' if d.time else ""
            rel = f"SELECT *{at}, 1 AS _n FROM {rel}"
        with duckdb.connect(":memory:") as con:
            cur = con.execute(rel)
            columns = [c[0] for c in cur.description or []]
            rows = [dict(zip(columns, r, strict=True)) for r in cur.fetchall()]
        dataset = TABLE_DATASETS[key]
        out += [
            {
                "dataset": dataset,
                "record_id": _text(row.get("id")) or f"{dataset}:row:{i}",
                "document_key": key,
                "document_id": document_id,
                "version_id": "",
                "file_name": f"SSB {d.en}",
                "sheet": "",
                "table": d.name,
                "row": row,
            }
            for i, row in enumerate(rows, 1)
        ]
    return out


def _weight(src: dict[str, Any]) -> int:
    return int(src["row"].get("_n") or 1)


#: Bounded per-process cache of the name index, keyed by (roles, permission fingerprint).
_NAME_INDEX_CACHE: dict[tuple[tuple[int, ...], str], Inventory] = {}
_NAME_INDEX_CACHE_LIMIT = 8


def _permission_fingerprint(session: Session) -> str:
    """Digest of the permission state the index depends on.

    Any document-role or role-permission change changes the digest, so a cached
    index can never outlive a permission change (no TTL guess needed).
    """
    import hashlib

    from app.db.models import RolePermission

    doc_roles = session.execute(select(DocumentRole.document_id, DocumentRole.role_id)).all()
    role_perms = session.execute(select(RolePermission.role_id, RolePermission.permission_id)).all()
    payload = repr(sorted((str(a), int(b)) for a, b in doc_roles)) + repr(
        sorted((int(a), int(b)) for a, b in role_perms)
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def name_identity_index(session: Session, roles: list[int], storage: LocalStorage) -> Inventory:
    """Small identity index (names, MMSI, IMO) for answer post-checks.

    Reads only the name/identifier-bearing datasets (no fixes or map-events scan),
    with the same permission filtering as the full inventory. Cached per process
    and invalidated by any permission change (fingerprint), bounded to 8 entries.
    """
    from app.ssb_import.history import History

    # the state changes with every import, so new ships are known at once
    fingerprint = _permission_fingerprint(session) + History(storage.root).current_name()
    key = (tuple(sorted(roles)), fingerprint)
    cached = _NAME_INDEX_CACHE.get(key)
    if cached is not None:
        return cached
    inv = Inventory()
    for src in load_source_rows(session, roles, storage, datasets=set(NAME_INDEX_DATASETS)):
        inv.datasets_seen[src["dataset"]] = inv.datasets_seen.get(src["dataset"], 0) + _weight(src)
        obs = extract_observation(src)
        if obs is not None:
            observe(inv, obs)
    inv = assemble(inv)
    if len(_NAME_INDEX_CACHE) >= _NAME_INDEX_CACHE_LIMIT:
        _NAME_INDEX_CACHE.pop(next(iter(_NAME_INDEX_CACHE)))
    _NAME_INDEX_CACHE[key] = inv
    return inv


def _get(row: dict[str, Any], names: Iterable[str]) -> Any:
    lower = {str(k).lower(): k for k in row}
    for n in names:
        key = lower.get(n)
        if key is not None and row[key] not in (None, ""):
            return row[key]
    return None


def extract_observation(src: dict[str, Any]) -> Observation | None:
    """Vessel observation of one row, or None when the row has no vessel field."""
    row = src["row"]
    mmsi = normalize_mmsi(_get(row, _COL_MMSI))
    imo = normalize_imo(_get(row, _COL_IMO))
    name_original, name_normalized = normalize_name(_get(row, _COL_NAME))
    key = parse_vessel_key(_get(row, _COL_KEY))
    if key is not None:
        kind, value = key
        if kind == "mmsi" and mmsi is None:
            mmsi = normalize_mmsi(value)
        elif kind == "imo" and imo is None:
            imo = normalize_imo(value)
    callsign = normalize_callsign(_get(row, _COL_CALLSIGN))
    hull = _text(_get(row, _COL_HULL)) or None
    if mmsi is None and imo is None and name_normalized is None and not hull:
        return None
    return Observation(
        dataset=src["dataset"],
        record_id=src["record_id"],
        document_key=src["document_key"],
        file_name=src["file_name"],
        sheet=src["sheet"],
        table=src["table"],
        name_original=name_original,
        name_normalized=name_normalized,
        mmsi=mmsi,
        imo=imo,
        callsign=callsign,
        hull=hull,
        observed_at=parse_time(_get(row, _COL_TIME)),
        n=_weight(src),
        first_at=parse_time(row.get("_first")),
    )


# ----------------------------------------------------------------------- build
def build_inventory(session: Session, roles: list[int], storage: LocalStorage) -> Inventory:
    """Load, extract, validate and classify the whole accessible SSB inventory."""
    sources = load_source_rows(session, roles, storage)
    inv = Inventory(records_examined=sum(_weight(src) for src in sources))
    for src in sources:
        inv.datasets_seen[src["dataset"]] = inv.datasets_seen.get(src["dataset"], 0) + _weight(src)
        inv.source_meta.setdefault(
            src["dataset"],
            {
                "file_name": src["file_name"],
                "version_id": src["version_id"],
                "document_id": src["document_id"],
                "document_key": src["document_key"],
                "sheet": src["sheet"],
            },
        )
        obs = extract_observation(src)
        if obs is None:
            inv.rows_without_vessel_fields += 1
            continue
        observe(inv, obs)

    return assemble(inv)


def observe(inv: Inventory, obs: Observation) -> None:
    """Add one observation to the raw identifier maps."""
    inv.observations.append(obs)
    if obs.mmsi is not None:
        k = obs.mmsi.normalized or obs.mmsi.original
        inv.mmsi_values.setdefault(k, obs.mmsi)
        inv.mmsi_rows[k] += obs.n
    if obs.imo is not None:
        k = obs.imo.normalized or obs.imo.original
        inv.imo_values.setdefault(k, obs.imo)
        inv.imo_rows[k] += obs.n
    if obs.name_normalized:
        inv.name_originals.setdefault(obs.name_normalized, obs.name_original or "")


def assemble(inv: Inventory) -> Inventory:
    """Identity components, conflicts and classification of collected observations."""
    uf = UnionFind()
    nodes: dict[int, list[str]] = {}
    for idx, obs in enumerate(inv.observations):
        own: list[str] = []
        if obs.mmsi is not None and obs.mmsi.valid:
            own.append(f"mmsi:{obs.mmsi.normalized}")
        if obs.imo is not None and obs.imo.valid:
            own.append(f"imo:{obs.imo.normalized}")
        nodes[idx] = own
        for n in own:
            uf.find(n)
        for a, b in pairwise(own):
            uf.union(a, b)
    root_of = {n: root for root, group in uf.groups().items() for n in group}

    # one identity per component of valid identifiers
    raw: dict[str, Identity] = {}
    for idx, obs in enumerate(inv.observations):
        if not nodes[idx]:
            continue
        root = root_of[nodes[idx][0]]
        ident = raw.setdefault(root, Identity(inventory_id=root))
        if obs.mmsi is not None and obs.mmsi.valid:
            ident.mmsi.add(obs.mmsi.normalized)
        if obs.imo is not None and obs.imo.valid:
            ident.imo.add(obs.imo.normalized)
        if obs.name_normalized:
            ident.names[obs.name_normalized] += 1
            if obs.name_original:
                ident.original_names.setdefault(obs.name_normalized, obs.name_original)
        if obs.callsign:
            ident.callsigns.add(obs.callsign)
        ident.datasets.add(obs.dataset)
        ident.observations.append(f"{obs.dataset}:{obs.record_id}")
        ident.records[obs.dataset] += obs.n
        if obs.observed_at:
            first = obs.first_at or obs.observed_at
            ident.first_seen = min(filter(None, (ident.first_seen, first)))
            ident.last_seen = max(filter(None, (ident.last_seen, obs.observed_at)))
    # stable, human-readable ids: mmsi first, then imo
    for ident in raw.values():
        if ident.mmsi:
            ident.inventory_id = f"mmsi:{sorted(ident.mmsi)[0]}"
        elif ident.imo:
            ident.inventory_id = f"imo:{sorted(ident.imo)[0]}"
        ident.status = (
            "IDENTITY_CONFLICT"
            if len(ident.mmsi) > 1 or len(ident.imo) > 1
            else "CONFIRMED_IDENTIFIER"
        )
        inv.identities[ident.inventory_id] = ident
    by_root = {root: ident for root, ident in raw.items()}
    for idx, obs in enumerate(inv.observations):
        if nodes[idx]:
            obs.identity_id = by_root[root_of[nodes[idx][0]]].inventory_id

    for ident in inv.identities.values():
        for name in ident.names:
            inv.name_index[name].add(ident.inventory_id)

    for obs in inv.observations:
        flags: list[str] = []
        for ident in obs.ids():
            if ident.valid:
                continue
            flags.append(f"invalid_{ident.kind}")
        if obs.identity_id:
            ident_obj = inv.identities[obs.identity_id]
            obs.classification = (
                "IDENTITY_CONFLICT"
                if ident_obj.status == "IDENTITY_CONFLICT"
                else "CONFIRMED_IDENTIFIER"
            )
        elif flags:
            obs.classification = "INVALID_IDENTIFIER"
        elif obs.name_normalized:
            candidates = inv.name_index.get(obs.name_normalized) or set()
            if candidates:
                obs.classification = "POSSIBLE_MATCH"
                if len(candidates) > 1:
                    flags.append("ambiguous_name")
            else:
                obs.classification = "NAME_ONLY_MENTION"
        obs.flags = flags
    return inv
