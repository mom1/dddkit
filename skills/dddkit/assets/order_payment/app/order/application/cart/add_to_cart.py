from __future__ import annotations

from dataclasses import dataclass, field

from dddkit.stories import I, Story

from app.order.domain import Adjustment, CustomerId, ProductId, ShoppingCart

from ..ports import Offers  # noqa: TID252 - stay within the application layer
from .ports import Carts


@dataclass(frozen=True, slots=True)
class CartUpdate:
    cart: ShoppingCart
    adjustments: dict[ProductId, Adjustment]


@dataclass(frozen=True, slots=True)
class AddToCart(Story):
    """Set requested quantities against current offers without claiming stock."""

    I.load_cart
    I.apply_offers
    I.save_cart

    @dataclass(kw_only=True)
    class State:
        customer_id: CustomerId
        requested: dict[ProductId, int]
        cart: ShoppingCart = field(init=False)
        result: CartUpdate = field(init=False)

    def load_cart(self, state: State) -> None:
        customer_id = state.customer_id
        state.cart = self.carts.current(customer_id) or ShoppingCart.new(customer_id)

    def apply_offers(self, state: State) -> None:
        cart, requested = state.cart, state.requested

        adjustments = cart.add(requested, self.offers(requested))
        state.result = CartUpdate(cart, adjustments)

    def save_cart(self, state: State) -> None:
        self.carts.save(state.cart)

    carts: Carts
    offers: Offers
