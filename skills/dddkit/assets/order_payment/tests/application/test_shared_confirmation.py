from __future__ import annotations

import pytest
from dddkit.stories import Call
from pytest_mock import MockerFixture

from alternatives.dataclasses import Order as AlternativeOrder
from alternatives.draft.order.application import Orders
from alternatives.draft.order.domain import AlreadyConfirmed, EmptyOrder, Order as MainOrder, OrderId, OrderNotFound
from alternatives.shared_confirmation import SharedConfirmation
from tests.orders import Order, S, add_book, dataclass_orders, memory_orders


@pytest.fixture
def orders(order: Order) -> Orders[MainOrder] | Orders[AlternativeOrder]:
    return memory_orders() if isinstance(order, MainOrder) else dataclass_orders()


@pytest.fixture
def saved_draft(order: S, orders: Orders[S]) -> S:
    add_book(order)
    orders.save(order)
    return order


@pytest.fixture
def saved_empty_order(order: S, orders: Orders[S]) -> S:
    orders.save(order)
    return order


def test_confirmation_saves_a_detached_order(saved_draft: S, orders: Orders[S]) -> None:
    story = SharedConfirmation(orders)
    state = story.State(order_id=saved_draft.order_id)

    _ = story(state)

    saved = orders.get(saved_draft.order_id)
    assert saved is not None
    assert saved.confirmed
    assert saved.lines == saved_draft.lines
    assert not saved.get_events()
    assert not state.order.get_events()
    assert not saved_draft.confirmed


@pytest.mark.usefixtures('saved_empty_order')
def test_missing_order_stops_before_loading_state(orders: Orders[S], mocker: MockerFixture) -> None:
    save = mocker.spy(type(orders), 'save')
    story = SharedConfirmation(orders)
    state = story.State(order_id=OrderId('missing'))

    with pytest.raises(OrderNotFound) as error:
        _ = story(state)

    assert error.value.order_id == state.order_id
    save.assert_not_called()
    assert not hasattr(state, 'order')


def test_empty_order_is_loaded_but_not_saved(saved_empty_order: S, orders: Orders[S], mocker: MockerFixture) -> None:
    save = mocker.spy(type(orders), 'save')
    story = SharedConfirmation(orders)
    state = story.State(order_id=saved_empty_order.order_id)

    with pytest.raises(EmptyOrder, match='empty order') as error:
        _ = story(state)

    assert error.value.order_id == saved_empty_order.order_id
    save.assert_not_called()
    assert not state.order.confirmed
    assert not state.order.get_events()


def test_shared_runner_preserves_the_model(saved_draft: S, orders: Orders[S]) -> None:
    confirm = Call(SharedConfirmation(orders))

    result = confirm(order_id=saved_draft.order_id)
    saved = orders.get(saved_draft.order_id)

    assert type(result) is type(saved_draft)
    assert result.confirmed
    assert result == saved


def test_shared_runner_rejects_repeated_confirmation(saved_draft: S, orders: Orders[S], mocker: MockerFixture) -> None:
    confirm = Call(SharedConfirmation(orders))
    result = confirm(order_id=saved_draft.order_id)
    save = mocker.spy(type(orders), 'save')

    with pytest.raises(AlreadyConfirmed) as error:
        _ = confirm(order_id=saved_draft.order_id)

    save.assert_not_called()
    assert error.value.order_id == saved_draft.order_id
    assert type(result) is type(saved_draft)
    assert result == orders.get(saved_draft.order_id)
