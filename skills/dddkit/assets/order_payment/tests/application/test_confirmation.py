from __future__ import annotations

import pytest
from dddkit.stories import Call
from pytest_mock import MockerFixture
from typing_extensions import assert_type

from alternatives.draft.order.application import ConfirmOrder, Orders
from alternatives.draft.order.domain import AlreadyConfirmed, EmptyOrder, Order, OrderId, OrderNotFound
from tests.factories import OrderFactory
from tests.orders import add_book, memory_orders


@pytest.fixture
def orders() -> Orders[Order]:
    return memory_orders()


@pytest.fixture
def confirm(orders: Orders[Order]) -> Call[ConfirmOrder]:
    return Call(ConfirmOrder(orders))


@pytest.fixture
def saved_draft(orders: Orders[Order]) -> Order:
    draft = OrderFactory.created(OrderId('draft'))
    add_book(draft)
    orders.save(draft)
    return draft


def test_confirmation_returns_the_saved_pydantic_order(
    saved_draft: Order, orders: Orders[Order], confirm: Call[ConfirmOrder]
) -> None:
    confirmed = confirm(order_id=saved_draft.order_id)

    _ = assert_type(confirmed, Order)
    assert confirmed.confirmed
    saved = orders.get(saved_draft.order_id)
    assert saved is not None
    assert confirmed == saved
    assert saved.lines == saved_draft.lines
    assert not saved.get_events()
    assert not confirmed.get_events()
    assert not saved_draft.confirmed


def test_missing_order_stops_confirmation_before_save(
    orders: Orders[Order], confirm: Call[ConfirmOrder], mocker: MockerFixture
) -> None:
    orders.save(OrderFactory.created(OrderId('existing')))
    save = mocker.spy(type(orders), 'save')
    missing = OrderId('missing')

    with pytest.raises(OrderNotFound, match='Order not found') as error:
        _ = confirm(order_id=missing)

    assert error.value.order_id == missing
    save.assert_not_called()


def test_empty_order_stops_confirmation_before_save(orders: Orders[Order], mocker: MockerFixture) -> None:
    draft = Order.new(OrderId('empty'))
    orders.save(draft)
    save = mocker.spy(type(orders), 'save')
    story = ConfirmOrder(orders)
    state = story.State(order_id=draft.order_id)

    with pytest.raises(EmptyOrder, match='empty order') as error:
        _ = story(state)

    assert error.value.order_id == draft.order_id
    save.assert_not_called()
    assert not state.order.confirmed
    assert not state.order.get_events()
    assert orders.get(draft.order_id) == draft


def test_repeated_confirmation_stops_before_save(
    orders: Orders[Order], confirm: Call[ConfirmOrder], mocker: MockerFixture
) -> None:
    order = OrderFactory.confirmed(OrderId('confirmed'), pending=True)
    orders.save(order)
    save = mocker.spy(type(orders), 'save')

    with pytest.raises(AlreadyConfirmed) as error:
        _ = confirm(order_id=order.order_id)

    assert error.value.order_id == order.order_id
    save.assert_not_called()
    assert orders.get(order.order_id) == order
