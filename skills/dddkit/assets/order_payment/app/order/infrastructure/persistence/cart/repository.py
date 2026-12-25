from __future__ import annotations

from datetime import datetime
from typing import Protocol

from typing_extensions import override

from app.order.application import CartReader, Carts
from app.order.domain import CartId, CustomerId, ShoppingCart

from .changes_handler import CartChangesHandler
from .mappers import to_cart
from .records import CartSource, CartWrite


class CartStore(Protocol):
    def current(self, customer_id: str) -> CartSource | None: ...
    def by_id(self, cart_id: str) -> CartSource: ...
    def save(self, cart: CartWrite) -> None: ...


class CartRepository(CartReader, Carts):
    def __init__(self, dao: CartStore, changes_handler: CartChangesHandler) -> None:
        self.dao: CartStore = dao
        self.changes_handler: CartChangesHandler = changes_handler

    @override
    def current(self, customer_id: CustomerId) -> ShoppingCart | None:
        record = self.dao.current(customer_id)
        return to_cart(record) if record is not None else None

    @override
    def by_id(self, cart_id: CartId) -> ShoppingCart:
        return to_cart(self.dao.by_id(cart_id))

    @override
    def save(self, cart: ShoppingCart) -> None:
        events = cart.get_events()
        if cart.modified_at is None and not any(isinstance(event, ShoppingCart.Created) for event in events):
            raise ValueError('Expected creation event for the new cart')
        if cart.modified_at is not None and not events:
            plan = CartWrite.check_version(cart.cart_id, cart.customer_id, cart.modified_at.isoformat())
        else:
            with self.changes_handler as handle_changes:
                plan = handle_changes(cart)
        if cart.modified_at is None:
            initial = {row['product']: row['quantity'] for row in plan.additions}
            if initial != cart.items:
                raise ValueError('Expected creation and item events for the new cart')
        self.dao.save(plan)
        cart.modified_at = datetime.fromisoformat(plan.root['modified_at'])
