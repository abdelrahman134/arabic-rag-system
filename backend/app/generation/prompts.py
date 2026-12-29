"""Versioned prompt templates loaded from ``app/prompts/<group>/<name>.<version>.yaml``.

Prompts never live inline in code (CLAUDE.md §8). A prompt's version is part of every cache
key, so editing a prompt requires bumping its version file (old outputs are not reused).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


class PromptTemplate(BaseModel):
    """A system + user template pair."""

    name: str
    version: str
    system: str
    user: str
    max_tokens: int = 512
    json_mode: bool = False
    #: JSON schema for constrained decoding (None: free JSON when ``json_mode``)
    json_schema: dict[str, Any] | None = None

    def render(self, **values: str) -> list[dict[str, str]]:
        """Chat messages with ``{placeholders}`` filled (missing keys raise KeyError)."""
        return [
            {"role": "system", "content": self.system.format(**values).strip()},
            {"role": "user", "content": self.user.format(**values).strip()},
        ]


@lru_cache(maxsize=64)
def load_prompt(
    group: str, name: str, version: str = "v1", root: Path = PROMPTS_DIR
) -> PromptTemplate:
    """Load ``<root>/<group>/<name>.<version>.yaml``."""
    data = yaml.safe_load((root / group / f"{name}.{version}.yaml").read_text("utf-8"))
    if data.get("name") != name or data.get("version") != version:
        raise ValueError(f"prompt file {group}/{name}.{version} has mismatched name/version")
    return PromptTemplate(
        name=name,
        version=version,
        system=data["system"],
        user=data["user"],
        max_tokens=int(data.get("max_tokens", 512)),
        json_mode=bool(data.get("json", False)),
        json_schema=data.get("json_schema"),
    )
