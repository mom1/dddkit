from __future__ import annotations

from dataclasses import dataclass, field

from dddkit.stories import AwaitCall, I, Story

from app.order.domain import CartId, CartOffer, CustomerId, Order, ShoppingCart

from ..cart.ports import CartReader  # noqa: TID252 - stay within the application layer
from ..ports import WriteConflict  # noqa: TID252 - stay within the application layer
from .ports import CartOffers, NewOrders


class CartChanged(RuntimeError):
    """The submitted cart must be rechecked before an order can be accepted."""


@dataclass(frozen=True, slots=True)
class Checkout(Story):
    """Retry the original cart once if the attempt lost a race before commit."""

    I.submit_cart
    I.retry_if_cart_changed

    @dataclass(kw_only=True)
    class State:
        customer_id: CustomerId
        cart_id: CartId
        cart_changed: bool = field(init=False, default=False)
        result: Order = field(init=False)

    async def submit_cart(self, state: State) -> None:
        try:
            state.result = await self.attempt(customer_id=state.customer_id, cart_id=state.cart_id)
        except CartChanged:
            state.cart_changed = True

    async def retry_if_cart_changed(self, state: State) -> None:
        if state.cart_changed:
            state.result = await self.attempt(customer_id=state.customer_id, cart_id=state.cart_id)

    attempt: AwaitCall[CheckoutAttempt]


@dataclass(frozen=True, slots=True)
class CheckoutAttempt(Story):
    """Accept one submission.

    Only Inventory can make placement successful.
    """

    I.load_cart
    I.get_cart_offer
    I.recheck_cart_on_shortage
    I.create_order
    I.save_order

    @dataclass(kw_only=True)
    class State:
        customer_id: CustomerId
        cart_id: CartId
        cart: ShoppingCart = field(init=False)
        offer: CartOffer = field(init=False)
        result: Order = field(init=False)

    def load_cart(self, state: State) -> None:
        cart_id = state.cart_id
        state.cart = self.carts.by_id(cart_id)
        if state.cart.customer_id != state.customer_id:
            raise PermissionError('Not your cart')
        self._check_submission(cart_id)

    def _check_submission(self, cart_id: CartId) -> None:
        previous = self.orders.by_cart(cart_id)
        if previous is not None:
            reject_duplicate(previous)

    async def get_cart_offer(self, state: State) -> None:
        cart = state.cart
        offer = await self.offers.for_cart(cart)
        offer.require_match(cart)
        state.offer = offer

    def recheck_cart_on_shortage(self, state: State) -> None:
        if state.offer.sufficient:
            return
        cart_id = state.cart_id
        current = self.carts.by_id(cart_id)
        # Checkout changes the order, not the cart stamp. Look up the order after rereading the cart.
        self._check_submission(cart_id)
        if current.modified_at != state.cart.modified_at:
            raise CartChanged(cart_id)

    def create_order(self, state: State) -> None:
        state.result = Order.create(state.offer)

    def save_order(self, state: State) -> None:
        try:
            self.orders.create(state.result, state.cart.modified_at)
        except WriteConflict as error:
            raise CartChanged(state.cart_id) from error

    carts: CartReader
    orders: NewOrders
    offers: CartOffers


def reject_duplicate(order: Order) -> None:
    if order.cancelled_at is not None:
        raise ValueError(f'Order cancelled: {order.cancellation_reason}. Repeat from history')
    if order.placed_at is not None:
        raise ValueError('Order already placed')
    raise ValueError('Order is processing')
