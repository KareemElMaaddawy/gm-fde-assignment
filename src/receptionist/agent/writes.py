"""Database calls off the event loop, and writes that survive an interruption."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

# The event loop keeps only weak references to tasks.
_running: set[asyncio.Task[Any]] = set()


async def shielded[T](write: Coroutine[Any, Any, T]) -> T:
    """Run a write to the end even if the caller's task is cancelled.

    Shielding alone does not stop a second attempt: the write must also be idempotent per call.
    """
    task = asyncio.create_task(write)
    _running.add(task)
    task.add_done_callback(_running.discard)
    return await asyncio.shield(task)


async def in_thread[T](call: Callable[..., T], *args: Any) -> T:
    """SQLite would otherwise block the event loop. Tests make writes slow here."""
    return await asyncio.to_thread(call, *args)
