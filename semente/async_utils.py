"""Async helpers shared by the harness, engines and channels.

The pipeline is async-first. ``Harness.run`` is a thin sync facade for
Streamlit/legacy callers; every other surface awaits the async path.

``to_thread`` is reserved for blocking boundaries (DB, geo conversion, TTS,
sync-only custom agents/tools).
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
from concurrent.futures import ThreadPoolExecutor
from typing import Any


def run_sync(coro):
    """Run a coroutine from synchronous code.

    Uses ``asyncio.run`` on the calling thread. If a loop is already running
    in this thread, the coroutine runs on a dedicated thread with its own
    loop instead of raising ``RuntimeError``.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    ctx = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(ctx.run, asyncio.run, coro).result()


async def maybe_await(value: Any) -> Any:
    """Await ``value`` when it is awaitable; otherwise return it unchanged."""
    if inspect.isawaitable(value):
        return await value
    return value


async def arun_agent(agent, agent_input):
    """Run a backend agent, preferring its async method."""
    arun = getattr(agent, "arun", None)
    if callable(arun):
        return await arun(agent_input)
    return await asyncio.to_thread(agent.run, agent_input)


async def arun_harness(harness, **kwargs):
    """Run a harness, preferring its async method (sync fakes still work)."""
    arun = getattr(harness, "arun", None)
    if callable(arun):
        return await arun(**kwargs)
    return await asyncio.to_thread(harness.run, **kwargs)


async def aget_session_state(harness, **kwargs):
    """Read session state, preferring the harness async accessor."""
    aget = getattr(harness, "aget_session_state", None)
    if callable(aget):
        return await aget(**kwargs)
    return await asyncio.to_thread(harness.get_session_state, **kwargs)
