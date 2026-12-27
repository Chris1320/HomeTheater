"""Loguru logging setup and stdlib interception for Werkzeug."""

from __future__ import annotations

import inspect
import logging
import sys
from pathlib import Path
from types import FrameType
from typing import override

from loguru import logger

_CONSOLE_FORMAT = (
    "<green>{time:HH:mm:ss}</green> | "
    "<level>{level: <7}</level> | "
    "<cyan>{module}</cyan> | "
    "<level>{message}</level>"
)
_FILE_FORMAT = "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <7} | {module}:{function}:{line} | {message}"


class _InterceptHandler(logging.Handler):
    """Route stdlib logging records (for example Werkzeug) into loguru."""

    @override
    def emit(self, record: logging.LogRecord) -> None:
        level: str | int
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        frame: FrameType | None = inspect.currentframe()
        depth = 0
        while frame is not None:
            filename = frame.f_code.co_filename
            is_logging = filename == logging.__file__
            is_frozen = "importlib" in filename and "_bootstrap" in filename
            if depth > 0 and not (is_logging or is_frozen):
                break
            frame = frame.f_back
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


def configure_logging(level: str = "INFO", log_file: Path | None = None) -> None:
    """Configure loguru stderr sink, optional rotating file sink, and Werkzeug routing."""
    normalized = level.strip().upper() or "INFO"
    logger.remove()
    _ = logger.add(
        sys.stderr,
        format=_CONSOLE_FORMAT,
        level=normalized,
        colorize=True,
    )
    if log_file is not None:
        resolved = log_file.expanduser().resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        _ = logger.add(
            str(resolved),
            format=_FILE_FORMAT,
            level=normalized,
            rotation="10 MB",
            retention=5,
            encoding="utf-8",
        )

    werkzeug_logger = logging.getLogger("werkzeug")
    werkzeug_logger.handlers = [_InterceptHandler()]
    werkzeug_logger.setLevel(logging.DEBUG if normalized == "DEBUG" else logging.INFO)
    werkzeug_logger.propagate = False
