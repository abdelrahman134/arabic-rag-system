"""Fail if any shipped (runtime) backend dependency has a disallowed licence.

Scope: the backend's runtime dependency closure only (``uv export --no-dev
--no-default-groups``). Development tools and the dev-only corpus generator group are
excluded because they are never shipped.

Policy (docs/DECISIONS.md, D-003):
* FAIL: GPL, AGPL, SSPL, RSAL/Redis Source Available, BUSL, Commons Clause, any
  non-commercial (NC) licence, and UNKNOWN licences.
* LGPL: fails unless listed in ``scripts/license_allowlist.json`` with a justification.
* Also fails if backend/app imports PyMuPDF (``fitz``/``pymupdf``) or a corpus-only library.

Usage: ``python scripts/check_licenses.py`` (run from repo root via ``make license-check``).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
ALLOWLIST = ROOT / "scripts" / "license_allowlist.json"

FORBIDDEN = re.compile(
    r"(?<!L)\bA?GPL|GNU (Affero )?General Public|SSPL|Server Side Public|RSAL|"
    r"Redis Source Available|BUSL|Business Source|Commons Clause|"
    r"Non[- ]?Commercial|\bCC[- ]BY[- ]NC|\bNC\b",
    re.IGNORECASE,
)
NEEDS_REVIEW = re.compile(r"LGPL|Lesser General Public|UNKNOWN", re.IGNORECASE)
FORBIDDEN_IMPORTS = re.compile(
    r"^\s*(import|from)\s+(fitz|pymupdf|reportlab|arabic_reshaper)\b", re.MULTILINE
)


def runtime_packages() -> list[str]:
    """Names of the backend runtime dependency closure, from the uv lockfile."""
    out = subprocess.run(
        [
            "uv",
            "export",
            "--no-dev",
            "--no-default-groups",
            "--no-hashes",
            "--format",
            "requirements-txt",
            "--frozen",
        ],
        cwd=BACKEND,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    from packaging.requirements import Requirement  # dev-only dependency of this script

    names = []
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        req = Requirement(line)
        # Skip platform-specific deps that do not apply to the deployment platform
        # (e.g. emscripten-only packages). Deployment target is Linux, like this check.
        if req.marker is None or req.marker.evaluate():
            names.append(req.name)
    return names


def licences(packages: list[str]) -> list[dict[str, str]]:
    """Licence info for the given installed packages via pip-licenses."""
    out = subprocess.run(
        [
            str(BACKEND / ".venv" / "bin" / "pip-licenses"),
            "--format=json",
            "--from=mixed",
            "--with-system",  # otherwise setuptools/pip/wheel are silently skipped
            "--packages",
            *packages,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return list(json.loads(out))


def forbidden_imports() -> list[str]:
    """Files under backend/app importing PyMuPDF or dev-only corpus libraries."""
    bad = []
    for path in (BACKEND / "app").rglob("*.py"):
        if FORBIDDEN_IMPORTS.search(path.read_text("utf-8")):
            bad.append(str(path.relative_to(ROOT)))
    return bad


def main() -> int:
    """Run all checks; print a table; return a process exit code."""
    allow: dict[str, str] = json.loads(ALLOWLIST.read_text("utf-8")) if ALLOWLIST.exists() else {}
    pkgs = runtime_packages()
    rows = licences(pkgs)
    found = {r["Name"].lower().replace("_", "-") for r in rows}
    missing = [p for p in pkgs if p.lower().replace("_", "-") not in found]
    failures: list[str] = []
    for r in sorted(rows, key=lambda r: r["Name"].lower()):
        name, lic = r["Name"], r["License"]
        status = "ok"
        if FORBIDDEN.search(lic):
            status = "FORBIDDEN"
        elif NEEDS_REVIEW.search(lic):
            status = "allowlisted" if name.lower() in allow else "NEEDS REVIEW"
        if status in ("FORBIDDEN", "NEEDS REVIEW"):
            failures.append(f"{name} {r['Version']}: {lic} -> {status}")
        print(f"{name:32} {r['Version']:14} {status:12} {lic}")
    for p in missing:
        failures.append(f"{p}: not installed in backend/.venv (run `make install`)")
    for f in forbidden_imports():
        failures.append(f"{f}: imports PyMuPDF or a dev-only corpus library")
    print(f"\nChecked {len(rows)} runtime packages.")
    if failures:
        print("LICENCE CHECK FAILED:\n  " + "\n  ".join(failures))
        return 1
    print("Licence check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
