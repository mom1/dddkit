from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import wraps
from typing import ParamSpec

import pytest

from dddkit.stories import Call, I, Story

P = ParamSpec('P')


def trace(step: Callable[P, Awaitable[None]]) -> Callable[P, Awaitable[None]]:
    @wraps(step)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> Awaitable[None]:
        return step(*args, **kwargs)

    return wrapper


@dataclass(frozen=True, slots=True)
class ConfirmOrder(Story):
    I.save
    I.notify

    @dataclass
    class State:
        result: list[str] = field(default_factory=list)

    @trace
    async def save(self, state: State) -> None:
        state.result.append('saved')

    def notify(self, state: State) -> None:
        state.result.append('notified')


@pytest.fixture(params=[False, True], ids=['plain', 'hooks'])
def confirmation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> ConfirmOrder:
    if request.param:
        monkeypatch.setitem(ConfirmOrder.__step_hooks__, 'after', [])
        ConfirmOrder.register_hook('after', lambda _context, _step: None)
    return ConfirmOrder()


async def test_decorated_save_completes_before_notification(confirmation: ConfirmOrder) -> None:
    state = confirmation.State()
    await confirmation(state)
    assert state.result == ['saved', 'notified']


def test_sync_story_stops_at_decorated_async_step(confirmation: ConfirmOrder) -> None:
    state = confirmation.State()
    with pytest.raises(TypeError, match='synchronous'):
        confirmation(state)
    assert not state.result


def test_call_rejects_decorated_async_step() -> None:
    with pytest.raises(TypeError, match='synchronous'):
        Call(ConfirmOrder())()
