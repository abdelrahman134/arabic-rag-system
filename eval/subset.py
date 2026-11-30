"""Print the fast-iteration subset for the Makefile: ``python -m eval.subset synthetic``."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

SUBSET = Path(__file__).resolve().parent / "subset.yaml"


def files(group: str) -> list[str]:
    """Paths (synthetic) or file names (real_world) of one subset group."""
    data = yaml.safe_load(SUBSET.read_text("utf-8"))
    return [str(x) for x in data[group]]


if __name__ == "__main__":
    print(" ".join(files(sys.argv[1])))
