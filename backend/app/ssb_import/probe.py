"""Test connection: the columns of the source and ten rows. Nothing is stored."""

from __future__ import annotations

from typing import Any

from app.core.settings import Settings
from app.ssb_import.config import load
from app.ssb_import.errors import ImportFailed
from app.ssb_import.sources import SourceAdapter, source_for

ROWS = 10
LONG = 200


def probe(settings: Settings, source: SourceAdapter | None = None) -> dict[str, Any]:
    """Per table: columns, sample rows, and mapped columns that the source does not have."""
    out: dict[str, Any] = {"ok": False, "error": "", "detail": "", "tables": []}
    try:
        cfg = load(settings.ssb.import_config)
        # one try and a short wait: somebody is looking at the page
        cfg.source.retries = 0
        cfg.source.timeout_s = min(cfg.source.timeout_s, 20)
        source = source or source_for(cfg, settings.ssb)
        for name, t in cfg.tables.items():
            cols, rows = source.sample(name, t, ROWS)
            wanted = {*t.columns.values(), *filter(None, (t.id, t.updated))}
            if t.cursor:
                wanted.add(t.cursor.column)
            out["tables"].append(
                {
                    "table": name,
                    "columns": cols,
                    "mapping": t.columns,
                    "missing": sorted(wanted - set(cols)) if cols else [],
                    "rows": [[_short(r.get(c)) for c in cols] for r in rows],
                }
            )
    except ImportFailed as e:
        out |= {"error": e.code, "detail": e.detail}
        return out
    out["ok"] = all(not t["missing"] for t in out["tables"])
    if not out["ok"]:
        out["error"] = "column_missing"
    return out


def _short(v: Any) -> str:
    return "" if v is None else str(v)[:LONG]
