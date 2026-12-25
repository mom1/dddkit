from __future__ import annotations

from dataclasses import dataclass, field

from dddkit.stories import I, Story

from app.order.domain import Order, OrderId, ProductId

from .ports import Orders


@dataclass(frozen=True, slots=True)
class CompletePicking(Story):
    """Apply the warehouse count and let the order decide whether anything remains."""

    I.load_order
    I.apply_count
    I.save_order

    @dataclass(kw_only=True)
    class State:
        order_id: OrderId
        quantities: dict[ProductId, int]
        result: Order = field(init=False)

    def load_order(self, state: State) -> None:
        state.result = self.orders.by_id(state.order_id)

    def apply_count(self, state: State) -> None:
        order = state.result
        if order.cancelled_at is not None:
            return
        if order.picked_at is not None:
            actual = {sku: qty for sku, qty in order.actual.items() if qty}
            if actual != {sku: qty for sku, qty in state.quantities.items() if qty}:
                raise ValueError('Conflicting picking result')
            return
        order.pick(state.quantities)

    def save_order(self, state: State) -> None:
        self.orders.save(state.result)

    orders: Orders
