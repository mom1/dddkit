from __future__ import annotations

from typing import Protocol

from app.order.domain import CartId, CustomerId, ShoppingCart


class CartReader(Protocol):
    def by_id(self, cart_id: CartId) -> ShoppingCart: ...


class Carts(Protocol):
    def current(self, customer_id: CustomerId) -> ShoppingCart | None: ...
    def save(self, cart: ShoppingCart) -> None: ...
