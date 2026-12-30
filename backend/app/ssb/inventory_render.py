"""Wording and export of the vessel inventory (:mod:`app.ssb.inventory`)."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.settings import get_settings
from app.ssb.identity import Identity, Inventory, Observation, normalize_name


# ---------------------------------------------------------------------- render
def _num(v: int) -> str:
    return f"{v:,}"


def _scope(lang: str, not_ingested: list[str]) -> str:
    if lang == "ar":
        line = (
            "النطاق: سجلات SSB المُدخلة والمتاحة في هذا النظام فقط؛ "
            "وليست أرشيف SSB الكامل في النظام الأصلي."
        )
        if not_ingested:
            line += " مجموعات بيانات غير مُدخلة: " + ", ".join(not_ingested[:12]) + "."
        return line
    line = (
        "Scope: SSB records currently ingested and accessible in this system only; "
        "this is not the complete upstream SSB archive."
    )
    if not_ingested:
        line += " Not ingested: " + ", ".join(not_ingested[:12]) + "."
    return line


def _page_line(page: int, pages: int, lang: str, total: int, page_size: int) -> str:
    first = (page - 1) * page_size + 1 if total else 0
    last = min(page * page_size, total)
    if lang == "ar":
        return (
            f"يُعرض {first}-{last} من {_num(total)} (الصفحة {page} من {pages}). "
            'اطلب "الصفحة N" أو "الكل".'
        )
    return (
        f"Showing {first}-{last} of {_num(total)} (page {page} of {pages}). "
        'Ask for "page N" or "all".'
    )


@dataclass
class InventoryAnswer:
    """Rendered deterministic answer plus its provenance."""

    text: str
    sql: str
    source_dataset: str
    source_file: str = ""
    source_version: str = ""
    source_document: str = ""
    source_sheet: str = ""


def _page(items: list[Any], page: int, page_size: int) -> tuple[list[Any], int, int]:
    total = len(items)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(1, page), pages)
    return items[(page - 1) * page_size : page * page_size], page, pages


def identity_for_value(inv: Inventory, value: str) -> list[Identity]:
    """Identities whose valid MMSI/IMO or exact name appears in the value.

    Identifier tokens are matched whole (7-9 digit runs), names with word
    boundaries; several matches are returned as several candidates.
    """
    text = normalize_name(value)[1] or ""
    found: dict[str, Identity] = {}
    for token in re.findall(r"\d{7,9}", text):
        for ident in inv.identities.values():
            if token in ident.mmsi or token in ident.imo:
                found[ident.inventory_id] = ident
    if found:
        return [found[k] for k in sorted(found)]
    for ident in inv.identities.values():
        if any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text) for n in ident.names):
            found[ident.inventory_id] = ident
    return [found[k] for k in sorted(found)]


def _format_id(ident: Identity, lang: str) -> str:
    parts = []
    if ident.mmsi:
        parts.append("MMSI " + ", ".join(sorted(ident.mmsi)))
    if ident.imo:
        parts.append("IMO " + ", ".join(sorted(ident.imo)))
    return (", ".join(parts)) or ("غير محدد" if lang == "ar" else "no identifier")


def render(
    inv: Inventory,
    request: dict[str, Any],
    lang: str,
    *,
    page: int = 1,
    page_size: int | None = None,
    not_ingested: list[str] | None = None,
) -> InventoryAnswer:
    """Render one inventory request (kind + optional value) in Arabic or English."""
    ar = lang == "ar"
    not_ingested = not_ingested or []
    page_size = page_size or get_settings().ssb_inventory_page_size
    kind = request["kind"]
    value = request.get("value")
    stats = inv.stats()
    lines: list[str] = []
    source = "tracked-vessels"

    def scope() -> None:
        lines.append("")
        lines.append(_scope(lang, not_ingested))

    if kind == "names":
        source = "tracked-vessels"
        names = sorted(inv.name_index)
        paged, page, pages = _page(names, page, page_size)
        lines.append(
            f"أسماء السفن المميزة في السجلات المتاحة: {_num(len(names))}."
            if ar
            else f"Distinct vessel names in the accessible records: {_num(len(names))}."
        )
        for n in paged:
            ids = sorted(inv.name_index[n])
            datasets = sorted({d for i in ids for d in inv.identities[i].datasets})
            datasets += sorted(
                {
                    o.dataset
                    for o in inv.observations
                    if o.name_normalized == n and not o.identity_id
                }
            )
            original = inv.name_originals.get(n, n)
            label = original if original.casefold() == n else f"{original} [{n}]"
            lines.append(
                f"- {label}: {len(ids)} {'هوية' if ar else 'identities'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(sorted(set(datasets))) or '-'}"
            )
        lines.append(_page_line(page, pages, lang, len(names), page_size))
        scope()

    elif kind in {"mmsi", "imo"}:
        source = "fixes" if kind == "mmsi" else "tracked-vessels"
        values = sorted(
            k for k, v in (inv.mmsi_values if kind == "mmsi" else inv.imo_values).items() if v.valid
        )
        invalid = sorted(
            k
            for k, v in (inv.mmsi_values if kind == "mmsi" else inv.imo_values).items()
            if not v.valid
        )
        rows = inv.mmsi_rows if kind == "mmsi" else inv.imo_rows
        paged, page, pages = _page(values, page, page_size)
        title = "MMSI" if kind == "mmsi" else "IMO"
        lines.append(
            f"قيم {title} الصحيحة المميزة: {_num(len(values))}؛ غير صحيحة: {_num(len(invalid))}."
            if ar
            else f"Distinct valid {title} values: {_num(len(values))}; invalid: {_num(len(invalid))}."
        )
        for v in paged:
            idents = identity_for_value(inv, v)
            mmsis = sorted({m for i in idents for m in i.mmsi}) if kind == "imo" else [v]
            imos = sorted({m for i in idents for m in i.imo}) if kind == "mmsi" else [v]
            names = sorted({inv.name_originals.get(n, n) for i in idents for n in i.names})
            datasets = sorted({d for i in idents for d in i.datasets})
            lines.append(
                f"- {title} {v}: {_num(rows.get(v, 0))} {'سجلًا' if ar else 'records'}; "
                f"MMSI {', '.join(mmsis) or '-'}; IMO {', '.join(imos) or '-'}; "
                f"{'الأسماء' if ar else 'names'}: {', '.join(names[:4]) or '-'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(datasets) or '-'}"
            )
        if invalid:
            lines.append(
                "قيم غير صالحة (محفوظة وليست هوية): " + ", ".join(invalid[:12]) + "."
                if ar
                else "Invalid values (kept, never identity): " + ", ".join(invalid[:12]) + "."
            )
        lines.append(_page_line(page, pages, lang, len(values), page_size))
        scope()

    elif kind == "counts":
        source = "tracked-vessels"
        ident = stats["identities"]
        lines += [
            "لا يوجد رقم واحد للسفن: كل فئة منفصلة."
            if ar
            else "There is no single vessel total: each category is separate.",
            f"- {'السفن المؤكدة بالمعرّف' if ar else 'Confirmed vessels by identifier'}: {_num(ident['confirmed'])}",
            f"- {'تعارضات الهوية' if ar else 'Identity conflicts'}: {_num(ident['conflicts'])}",
            f"- {'ذكر بالاسم فقط' if ar else 'Name-only mentions'}: {_num(stats['name_only_rows'])} "
            f"({_num(len({o.name_normalized for o in inv.observations if o.classification == 'NAME_ONLY_MENTION' and o.name_normalized}))} "
            f"{'اسمًا بلا هوية' if ar else 'names with no identity'})",
            f"- {'مطابقة محتملة بالاسم' if ar else 'Possible name matches'}: {_num(stats['possible_match_rows'])}",
            f"- {'معرّفات غير صالحة' if ar else 'Invalid identifier observations'}: {_num(stats['invalid_identifier_rows'])}",
            f"- {'غير محسومة' if ar else 'Unresolved'}: {_num(stats['unresolved_rows'])}",
            "",
            (
                f"أُرقام المعرّفات: MMSI صالحة {stats['mmsi']['valid']} (غير صالحة {stats['mmsi']['invalid']})؛ "
                f"IMO صالحة {stats['imo']['valid']} (غير صالحة {stats['imo']['invalid']})؛ "
                f"أسماء مميزة {stats['distinct_vessel_names']}."
                if ar
                else f"Identifier values: valid MMSI {stats['mmsi']['valid']} (invalid {stats['mmsi']['invalid']}); "
                f"valid IMO {stats['imo']['valid']} (invalid {stats['imo']['invalid']}); "
                f"distinct names {stats['distinct_vessel_names']}."
            ),
        ]
        scope()

    elif kind == "vessel_datasets":
        source = "tracked-vessels"
        idents = identity_for_value(inv, value or "")
        if not idents:
            lines.append(
                f"لم أجد هوية مؤكدة أو اسمًا مطابقًا لـ {value!r}."
                if ar
                else f"No confirmed identity or matching name found for {value!r}."
            )
            # name-only mentions still have datasets
            name = normalize_name(value)[1]
            mentions = [o for o in inv.observations if name and o.name_normalized == name]
            if mentions:
                by_ds = Counter(o.dataset for o in mentions)
                lines.append(
                    "إلا أن الاسم ورد في: "
                    + ", ".join(f"{k} ({v})" for k, v in sorted(by_ds.items()))
                    if ar
                    else "The name does appear in: "
                    + ", ".join(f"{k} ({v})" for k, v in sorted(by_ds.items()))
                )
            scope()
        else:
            if len(idents) > 1:
                lines.append(
                    "عدة هويات تطابق الاسم: " + ", ".join(i.inventory_id for i in idents) + "."
                    if ar
                    else "Several identities match the name: "
                    + ", ".join(i.inventory_id for i in idents)
                    + "."
                )
            for ident in idents[:5]:
                lines.append(
                    f"الهوية {ident.inventory_id}: {_format_id(ident, lang)}؛ "
                    f"الأسماء: {', '.join(ident.names) or '-'}."
                    if ar
                    else f"Identity {ident.inventory_id}: {_format_id(ident, lang)}; "
                    f"names: {', '.join(ident.names) or '-'}."
                )
                by_ds = ident.records
                for ds, n in sorted(by_ds.items()):
                    lines.append(f"  - {ds}: {n} {'سجلًا' if ar else 'records'}")
                if ident.first_seen:
                    lines.append(
                        f"  {'أول رصد' if ar else 'first'}: {ident.first_seen}؛ "
                        f"{'آخر رصد' if ar else 'last'}: {ident.last_seen}"
                    )
            scope()

    elif kind == "records":
        source = "fixes"
        obs = [
            o
            for o in inv.observations
            if value
            and (
                (o.mmsi and o.mmsi.normalized == re.sub(r"\D", "", value))
                or (o.imo and o.imo.normalized == re.sub(r"\D", "", value))
            )
        ]
        paged, page, pages = _page(obs, page, page_size)
        total = sum(o.n for o in obs)
        lines.append(
            f"السجلات التي تحتوي {value}: {_num(total)}."
            if ar
            else f"Records containing {value}: {_num(total)}."
        )
        if total > len(obs):
            lines.append(
                "من بلاغات AIS يظهر أحدثها فقط." if ar else "Of the AIS reports, the latest is shown."
            )
        for o in paged:
            lines.append(
                f"- {o.dataset} [{o.record_id}] {o.name_original or '-'} "
                f"({o.classification}{', ' + ', '.join(o.flags) if o.flags else ''})"
            )
        lines.append(_page_line(page, pages, lang, len(obs), page_size))
        scope()

    elif kind == "confirmed":
        source = "tracked-vessels"
        idents = [i for i in inv.identities.values() if i.status == "CONFIRMED_IDENTIFIER"]
        paged, page, pages = _page(sorted(idents, key=lambda i: i.inventory_id), page, page_size)
        lines.append(
            f"الهويات المؤكدة بمعرّف صالح (دون تعارض): {_num(len(idents))}."
            if ar
            else f"Identities confirmed by a valid identifier (no conflict): {_num(len(idents))}."
        )
        for i in paged:
            lines.append(
                f"- {i.inventory_id}: {_format_id(i, lang)}; "
                f"{'الأسماء' if ar else 'names'}: {', '.join(i.names) or '-'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(sorted(i.datasets))}"
            )
        lines.append(_page_line(page, pages, lang, len(idents), page_size))
        scope()

    elif kind == "name_only":
        source = "ship-sightings"
        obs = [o for o in inv.observations if o.classification == "NAME_ONLY_MENTION"]
        names = sorted({o.name_normalized for o in obs if o.name_normalized})
        paged, page, pages = _page(names, page, page_size)
        lines.append(
            f"أسماء وردت دون أي معرّف يثبت الهوية: {_num(len(names))} اسمًا ({_num(len(obs))} سجلًا). "
            "هذه ليست هويات."
            if ar
            else f"Names mentioned without any identity-establishing identifier: "
            f"{_num(len(names))} names ({_num(len(obs))} records). These are not identities."
        )
        for n in paged:
            ds = sorted({o.dataset for o in obs if o.name_normalized == n})
            lines.append(f"- {inv.name_originals.get(n, n)}: {', '.join(ds)}")
        lines.append(_page_line(page, pages, lang, len(names), page_size))
        scope()

    elif kind == "conflicts":
        source = "tracked-vessels"
        conflicts = [i for i in inv.identities.values() if i.status == "IDENTITY_CONFLICT"]
        ambiguous = {n: v for n, v in inv.name_index.items() if len(v) > 1}
        lines.append(
            f"تعارضات المعرّفات: {_num(len(conflicts))}؛ أسماء تحمل أكثر من هوية: {_num(len(ambiguous))}."
            if ar
            else f"Identifier conflicts: {_num(len(conflicts))}; names shared by several identities: {_num(len(ambiguous))}."
        )
        for i in conflicts:
            lines.append(
                f"- {i.inventory_id}: MMSI {', '.join(sorted(i.mmsi)) or '-'}; "
                f"IMO {', '.join(sorted(i.imo)) or '-'}; "
                f"{'السجلات' if ar else 'records'}: {', '.join(i.observations[:6])}"
            )
        for n, ids in list(ambiguous.items())[:10]:
            lines.append(f"- {n}: {', '.join(sorted(ids))}")
        scope()

    elif kind == "multi_dataset":
        source = "tracked-vessels"
        idents = sorted(
            (i for i in inv.identities.values() if len(i.datasets) > 1),
            key=lambda i: (-len(i.datasets), i.inventory_id),
        )
        paged, page, pages = _page(idents, page, page_size)
        lines.append(
            f"هويات ظهرت في أكثر من مجموعة بيانات: {_num(len(idents))}."
            if ar
            else f"Identities appearing in more than one dataset: {_num(len(idents))}."
        )
        for i in paged:
            lines.append(
                f"- {i.inventory_id}: {', '.join(sorted(i.datasets))} "
                f"({i.records.total()} {'سجلًا' if ar else 'records'})"
            )
        lines.append(_page_line(page, pages, lang, len(idents), page_size))
        scope()

    elif kind == "evidence":
        source = "tracked-vessels"
        idents = identity_for_value(inv, value or "")
        if not idents:
            lines.append(
                f"لا توجد هوية أو اسم مطابق لـ {value!r}."
                if ar
                else f"No identity or matching name for {value!r}."
            )
            scope()
        else:
            for ident in idents[:3]:
                lines.append(
                    f"الهوية {ident.inventory_id}: {_format_id(ident, lang)}"
                    if ar
                    else f"Identity {ident.inventory_id}: {_format_id(ident, lang)}"
                )
                by_dataset: dict[str, list[Observation]] = defaultdict(list)
                for o in inv.observations:
                    if o.identity_id == ident.inventory_id:
                        by_dataset[o.dataset].append(o)
                for dataset in sorted(by_dataset):
                    group = by_dataset[dataset]
                    lines.append(f"- {dataset}: {sum(o.n for o in group)} {'سجلًا' if ar else 'records'}")
                    for o in group[:3]:
                        ev = []
                        if o.mmsi and o.mmsi.valid:
                            ev.append(f"MMSI {o.mmsi.normalized}")
                        if o.imo and o.imo.valid:
                            ev.append(f"IMO {o.imo.normalized}")
                        if o.name_original:
                            ev.append(f"name {o.name_original}")
                        if o.callsign:
                            ev.append(f"callsign {o.callsign}")
                        lines.append(
                            f"  - [{o.record_id}] {o.observed_at or '-'}: " + (", ".join(ev) or "-")
                        )
            scope()

    elif kind == "coverage":
        source = "tracked-vessels"
        lines += [
            "تغطية الجرد:" if ar else "Inventory coverage:",
            f"- {'مجموعات البيانات المفحوصة' if ar else 'Datasets examined'}: {stats['datasets_examined']} "
            f"({', '.join(f'{k}={v}' for k, v in stats['dataset_rows'].items())})",
            f"- {'السجلات المفحوصة' if ar else 'Records examined'}: {_num(stats['records_examined'])}",
            f"- {'صفوف بلا حقول سفن (أحداث الخريطة)' if ar else 'Rows without vessel fields (map events)'}: {_num(stats['rows_without_vessel_fields'])}",
            f"- {'سجلات ذات معلومات سفن' if ar else 'Records with vessel information'}: {_num(sum(o.n for o in inv.observations))}",
            f"- {'معرّفات غير صالحة' if ar else 'Invalid identifiers'}: MMSI {stats['mmsi']['invalid']}, IMO {stats['imo']['invalid']}",
            f"- {'أسماء بلا هوية' if ar else 'Name-only names'}: {_num(stats['name_only_rows'])}",
            f"- {'تعارضات' if ar else 'Conflicts'}: {stats['identities']['conflicts']}",
        ]
        if not_ingested:
            lines.append(
                f"- {'غير مُدخلة (لا يمكن جردها)' if ar else 'Not ingested (cannot be inventoried)'}: "
                + ", ".join(not_ingested)
            )
        lines.append(
            "- الاكتمال: كامل بالنسبة للسجلات المُدخلة والمتاحة، وليس بالنسبة للنظام الأصلي."
            if ar
            else "- Completeness: complete for the ingested, accessible records; not for the upstream system."
        )
        scope()

    elif kind == "all_vessels":
        source = "tracked-vessels"
        ident = stats["identities"]
        lines += [
            "لا يوجد رقم واحد للسفن: كل فئة منفصلة."
            if ar
            else "There is no single vessel total: each category is separate.",
            f"- {'السفن المؤكدة بالمعرّف' if ar else 'Confirmed vessels by identifier'}: {_num(ident['confirmed'])}",
            f"- {'تعارضات الهوية (لا تُدمج)' if ar else 'Identity conflicts (never merged)'}: {_num(ident['conflicts'])}",
            f"- {'أسماء تحمل أكثر من هوية' if ar else 'Names with several identities'}: {_num(stats['ambiguous_names'])}",
            f"- {'ذكر بالاسم فقط (ليست هوية)' if ar else 'Name-only mentions (not identity)'}: {_num(stats['name_only_rows'])}",
            f"- {'معرّفات غير صالحة' if ar else 'Invalid identifier observations'}: {_num(stats['invalid_identifier_rows'])}",
            "",
            ("مجموعات البيانات المفحوصة: " if ar else "Datasets examined: ")
            + ", ".join(sorted(inv.datasets_seen)),
            "",
        ]
        idents = sorted(
            (i for i in inv.identities.values() if i.status == "CONFIRMED_IDENTIFIER"),
            key=lambda i: i.inventory_id,
        )
        paged, page, pages = _page(idents, page, page_size)
        lines.append(
            "الهويات المؤكدة (كل هوية معرّف صالح واحد على الأقل):"
            if ar
            else "Confirmed identities (each with at least one valid identifier):"
        )
        for i in paged:
            parts = []
            if i.mmsi:
                parts.append("MMSI " + ", ".join(sorted(i.mmsi)))
            if i.imo:
                parts.append("IMO " + ", ".join(sorted(i.imo)))
            lines.append(
                f"- {i.inventory_id}: {'; '.join(parts) or '-'}; "
                f"{'الأسماء' if ar else 'names'}: {', '.join(i.names) or '-'}; "
                f"{'مجموعات البيانات' if ar else 'datasets'}: {', '.join(sorted(i.datasets))}"
            )
        lines.append(_page_line(page, pages, lang, len(idents), page_size))
        scope()

    else:  # pragma: no cover - request parsing only emits known kinds
        raise ValueError(f"unknown inventory kind {kind}")

    sql = (
        "SELECT DISTINCT identifiers FROM SSB structured tables "
        f"({', '.join(sorted(inv.datasets_seen))}) WHERE allowed_role_ids contains caller roles"
    )
    if source not in inv.datasets_seen and inv.datasets_seen:
        source = sorted(inv.datasets_seen)[0]
    meta = inv.source_meta.get(source) or next(iter(inv.source_meta.values()), {})
    return InventoryAnswer(
        "\n".join(lines).strip(),
        sql,
        source,
        meta.get("file_name", ""),
        meta.get("version_id", ""),
        meta.get("document_id", ""),
        meta.get("sheet", ""),
    )


def export_rows(inv: Inventory, kind: str) -> list[dict[str, Any]]:
    """Flat rows for the CSV/JSON export (identifiers, classification, provenance)."""
    if kind in {"mmsi", "imo"}:
        values = inv.mmsi_values if kind == "mmsi" else inv.imo_values
        rows = inv.mmsi_rows if kind == "mmsi" else inv.imo_rows
        return [
            {
                "value": v,
                "kind": kind,
                "valid": values[v].valid,
                "reason": values[v].reason,
                "observations": rows.get(v, 0),
                "identities": ";".join(
                    sorted({i.inventory_id for i in identity_for_value(inv, v)})
                ),
            }
            for v in sorted(values)
        ]
    if kind == "names":
        return [
            {
                "name_normalized": n,
                "name_original": inv.name_originals.get(n, n),
                "identities": ";".join(sorted(inv.name_index.get(n) or [])),
            }
            for n in sorted(inv.name_index)
        ]
    if kind == "identities":
        return [i.summary() for i in sorted(inv.identities.values(), key=lambda x: x.inventory_id)]
    if kind == "conflicts":
        return [i.summary() for i in inv.identities.values() if i.status == "IDENTITY_CONFLICT"]
    raise ValueError(f"unknown export kind {kind}")


def write_export(inv: Inventory, kind: str, fmt: str, out: Path) -> int:
    """Write the export file (csv or json); returns the row count."""
    rows = export_rows(inv, kind)
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    elif fmt == "csv":
        import csv

        with out.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["value"])
            writer.writeheader()
            writer.writerows(rows)
    else:
        raise ValueError(f"unsupported format {fmt}")
    return len(rows)
