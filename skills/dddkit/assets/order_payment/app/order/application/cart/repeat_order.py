from __future__ import annotations

from dataclasses import dataclass, field

from dddkit.stories import AwaitCall, I, Story

from app.order.domain import CustomerId, OrderId, ProductId

from ..order.ports import OrderReader  # noqa: TID252 - stay within the application layer
from .add_to_cart import AddToCart, CartUpdate


@dataclass(frozen=True, slots=True)
class RepeatOrder(Story):
    """Restore the original request to today's cart, not a copy of the fulfillment."""

    I.load_request
    I.update_cart

    @dataclass(kw_only=True)
    class State:
        customer_id: CustomerId
        order_id: OrderId
        requested: dict[ProductId, int] = field(init=False)
        result: CartUpdate = field(init=False)

    def load_request(self, state: State) -> None:
        order = self.orders.by_id(state.order_id)
        if order.customer_id != state.customer_id:
            raise PermissionError('Not your order')
        state.requested = order.requested

    async def update_cart(self, state: State) -> None:
        state.result = await self.add(customer_id=state.customer_id, requested=state.requested)

    orders: OrderReader
    add: AwaitCall[AddToCart]
