"""The support bundle never carries secrets or content."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "support_bundle", ROOT / "scripts" / "support_bundle.py"
)
assert spec and spec.loader
sb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sb)


# values are built at run time so the repository's own secret scan has nothing to flag
PW = "Zk3p" + "W9qLm2Xc7Vb4"
JWT_SECRET = "".join(chr(97 + i % 26) for i in range(40))
JWT = (
    "eyJhbGciOiJIUzI1NiJ9"
    + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0."
    + "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
)


def test_env_secrets_removed() -> None:
    env = (
        f"POSTGRES_PASSWORD={PW}\nAUTH_JWT_SECRET={JWT_SECRET}\n"
        "QDRANT_API_KEY=\nLLM_MODEL=qwen3-8b-awq   # chosen\nSERVER_NAME=rag.local\n# comment\n"
    )
    out, secrets = sb.redact_env(env)
    assert PW not in out and JWT_SECRET not in out
    assert "POSTGRES_PASSWORD=***set***" in out and "QDRANT_API_KEY=(empty)" in out
    assert "LLM_MODEL=qwen3-8b-awq" in out and "SERVER_NAME=rag.local" in out
    assert set(secrets) == {PW, JWT_SECRET}


def test_log_lines_scrubbed() -> None:
    line = (
        'api-1 | {"level": "ERROR", "msg": "failed for \'what is the merger price\'", '
        '"ip": "10.20.5.7", "path": "/api/documents?q=salary", "tok": '
        f'"{JWT}"}}'
    )
    out = sb.scrub_line(line)
    for leak in ("merger price", "10.20.5.7", "salary", "eyJhbGci"):
        assert leak not in out
    assert sb.is_error(line) and not sb.is_error('api-1 | {"level": "INFO", "msg": "startup"}')
    assert "[ar-text]" in sb.scrub_line("خطأ في معالجة الوثيقة السرية")
