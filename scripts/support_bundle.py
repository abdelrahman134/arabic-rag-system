#!/usr/bin/env python3
"""`make support-bundle`: one text file you can safely send to support.

Contents: versions (app, OS, Docker, NVIDIA driver/GPU, images), service states, the
`doctor` report, the settings with every secret removed, TLS certificate expiry, disk
usage, and the last 24 h of warnings/errors from every container.

Safety: settings whose name contains PASSWORD / SECRET / KEY / TOKEN / CREDENTIAL /
PRIVATE are replaced by "***set***"; log lines are scrubbed (quoted values, Arabic text,
URL query strings, IP addresses, token-like strings), and the application never logs
document text, questions or answers in the first place. Before writing, the bundle is
checked for every secret value of .env and refused if one appears.

    python3 scripts/support_bundle.py [--since 24h] [--out data/support]
Standard library only (runs on the air-gapped server without a venv).
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_NAME = re.compile(r"PASSWORD|SECRET|KEY|TOKEN|CREDENTIAL|PRIVATE", re.I)
SERVICES = (
    "api",
    "worker",
    "vllm",
    "llamacpp",
    "frontend",
    "migrate",
    "postgres",
    "redis",
    "qdrant",
)
_AR = "\u0600-ۿݐ-ݿﭐ-﷿ﹰ-\ufeff"
_RULES = [
    (re.compile(r"(['\"`])(?:(?!\1).){6,}?\1"), r"\1…\1"),  # quoted values
    (re.compile(rf"[{_AR}]+(?:[\s،؛.,:;!?()\-]+[{_AR}]+)*"), "[ar-text]"),
    (re.compile(r"(/[^\s?\"]*)\?[^\s\"]*"), r"\1"),  # URL query strings
    (re.compile(r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}"), "[jwt]"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[ip]"),
    (re.compile(r"\b[A-Za-z0-9+/_-]{40,}={0,2}"), "[long-token]"),
]


def scrub_line(line: str) -> str:
    """Remove anything content- or secret-like from a log line."""
    for rx, rep in _RULES:
        line = rx.sub(rep, line)
    return line[:600]


def redact_env(text: str) -> tuple[str, list[str]]:
    """(.env with secret values replaced, the secret values found)."""
    out, secrets = [], []
    for line in text.splitlines():
        m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if not m or line.lstrip().startswith("#"):
            out.append(line)
            continue
        key, raw = m.group(1), m.group(2)
        value = raw.split(" #")[0].strip().strip("'\"")
        if SECRET_NAME.search(key):
            if value:
                secrets.append(value)
            out.append(f"{key}={'***set***' if value else '(empty)'}")
        else:
            out.append(f"{key}={scrub_line(raw)}")
    return "\n".join(out), secrets


def sh(cmd: list[str], timeout: int = 60) -> str:
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return (p.stdout + (p.stderr if p.returncode else "")).strip() or f"(exit {p.returncode})"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"(not available: {type(exc).__name__})"


def compose() -> list[str]:
    return ["docker", "compose", "-f", "docker-compose.prod.yml"]


def is_error(line: str) -> bool:
    try:
        rec = json.loads(line.split("|", 1)[-1].strip())
        return str(rec.get("level", "")).upper() in ("WARNING", "ERROR", "CRITICAL")
    except (ValueError, AttributeError):
        return bool(
            re.search(
                r"\b(ERROR|CRITICAL|FATAL|Traceback|\[error\]|\[emerg\]|"
                r"out of memory|CUDA error|Exception)\b",
                line,
                re.I,
            )
        )


def build(since: str) -> tuple[str, list[str]]:
    sections: list[tuple[str, str]] = []
    env_file = ROOT / ".env"
    env_text, secrets = (
        redact_env(env_file.read_text("utf-8")) if env_file.exists() else ("(no .env)", [])
    )
    version = (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "-"
    sections.append(
        (
            "Versions",
            "\n".join(
                [
                    f"bundle VERSION: {version}",
                    "git: "
                    + (
                        sh(["git", "describe", "--always", "--dirty"])
                        if (ROOT / ".git").exists()
                        else "-"
                    ),
                    f"os: {platform.system()} {platform.release()} ({platform.machine()})",
                    f"docker: {sh(['docker', '--version'])}",
                    f"compose: {sh(['docker', 'compose', 'version'])}",
                    "nvidia-smi: "
                    + (
                        sh(
                            [
                                "nvidia-smi",
                                "--query-gpu=name,driver_version,memory.total,memory.used,"
                                "compute_cap",
                                "--format=csv,noheader",
                            ]
                        )
                        if shutil.which("nvidia-smi")
                        else "not installed"
                    ),
                    "images:\n"
                    + sh(
                        [
                            "docker",
                            "images",
                            "--format",
                            "{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}",
                        ]
                    ),
                ]
            ),
        )
    )
    sections.append(
        (
            "Services",
            sh([*compose(), "ps", "-a", "--format", "{{.Service}}\t{{.State}}\t{{.Status}}"]),
        )
    )
    sections.append(
        (
            "Doctor",
            sh([*compose(), "exec", "-T", "api", "python", "-m", "app.cli", "doctor"], timeout=180),
        )
    )
    sections.append(("Settings (.env, secrets removed)", env_text))
    cert = ROOT / "data" / "tls" / "cert.pem"
    sections.append(
        (
            "TLS certificate",
            sh(["openssl", "x509", "-noout", "-enddate", "-subject", "-in", str(cert)])
            if cert.exists()
            else "(none)",
        )
    )
    sections.append(("Disk", sh(["df", "-h", str(ROOT)]) + "\n" + sh(["docker", "system", "df"])))
    errors = []
    for svc in SERVICES:
        out = sh([*compose(), "logs", "--no-color", "--since", since, svc], timeout=120)
        lines = [scrub_line(ln) for ln in out.splitlines() if is_error(ln)]
        errors.append(f"--- {svc}: {len(lines)} warning/error line(s), last 200 shown")
        errors += lines[-200:]
    sections.append((f"Warnings and errors (last {since})", "\n".join(errors)))
    head = (
        f"RAG support bundle, {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}\n"
        "Contains no secrets, document text, questions or answers "
        "(see scripts/support_bundle.py).\n"
    )
    body = head + "".join(f"\n===== {t} =====\n{c}\n" for t, c in sections)
    return body, secrets


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--since", default="24h")
    ap.add_argument("--out", default=str(ROOT / "data" / "support"))
    args = ap.parse_args()
    body, secrets = build(args.since)
    leaked = [s for s in secrets if len(s) >= 6 and s in body]
    if leaked:
        print("refused: a secret value from .env appears in the bundle", file=sys.stderr)
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"support_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}.txt"
    path.write_text(body, "utf-8")
    path.chmod(0o600)
    print(f"support bundle: {path} ({path.stat().st_size // 1024} KB). Read it before sending.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
