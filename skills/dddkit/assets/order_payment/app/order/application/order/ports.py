from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from app.order.domain import CartId, CartOffer, Order, OrderId, ShoppingCart

Clock = Callable[[], datetime]


class CartOffers(Protocol):
    async def for_cart(self, cart: ShoppingCart) -> CartOffer: ...


class OrderReader(Protocol):
    def by_id(self, order_id: OrderId) -> Order: ...


class Orders(OrderReader, Protocol):
    def save(self, order: Order) -> None: ...


class NewOrders(Protocol):
    def by_cart(self, cart_id: CartId) -> Order | None: ...
    def create(self, order: Order, cart_stamp: datetime | None) -> None:
        """Insert the order and outbox entry atomically.

        Raise WriteConflict on a rejected precondition.
        """


class OverdueOrders(Protocol):
    def overdue(self, now: datetime) -> list[Order]: ...
    def save(self, order: Order) -> None: ...
