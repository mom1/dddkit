from __future__ import annotations

from dddkit.pydantic import Aggregate, AggregateEvent
from pydantic import AwareDatetime, Field, TypeAdapter

from ..identifiers import (  # noqa: TID252 - stay within the domain layer
    CartId,
    CustomerId,
    NonEmptyProductId,
    ProductId,
    new_cart_id,
)
from ..offers import Offer, PositiveQuantity  # noqa: TID252 - stay within the domain layer
from .adjustment import Adjustment, AdjustmentReason

_requested_items = TypeAdapter(dict[NonEmptyProductId, PositiveQuantity])


class ShoppingCart(Aggregate):
    cart_id: CartId
    customer_id: CustomerId
    checked_out: bool = False
    modified_at: AwareDatetime | None = None
    items: dict[NonEmptyProductId, PositiveQuantity] = Field(default_factory=dict)

    class Created(AggregateEvent):
        cart_id: CartId = Field(default_factory=new_cart_id)

    class ItemsSet(AggregateEvent):
        cart_id: CartId
        items: dict[ProductId, int]
        previous: dict[ProductId, int] = Field(default_factory=dict)

    class ItemRemoved(AggregateEvent):
        cart_id: CartId
        product: ProductId
        previous: int

    @classmethod
    def new(cls, customer_id: CustomerId) -> ShoppingCart:
        created = cls.Created()
        cart = cls(cart_id=created.cart_id, customer_id=customer_id)
        cart.add_event(created)
        return cart

    def add(self, requested: dict[ProductId, int], offers: dict[ProductId, Offer]) -> dict[ProductId, Adjustment]:
        self._require_open()
        adjustments: dict[ProductId, Adjustment] = {}
        changes: dict[ProductId, int] = {}
        for product, quantity in _requested_items.validate_python(requested).items():
            offer = offers.get(product)
            if offer is None or offer.available == 0:
                reason = AdjustmentReason.DISCONTINUED if offer is None else AdjustmentReason.SOLD_OUT
                adjustments[product] = Adjustment(reason=reason, requested=quantity, accepted=0)
                continue
            accepted = min(quantity, offer.available)
            if accepted != quantity:
                adjustments[product] = Adjustment(
                    reason=AdjustmentReason.QUANTITY_REDUCED, requested=quantity, accepted=accepted
                )
            if self.items.get(product) != accepted:
                changes[product] = accepted
        if changes:
            previous = {product: self.items[product] for product in changes if product in self.items}
            self.items.update(changes)
            self.add_event(self.ItemsSet(cart_id=self.cart_id, items=changes, previous=previous))
        return adjustments

    def remove(self, product: ProductId) -> None:
        self._require_open()
        previous = self.items.pop(product, None)
        if previous is not None:
            self.add_event(self.ItemRemoved(cart_id=self.cart_id, product=product, previous=previous))

    def _require_open(self) -> None:
        if self.checked_out:
            raise ValueError('Cart is closed')
