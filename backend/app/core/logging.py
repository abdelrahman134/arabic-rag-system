"""Structured logging (JSON lines by default), standard library only.

Privacy rule: logs contain IDs, timings, status codes and error types, never document
text, questions or answers. Call sites log only IDs and short reasons, and one filter on
the root handler enforces the rule for every logger, libraries included:

* fields named like content (``question``, ``answer``, ``text``, ``prompt``...) are dropped;
* quoted values in messages and exception texts are cut (``'…'``); errors from
  SQLAlchemy, pydantic, HTTP clients and model servers quote the offending value;
* runs of Arabic words are replaced (Arabic in a log line can only be content here);
* free-text fields are capped at 300 characters;
* exceptions keep their traceback frames (file, line, function) and type, with the
  message scrubbed the same way;
* access-log paths lose their query string (``/api/documents?q=...`` -> ``/api/documents``).

SQL bound parameters are also hidden at the source (``hide_parameters=True`` on the
engine). ``tests/test_log_privacy.py`` proves the rule end to end with canary text.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import traceback
from datetime import UTC, datetime
from typing import Any

_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}
SENSITIVE_FIELDS = frozenset(
    {
        "question",
        "answer",
        "text",
        "content",
        "prompt",
        "excerpt",
        "markdown",
        "query",
        "standalone",
        "standalone_question",
        "history",
        "messages",
        "body",
        "sources",
        "comment",
        "response",
        "completion",
        "chunk",
        "passage",
        "title",
    }
)
MAX_FIELD = 300
_AR = "\u0600-ۿݐ-ݿﭐ-﷿ﹰ-\ufeff"
_QUOTED = re.compile(r"(['\"`«“])(?:(?!\1).){6,}?(?:\1|['\"`»”])", re.S)
_ARABIC_RUN = re.compile(rf"[{_AR}]+(?:[\s،؛.,:;!?()\-]+[{_AR}]+)*")
_QUERY = re.compile(r"(/[^\s?\"]*)\?[^\s\"]*")


def scrub(value: str, limit: int = MAX_FIELD) -> str:
    """Remove content-like parts of a free-text log value."""
    out = _QUOTED.sub(lambda m: f"{m.group(1)}…{m.group(1)}", value)
    out = _ARABIC_RUN.sub("[ar-text]", out)
    out = _QUERY.sub(r"\1", out)
    return out if len(out) <= limit else out[:limit] + "…"


def safe_exception(exc_info: Any) -> str:
    """Traceback frames + exception types with scrubbed messages (chained ones too)."""
    _, exc, tb = exc_info
    parts: list[str] = []
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        frames = traceback.extract_tb(exc.__traceback__ or tb)
        parts += [f'  File "{f.filename}", line {f.lineno}, in {f.name}' for f in frames]
        parts.append(f"{type(exc).__module__}.{type(exc).__qualname__}: {scrub(str(exc), 200)}")
        exc = exc.__cause__ or exc.__context__
        tb = None
    return "\n".join(parts)


class PrivacyFilter(logging.Filter):
    """Rewrite every record so no content reaches a handler (see module docstring)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # a malformed log call must not crash the caller
            message = str(record.msg)
        record.msg, record.args = scrub(message, 2000), ()
        for key, value in list(vars(record).items()):
            if key in _RESERVED or key.startswith("_"):
                continue
            if key.lower() in SENSITIVE_FIELDS:
                setattr(record, key, "[redacted]")
            elif isinstance(value, str):
                setattr(record, key, scrub(value))
            elif isinstance(value, (dict, list, tuple)):
                setattr(record, key, scrub(json.dumps(value, ensure_ascii=False, default=str)))
        if record.exc_info:
            record.exc_text = safe_exception(record.exc_info)
            record.exc_info = None
        record.stack_info = None
        return True


class JsonFormatter(logging.Formatter):
    """Render log records as one JSON object per line, including ``extra=`` fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_text:
            payload["exc"] = record.exc_text
        return json.dumps(payload, ensure_ascii=False, default=str)


class _TextFormatter(logging.Formatter):
    """Human-readable lines; the (already scrubbed) exception text replaces the traceback."""

    def formatException(self, ei: Any) -> str:
        return safe_exception(ei)


def configure_logging(level: str = "INFO", json_output: bool = True) -> None:
    """Configure the root logger once. Safe to call repeatedly (replaces handlers).

    Args:
        level: Log level name.
        json_output: JSON lines if True, human-readable text otherwise.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(PrivacyFilter())
    if json_output:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(_TextFormatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # uvicorn: no handlers of its own; its records reach the root handler (filtered above)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
