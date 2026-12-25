from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from dddkit.dataclasses import AggregateEvent as DataclassEvent, DomainEvent as DataclassFact
from dddkit.pydantic import AggregateEvent, DomainEvent

import alternatives.dataclasses as dc
import alternatives.draft.order.domain as pd
from alternatives.dataclasses import fold as fold_dataclass
from alternatives.draft.order.domain import Currency, Order as MainOrder, ProductId
from alternatives.draft.order.infrastructure import OrderChanges, fold
from tests.orders import Order, add_book, change_book_quantity


def fold_order(order: Order) -> OrderChanges[DomainEvent] | OrderChanges[DataclassFact]:
    return fold(order) if isinstance(order, MainOrder) else fold_dataclass(order)


def test_fold_prepares_an_insert_without_changing_the_order_stamp(order: Order) -> None:
    plan = fold_order(order)

    assert plan.create_order
    assert plan.order is not None
    assert set(plan.order) == {'order_id', 'confirmed', 'modified_at'}
    assert plan.order['order_id'] == order.order_id
    assert not plan.order['confirmed']
    assert datetime.fromisoformat(plan.order['modified_at']).tzinfo == timezone.utc
    assert order.modified_at is None
    assert fold_order(order).order is None


def test_child_only_edit_prepares_a_guarded_root_update(order: Order) -> None:
    order.clear_events()
    previous = datetime(2099, 1, 1, tzinfo=timezone.utc)
    order.modified_at = previous
    add_book(order)

    plan = fold_order(order)

    assert not plan.create_order
    assert plan.order is not None
    assert plan.order.get('expected_modified_at') == previous.isoformat()
    assert datetime.fromisoformat(plan.order['modified_at']) > previous
    assert not plan.order['confirmed']
    assert order.modified_at == previous


def test_fold_separates_new_and_stored_products(order: Order) -> None:
    add_book(order)
    _ = fold_order(order)
    change_book_quantity(order, 3)
    add_book(order, product='second-book')
    change_book_quantity(order, 4)

    lines = fold_order(order).lines

    assert lines.additions == ({'order_id': 'order-1', 'product_id': 'second-book', 'quantity': 2, 'price': '62.75'},)
    assert lines.updates == ({'order_id': 'order-1', 'product_id': 'book', 'quantity': 4, 'price': None},)
    assert not lines.removals


def test_fold_prepares_only_the_keys_for_a_delete(order: Order) -> None:
    add_book(order)
    _ = fold_order(order)
    order.remove_line(ProductId('book'))

    assert fold_order(order).lines.removals == ({'order_id': 'order-1', 'product_id': 'book'},)


def test_fold_consumes_events_and_keeps_the_amount_at_confirmation(order: Order) -> None:
    add_book(order)
    order.confirm()
    order.lines[ProductId('book')].unit_price = Decimal(1)

    changes = fold_order(order)

    assert changes.create_order
    assert changes.order is not None
    assert changes.order['confirmed']
    assert changes.lines.additions == ({'order_id': 'order-1', 'product_id': 'book', 'quantity': 2, 'price': '62.75'},)
    (fact,) = changes.domain_events
    assert isinstance(fact, pd.OrderConfirmed | dc.OrderConfirmed)
    assert (fact.order_id, fact.amount) == ('order-1', Decimal('125.50'))
    assert fact.currency is Currency.USD
    assert not order.get_events()


class ImportedLineAdded(MainOrder.LineAdded):
    """An imported line requires the same write as a manually added line."""


@dataclass(frozen=True, kw_only=True)
class DataclassImportedLineAdded(dc.Order.LineAdded):
    """An imported line requires the same write as a manually added line."""


@pytest.fixture
def imported_order(order: Order) -> Order:
    product = ProductId('book')
    if isinstance(order, MainOrder):
        order.add_event(ImportedLineAdded(product_id=product, quantity=pd.Quantity(value=1), unit_price=Decimal(5)))
    else:
        order.add_event(
            DataclassImportedLineAdded(product_id=product, quantity=dc.Quantity(value=1), unit_price=Decimal(5))
        )
    return order


def test_specialization_can_reuse_the_parent_write(imported_order: Order) -> None:
    plan = fold_order(imported_order)

    assert plan.lines.additions == ({'order_id': 'order-1', 'product_id': 'book', 'quantity': 1, 'price': '5'},)
    assert plan.domain_events == ()
    assert not imported_order.get_events()


@pytest.fixture
def order_with_unknown_change(order: Order) -> Order:
    if isinstance(order, MainOrder):
        order.add_event(AggregateEvent())
    else:
        order.add_event(DataclassEvent())
    return order


def test_unknown_changes_are_not_acknowledged(order_with_unknown_change: Order) -> None:
    pending = tuple(order_with_unknown_change.get_events())

    with pytest.raises(NotImplementedError):
        _ = fold_order(order_with_unknown_change)

    assert tuple(order_with_unknown_change.get_events()) == pending
    assert len(pending) == 2
