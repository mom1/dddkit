from __future__ import annotations

from asyncio import AbstractEventLoop, CancelledError, get_running_loop
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from inspect import CORO_CLOSED, getcoroutinestate
from types import CoroutineType, new_class
from typing import Annotated, Generic, TypeVar
from warnings import catch_warnings

import pytest
from pydantic import BaseModel, Field, NegativeInt, PositiveInt, PrivateAttr, ValidationError
from typing_extensions import assert_type, override

from dddkit import stories
from dddkit.stories import AsyncCall, AwaitCall, Call, I, Input, Output, Result, Story


def test_runner_api_is_public() -> None:
    assert {'Call', 'AsyncCall', 'AwaitCall', 'Input', 'Output', 'Result'} <= set(stories.__all__)


@dataclass(frozen=True, slots=True)
class Order:
    number: int


_T = TypeVar('_T')


@dataclass(slots=True)
class Confirmation(Output[_T]):
    value: Result[_T]


class PlaceOrder(Story):
    I.place

    @dataclass(kw_only=True, slots=True)
    class State(Output[Order]):
        number: Input[int]
        order: Result[Order] = field(init=False)

    def place(self, state: State) -> None:
        state.order = Order(state.number)


class ValidateQuantity(Story):
    I.accept

    class State(BaseModel, Output[int]):  # pyright: ignore[reportUnsafeMultipleInheritance] - Output has no init
        quantity: Input[int] = Field(ge=0)
        _accepted: Result[int] = PrivateAttr()

    def accept(self, state: State) -> None:
        state._accepted = state.quantity  # pyright: ignore[reportPrivateUsage] - private Pydantic output


def test_output_reads_the_marked_field() -> None:
    state = PlaceOrder.State(number=42)
    state.order = Order(42)

    assert state.result is state.order


def test_output_reads_inherited_generic_result() -> None:
    @dataclass(slots=True)
    class ConfirmedOrder(Confirmation['Order']):
        pass

    order = Order(42)
    assert assert_type(ConfirmedOrder(order).result, Order) is order


def test_output_uses_specialized_type_for_redeclared_result() -> None:
    @dataclass
    class State(Confirmation[PositiveInt]):
        value: Result[PositiveInt]

    assert State(3).result == 3


def test_output_keeps_specialized_result_in_plain_subclass() -> None:
    class ConfirmedOrder(Confirmation[Order]):
        pass

    class State(ConfirmedOrder):
        pass

    order = Order(42)
    assert State(order).result is order


def test_output_keeps_concrete_result_when_specializing_unrelated_parameter() -> None:
    class WithInput(Confirmation[int], Generic[_T]):
        requested: Input[_T]

    class State(WithInput[str]):
        pass

    assert State(3).result == 3


def test_output_specializes_nested_result_across_generic_bases() -> None:
    class GroupConfirmation(Confirmation[list[_T]]):
        pass

    @dataclass
    class State(GroupConfirmation[Order]):
        value: Result[list[Order]]

    orders = [Order(42)]
    assert State(orders).result is orders


@pytest.mark.parametrize(
    'annotation',
    [
        pytest.param(Result[str], id='type'),
        pytest.param('Result[_T]', id='generic'),
        pytest.param(Result[NegativeInt], id='metadata'),
    ],
)
def test_output_rejects_mismatched_redeclaration_after_specialization(annotation: object) -> None:
    with pytest.raises(TypeError, match=r'value.*does not match Output\[typing\.Annotated\[int,'):
        new_class(
            'State',
            (Confirmation[PositiveInt],),
            exec_body=lambda ns: ns.update(__module__=__name__, __annotations__={'value': annotation}),
        )


def test_output_ignores_metadata_on_the_field_outside_result() -> None:
    @dataclass
    class State(Output[int]):
        value: Annotated[Result[int], 'label']

    assert State(value=3).result == 3


def test_output_reads_annotated_result() -> None:
    @dataclass
    class State(Output[PositiveInt]):
        requested: PositiveInt
        accepted: Result[PositiveInt]

    assert State(requested=5, accepted=3).result == 3


@pytest.mark.parametrize('annotation', [Result[int], Result[NegativeInt]], ids=['missing', 'different'])
def test_output_rejects_mismatched_metadata(annotation: object) -> None:
    with pytest.raises(TypeError, match=r'accepted.*does not match Output'):
        new_class(
            'State', (Output[PositiveInt],), exec_body=lambda ns: ns.update(__annotations__={'accepted': annotation})
        )


def test_state_field_cannot_redirect_result() -> None:
    @dataclass
    class State(Output[int]):
        value: Result[int]
        other: int
        _result_name: str

    state = State(value=42, _result_name='other', other=13)
    assert state.result == 42


def test_output_resolves_quoted_type_at_definition() -> None:
    @dataclass
    class State(Output['Order']):
        order: Result[Order]

    order = Order(42)
    assert State(order).result is order


def test_output_resolves_the_same_class_local_name_as_the_field() -> None:
    class LocalOrder:
        """Only visible to runtime annotation resolution through the State namespace."""

    state = new_class(
        'State',
        (Output['LocalOrder'],),
        exec_body=lambda ns: ns.update(
            LocalOrder=LocalOrder, __annotations__={'order': 'Result[LocalOrder]'}, __module__=__name__
        ),
    )
    assert issubclass(state, Output)


@pytest.mark.parametrize(
    ('base', 'annotation'),
    [
        pytest.param(Output['Order'], Result[Order], id='quoted-output'),
        pytest.param(Output[Order], 'Result[Order]', id='quoted-result'),
    ],
)
def test_module_name_takes_precedence_over_class_name(base: type[Output[Order]], annotation: object) -> None:
    state = new_class(
        'State',
        (base,),
        exec_body=lambda ns: ns.update(Order=int, __annotations__={'order': annotation}, __module__=__name__),
    )
    assert issubclass(state, Output)


