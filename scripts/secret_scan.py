"""Secret scanner: blocks commits that contain credentials. Standard library only.

Modes:
  --staged   added lines in the git index (used by the pre-commit hook)
  --all      every tracked file in the working tree
  --history  every line ever added in any commit reachable from HEAD

Checks:
  1. Known token formats (Hugging Face, GitHub, OpenAI/Anthropic-style, AWS, Slack,
     private-key blocks, JWTs).
  2. Generic "secret = <long random value>" assignments with high entropy.
  3. The *values* of secret-looking environment variables of the current process. Values
     are never printed - only the variable name and the file/line where one was found.
  4. Forbidden file names (.env, keys, credential files, tmp_*, *.bak*) and document files under
     eval/real_world/files|originals and eval/corpus (only URLs and hashes are committed).

False positives are allowlisted in ``scripts/secret_allowlist.txt`` (one regex per line,
matched against "path:line-text"). Exit code 1 if anything is found.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = ROOT / "scripts" / "secret_allowlist.txt"
SELF_EXEMPT = "scripts/secret_allowlist.txt"

TOKEN_PATTERNS = {
    "huggingface token": re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"),
    "github token": re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "openai/anthropic-style key": re.compile(r"\bsk-(ant-)?[A-Za-z0-9_\-]{20,}\b"),
    "aws access key id": re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    "slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
}
ASSIGNMENT = re.compile(
    r"(?i)\b[\w.-]*(api[_-]?key|secret|token|passw(or)?d|credential)[\w.-]*\s*[:=]\s*"
    r"['\"]?([A-Za-z0-9_\-+/=]{16,})['\"]?"
)
SECRET_ENV_NAME = re.compile(r"(?i)(token|secret|passw|api[_-]?key|access[_-]?key|credential)")
FORBIDDEN_NAMES = re.compile(
    r"(^|/)(\.env(\.[^/]*)?|id_[rd]sa[^/]*|[^/]*\.(pem|key|p12|pfx|keystore)|\.netrc|"
    r"credentials[^/]*\.json|\.hf_token|token)$"
)
# Scratch and backup files are how real credentials reached this repository: they are
# never committed, whatever they contain. Example/profile configs live in configs/*.env.
FORBIDDEN_SCRATCH = re.compile(
    r"(^|/)tmp_[^/]*(/|$)|\.bak([.\-_][^/]*)?$|^(?!configs/)[^/]+\.env$|(^|/)sealed_expected[^/]*\.json$"
)
ALLOWED_NAMES = re.compile(r"(^|/)\.env\.example$")
# Downloaded or owner-supplied documents: only their URLs and hashes may be committed
# (eval/real_world/sources.yaml, sources.lock.json), never the files themselves.
DOCUMENT_DIRS = re.compile(r"^eval/(real_world/(files|originals)|corpus)/")
MIN_ENV_VALUE_LEN = 12
# Values that are placeholders, not secrets (some sandboxes set credential variables to
# these while a network proxy injects the real credential).
PLACEHOLDER_VALUES = re.compile(
    r"^(proxy[-_]?injected|changeme|change[-_]me|dummy|placeholder|none|null|unused|redacted|"
    r"x+|\*+)$",
    re.IGNORECASE,
)


def shannon_entropy(s: str) -> float:
    """Bits of entropy per character."""
    if not s:
        return 0.0
    return -sum((n / len(s)) * math.log2(n / len(s)) for n in (s.count(c) for c in set(s)))


def load_allowlist() -> list[re.Pattern[str]]:
    """Allowlist regexes (comments and blank lines ignored)."""
    if not ALLOWLIST.exists():
        return []
    lines = ALLOWLIST.read_text("utf-8").splitlines()
    return [re.compile(x) for x in lines if x.strip() and not x.lstrip().startswith("#")]


def env_secret_values() -> dict[str, str]:
    """Secret-looking environment variables -> value (kept in memory only)."""
    return {
        k: v
        for k, v in os.environ.items()
        if SECRET_ENV_NAME.search(k)
        and len(v) >= MIN_ENV_VALUE_LEN
        and not v.startswith("/")
        and not PLACEHOLDER_VALUES.match(v)
    }


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True, errors="replace"
    ).stdout


def staged_lines() -> Iterator[tuple[str, int, str]]:
    """(path, line_no, text) of lines added in the index."""
    yield from _diff_lines(_git("diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR"))


def history_lines() -> Iterator[tuple[str, int, str]]:
    """Every added line in every commit reachable from HEAD."""
    yield from _diff_lines(_git("log", "-p", "-U0", "--no-color", "--format=", "HEAD"))


def _diff_lines(diff: str) -> Iterator[tuple[str, int, str]]:
    path, line_no = "", 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            line_no = int(m.group(1)) if m else 0
        elif line.startswith("+") and not line.startswith("+++"):
            yield path, line_no, line[1:]
            line_no += 1


def tracked_lines() -> Iterator[tuple[str, int, str]]:
    """Lines of every tracked text file."""
    for path in _git("ls-files").splitlines():
        p = ROOT / path
        try:
            text = p.read_text("utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        for i, line in enumerate(text.splitlines(), start=1):
            yield path, i, line


def file_names(mode: str) -> list[str]:
    """Paths to check against forbidden names."""
    if mode == "staged":
        return _git("diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines()
    if mode == "history":
        return sorted(set(_git("log", "--format=", "--name-only", "HEAD").split()))
    return _git("ls-files").splitlines()


def scan(lines: Iterator[tuple[str, int, str]], names: list[str]) -> list[str]:
    """Return findings (never containing secret values)."""
    allow = load_allowlist()
    env_values = env_secret_values()
    findings: list[str] = []
    for name in names:
        if FORBIDDEN_NAMES.search(name) and not ALLOWED_NAMES.search(name):
            findings.append(f"{name}: forbidden file name (secrets file)")
        if FORBIDDEN_SCRATCH.search(name):
            findings.append(f"{name}: scratch, backup or sealed-answer file")
        if DOCUMENT_DIRS.search(name):
            findings.append(f"{name}: document file (commit only its URL and hash)")
    for path, n, text in lines:
        if path == SELF_EXEMPT:
            continue  # the allowlist necessarily quotes the placeholders it permits
        where = f"{path}:{n}"
        if any(a.search(f"{path}:{text}") for a in allow):
            continue
        for label, pat in TOKEN_PATTERNS.items():
            if pat.search(text):
                findings.append(f"{where}: looks like a {label}")
        m = ASSIGNMENT.search(text)
        if m and shannon_entropy(m.group(3)) >= 3.5:
            findings.append(f"{where}: high-entropy value assigned to '{m.group(1)}'")
        for var, value in env_values.items():
            if value in text:
                findings.append(f"{where}: contains the value of environment variable {var}")
    return findings


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description="Scan for committed secrets")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--staged", action="store_true")
    g.add_argument("--history", action="store_true")
    g.add_argument("--all", action="store_true", help="tracked files (default)")
    args = ap.parse_args(argv)
    mode = "staged" if args.staged else "history" if args.history else "all"
    lines = {"staged": staged_lines, "history": history_lines, "all": tracked_lines}[mode]()
    findings = scan(lines, file_names(mode))
    for f in findings:
        print("SECRET?", f)
    print(f"secret scan ({mode}): {len(findings)} finding(s)")
    if findings:
        print(
            "If a finding is a false positive, add a precise regex to "
            "scripts/secret_allowlist.txt. Never commit real credentials."
        )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
