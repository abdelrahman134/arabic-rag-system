"""Questions about the vessel register as a whole: lists of names and numbers, confirmed
identities, which tables hold a vessel, which datasets exist.

The answers come from :mod:`app.ssb.inventory` and :mod:`app.ssb.datasets`, which read only what
the roles may read; the meaning says which of them is asked.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.services.storage import LocalStorage
from app.ssb import inventory, inventory_render
from app.ssb.datasets import dataset_answer, dataset_inventory

if TYPE_CHECKING:
    from app.understanding.meaning import Meaning

#: metric -> (kind in app.ssb.inventory, English, Arabic)
REGISTER: dict[str, tuple[str, str, str]] = {
    "all_vessels": ("all_vessels", "list of all vessels", "قائمة كل السفن"),
    "list_names": ("names", "vessel names", "أسماء السفن"),
    "list_mmsi": ("mmsi", "MMSI numbers", "أرقام MMSI"),
    "list_imo": ("imo", "IMO numbers", "أرقام IMO"),
    "unique_vessels": ("counts", "number of unique vessels", "عدد السفن الفريدة"),
    "confirmed": ("confirmed", "confirmed vessel identities", "هويات السفن المؤكدة"),
    "name_only": ("name_only", "vessels known by name only", "سفن معروفة بالاسم فقط"),
    "identity_conflicts": ("conflicts", "identity conflicts", "تعارضات الهوية"),
    "in_several_tables": (
        "multi_dataset",
        "vessels found in several datasets",
        "سفن موجودة في أكثر من مجموعة بيانات",
    ),
    "tables_of": ("vessel_datasets", "datasets that hold the vessel", "مجموعات بيانات السفينة"),
    "source_records": ("evidence", "source records of the vessel", "السجلات المصدرية للسفينة"),
    "completeness": ("coverage", "completeness of the vessel register", "اكتمال سجل السفن"),
    "datasets": ("", "available datasets", "مجموعات البيانات المتاحة"),
}
NEEDS_VESSEL = ("tables_of", "source_records")
_NONE = {
    "en": "No vessel data is available to you here.",
    "ar": "لا توجد بيانات سفن متاحة لك هنا.",
}


@dataclass
class RegisterAnswer:
    """Finished text and where it comes from; ``text`` without ``sql`` means nothing readable."""

    text: str
    sql: str = ""
    file: dict[str, str] | None = None


def answer(
    m: Meaning, lang: str, session: Session, roles: list[int], storage: LocalStorage
) -> RegisterAnswer:
    """Deterministic answer for a register metric."""
    entries = dataset_inventory(session, roles)
    if m.metric == "datasets":
        if not any(e["ingested_count"] for e in entries):
            return RegisterAnswer(_NONE[lang])
        return RegisterAnswer(
            dataset_answer(entries, lang) + "\n\n[1]",
            "dataset catalogue and document registry",
            {"file_name": "dataset_catalog.json"},
        )
    inv = inventory.build_inventory(session, roles, storage)
    if not inv.observations:
        return RegisterAnswer(_NONE[lang])
    s = get_settings()
    request: dict[str, Any] = {
        "kind": REGISTER[m.metric or ""][0],
        "value": m.vessels[0] if m.vessels else None,
    }
    # An identifier asks for the records that carry it; a name for the identity behind it.
    if m.metric == "source_records" and (request["value"] or "").isdigit():
        request["kind"] = "records"
    out = inventory_render.render(
        inv,
        request,
        lang,
        page=m.page or 1,
        page_size=s.ssb_inventory_page_size,
        not_ingested=[
            str(e["dataset_id"]) for e in entries if e["ingestion_status"] == "not_ingested"
        ],
    )
    return RegisterAnswer(
        out.text.rstrip() + "\n\n[1]",
        out.sql,
        {
            "file_name": out.source_file,
            "version_id": out.source_version,
            "document_id": out.source_document,
        },
    )


def label(m: Meaning, lang: str) -> str:
    """The question as understood."""
    text = REGISTER[m.metric or ""][2 if lang == "ar" else 1]
    text += f": {m.vessels[0]}" if m.vessels else ""
    if m.page:
        text += f" ({'صفحة' if lang == 'ar' else 'page'} {m.page})"
    return text
