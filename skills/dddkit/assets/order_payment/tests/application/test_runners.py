from __future__ import annotations

from asyncio import AbstractEventLoop, CancelledError, get_running_loop
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import pytest
from dddkit.stories import AsyncCall, AwaitCall, Call, I, Story
from pydantic import BaseModel, Field, ValidationError

from alternatives.draft.order.application import ConfirmOrder, Orders
from alternatives.draft.order.domain import Order, OrderId
from tests.orders import add_book, memory_orders


@pytest.fixture
def sync_entry_point() -> Iterator[ThreadPoolExecutor]:
    # asyncio.run clears the thread's current loop; keep it off pytest-asyncio's thread.
    with ThreadPoolExecutor(max_workers=1) as executor:
        yield executor


@dataclass(frozen=True, slots=True)
class Echo(Story):
    I.record

    @dataclass(kw_only=True)
    class State:
        value: object

        @property
        def result(self) -> object:
            return self.value

    def record(self, state: State) -> None:
        self.observed.append(state)

    observed: list[Echo.State]


@dataclass(frozen=True, slots=True)
class ValidatedEcho(Story):
    I.record

    class State(BaseModel):
        value: int = Field(gt=0)

        @property
        def result(self) -> int:
            return self.value

    def record(self, state: State) -> None:
        self.observed.append(state.value)

    observed: list[int]


@dataclass(frozen=True, slots=True)
class LoopProbe(Story):
    I.record

    @dataclass(kw_only=True)
    class State:
        fail: bool = False
        cancel: bool = False

        @property
        def result(self) -> AbstractEventLoop:
            return get_running_loop()

    async def record(self, state: State) -> None:
        self.observed.append(get_running_loop())
        if state.cancel:
            raise CancelledError
        if state.fail:
            raise ValueError('step failed')

    observed: list[AbstractEventLoop]


def test_sync_runner_allocates_state_for_each_call() -> None:
    observed: list[Echo.State] = []
    runner = Call(Echo(observed))

    first = runner(value=1)
    second = runner(value=2)

    assert (first, second) == (1, 2)
    assert observed[0] is not observed[1]


@pytest.mark.parametrize('value', [None, False, 0], ids=['none', 'false', 'zero'])
def test_sync_runner_preserves_falsy_results(value: object) -> None:
    observed: list[Echo.State] = []
    runner = Call(Echo(observed))

    result = runner(value=value)

    assert result is value
    assert len(observed) == 1


def test_sync_runner_rejects_async_steps() -> None:
    observed: list[AbstractEventLoop] = []
    runner = Call(LoopProbe(observed))

    with pytest.raises(TypeError, match='synchronous'):
        _ = runner()

    assert not observed


def test_runner_uses_pydantic_state_validation() -> None:
    observed: list[int] = []
    runner = Call(ValidatedEcho(observed))

    assert runner(value=2) == 2
    assert observed == [2]


def test_state_validation_failure_prevents_story_steps() -> None:
    observed: list[int] = []
    runner = Call(ValidatedEcho(observed))

    with pytest.raises(ValidationError):
        _ = runner(value=0)

    assert not observed


def test_dataclass_state_rejects_unknown_inputs() -> None:
    observed: list[Echo.State] = []
    runner = Call(Echo(observed))

    inputs = {'value': 1, 'unknown': True}
    with pytest.raises(TypeError, match='unexpected keyword'):
        _ = runner(**inputs)

    assert not observed


def test_missing_result_attribute_is_not_silently_none() -> None:
    class MissingResult(Story):
        @dataclass
        class State:
            result: int = field(init=False)

    runner = Call(MissingResult())

    with pytest.raises(AttributeError, match='result'):
        _ = runner()


@pytest.mark.parametrize('runner_type', [Call, AsyncCall])
async def test_blocking_runner_rejects_an_active_loop(runner_type: type[Call[Echo] | AsyncCall[Echo]]) -> None:
    observed: list[Echo.State] = []
    runner = runner_type(Echo(observed))
    loop = get_running_loop()

    with pytest.raises(RuntimeError, match='AwaitCall'):
        _ = runner(value=1)

    assert not observed
    assert get_running_loop() is loop
    assert not loop.is_closed()


def test_sync_async_bridge_closes_its_loop_after_failure(sync_entry_point: ThreadPoolExecutor) -> None:
    observed: list[AbstractEventLoop] = []
    runner = AsyncCall(LoopProbe(observed))

    with pytest.raises(ValueError, match='step failed'):
        _ = sync_entry_point.submit(runner, fail=True).result()

    assert len(observed) == 1
    assert observed[0].is_closed()


def test_sync_async_bridge_can_be_called_again(sync_entry_point: ThreadPoolExecutor) -> None:
    observed: list[AbstractEventLoop] = []
    runner = AsyncCall(LoopProbe(observed))

    first = sync_entry_point.submit(runner, fail=False).result()
    assert len(observed) == 1
    assert first is observed[0]
    assert first.is_closed()

    second = sync_entry_point.submit(runner).result()
    assert len(observed) == 2
    assert second is observed[1]
    assert second is not first
    assert second.is_closed()


def test_sync_async_bridge_closes_its_loop_on_cancellation(sync_entry_point: ThreadPoolExecutor) -> None:
    observed: list[AbstractEventLoop] = []
    runner = AsyncCall(LoopProbe(observed))

    with pytest.raises(CancelledError):
        _ = sync_entry_point.submit(runner, cancel=True).result()

    assert len(observed) == 1
    assert observed[0].is_closed()


async def test_await_runner_preserves_cancellation() -> None:
    observed: list[AbstractEventLoop] = []
    runner = AwaitCall(LoopProbe(observed))

    with pytest.raises(CancelledError):
        _ = await runner(cancel=True)

    assert observed == [get_running_loop()]
    assert not observed[0].is_closed()


async def test_await_runner_allocates_state_for_each_call() -> None:
    observed: list[Echo.State] = []
    runner = AwaitCall(Echo(observed))

    first = await runner(value=1)
    second = await runner(value=2)

    assert (first, second) == (1, 2)
    assert observed[0] is not observed[1]


@pytest.fixture
def cli_orders() -> Orders[Order]:
    return memory_orders()


@pytest.fixture
def saved_cli_draft(cli_orders: Orders[Order]) -> Order:
    order = Order.new(OrderId('cli-order'))
    add_book(order)
    cli_orders.save(order)
    return order


def test_sync_runner_confirms_a_saved_draft(cli_orders: Orders[Order], saved_cli_draft: Order) -> None:
    runner = Call(ConfirmOrder(cli_orders))

    result = runner(order_id=saved_cli_draft.order_id)

    assert isinstance(result, Order)
    assert result.confirmed
    assert cli_orders.get(saved_cli_draft.order_id) == result
