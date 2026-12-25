from __future__ import annotations

from dataclasses import dataclass, field

from dddkit.stories import I, Story

from app.order.domain import CancellationReason, Order, OrderId, ProductId

from .ports import Clock, Orders


@dataclass(frozen=True, slots=True)
class ApplyReservation(Story):
    """Apply a reservation reply once.

    A missing reply never invokes this Story.
    """

    I.load_order
    I.apply_reply
    I.save_order

    @dataclass(kw_only=True)
    class State:
        order_id: OrderId
        quantities: dict[ProductId, int] | None
        result: Order = field(init=False)

    def load_order(self, state: State) -> None:
        state.result = self.orders.by_id(state.order_id)

    def apply_reply(self, state: State) -> None:
        order = state.result
        if order.cancelled_at is not None or order.placed_at is not None:
            return  # Late response or retry after the order commit.
        if order.expired(self.clock()):
            order.cancel(CancellationReason.TIMEOUT)
        elif state.quantities is None:
            order.cancel(CancellationReason.FAILED)
        else:
            order.reserve(state.quantities)

    def save_order(self, state: State) -> None:
        self.orders.save(state.result)

    orders: Orders
    clock: Clock
