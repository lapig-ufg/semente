import logging
import os
import shutil
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable, Optional

LOG_DIR = Path.cwd() / "logs"

# Labels keep their natural width; continuation lines align under the message.
_GAP = "  "
_CONSOLE_DATE_FORMAT = "%H:%M:%S"
_FILE_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

_RESET = "\033[0m"
_BOLD = "\033[1m"
_LEVEL_COLORS = {
    "DEBUG": "\033[36m",  # cyan
    "INFO": "\033[32m",  # green
    "WARNING": "\033[33m",  # yellow
    "ERROR": "\033[31m",  # red
    "CRITICAL": "\033[35m",  # magenta
}

_TRUTHY = {"1", "true", "yes", "on"}


def _use_color(stream: Any) -> bool:
    """Whether ANSI colors should be emitted for ``stream``."""
    if os.getenv("NO_COLOR"):
        return False
    if os.getenv("FORCE_COLOR") or os.getenv("SEMENTE_LOG_COLOR"):
        return True
    return bool(getattr(stream, "isatty", lambda: False)())


def _terminal_width() -> int:
    try:
        return shutil.get_terminal_size().columns
    except OSError:  # pragma: no cover - defensive, get_terminal_size has a fallback
        return 80


class LogContextFilter(logging.Filter):
    """Copies the current turn's correlation fields onto every record.

    The provider is :func:`semente.logging.current_context` — passed in rather
    than imported so the formatter/config module never depends on the facade.
    """

    def __init__(self, provider: Callable[[], dict]):
        super().__init__()
        self._provider = provider

    def filter(self, record: logging.LogRecord) -> bool:
        record.log_context = self._provider()
        return True


def _context_tag(context: dict | None) -> str:
    """Render ``[run a1b2c3]`` / ``[wa a1b2c3]``; empty when untagged."""
    if not context:
        return ""
    run_id = context.get("run")
    if not run_id:
        return ""
    channel = context.get("channel")
    return f"[{channel} {run_id}]" if channel else f"[{run_id}]"


class SementeFormatter(logging.Formatter):
    """Label-first, color-coded, multi-line aligned log formatter.

    The first line is ``HH:MM:SS LEVEL  [run a1b2c3] message``. Every following
    line (including tracebacks) is indented by the width of that prefix, so
    multi-line messages stay visually attached to their label.

    Messages flagged with ``record.center=True`` are centered across the
    remaining terminal width between ``record.symbol`` characters (``=`` by
    default).
    """

    def __init__(self, *, color: bool = False, with_date: bool = False) -> None:
        super().__init__(
            fmt="%(message)s",
            datefmt=_FILE_DATE_FORMAT if with_date else _CONSOLE_DATE_FORMAT,
        )
        self.color = color

    def format(self, record: logging.LogRecord) -> str:
        level = record.levelname
        label_width = len(level)
        plain_label = f"{level:<{label_width}}"
        color = _LEVEL_COLORS.get(level)
        label = f"{_BOLD}{color}{plain_label}{_RESET}" if self.color and color else plain_label
        stamp = self.formatTime(record, self.datefmt)
        tag = _context_tag(getattr(record, "log_context", None))
        tag_part = f"{tag} " if tag else ""
        prefix_width = len(stamp) + 1 + label_width + len(_GAP) + len(tag_part)
        indent = " " * prefix_width

        message = record.getMessage()
        if getattr(record, "center", False):
            symbol = str(getattr(record, "symbol", "=") or "=")[0]
            message = self._center(message, symbol, _terminal_width() - prefix_width)
        lines = message.splitlines() or [""]

        body = "\n".join(
            [lines[0], *(f"{indent}{line}" if line else "" for line in lines[1:])]
        )
        output = f"{stamp} {label}{_GAP}{tag_part}{body}"
        if record.exc_info:
            traceback = self.formatException(record.exc_info)
            output += "\n" + "\n".join(
                f"{indent}{line}" if line else "" for line in traceback.splitlines()
            )
        return output

    @staticmethod
    def _center(message: str, symbol: str, width: int) -> str:
        """Center the first line in ``width`` chars; keep the rest untouched."""
        lines = message.splitlines() or [""]
        centered = f" {lines[0]} ".center(max(width, 1), symbol)
        return "\n".join([centered, *lines[1:]])


