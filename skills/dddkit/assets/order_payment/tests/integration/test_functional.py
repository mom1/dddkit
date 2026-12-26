from __future__ import annotations

from decimal import Decimal
from sqlite3 import IntegrityError

import pytest
from dddkit.pydantic import AggregateEvent, DomainEvent

from alternatives.draft.order.domain import Currency, Order, OrderConfirmed, OrderId, ProductId
from alternatives.draft.order.infrastructure import OrderDAO, to_order
from alternatives.functional import fold, save
from tests.orders import add_book, change_book_quantity


@pytest.fixture
def draft() -> Order:
    order = Order.new(OrderId('order-1'))
    add_book(order)
    return order


def test_fold_keeps_events_and_prepares_final_quantity_and_confirmation(draft: Order) -> None:
    change_book_quantity(draft, 3)
    draft.confirm()
    pending = tuple(draft.get_events())
    draft.lines[ProductId('book')].unit_price = Decimal(1)

    plan = fold(draft)

    assert tuple(draft.get_events()) == pending
    assert plan.create_order
    assert plan.order is not None
    assert plan.order['confirmed']
    assert plan.lines.additions == ({'order_id': 'order-1', 'product_id': 'book', 'quantity': 3, 'price': '62.75'},)
    (fact,) = plan.domain_events
    assert isinstance(fact, OrderConfirmed)
    assert (fact.order_id, fact.amount, fact.currency) == (draft.order_id, Decimal('188.25'), Currency.USD)
    assert fact.occurred_on == pending[-1].occurred_on


def test_unknown_change_preserves_the_whole_batch(draft: Order) -> None:
    draft.add_event(AggregateEvent())
    pending = tuple(draft.get_events())

    with pytest.raises(NotImplementedError):
        fold(draft)

    assert tuple(draft.get_events()) == pending


def test_second_save_only_applies_new_events(dao: OrderDAO, draft: Order) -> None:
    received: list[DomainEvent] = []
    save(draft, dao, received.append)
    change_book_quantity(draft, 4)
    draft.remove_line(ProductId('book'))
    add_book(draft, product='second-book')
    draft.confirm()

    save(draft, dao, received.append)
    save(draft, dao, received.append)

    rows = dao.load(draft.order_id)
    assert rows is not None
    stored = to_order(rows)
    assert stored.confirmed
    assert stored.lines == draft.lines
    assert stored.modified_at == draft.modified_at
    assert not draft.get_events()
    (fact,) = received
    assert isinstance(fact, OrderConfirmed)


def test_cancelled_addition_needs_no_write_or_notification(dao: OrderDAO, draft: Order) -> None:
    received: list[DomainEvent] = []
    save(draft, dao, received.append)
    previous = draft.modified_at
    add_book(draft, product='second-book')
    draft.remove_line(ProductId('second-book'))

    save(draft, dao, received.append)

    assert draft.modified_at == previous
    assert not draft.get_events()
    assert not received


def test_failed_insert_leaves_events_pending_and_publishes_nothing(dao: OrderDAO, draft: Order) -> None:
    received: list[DomainEvent] = []
    save(Order.new(draft.order_id), dao, received.append)
    draft.confirm()
    pending = tuple(draft.get_events())

    with pytest.raises(IntegrityError, match='UNIQUE'):
        save(draft, dao, received.append)

    assert tuple(draft.get_events()) == pending
    assert draft.modified_at is None
    assert not received


def test_delivery_failure_does_not_reopen_committed_changes(dao: OrderDAO, draft: Order) -> None:
    def unavailable(_: DomainEvent) -> None:
        raise ConnectionError

    draft.confirm()
    with pytest.raises(ConnectionError):
        save(draft, dao, unavailable)

    assert not draft.get_events()
    rows = dao.load(draft.order_id)
    assert rows is not None
    assert to_order(rows).confirmed
