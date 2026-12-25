from __future__ import annotations

from functools import singledispatchmethod

from dddkit.pydantic import AggregateEvent, ChangesHandler
from typing_extensions import override

from app.order.domain import ProductId, ShoppingCart

from ..concurrency import stamp  # noqa: TID252 - stay within the infrastructure layer
from .records import CartChange, CartWrite, HistoryRow, ItemKey, ItemRow


class CartChangesHandler(ChangesHandler[ShoppingCart, CartWrite]):
    result_type: type[CartWrite] = CartWrite

    def __init__(self) -> None:
        self._root: CartChange | None = None
        self.history: list[HistoryRow] = []
        self.original: dict[ProductId, int | None] = {}
        self.final: dict[ProductId, int | None] = {}
        super().__init__()

    @override
    def _clear_state(self) -> None:
        self._root = None
        self.history = []
        self.original = {}
        self.final = {}

    @property
    def root(self) -> CartChange:
        if self._root is None:
            raise ValueError('Expected a cart event')
        expected = self._root['expected']
        if expected is not None and self.original == self.final:
            return {**self._root, 'modified_at': expected}
        return self._root

    @property
    def additions(self) -> list[ItemRow]:
        cart_id = self.root['cart_id']
        return [
            ItemRow(cart_id=cart_id, product=product, quantity=count)
            for product, count in self.final.items()
            if count is not None and self.original[product] is None
        ]

    @property
    def updates(self) -> list[ItemRow]:
        cart_id = self.root['cart_id']
        return [
            ItemRow(cart_id=cart_id, product=product, quantity=count)
            for product, count in self.final.items()
            if count is not None and self.original[product] not in (None, count)
        ]

    @property
    def removals(self) -> list[ItemKey]:
        cart_id = self.root['cart_id']
        return [
            ItemKey(cart_id=cart_id, product=product)
            for product, count in self.final.items()
            if count is None and self.original[product] is not None
        ]

    @singledispatchmethod
    @override
    def handle_changes(self, event: AggregateEvent, cart: ShoppingCart) -> None:
        raise NotImplementedError(f'Unmapped cart event: {type(event).__name__}')

    @handle_changes.register(ShoppingCart.Created)
    def created(self, event: ShoppingCart.Created, cart: ShoppingCart) -> None:
        self._record(event, cart)

    @handle_changes.register(ShoppingCart.ItemsSet)
    def items_set(self, event: ShoppingCart.ItemsSet, cart: ShoppingCart) -> None:
        self._record(event, cart)
        for product, count in event.items.items():
            _ = self.original.setdefault(product, event.previous.get(product))
            self.final[product] = count

    @handle_changes.register(ShoppingCart.ItemRemoved)
    def item_removed(self, event: ShoppingCart.ItemRemoved, cart: ShoppingCart) -> None:
        self._record(event, cart)
        _ = self.original.setdefault(event.product, event.previous)
        self.final[event.product] = None

    def _record(
        self, event: ShoppingCart.Created | ShoppingCart.ItemsSet | ShoppingCart.ItemRemoved, cart: ShoppingCart
    ) -> None:
        if event.cart_id != cart.cart_id:
            raise ValueError('Mismatched cart_id in cart event')
        if self._root is None:
            modified_at, expected = stamp(cart.modified_at)
            self._root = CartChange(
                cart_id=cart.cart_id, customer_id=cart.customer_id, modified_at=modified_at, expected=expected
            )
        self.history.append(
            {'cart_id': event.cart_id, 'kind': type(event).__name__, 'payload': event.model_dump_json()}
        )
