"""``make doctor`` / ``python -m app.cli doctor``: is this installation healthy?

Every check prints OK / WARN / FAIL with a one-line explanation; the exit code is 1 when
anything FAILs. Read-only: it changes nothing.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import socket
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.production import production_problems
from app.core.settings import Settings

OK, WARN, FAIL = "OK", "WARN", "FAIL"


@dataclass
class Result:
    """One check outcome."""

    name: str
    status: str
    detail: str


def _try(name: str, fn: Callable[[], tuple[str, str]]) -> Result:
    try:
        status, detail = fn()
    except Exception as exc:  # a failing check is a result, not a crash
        status, detail = FAIL, f"{type(exc).__name__}: {str(exc)[:200]}"
    return Result(name, status, detail)


def check_settings(s: Settings) -> tuple[str, str]:
    probs = production_problems(s)
    errors = [m for lvl, _, m in probs if lvl == "error"]
    warns = [m for lvl, _, m in probs if lvl == "warn"]
    if s.app_env == "production" and errors:
        return FAIL, "; ".join(errors)
    if errors or warns:
        return WARN, f"APP_ENV={s.app_env}: " + "; ".join(errors + warns)
    return OK, f"APP_ENV={s.app_env}, remote models off, secrets set, secure cookies"


def check_database(s: Settings) -> tuple[str, str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text

    from app.db.session import get_engine

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "db" / "migrations"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    with get_engine(s).connect() as c:
        current = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
        users = c.execute(text("SELECT count(*) FROM users")).scalar()
    if current != head:
        return FAIL, f"migrations at {current}, code expects {head}: run `make db-upgrade`"
    if not users:
        return WARN, "no users yet: python -m app.cli create-user <name> --roles super_admin"
    return OK, f"PostgreSQL reachable, migrations at head ({head}), {users} user(s)"


def check_redis(s: Settings) -> tuple[str, str]:
    from app.workers.jobs import INGEST_QUEUE, redis_client

    r = redis_client(s)
    r.ping()
    return (
        OK,
        f"Redis/Valkey reachable, {r.llen(f'rq:queue:{INGEST_QUEUE}')} ingestion job(s) queued",
    )


def check_qdrant(s: Settings) -> tuple[str, str]:
    from app.retrieval.index import make_client

    c = make_client(s)
    aliases = {a.alias_name: a.collection_name for a in c.get_aliases().aliases}
    target = aliases.get(s.qdrant.collection_alias)
    if target is None:
        return WARN, f"alias {s.qdrant.collection_alias!r} missing (created at first ingestion)"
    n = c.count(target, exact=True).count
    if target != s.qdrant.collection:
        return FAIL, (
            f"alias {s.qdrant.collection_alias!r} -> {target} but QDRANT_COLLECTION="
            f"{s.qdrant.collection}: new documents would go to the wrong collection"
        )
    return OK, f"Qdrant alias {s.qdrant.collection_alias!r} -> {target} ({n} points)"


def sha256_file(path: Path) -> str:
    """Streaming SHA-256 (model files are several GB)."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def _manifest(root: Path) -> dict[str, Any]:
    p = root / "MANIFEST.json"
    return dict(json.loads(p.read_text("utf-8"))) if p.exists() else {}


def check_models(s: Settings, deep: bool = False) -> tuple[str, str]:
    paths = {"embedding": s.embedding.local_path, "reranker": s.reranker.local_path}
    if s.ocr.backend == "nuqta":
        paths["ocr"] = s.ocr.local_path
    if s.vlm.enabled:
        paths["vlm"] = s.vlm.local_path
    paths["docling"] = s.parsing.docling_artifacts_path
    missing = [k for k, p in paths.items() if not Path(p).exists() or not any(Path(p).iterdir())]
    if missing:
        return FAIL, f"missing model folders: {', '.join(f'{k}={paths[k]}' for k in missing)}"
    root = Path(s.embedding.local_path).parents[1]
    manifest = _manifest(root)
    if not manifest:
        return WARN, f"{len(paths)} model folders present; no MANIFEST.json to verify against"
    bad = []
    for rel, meta in manifest.get("files", {}).items():
        f = root / rel
        if (
            not f.exists()
            or f.stat().st_size != meta["size"]
            or (deep and sha256_file(f) != meta["sha256"])
        ):
            bad.append(rel)
    if bad:
        return FAIL, f"{len(bad)} model file(s) differ from MANIFEST.json, e.g. {bad[0]}"
    how = "sizes + SHA-256" if deep else "sizes (use --deep for SHA-256)"
    return OK, f"{len(manifest.get('files', {}))} model files match MANIFEST.json ({how})"