def _rotate(path: Path) -> Optional[RotatingFileHandler]:
    """A 5MB x 3 rotating handler at ``path``, or None when unwritable."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        return RotatingFileHandler(
            filename=path,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    except OSError as exc:
        # Log dir not writable (e.g. host-mounted logs/ owned by root from a
        # prior Docker run). Don't crash the app; emit a warning to stderr.
        print(
            f"[logging_config] WARNING: cannot write log to {path} "
            f"({exc}); file logging disabled.",
            file=sys.stderr,
        )
        return None


def _build_error_file_handler() -> Optional[RotatingFileHandler]:
    """Build the rotating error file handler, or None if the log dir is not writable."""
    handler = _rotate(LOG_DIR / "errors.log")
    if handler is None:
        return None
    handler.setLevel(logging.ERROR)
    handler.setFormatter(SementeFormatter(color=False, with_date=True))
    return handler


def _build_all_file_handler() -> Optional[RotatingFileHandler]:
    """Full-trail rotating handler (DEBUG+) for post-mortem debugging."""
    handler = _rotate(LOG_DIR / "semente.log")
    if handler is None:
        return None
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(SementeFormatter(color=False, with_date=True))
    return handler


def _build_console_handler(level: int) -> logging.StreamHandler:
    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(SementeFormatter(color=_use_color(sys.stderr)))
    return console


def _attach(logger: logging.Logger, handler: logging.Handler, context: Callable) -> None:
    handler.addFilter(LogContextFilter(context))
    logger.addHandler(handler)


def _find(logger: logging.Logger, path: Optional[str]) -> Optional[logging.Handler]:
    if path is None:
        return None
    return next(
        (h for h in logger.handlers if getattr(h, "baseFilename", None) == path),
        None,
    )


def setup_logging(config: Any) -> None:
    """Configure the Semente logger (and agno's, when installed).

    - Errors -> logs/errors.log (rotating 5MB x 3) in every environment.
    - Info -> terminal in every environment.
    - Debug -> terminal only when config.DEBUG_MODE is True (dev/staging).
    - Full trail -> logs/semente.log when DEBUG_MODE or SEMENTE_LOG_FILE=1.
    """
    from semente.logging import current_context

    debug_mode = bool(getattr(config, "DEBUG_MODE", False))
    file_trail = debug_mode or os.getenv("SEMENTE_LOG_FILE", "").lower() in _TRUTHY
    console_level = logging.DEBUG if debug_mode else logging.INFO

    error_handler = _build_error_file_handler()
    error_path = str(LOG_DIR / "errors.log")

    trail_handler = _build_all_file_handler() if file_trail else None
    trail_path = str(LOG_DIR / "semente.log")

    # Semente-level logger (stdlib).
    semente_logger = logging.getLogger("semente")
    semente_logger.setLevel(logging.DEBUG if trail_handler else console_level)
    console = next(
        (h for h in semente_logger.handlers if type(h) is logging.StreamHandler),
        None,
    )
    if console is None:
        console = _build_console_handler(console_level)
        _attach(semente_logger, console, current_context)
    else:
        # Re-apply the formatter: an interpreter that configured logging before
        # this module loaded could otherwise keep a stale, unformatted handler.
        console.setLevel(console_level)
        console.setFormatter(
            SementeFormatter(color=_use_color(getattr(console, "stream", sys.stderr)))
        )
        if not any(isinstance(f, LogContextFilter) for f in console.filters):
            console.addFilter(LogContextFilter(current_context))
    if error_handler is not None and _find(semente_logger, error_path) is None:
        _attach(semente_logger, error_handler, current_context)
    if trail_handler is not None and _find(semente_logger, trail_path) is None:
        _attach(semente_logger, trail_handler, current_context)

    # Agno's loggers — only when the agno backend is installed (bare must not
    # require agno).
    try:
        from agno.utils.log import agent_logger, team_logger, workflow_logger
    except ImportError:
        agent_logger = team_logger = workflow_logger = None

    for logger in (agent_logger, team_logger, workflow_logger):
        if logger is None:
            continue
        if error_handler is not None and _find(logger, error_path) is None:
            logger.addHandler(error_handler)
        for handler in logger.handlers:
            if isinstance(handler, RotatingFileHandler):
                continue
            handler.setLevel(console_level)

    from semente.logging import log_info

    log_info(
        "logging configured "
        f"env={getattr(config, 'APP_ENV', 'unknown')} "
        f"level={logging.getLevelName(console_level)} "
        f"file={'logs/semente.log' if trail_handler else 'off'} "
        f"errors=logs/errors.log color={'on' if _use_color(sys.stderr) else 'off'}"
    )
