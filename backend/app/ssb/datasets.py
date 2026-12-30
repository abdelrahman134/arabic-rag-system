"""Which SSB datasets exist, what is ingested, and how that is told to a user."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentRole, DocumentVersion
from app.services.rbac import ssb_role_ids

_TABLE_DATASET = {
    "ssb:table:fixes": "ais_fixes",
    "ssb:table:tracked-vessels": "vessels/",
    "ssb:table:vessel-events": "vessel_events/",
    "ssb:table:screening-state": "screening_alert_state/",
    "ssb:table:ais-contacts": "ais_contacts/",
    "ssb:table:area-contacts": "area_contacts/",
    "ssb:table:map-events": "map_events/",
    "ssb:table:ship-sightings": "ship_sightings/",
}


_CATALOG: dict[str, Any] | None = None


def dataset_catalog() -> dict[str, Any]:
    """The checked-in catalogue generated from the sample manifest."""
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = json.loads(
            (Path(__file__).with_name("dataset_catalog.json")).read_text(encoding="utf-8")
        )
    return _CATALOG


def dataset_inventory(session: Session, roles: list[int]) -> list[dict[str, Any]]:
    """Every known SSB dataset with its ingestion status and provenance.

    Availability comes from ``dataset_catalog.json`` (generated from the sample
    manifest, never from a vector search); ingested counts come from the document
    registry filtered by the user's roles (SSB administrators see every SSB
    document). Nothing here is hard-coded.
    """
    roles = ssb_role_ids(session, roles)
    rows = session.execute(
        select(Document.document_key, DocumentVersion.file_metadata, DocumentVersion.languages)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .where(
            Document.document_key.like("ssb:%"),
            DocumentVersion.is_latest.is_(True),
            # A subquery, not a join: a document shared with several of the
            # user's roles must still be counted once.
            Document.id.in_(
                select(DocumentRole.document_id).where(DocumentRole.role_id.in_(roles))
            ),
            Document.deleted_at.is_(None),
        )
    ).all()
    registry: dict[str, dict[str, Any]] = {}
    for key, meta, languages in rows:
        ssb = (meta or {}).get("ssb") or {}
        if key.startswith("ssb:report:"):
            name = "reports"
        elif key.startswith("ssb:doc:"):
            name = "documentation"
        elif key.startswith("ssb:table:"):
            name = _TABLE_DATASET.get(key, "structured tables")
        else:
            coll = ssb.get("collection") or "?"
            kind = ssb.get("kind") or ""
            name = f"{coll}/{kind}" if kind else f"{coll}/"
        g = registry.setdefault(
            name, {"ingested": 0, "languages": set(), "first": None, "last": None}
        )
        g["ingested"] += 1
        g["languages"].update(languages or [])
        when = ssb.get("occurred_at") or ssb.get("recorded_at")
        if when:
            g["first"] = min(g["first"] or when, when)
            g["last"] = max(g["last"] or when, when)
    _add_imported(session, roles, registry)
    cat = dataset_catalog()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for e in cat.get("datasets") or []:
        did = str(e["dataset_id"])
        seen.add(did)
        reg = registry.get(did, {})
        ingested = int(reg.get("ingested", 0))
        if e.get("canonical_or_derived") == "derived":
            status = "derived"
        elif e.get("source_type") == "operational" or did.startswith("source_runs"):
            status = "operational"
        elif ingested:
            status = "ingested"
        else:
            status = "not_ingested"
        out.append(
            {
                **e,
                "ingested_count": ingested,
                "ingestion_status": status,
                "language_ingested": sorted(reg.get("languages") or []),
                "first_ingested": reg.get("first"),
                "last_ingested": reg.get("last"),
            }
        )
    for name, reg in sorted(registry.items()):
        if name in seen:
            continue
        out.append(
            {
                "dataset_id": name,
                "dataset_name_en": name,
                "dataset_name_ar": name,
                "source_file": "documents.jsonl",
                "source_type": "record_collection",
                "source_format": "jsonl",
                "available_count": None,
                "source_total": None,
                "sample_cap": None,
                "language": {},
                "timestamp_fields": ["occurred_at", "recorded_at"],
                "coordinate_fields": [],
                "identifier_fields": ["id"],
                "canonical_or_derived": "canonical",
                "duplicate_of": None,
                "ingested_count": int(reg["ingested"]),
                "ingestion_status": "ingested",
                "language_ingested": sorted(reg.get("languages") or []),
                "first_ingested": reg.get("first"),
                "last_ingested": reg.get("last"),
                "provenance": "documents registry",
            }
        )
    return out


def _add_imported(
    session: Session, roles: list[int], registry: dict[str, dict[str, Any]]
) -> None:
    """Tables with scheduled imports have no uploaded file, but they are here."""
    from app.core.settings import get_settings
    from app.ssb.tables import permitted_ssb_documents
    from app.ssb_import.history import History
    from app.understanding.layer import DATASETS

    tables = History(get_settings().storage_root).current().tables
    here = {DATASETS[n].document_key: t for n, t in tables.items() if t.files}
    if not here:
        return
    for key in permitted_ssb_documents(session, roles):
        if key in here:
            g = registry.setdefault(
                _TABLE_DATASET.get(key, "structured tables"),
                {"ingested": 0, "languages": set(), "first": None, "last": None},
            )
            g["ingested"] = max(1, g["ingested"])
            g["last"] = here[key].until or g["last"]


_VESSEL_DATASET_FAMILIES = {
    "vessels",
    "vessel_events",
    "area_contacts",
    "area_sweeps",
    "ship_sightings",
    "ais_contacts",
    "screening_alert_state",
    "vessel_tracks",
    "observations/ship",
}


_STATUS = {
    "ingested": ("ingested", "مُدرجة"),
    "not_ingested": ("not ingested", "غير مُدرجة"),
    "derived": ("derived export", "تصدير مشتق"),
    "operational": ("operational metadata", "بيانات تشغيلية"),
}


def _entry_line(e: dict[str, Any], lang: str) -> str:
    ar = lang == "ar"
    desc = (e.get("dataset_name_ar") if ar else e.get("dataset_name_en")) or e["dataset_id"]
    st_en, st_ar = _STATUS.get(
        e["ingestion_status"], (e["ingestion_status"], e["ingestion_status"])
    )
    st = st_ar if ar else st_en
    ing = e.get("ingested_count") or 0
    avail = e.get("available_count")
    src = e.get("source_total")
    langs = sorted(e.get("language_ingested") or []) or (
        sorted(e["language"]) if isinstance(e.get("language"), dict) else []
    )
    if ar:
        s = f"- {e['dataset_id']} - {desc}: {ing} مُدرجة"
        if avail is not None:
            s += f" من {avail} متاحة في العينة"
        if src:
            s += f" (إجمالي المصدر {src})"
        s += f" [{st}]"
        if langs:
            s += f"؛ اللغات: {', '.join(langs)}"
        if e.get("duplicate_of") and e["ingestion_status"] == "derived":
            s += f"؛ مشتق من {e['duplicate_of']}"
        return s
    s = f"- {e['dataset_id']} - {desc}: {ing} ingested"
    if avail is not None:
        s += f" of {avail} available in the sample"
    if src:
        s += f" (upstream {src})"
    s += f" [{st}]"
    if langs:
        s += f"; languages: {', '.join(langs)}"
    if e.get("duplicate_of") and e["ingestion_status"] == "derived":
        s += f"; derived from {e['duplicate_of']}"
    return s


def dataset_answer(entries: list[dict[str, Any]], lang: str, view: str = "all") -> str:
    """Deterministic inventory answer. ``view``: all|vessel|not_ingested|derived|duplicates|operational."""
    ar = lang == "ar"
    titles = {
        "all": (
            "مخزون مجموعات بيانات SSB: ما هو مُدرج وما هو متاح وغير مُدرج (من فهرس البيانات ومستندات قاعدة المعرفة):"
            if ar
            else "SSB dataset inventory: what is ingested and what is available but not ingested "
            "(from the dataset catalogue and the document registry):"
        ),
        "vessel": (
            "مجموعات بيانات SSB المتعلقة بالسفن:" if ar else "SSB datasets related to vessels:"
        ),
        "not_ingested": (
            "مجموعات بيانات SSB المتاحة في العينة وغير مُدرجة:"
            if ar
            else "SSB datasets available in the sample but NOT ingested:"
        ),
        "derived": (
            "ملفات SSB المشتقة (ليست بيانات مستقلة):"
            if ar
            else "SSB derived exports (not independent data):"
        ),
        "duplicates": ("ملفات SSB المكررة أو الجزئية:" if ar else "SSB duplicate or subset files:"),
        "operational": (
            "بيانات SSB التشغيلية (منفصلة عن الاسترجاع العادي):"
            if ar
            else "SSB operational metadata (kept out of ordinary retrieval):"
        ),
    }
    lines = [titles.get(view, titles["all"])]
    if view == "all":
        group = [e for e in entries if e["ingestion_status"] == "ingested"]
        if group:
            lines.append("مُدرجة:" if ar else "Ingested:")
            lines += [_entry_line(e, lang) for e in group]
        not_ing = [e for e in entries if e["ingestion_status"] == "not_ingested"]
        lines.append(
            (f"غير مُدرجة ({len(not_ing)}): " if ar else f"Not ingested ({len(not_ing)}): ")
            + ", ".join(e["dataset_id"] for e in not_ing)
        )
        der = [e for e in entries if e["ingestion_status"] == "derived"]
        if der:
            lines.append(
                (f"ملفات مشتقة ({len(der)}): " if ar else f"Derived exports ({len(der)}): ")
                + ", ".join(f"{e['dataset_id']} ({e.get('available_count')})" for e in der)
            )
        dup = [
            e
            for e in entries
            if e.get("duplicate_of") and e.get("source_type") == "record_collection"
        ]
        if dup:
            lines.append(
                f"ملفات مكررة ({len(dup)}): نسخ JSONL لكل مجموعة هي نسخ مطابقة من documents.jsonl، لا تُدرج مرتين."
                if ar
                else f"Duplicate files ({len(dup)}): the per-category JSONL copies are exact copies "
                "of documents.jsonl and are not ingested twice."
            )
        ops = [e for e in entries if e["ingestion_status"] == "operational"]
        if ops:
            lines.append(
                (f"تشغيلية ({len(ops)}): " if ar else f"Operational ({len(ops)}): ")
                + ", ".join(e["dataset_id"] for e in ops)
                + (
                    " - مخزنة وليست معرفة للمستخدم."
                    if ar
                    else " - stored, not offered as knowledge."
                )
            )
    else:
        if view == "vessel":
            sel = [e for e in entries if e["dataset_id"].split("/")[0] in _VESSEL_DATASET_FAMILIES]
        elif view == "duplicates":
            sel = [e for e in entries if e.get("duplicate_of")]
        else:
            sel = [e for e in entries if e["ingestion_status"] == view]
        if not sel:
            lines.append("- لا توجد" if ar else "- none")
        lines += [_entry_line(e, lang) for e in sel]
    lines.append(
        "المصدر: dataset_catalog.json المولد من manifest.json وdocuments.jsonl، مع سجل المستندات الحي. "
        "الأعداد أعداد العينة وليست إجمالي نظام SSB الأصلي."
        if ar
        else "Provenance: dataset_catalog.json generated from manifest.json and documents.jsonl, "
        "merged with the live document registry. Counts are SAMPLE counts, never the upstream "
        "SSB totals."
    )
    return "\n".join(lines)