def check_llm(s: Settings) -> tuple[str, str]:
    import os

    profiles = os.environ.get("COMPOSE_PROFILES_SEEN")
    if profiles is not None and s.llm_runtime not in profiles.split(","):
        return FAIL, (
            f"LLM_RUNTIME={s.llm_runtime} but COMPOSE_PROFILES={profiles!r}: set both to the "
            "same runtime in .env, then docker compose up -d"
        )
    base = (s.llm.base_url or "").rstrip("/")
    if not base:
        return FAIL, "LLM_BASE_URL is not set"
    with urllib.request.urlopen(f"{base}/models", timeout=5) as r:
        data = json.loads(r.read())
    names = [str(m.get("id", "")).removeprefix("models/") for m in data.get("data", [])]
    if s.llm.model not in names:
        shown = ", ".join(names[:5]) + (" …" if len(names) > 5 else "")
        return FAIL, f"LLM endpoint up but does not serve LLM_MODEL={s.llm.model} ({shown})"
    return OK, f"LLM endpoint ({s.llm_runtime}) serves {s.llm.model}"


def check_tools(s: Settings) -> tuple[str, str]:
    need = {"LibreOffice": s.parsing.libreoffice_bin}
    if s.ocr.backend == "tesseract":
        need["Tesseract"] = "tesseract"
    missing = [k for k, b in need.items() if shutil.which(b) is None]
    if missing:
        return FAIL, f"not installed: {', '.join(missing)}"
    return OK, f"{', '.join(need)} installed"


# Minimum NVIDIA driver (Linux) per component, and supported GPU compute capabilities.
# Backend CUDA 13.x and vLLM v0.34.0 (CUDA 13.0) need the R580 driver or newer; CUDA 13
# dropped Maxwell, Pascal and Volta (compute capability < 7.5). The CUDA 12 fallback
# (backend CUDA 12.6 + llama.cpp CUDA 12.8 image) needs R570+ and supports Maxwell to
# Hopper (5.0-9.0; no Blackwell). docs/INSTALL.md "CUDA compatibility".
MIN_DRIVER = {"backend13": 580, "backend12": 560, "vllm": 580, "llamacpp": 570}
CAPABILITY = {"13": ((7, 5), (12, 9)), "12": ((5, 0), (9, 0))}


def driver_version(path: Path = Path("/proc/driver/nvidia/version")) -> str | None:
    """NVIDIA kernel driver version (visible in containers given a GPU), e.g. 580.65.06."""
    import re

    if not path.exists():
        return None
    m = re.search(r"Kernel Module(?:\s+for\s+\S+)?\s+(\d+\.\d+(?:\.\d+)?)", path.read_text())
    return m.group(1) if m else None


