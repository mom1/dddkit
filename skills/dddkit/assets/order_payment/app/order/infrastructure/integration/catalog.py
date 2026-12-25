from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from typing_extensions import override

from app.order.application import CartOffers
from app.order.domain import CartOffer, Offer, ProductId, ShoppingCart


@dataclass
class Catalog(CartOffers):
    prices: dict[ProductId, Decimal]
    available: Callable[[ProductId], int]

    def for_items(self, items: dict[ProductId, int]) -> dict[ProductId, Offer]:
        return {
            sku: Offer(price=self.prices[sku], available=self.available(sku)) for sku in items if sku in self.prices
        }

    @override
    async def for_cart(self, cart: ShoppingCart) -> CartOffer:
        return CartOffer.for_cart(cart, self.for_items(cart.items))
