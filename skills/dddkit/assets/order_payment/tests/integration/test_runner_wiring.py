from __future__ import annotations

from asyncio import CancelledError
from collections.abc import Iterator
from typing import Protocol

import pytest
from dddkit.stories import Call
from dishka import AnyOf, Container, Provider, Scope
from typing_extensions import assert_type, override

from alternatives.dataclasses import Order as AlternativeOrder
from alternatives.draft.containers import build_container
from alternatives.draft.order.application import ConfirmOrder, Orders
from alternatives.draft.order.domain import Order, OrderId
from alternatives.shared_confirmation import SharedConfirmation
from tests.orders import add_book, dataclass_orders, memory_orders


class ConfirmPort(Protocol):
    def __call__(self, *, order_id: OrderId) -> Order: ...


def confirmation(story: ConfirmOrder) -> Call[ConfirmOrder]:
    return Call(story)


def alternative_story(orders: Orders[AlternativeOrder]) -> SharedConfirmation[AlternativeOrder]:
    return SharedConfirmation(orders)


@pytest.fixture
def dual_container() -> Iterator[Container]:
    provider = Provider(scope=Scope.REQUEST)
    _ = provider.provide(confirmation, provides=AnyOf[Call[ConfirmOrder], ConfirmPort])
    _ = provider.from_context(Orders[AlternativeOrder])
    _ = provider.provide(alternative_story)
    container = build_container(provider)
    try:
        yield container
    finally:
        container.close()


def test_concrete_port_leaves_the_other_runner_generic(dual_container: Container) -> None:
    orders = memory_orders()
    others = dataclass_orders()
    key = OrderId('same-id')
    draft = Order.new(key)
    other = AlternativeOrder.new(key)
    add_book(draft, 2)
    add_book(other, 3)
    orders.save(draft)
    others.save(other)

    with dual_container(context={Orders[Order]: orders, Orders[AlternativeOrder]: others}) as scope:
        port = scope.get(ConfirmPort)
        typed = scope.get(Call[ConfirmOrder])
        generic = scope.get(Call[SharedConfirmation[AlternativeOrder]])
        assert port is typed
        first = port(order_id=key)
        second = generic(order_id=key)
        _ = assert_type(first, Order)
        _ = assert_type(second, AlternativeOrder)
        assert first.confirmed
        assert first == orders.get(key)
        assert second.confirmed
        assert second == others.get(key)


class InterruptedOrders(Orders[Order]):
    @override
    def get(self, aggregate_id: OrderId) -> Order | None:
        raise CancelledError

    @override
    def save(self, aggregate: Order) -> None:
        raise AssertionError('Cancelled load must stop before saving')


@pytest.fixture
def released() -> list[Orders[Order]]:
    return []


@pytest.fixture
def interrupted_container(released: list[Orders[Order]]) -> Iterator[Container]:
    def repository() -> Iterator[Orders[Order]]:
        orders = InterruptedOrders()
        try:
            yield orders
        finally:
            released.append(orders)

    provider = Provider(scope=Scope.REQUEST)
    _ = provider.provide(repository, override=True)
    container = build_container(provider)
    try:
        yield container
    finally:
        container.close()


def confirm_in_request_scope(container: Container) -> None:
    with container() as scope:
        confirm = scope.get(Call[ConfirmOrder])
        _ = confirm(order_id=OrderId('cancelled'))


def test_cancelled_confirmation_releases_the_request_repository(
    interrupted_container: Container, released: list[Orders[Order]]
) -> None:
    with pytest.raises(CancelledError):
        confirm_in_request_scope(interrupted_container)

    assert len(released) == 1