def test_mixin_cannot_replace_the_declared_result() -> None:
    class OtherResult:
        @property
        def result(self) -> int:
            return 0

    with pytest.raises(TypeError, match='reserved'):
        new_class(
            'State', (OtherResult, Output[int]), exec_body=lambda ns: ns.update(__annotations__={'n': Result[int]})
        )


@pytest.mark.parametrize(
    ('annotations', 'message'),
    [
        pytest.param({'value': int}, 'exactly one Result', id='missing'),
        pytest.param({'a': Result[int], 'b': Result[int]}, 'exactly one Result', id='ambiguous'),
        pytest.param({'price': Result[str]}, r'price.*str.*int', id='mismatch'),
        pytest.param({'price': Result[PositiveInt]}, r'price.*does not match Output', id='extra-metadata'),
        pytest.param({'price': 'FuturePrice', 'total': Result[int]}, 'FuturePrice', id='unresolved'),
        pytest.param({'result': Result[int]}, 'reserved', id='shadowed'),
    ],
)
def test_invalid_output_fails_at_class_definition(annotations: dict[str, object], message: str) -> None:
    with pytest.raises(TypeError, match=message):
        new_class('State', (Output[int],), exec_body=lambda ns: ns.update(__annotations__=annotations))


def test_unparameterized_output_cannot_declare_a_contract() -> None:
    with pytest.raises(TypeError, match=r'Output\[T\]'):
        type('MissingType', (Output,), {})


class CountItems(Story):
    I.add_item

    @dataclass(kw_only=True)
    class State:
        items: list[str] = field(default_factory=list, init=False)

        @property
        def result(self) -> int:
            return len(self.items)

    def add_item(self, state: State) -> None:
        state.items.append('book')


@dataclass(frozen=True, slots=True)
class RecordLoop(Story):
    I.start
    I.finish

    @dataclass(kw_only=True)
    class State:
        cancel: bool = False
        result: AbstractEventLoop = field(init=False)

    def start(self, state: State) -> None:
        self.started.append(state)

    async def finish(self, state: State) -> None:
        state.result = get_running_loop()
        if state.cancel:
            raise CancelledError

    started: list[State] = field(default_factory=list)


def test_call_returns_the_domain_result() -> None:
    place: Call[PlaceOrder] = Call(PlaceOrder())
    order = place(number=42)
    assert_type(order, Order)
    assert order == Order(42)


def test_call_computes_result_on_fresh_state() -> None:
    count = Call(CountItems())
    assert count() == 1
    assert count() == 1


def test_call_rejects_async_steps_before_the_first_sync_step() -> None:
    story = RecordLoop()
    with pytest.raises(TypeError, match='synchronous'):
        Call(story)()
    assert not story.started


def test_call_rejects_async_callable_before_the_first_sync_step(monkeypatch: pytest.MonkeyPatch) -> None:
    class Finish:
        async def __call__(self, state: RecordLoop.State) -> None:
            state.result = get_running_loop()

    monkeypatch.setattr(RecordLoop, 'finish', Finish())
    story = RecordLoop()
    with pytest.raises(TypeError, match='synchronous'):
        Call(story)()
    assert not story.started


class AsyncCountItems(CountItems):
    @override
    async def __call__(self, state: object) -> None:
        await super().__call__(state)


def test_call_rejects_async_story_override() -> None:
    with catch_warnings(record=True) as warnings, pytest.raises(TypeError, match='synchronous'):
        Call(AsyncCountItems())()
    assert not warnings


def test_call_rejects_and_closes_coroutine_from_sync_story_wrapper() -> None:
    coroutines: list[CoroutineType[object, object, None]] = []

    class WrappedCountItems(AsyncCountItems):
        @override
        def __call__(self, state: object) -> CoroutineType[object, object, None]:
            coroutine = super().__call__(state)
            coroutines.append(coroutine)
            return coroutine

    try:
        with pytest.raises(TypeError, match='synchronous'):
            Call(WrappedCountItems())()
        assert [getcoroutinestate(coroutine) for coroutine in coroutines] == [CORO_CLOSED]
    finally:
        for coroutine in coroutines:
            coroutine.close()


async def test_await_call_validates_pydantic_inputs() -> None:
    validate = AwaitCall(ValidateQuantity())
    accepted = await validate(quantity=0)
    assert_type(accepted, int)
    assert accepted == 0
    with pytest.raises(ValidationError):
        await validate(quantity=-1)


async def test_await_call_keeps_the_callers_loop() -> None:
    record = AwaitCall(RecordLoop())
    assert await record() is get_running_loop()
    with pytest.raises(CancelledError):
        await record(cancel=True)


async def test_blocking_calls_reject_running_loop() -> None:
    with pytest.raises(RuntimeError, match='AwaitCall'):
        Call(PlaceOrder())(number=1)
    with pytest.raises(RuntimeError, match='AwaitCall'):
        AsyncCall(RecordLoop())()


def test_async_call_owns_its_loop() -> None:
    record = AsyncCall(RecordLoop())
    with ThreadPoolExecutor(max_workers=1) as pool:
        loop = pool.submit(record).result()
    assert_type(loop, AbstractEventLoop)
    assert loop.is_closed()


def test_async_call_closes_loop_on_cancellation() -> None:
    story = RecordLoop()
    with ThreadPoolExecutor(max_workers=1) as pool, pytest.raises(CancelledError):
        pool.submit(AsyncCall(story), cancel=True).result()
    assert story.started[0].result.is_closed()
