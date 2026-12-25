from __future__ import annotations

from dataclasses import dataclass, field

from dddkit.stories import I, Input, Output, Result, Story

from alternatives.draft.order.domain import Order, OrderId, OrderNotFound

from ..repositories import Orders  # noqa: TID252 - stay within the application layer


@dataclass(frozen=True, slots=True)
class ConfirmOrder(Story):
    """Confirm a draft and save the confirmed order."""

    I.load_order
    I.confirm_order
    I.save_order

    @dataclass(kw_only=True, slots=True)
    class State(Output[Order]):
        order_id: Input[OrderId]
        order: Result[Order] = field(init=False, repr=False)

    def load_order(self, state: State) -> None:
        order_id = state.order_id
        order = self.orders.get(order_id)
        if order is None:
            raise OrderNotFound(order_id)
        state.order = order

    def confirm_order(self, state: State) -> None:
        state.order.confirm()

    def save_order(self, state: State) -> None:
        self.orders.save(state.order)

    orders: Orders[Order]
