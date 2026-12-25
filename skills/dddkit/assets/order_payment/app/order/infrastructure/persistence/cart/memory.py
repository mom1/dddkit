from __future__ import annotations

from copy import deepcopy

from typing_extensions import override

from ..concurrency import Conflict  # noqa: TID252 - stay within the infrastructure layer
from ..memory import MemoryStorage  # noqa: TID252 - stay within the infrastructure layer
from .records import CartRecord, CartWrite, StoredCart
from .repository import CartStore


class InMemoryCartDAO(CartStore):
    def __init__(self, storage: MemoryStorage) -> None:
        self._storage: MemoryStorage = storage

    def _checked_out(self, cart_id: str) -> bool:
        return any(order['cart_id'] == cart_id for order in self._storage.orders.values())

    def _current(self, customer_id: str) -> StoredCart | None:
        for key, cart in self._storage.carts.items():
            if cart['customer_id'] == customer_id and not self._checked_out(key):
                return cart
        return None

    @override
    def current(self, customer_id: str) -> CartRecord | None:
        current = self._current(customer_id)
        return CartRecord(**deepcopy(current), checked_out=False) if current else None

    @override
    def by_id(self, cart_id: str) -> CartRecord:
        stored = self._storage.carts[cart_id]
        return CartRecord(**deepcopy(stored), checked_out=self._checked_out(cart_id))

    @override
    def save(self, cart: CartWrite) -> None:
        cart.validate_owner()
        root = cart.root
        key = root['cart_id']
        current = self._current(root['customer_id'])
        if root['expected'] is None:
            if current or key in self._storage.carts:
                raise Conflict(key)
            items: dict[str, int] = {}
        else:
            if current is None or current['cart_id'] != key or current['modified_at'] != root['expected']:
                raise Conflict(key)
            if not cart.history and not cart.additions and not cart.updates and not cart.removals:
                return
            items = current['items'].copy()
        _apply_items(items, cart)
        self._storage.carts[key] = StoredCart(
            cart_id=key, customer_id=root['customer_id'], modified_at=root['modified_at'], items=items
        )
        self._storage.history.extend(deepcopy(cart.history))


def _apply_items(items: dict[str, int], cart: CartWrite) -> None:
    for row in cart.additions:
        if row['product'] in items:
            raise Conflict(row['cart_id'])
        items[row['product']] = row['quantity']
    for row in cart.updates:
        if row['product'] not in items:
            raise Conflict(row['cart_id'])
        items[row['product']] = row['quantity']
    for removal in cart.removals:
        if items.pop(removal['product'], None) is None:
            raise Conflict(removal['cart_id'])
