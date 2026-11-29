"""Engine-neutral logging facade.

Stdlib ``logging`` adapters with the same signatures as the engine's log
functions, so domains and Semente-level code never import the engine. The agno
backend configures its own loggers; everything else logs through here.

Every line carries a level label (``INFO``, ``WARNING``, ...) and multi-line
messages are indented under it by the formatter in
``semente.configs.logging_config``. Pass ``center=True`` to center the message
between ``=`` characters across the terminal width (``symbol`` overrides the
filler character).
"""

from __future__ import annotations

import logging
from typing import Any, Callable

_logger = logging.getLogger("semente")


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


__all__ = ["log_debug", "log_info", "log_warning", "log_error"]
