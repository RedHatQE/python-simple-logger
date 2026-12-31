"""Optional handlers for standard Python loggers."""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path

from simple_logger._locking import _UNSUPPORTED_LOCK_ERRNOS, fcntl

_ANSI_ESCAPE = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC sequences, including terminal links
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"  # CSI sequences, including colors
    r"|\x1b[ -/]*[0-~]"
)


class JsonLogHandler(logging.Handler):
    """Append one JSON object per record to app_YYYY-MM-DD.json in UTC.

    Args:
        log_dir: Directory to create on the first write.
        level: Minimum level for records dispatched by a logger.
        context: Optional callable returning extra JSON fields for the current
            record. Pass a ContextVar's get method to include request metadata.
            The log record takes precedence over conflicting fields.
    """

    def __init__(
        self,
        log_dir: str | os.PathLike[str],
        level: int | str = logging.NOTSET,
        *,
        context: Callable[[], Mapping[str, object] | None] | None = None,
    ) -> None:
        super().__init__(level)
        self.log_dir = Path(log_dir).absolute()
        self.context = context

    def emit(self, record: logging.LogRecord) -> None:
        try:
            created = datetime.fromtimestamp(record.created, tz=timezone.utc)
            entry: dict[str, object] = {
                "timestamp": created.isoformat(),
                "level": record.levelname,
                "logger_name": record.name,
                "message": _ANSI_ESCAPE.sub("", record.getMessage()),
            }
            if record.exc_info and record.exc_info[0] is not None:
                entry["exc_info"] = _ANSI_ESCAPE.sub("", logging.Formatter().formatException(record.exc_info))
            if self.context is not None:
                for key, value in (self.context() or {}).items():
                    entry.setdefault(key, value)

            line = json.dumps(entry, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            path = self.log_dir / f"app_{created.date()}.json"
            self._append(path, (line + "\n").encode("utf-8"))
        except Exception:  # ruff: ignore[catch-exception-or-base-exception]
            self.handleError(record)

    @staticmethod
    def _append(path: Path, line: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Each append owns its descriptor. Closing it flushes the buffer before
        # releasing the lock, including when a write fails.
        with path.open("ab") as stream:
            if fcntl is not None:
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
                except OSError as exc:
                    if exc.errno not in _UNSUPPORTED_LOCK_ERRNOS:
                        raise
            stream.write(line)
