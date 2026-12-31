#!/usr/bin/env python3
"""Back up only what changed in the store of the SSB import, and restore it.

    python3 scripts/ssb_store_backup.py save    data/storage/ssb_store  POOL  MANIFEST
    python3 scripts/ssb_store_backup.py restore MANIFEST  POOL  data/storage/ssb_store

The files of the store never change once written, so each one is copied to POOL a single time.
MANIFEST lists what belongs to one backup, with checksums. ``restore`` checks every file before it
replaces anything and keeps the present store as ``ssb_store.old``. Needs only Python.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def _put(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, tmp)
    tmp.replace(dst)


def save(store: Path, pool: Path, manifest: Path) -> tuple[int, int]:
    """Returns (files in the backup, files copied now)."""
    index_file = pool / "index.json"
    index: dict[str, str] = json.loads(index_file.read_text()) if index_file.exists() else {}
    current = (store / "CURRENT").read_text() if (store / "CURRENT").exists() else ""
    # The state in use first: an import that ends meanwhile only adds files.
    wanted = [
        p for p in sorted(store.rglob("*")) if p.is_file() and p.suffix in (".parquet", ".json")
    ]
    wanted = [p for p in wanted if "work" not in p.relative_to(store).parts]
    files, copied = {}, 0
    for p in wanted:
        rel = p.relative_to(store).as_posix()
        if rel not in index or not (pool / rel).exists():
            try:
                _put(p, pool / rel)
            except FileNotFoundError:
                continue  # an old file that a running import has just tidied away
            index[rel] = _sha(pool / rel)
            copied += 1
        files[rel] = index[rel]
    pool.mkdir(parents=True, exist_ok=True)
    index_file.write_text(json.dumps(index))
    if current:
        state = json.loads((pool / "states" / f"{current}.json").read_text())
        for t in state["tables"].values():
            needed = (
                {f[0] for f in t["files"].values()} | set(t["days"].values()) | set(t["earlier"])
            )
            if needed - set(files):
                raise SystemExit("backup incomplete: run it again")
    manifest.write_text(json.dumps({"current": current, "files": files}, indent=0))
    return len(files), copied


def restore(manifest: Path, pool: Path, store: Path) -> int:
    """Check, copy, then exchange the folders."""
    m = json.loads(manifest.read_text())
    bad = [r for r, h in m["files"].items() if not (pool / r).exists() or _sha(pool / r) != h]
    if bad:
        raise SystemExit(f"backup damaged, nothing was changed: {len(bad)} file(s), first {bad[0]}")
    new, old = store.with_name("ssb_store.restoring"), store.with_name("ssb_store.old")
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir(parents=True)
    for rel in m["files"]:
        _put(pool / rel, new / rel)
    if m["current"]:
        (new / "CURRENT").write_text(m["current"])
    shutil.rmtree(old, ignore_errors=True)
    if store.exists():
        store.rename(old)
    new.rename(store)
    return len(m["files"])


def main() -> None:
    """Command line."""
    if len(sys.argv) != 5 or sys.argv[1] not in ("save", "restore"):
        raise SystemExit(__doc__)
    a, b, c = (Path(x) for x in sys.argv[2:])
    if sys.argv[1] == "save":
        n, copied = save(a, b, c)
        print(f"  SSB store: {n} files, {copied} new")
    else:
        print(f"  SSB store: {restore(a, b, c)} files restored and checked")


if __name__ == "__main__":
    main()
