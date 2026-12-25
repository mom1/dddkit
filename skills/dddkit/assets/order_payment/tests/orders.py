from __future__ import annotations

from decimal import Decimal
from sqlite3 import Row
from typing import Protocol, TypeVar

from dddkit.dataclasses import DomainEvent as DataclassEvent, EventBroker as DataclassBroker
from dddkit.pydantic import DomainEvent, EventBroker

import alternatives.dataclasses as dc
import alternatives.draft.order.domain as pd
from alternatives.draft.order.domain import OrderId, ProductId
from alternatives.draft.order.infrastructure import InMemoryOrderDAO, MemoryOrder, OrderRepository, fold, to_order

Order = pd.Order | dc.Order
BOOK_PRICE = Decimal('62.75')


def ignore_confirmation(_event: pd.OrderConfirmed | dc.OrderConfirmed) -> None:
    """Story tests that do not observe delivery still need a subscriber."""


def memory_orders(broker: EventBroker | None = None) -> OrderRepository[pd.Order, DomainEvent, MemoryOrder]:
    if broker is None:
        broker = EventBroker()
        _ = broker.instance(pd.OrderConfirmed)(ignore_confirmation)
    return OrderRepository(InMemoryOrderDAO(), to_order, fold, broker.publish)


def dataclass_orders(broker: DataclassBroker | None = None) -> OrderRepository[dc.Order, DataclassEvent, MemoryOrder]:
    if broker is None:
        broker = DataclassBroker()
        _ = broker.instance(dc.OrderConfirmed)(ignore_confirmation)
    return OrderRepository(InMemoryOrderDAO(), dc.to_order, dc.fold, broker.publish)


def add_book(order: Order, count: int = 2, *, product: str = 'book', price: Decimal = BOOK_PRICE) -> None:
    if isinstance(order, pd.Order):
        order.add_line(ProductId(product), pd.Quantity(value=count), price)
    else:
        order.add_line(ProductId(product), dc.Quantity(value=count), price)


def restore_order(order: Order, *, confirmed: bool) -> Order:
    if isinstance(order, pd.Order):
        return pd.Order(order_id=order.order_id, lines=order.lines, confirmed=confirmed)
    return dc.Order(order_id=order.order_id, lines=order.lines, confirmed=confirmed)


def overwrite_book_line(order: Order, *, count: int, price: Decimal) -> None:
    """Mutate the live line directly to check whether recorded events share it."""
    product = ProductId('book')
    order.lines[product].unit_price = price
    if isinstance(order, pd.Order):
        order.lines[product].quantity = pd.Quantity(value=count)
    else:
        order.lines[product].quantity = dc.Quantity(value=count)


def change_book_quantity(order: Order, count: int) -> None:
    if isinstance(order, pd.Order):
        order.change_quantity(ProductId('book'), pd.Quantity(value=count))
    else:
        order.change_quantity(ProductId('book'), dc.Quantity(value=count))


S = TypeVar('S', pd.Order, dc.Order)
E = TypeVar('E', DomainEvent, DataclassEvent)
SqliteOrders = OrderRepository[S, E, list[Row]]
Repository = SqliteOrders[S, E] | OrderRepository[S, E, MemoryOrder]


class ConfirmOrderCall(Protocol):
    def __call__(self, *, order_id: OrderId) -> Order: ...
