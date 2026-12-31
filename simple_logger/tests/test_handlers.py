from __future__ import annotations

import errno
import json
import logging
import multiprocessing
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

from simple_logger import handlers
from simple_logger.handlers import JsonLogHandler
from simple_logger.logger import LOGGERS, STEP, get_logger

MIDNIGHT = datetime(2026, 3, 15, tzinfo=timezone.utc).timestamp()


def _record(message: str, *args: object, created: float = MIDNIGHT) -> logging.LogRecord:
    record = logging.LogRecord("worker", logging.INFO, __file__, 1, message, args, None)
    record.created = created
    return record


def _entries(directory: Path, day: str = "2026-03-15") -> list[dict[str, object]]:
    lines = (directory / f"app_{day}.json").read_bytes().split(b"\n")
    assert lines.pop() == b""
    return [json.loads(line) for line in lines]


def test_compact_json_lines_preserve_record_and_unicode(tmp_path: Path) -> None:
    folder = tmp_path / "日志" / "nested"
    handler = JsonLogHandler(log_dir=str(folder))
    record = _record("\x1b[1;32m%s\x1b[0m\nnext", "café")
    handler.handle(record)
    handler.handle(_record("\x1b]8;;https://example.org\x1b\\link\x1b]8;;\x1b\\"))

    assert _entries(folder) == [
        {
            "timestamp": "2026-03-15T00:00:00+00:00",
            "level": "INFO",
            "logger_name": "worker",
            "message": "café\nnext",
        },
        {
            "timestamp": "2026-03-15T00:00:00+00:00",
            "level": "INFO",
            "logger_name": "worker",
            "message": "link",
        },
    ]
    raw = (folder / "app_2026-03-15.json").read_text(encoding="utf-8")
    assert '"message":"café\\nnext"' in raw
    assert record.getMessage() == "\x1b[1;32mcafé\x1b[0m\nnext"


def test_date_from_record_including_delayed_events(tmp_path: Path) -> None:
    handler = JsonLogHandler(tmp_path)
    handler.handle(_record("before", created=MIDNIGHT - 1))
    handler.handle(_record("after"))
    handler.handle(_record("delayed", created=MIDNIGHT - 0.5))
    previous = _entries(tmp_path, "2026-03-14")
    assert [entry["message"] for entry in previous] == ["before", "delayed"]
    assert previous[1]["timestamp"] == "2026-03-14T23:59:59.500000+00:00"
    assert [entry["message"] for entry in _entries(tmp_path)] == ["after"]


def test_context_is_read_for_each_record_and_cannot_replace_log_fields(tmp_path: Path) -> None:
    request: ContextVar[dict[str, object] | None] = ContextVar("request", default=None)
    handler = JsonLogHandler(tmp_path, context=request.get)
    metadata = {"request_id": 42, "level": "OTHER", "message": "replacement"}
    token = request.set(metadata)
    try:
        handler.handle(_record("inside"))
    finally:
        request.reset(token)
    handler.handle(_record("outside"))
    inside, outside = _entries(tmp_path)
    assert inside["request_id"] == 42
    assert inside["message"] == "inside"
    assert inside["level"] == "INFO"
    assert metadata["message"] == "replacement"
    assert "request_id" not in outside


def test_exception_stays_in_one_entry(tmp_path: Path) -> None:
    handler = JsonLogHandler(tmp_path)
    record = _record("failed")
    try:
        raise ValueError("unexpected\n\x1b[31mvalue\x1b[0m")
    except ValueError:
        record.exc_info = sys.exc_info()
        handler.handle(record)
    (entry,) = _entries(tmp_path)
    assert entry["message"] == "failed"
    assert "ValueError: unexpected\nvalue" in str(entry["exc_info"])


def test_adding_json_keeps_console_text_and_logger_filters(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = tmp_path / "app.log"
    logger = get_logger("test_json_outputs", filename=str(text), mask_sensitive=True, force_color=True)
    logger.addHandler(JsonLogHandler(tmp_path, level=logging.WARNING))
    try:
        logger.info("text only")
        logger.log(STEP, "password demo-value")
        logger.log(STEP, "password demo-value")
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        LOGGERS.pop(logger.name)

    for output in (text.read_text(encoding="utf-8"), capsys.readouterr().err):
        assert "text only" in output
        assert "password *****" in output
    (file,) = tmp_path.glob("app_*.json")
    (entry,) = _entries(tmp_path, file.stem.removeprefix("app_"))
    assert entry["level"] == "STEP"
    assert str(entry["message"]).strip() == "password *****"


@pytest.mark.parametrize("failure", ["callback", "unsupported value", "not finite", "format", "directory"])
def test_failed_record_uses_handle_error_and_writes_no_partial_entry(
    failure: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = Mock(return_value={})
    record = _record("failed")
    directory = tmp_path / "logs"
    if failure == "callback":
        context.side_effect = RuntimeError("unavailable")
    elif failure == "unsupported value":
        context.return_value = {"value": object()}
    elif failure == "not finite":
        context.return_value = {"value": float("nan")}
    elif failure == "format":
        record = _record("%d", "wrong type")
    else:
        directory.touch()

    handler = JsonLogHandler(directory, context=context)
    error = Mock()
    monkeypatch.setattr(handler, "handleError", error)
    handler.handle(record)
    error.assert_called_once_with(record)
    assert not list(tmp_path.rglob("*.json"))


def test_append_without_fcntl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handlers, "fcntl", None)
    handler = JsonLogHandler(tmp_path)
    handler.handle(_record("one"))
    handler.handle(_record("two"))
    assert [entry["message"] for entry in _entries(tmp_path)] == ["one", "two"]


def test_unsupported_lock_falls_back_but_other_errors_are_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = Mock()
    lock.flock.side_effect = [OSError(errno.ENOSYS, "unsupported"), OSError(errno.EIO, "failed"), None]
    monkeypatch.setattr(handlers, "fcntl", lock)
    handler = JsonLogHandler(tmp_path)
    error = Mock()
    monkeypatch.setattr(handler, "handleError", error)
    failed = _record("failed")
    handler.handle(_record("one"))
    handler.handle(failed)
    handler.handle(_record("two"))
    error.assert_called_once_with(failed)
    assert all(call.args[1] == lock.LOCK_EX for call in lock.flock.call_args_list)
    assert [entry["message"] for entry in _entries(tmp_path)] == ["one", "two"]


def _write_records(directory: Path, worker: int) -> None:
    handler = JsonLogHandler(directory, context=lambda: {"worker": worker})
    for index in range(20):
        handler.handle(_record("%d %s", index, "x" * 16384))


@pytest.mark.skipif(handlers.fcntl is None, reason="Requires POSIX flock")
def test_concurrent_appends_are_complete(tmp_path: Path) -> None:
    with multiprocessing.get_context("spawn").Pool(3) as pool:
        pool.starmap_async(_write_records, [(tmp_path, worker) for worker in range(3)]).get(timeout=30)

    entries = _entries(tmp_path)
    assert len(entries) == 60
    for worker in range(3):
        messages = [entry["message"] for entry in entries if entry["worker"] == worker]
        assert messages == [f"{index} {'x' * 16384}" for index in range(20)]
