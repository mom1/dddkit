from __future__ import annotations

from asyncio import CancelledError, Future, gather, get_running_loop, shield
from collections.abc import Callable, Iterable
from contextvars import copy_context
from inspect import CORO_CREATED, getcoroutinestate, isawaitable, iscoroutine, iscoroutinefunction
from threading import Event
from typing import TypeVar

_T = TypeVar('_T')


def is_async_callable(callback: Callable[..., object]) -> bool:
    return iscoroutinefunction(callback) or bool(iscoroutinefunction(type(callback).__call__))


def _close_unstarted_coroutine(result: object) -> None:
    if iscoroutine(result) and getcoroutinestate(result) == CORO_CREATED:
        result.close()


def require_sync(result: object) -> None:
    if isawaitable(result):
        _close_unstarted_coroutine(result)
        raise TypeError('Expected a synchronous result; use asynchronous dispatch instead')


def _discard_thread_result(worker: Future[object]) -> None:
    try:
        result = worker.result()
    except BaseException:  # noqa: BLE001
        # Retrieve late failures without replacing the cancellation already delivered to the publisher.
        return
    _close_unstarted_coroutine(result)


async def _call_in_thread(callback: Callable[[_T], object], argument: _T) -> object:
    abandoned = Event()

    def call_if_active() -> object:
        if not abandoned.is_set():
            return callback(argument)
        return None

    # Keep the executor future itself so cleanup still runs during normal loop shutdown.
    worker = get_running_loop().run_in_executor(None, copy_context().run, call_if_active)
    try:
        return await shield(worker)
    except CancelledError:
        abandoned.set()
        worker.add_done_callback(_discard_thread_result)
        raise


async def invoke(callback: Callable[[_T], object], argument: _T, *, threaded: bool = False) -> None:
    if threaded and not is_async_callable(callback):
        result = await _call_in_thread(callback, argument)
    else:
        result = callback(argument)
    if isawaitable(result):
        await result


async def dispatch(handlers: Iterable[Callable[[_T], object]], event: _T, *, parallel: bool) -> None:
    if parallel:
        await gather(*(invoke(handler, event, threaded=True) for handler in handlers))
    else:
        # Preserve the broker's sync-first order without creating pending coroutines up front.
        for handler in sorted(handlers, key=iscoroutinefunction):
            await invoke(handler, event)
