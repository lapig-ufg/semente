"""Engine-neutral logging facade.

Stdlib ``logging`` adapters with the same signatures as the engine's log
functions, so domains and Semente-level code never import the engine. The agno
backend configures its own loggers; everything else logs through here.

Every line carries a level label (``INFO``, ``WARNING``, ...) and multi-line
messages are indented under it by the formatter in
``semente.configs.logging_config``. Pass ``center=True`` to center the message
between ``=`` characters across the terminal width (``symbol`` overrides the
filler character).

Observability helpers for the pipeline:

- :func:`bind_run` tags every line of a conversation turn with its run id
  (``[run a1b2c3]``), so concurrent channel logs can be told apart.
- :func:`stage` logs a pipeline stage's start/outcome/elapsed and traceback.
- :func:`short` renders tool arguments/results for logs, masked through the
  active guardrail chain and truncated to one line.
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import json
import logging
import time
from contextvars import ContextVar
from typing import Any, Callable, Iterator

_logger = logging.getLogger("semente")

# Per-turn correlation fields rendered by SementeFormatter as "[run a1b2c3]".
_context: ContextVar[dict[str, str]] = ContextVar("semente_log_context", default={})
_masker: Callable[[str], str] | None = None

DEFAULT_PAYLOAD_LIMIT = 200


def set_log_masker(masker: Callable[[str], str] | None) -> None:
    """Register the guardrail mask used by payload logging (:func:`short`).

    Called by ``guardrails.set_active_chain``; logging never imports the
    guardrails itself, so there is no cycle and no chain means identity.
    """
    global _masker
    _masker = masker


def current_context() -> dict[str, str]:
    """The correlation fields of the current turn (``{"run": ..., ...}``)."""
    return dict(_context.get())


def is_enabled(level: int = logging.DEBUG) -> bool:
    """Whether a record at ``level`` would be emitted (guard payload building)."""
    return _logger.isEnabledFor(level)


@contextlib.contextmanager
def bind_run(run_id: str, channel: str | None = None) -> Iterator[None]:
    """Tag every log line emitted in this block with the turn's run id."""
    fields = {"run": run_id}
    if channel:
        fields["channel"] = channel
    token = _context.set(fields)
    try:
        yield
    finally:
        _context.reset(token)


def _mask(text: str) -> str:
    if _masker is None:
        return text
    try:
        return _masker(text)
    except Exception:  # pragma: no cover - logging must never break a run
        return text


def short(value: Any, limit: int = DEFAULT_PAYLOAD_LIMIT) -> str:
    """One-line, masked, truncated rendering of a payload for logs.

    Strings are used as-is; other values are JSON-encoded best effort. The
    result is masked through the active guardrail chain, whitespace-collapsed
    and cut to ``limit`` characters with a ``…(Nc)`` suffix when longer.
    """
    if isinstance(value, str):
        if len(value) > limit * 8:
            # Do not run the mask over a huge string just to log a prefix.
            prefix = _mask(" ".join(value[: limit * 8].split()))[:limit]
            return f"{prefix}…({len(value)}c)"
        text = value
    else:
        try:
            text = json.dumps(value, default=str, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            text = str(value)
    text = _mask(" ".join(text.split()))
    if len(text) > limit:
        return f"{text[:limit]}…({len(text)}c)"
    return text


def _elapsed(started: float) -> str:
    return f"{(time.perf_counter() - started) * 1000:.1f}ms"


def stage(name: str) -> Callable:
    """Log a pipeline stage's start/outcome/elapsed; re-raise failures.

    ``DEBUG`` lines mark the start and the successful end; a failure is an
    ``ERROR`` with the traceback (the caller only logs the turn summary, so a
    single traceback reaches the log).
    """

    def decorator(fn: Callable) -> Callable:
        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args, **kwargs):
                started = time.perf_counter()
                if _logger.isEnabledFor(logging.DEBUG):
                    log_debug(f"stage={name} start")
                try:
                    result = await fn(*args, **kwargs)
                except Exception:
                    log_error(f"stage={name} failed after {_elapsed(started)}", exc_info=True)
                    raise
                if _logger.isEnabledFor(logging.DEBUG):
                    log_debug(f"stage={name} ok in {_elapsed(started)}")
                return result

            return async_wrapper

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            started = time.perf_counter()
            if _logger.isEnabledFor(logging.DEBUG):
                log_debug(f"stage={name} start")
            try:
                result = fn(*args, **kwargs)
            except Exception:
                log_error(f"stage={name} failed after {_elapsed(started)}", exc_info=True)
                raise
            if _logger.isEnabledFor(logging.DEBUG):
                log_debug(f"stage={name} ok in {_elapsed(started)}")
            return result

        return wrapper

    return decorator


def _emit(
    level_fn: Callable[..., None],
    msg: Any,
    *,
    center: bool,
    symbol: str,
    args: tuple,
    exc_info: bool,
    kwargs: dict,
) -> None:
    extra = dict(kwargs.pop("extra", None) or {})
    if center:
        extra["center"] = True
        extra["symbol"] = symbol
    level_fn(msg, *args, exc_info=exc_info, extra=extra or None, **kwargs)


def log_debug(
    msg,
    *args,
    center: bool = False,
    symbol: str = "=",
    log_level: int = 1,
    exc_info: bool = False,
    **kwargs,
):
    # log_level is accepted for agno signature parity; the stdlib logger level
    # is what filters debug output here.
    _emit(
        _logger.debug,
        msg,
        center=center,
        symbol=symbol,
        args=args,
        exc_info=exc_info,
        kwargs=kwargs,
    )


def log_info(msg, *args, center: bool = False, symbol: str = "=", exc_info: bool = False, **kwargs):
    _emit(
        _logger.info,
        msg,
        center=center,
        symbol=symbol,
        args=args,
        exc_info=exc_info,
        kwargs=kwargs,
    )


def log_warning(msg, *args, center: bool = False, symbol: str = "=", exc_info: bool = False, **kwargs):
    _emit(
        _logger.warning,
        msg,
        center=center,
        symbol=symbol,
        args=args,
        exc_info=exc_info,
        kwargs=kwargs,
    )


def log_error(msg, *args, center: bool = False, symbol: str = "=", exc_info: bool = False, **kwargs):
    # exc_info=True inside an except block keeps the traceback in the log
    _emit(
        _logger.error,
        msg,
        center=center,
        symbol=symbol,
        args=args,
        exc_info=exc_info,
        kwargs=kwargs,
    )


def log_exception(msg, *args, **kwargs):
    """Log an error with the current traceback, always."""
    kwargs["exc_info"] = True
    log_error(msg, *args, **kwargs)


__all__ = [
    "bind_run",
    "current_context",
    "is_enabled",
    "log_debug",
    "log_error",
    "log_exception",
    "log_info",
    "log_warning",
    "set_log_masker",
    "short",
    "stage",
]
