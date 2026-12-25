from __future__ import annotations

from dddkit.pydantic import ValueObject
from pydantic import model_validator
from typing_extensions import Self

from ..identifiers import (  # noqa: TID252 - stay within the domain layer
    CartId,
    CustomerId,
    NonEmptyProductId,
    ProductId,
)
from ..offers import Offer, PositiveQuantity, StockShortfall  # noqa: TID252 - stay within the domain layer
from .aggregate import ShoppingCart


class CartOfferItem(ValueObject):
    product_id: NonEmptyProductId
    requested: PositiveQuantity
    offer: Offer | None

    @property
    def available(self) -> int:
        return self.offer.available if self.offer is not None else 0

    @property
    def sufficient(self) -> bool:
        return self.available >= self.requested

    @property
    def shortfall(self) -> StockShortfall:
        return StockShortfall(requested=self.requested, available=self.available)


class CartOffer(ValueObject):
    cart_id: CartId
    customer_id: CustomerId
    items: tuple[CartOfferItem, ...]

    @classmethod
    def for_cart(cls, cart: ShoppingCart, offers: dict[ProductId, Offer]) -> Self:
        return cls(
            cart_id=cart.cart_id,
            customer_id=cart.customer_id,
            items=tuple(
                CartOfferItem(product_id=product, requested=quantity, offer=offers.get(product))
                for product, quantity in cart.items.items()
            ),
        )

    @model_validator(mode='after')
    def _unique_products(self) -> Self:
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError('Duplicate product in cart offer')
        return self

    def require_match(self, cart: ShoppingCart) -> None:
        requested = {item.product_id: item.requested for item in self.items}
        if self.cart_id != cart.cart_id or self.customer_id != cart.customer_id or requested != cart.items:
            raise ValueError('Offer does not match the submitted cart')

    @property
    def sufficient(self) -> bool:
        return all(item.sufficient for item in self.items)

    @property
    def shortages(self) -> dict[ProductId, StockShortfall]:
        return {item.product_id: item.shortfall for item in self.items if not item.sufficient}
