from __future__ import annotations

import json
import logging

import pytest

from app.core.logging import JsonFormatter, configure_logging


def test_json_formatter_keeps_arabic_and_extra() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "سؤال", None, None)
    record.user_id = 7
    out = json.loads(JsonFormatter().format(record))
    assert out["msg"] == "سؤال"
    assert out["user_id"] == 7
    assert out["level"] == "INFO"


def test_configure_logging_replaces_handlers(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_output=True)
    configure_logging("INFO", json_output=True)
    assert len(logging.getLogger().handlers) == 1
    logging.getLogger("x").info("hello")
    assert json.loads(capsys.readouterr().err.strip())["msg"] == "hello"
