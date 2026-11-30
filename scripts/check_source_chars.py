"""Keep invisible/format Unicode characters out of Python source.

Characters of category Cf/Co/Cn (e.g. U+FEFF, U+0600, U+200F) render as nothing in most
editors, which makes regex ranges and string literals impossible to review. Visible
Arabic text in literals is fine and is left alone.

  python scripts/check_source_chars.py          # report, exit 1 if any
  python scripts/check_source_chars.py --fix    # rewrite them as \\uXXXX escapes
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRS = ["backend/app", "backend/tests", "eval", "scripts"]
BAD = {"Cf", "Co", "Cn"}


def offenders(text: str) -> list[tuple[int, str]]:
    """(line, char) for every invisible/format character."""
    out = []
    for n, line in enumerate(text.splitlines(), start=1):
        for ch in line:
            if unicodedata.category(ch) in BAD:
                out.append((n, ch))
    return out


def fix(text: str) -> str:
    """Replace invisible characters with escapes (valid inside str/regex literals)."""
    return "".join(f"\\u{ord(ch):04x}" if unicodedata.category(ch) in BAD else ch for ch in text)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--fix", action="store_true")
    args = ap.parse_args(argv)
    found = 0
    for d in DIRS:
        for path in (ROOT / d).rglob("*.py"):
            if ".venv" in path.parts:
                continue
            text = path.read_text("utf-8")
            bad = offenders(text)
            if not bad:
                continue
            found += len(bad)
            if args.fix:
                path.write_text(fix(text), "utf-8")
            for n, ch in bad:
                print(
                    f"{path.relative_to(ROOT)}:{n}: U+{ord(ch):04X} {unicodedata.name(ch, '?')}"
                    f"{' (fixed)' if args.fix else ''}"
                )
    if found and not args.fix:
        print("invisible characters in source; run `make format` to escape them")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