def cuda_compatibility(
    driver: str | None,
    backend_cuda: str | None,
    runtime: str,
    capability: tuple[int, int] | None,
) -> list[str]:
    """Problems that stop the GPU stack (empty = compatible)."""
    problems = []
    if driver is None:
        return ["no NVIDIA driver visible (is the GPU passed to the container?)"]
    major = int(driver.split(".")[0])
    if backend_cuda:
        key = "backend13" if backend_cuda.startswith("13") else "backend12"
        if major < MIN_DRIVER[key]:
            fix = (
                "build the CUDA 12 image (make images CUDA12=1) or upgrade the driver"
                if key == "backend13"
                else "upgrade the driver"
            )
            need = MIN_DRIVER[key]
            problems.append(f"backend CUDA {backend_cuda} needs driver >= {need} ({driver}): {fix}")
        lo, hi = CAPABILITY["13" if backend_cuda.startswith("13") else "12"]
        if capability is not None and not (lo <= capability <= hi):
            cc = f"{capability[0]}.{capability[1]}"
            hint = (
                "use the CUDA 12 image (Maxwell/Pascal/Volta)"
                if capability < lo
                else "use the CUDA 13 image (Blackwell)"
            )
            problems.append(
                f"GPU compute capability {cc} not supported by CUDA {backend_cuda}: {hint}"
            )
    if major < MIN_DRIVER[runtime]:
        alt = " or use LLM_RUNTIME=llamacpp (driver >= 570)" if runtime == "vllm" else ""
        problems.append(
            f"LLM runtime {runtime} needs driver >= {MIN_DRIVER[runtime]} (have {driver}){alt}"
        )
    return problems


def check_gpu(s: Settings) -> tuple[str, str]:
    import torch

    driver = driver_version()
    backend_cuda = torch.version.cuda
    if driver is None and s.reranker.device.value != "cuda":
        return (
            OK,
            f"no GPU here (reranker on {s.reranker.device.value}); torch CUDA {backend_cuda}",
        )
    capability = torch.cuda.get_device_capability(0) if torch.cuda.is_available() else None
    problems = cuda_compatibility(driver, backend_cuda, s.llm_runtime, capability)
    if s.reranker.device.value == "cuda" and not torch.cuda.is_available():
        problems.append("RERANKER_DEVICE=cuda but torch sees no GPU in this container")
    summary = f"driver {driver}, backend CUDA {backend_cuda}, LLM runtime {s.llm_runtime}"
    if problems:
        return FAIL, summary + ": " + "; ".join(problems)
    free, total = torch.cuda.mem_get_info()
    name = torch.cuda.get_device_name(0)
    cc = f"{capability[0]}.{capability[1]}" if capability else "?"
    return (
        OK,
        f"{name} (compute {cc}), {summary}: compatible; "
        f"{free / 2**30:.1f} of {total / 2**30:.1f} GiB free",
    )


def check_disk(s: Settings) -> tuple[str, str]:
    root = Path(s.storage_root)
    root.mkdir(parents=True, exist_ok=True)
    du = shutil.disk_usage(root)
    pct = du.free / du.total
    probe = root / ".doctor_write_test"
    probe.write_text("ok")
    probe.unlink()
    detail = f"storage {root}: {du.free / 2**30:.0f} GiB free ({pct:.0%}), writable"
    return (WARN if pct < 0.10 else OK), detail


def check_egress(s: Settings) -> tuple[str, str]:
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
    except OSError:
        return OK, "no outbound internet from this host/container (as intended offline)"
    level = FAIL if s.app_env == "production" else WARN
    return level, "outbound internet is reachable: block it (docs/INSTALL.md, firewall rules)"


def run(settings: Settings, deep: bool = False) -> list[Result]:
    """All checks, in order."""
    return [
        _try("settings", lambda: check_settings(settings)),
        _try("database", lambda: check_database(settings)),
        _try("redis", lambda: check_redis(settings)),
        _try("qdrant", lambda: check_qdrant(settings)),
        _try("models", lambda: check_models(settings, deep)),
        _try("llm", lambda: check_llm(settings)),
        _try("tools", lambda: check_tools(settings)),
        _try("gpu", lambda: check_gpu(settings)),
        _try("disk", lambda: check_disk(settings)),
        _try("egress", lambda: check_egress(settings)),
    ]


def report(results: list[Result]) -> int:
    """Print the results; 1 if any FAIL."""
    for r in results:
        print(f"{r.status:4}  {r.name:9} {r.detail}")
    fails = sum(r.status == FAIL for r in results)
    warns = sum(r.status == WARN for r in results)
    print(f"\n{len(results) - fails - warns} ok, {warns} warning(s), {fails} failure(s)")
    return 1 if fails else 0
