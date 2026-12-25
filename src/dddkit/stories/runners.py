from __future__ import annotations

from abc import ABCMeta, abstractmethod
from asyncio import get_running_loop, run
from collections.abc import Awaitable, Callable
from inspect import iscoroutinefunction
from typing import Generic, ParamSpec, Protocol, TypeVar

from dddkit._dispatch import is_async_callable, require_sync
from dddkit.stories.story import Steps

_ST_co = TypeVar('_ST_co', covariant=True)
_P = ParamSpec('_P')
_R_co = TypeVar('_R_co', covariant=True)


class _State(Protocol[_R_co], metaclass=ABCMeta):
    @property
    @abstractmethod
    def result(self) -> _R_co: ...


class _WithState(Protocol[_P, _R_co], metaclass=ABCMeta):
    @property
    @abstractmethod
    def I(self) -> Steps: ...  # noqa: E743, N802 - Story step recorder

    # Specializing self on this protocol keeps the concrete Story as the sole DI key parameter.
    @property
    @abstractmethod
    def State(self) -> Callable[_P, _State[_R_co]]: ...  # noqa: N802 - nested Story class

    @abstractmethod
    def __call__(self, state: object, /) -> Awaitable[None]: ...


def _require_sync_caller() -> None:
    try:
        _ = get_running_loop()
    except RuntimeError:
        return
    raise RuntimeError('Use AwaitCall inside a running event loop')


class _Runner(Generic[_ST_co]):
    __slots__: tuple[str, ...] = ('_story',)

    def __init__(self, story: _ST_co) -> None:
        self._story: _ST_co = story


class Call(_Runner[_ST_co]):
    """Run synchronous steps without an event loop."""

    __slots__: tuple[str, ...] = ()

    def __call__(self: Call[_WithState[_P, _R_co]], /, *args: _P.args, **kwargs: _P.kwargs) -> _R_co:
        _require_sync_caller()
        story = self._story
        if iscoroutinefunction(type(story).__call__):
            raise TypeError('Call requires a synchronous Story __call__')
        if any(is_async_callable(getattr(story, step)) for step in story.I.__steps__):
            raise TypeError('Call requires synchronous Story steps')
        state = story.State(*args, **kwargs)
        require_sync(story(state))
        return state.result


class AwaitCall(_Runner[_ST_co]):
    """Run a Story in the caller's event loop."""

    __slots__: tuple[str, ...] = ()

    async def __call__(self: AwaitCall[_WithState[_P, _R_co]], /, *args: _P.args, **kwargs: _P.kwargs) -> _R_co:
        state = self._story.State(*args, **kwargs)
        await self._story(state)
        return state.result


class AsyncCall(_Runner[_ST_co]):
    """Run a Story in a fresh event loop from synchronous code."""

    __slots__: tuple[str, ...] = ()

    def __call__(self: AsyncCall[_WithState[_P, _R_co]], /, *args: _P.args, **kwargs: _P.kwargs) -> _R_co:
        _require_sync_caller()
        return run(AwaitCall(self._story)(*args, **kwargs))
