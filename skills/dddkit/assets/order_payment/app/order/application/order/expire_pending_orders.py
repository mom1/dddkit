from __future__ import annotations

from dataclasses import dataclass, field

from dddkit.stories import I, Story

from app.order.domain import CancellationReason, Order

from .ports import Clock, OverdueOrders


@dataclass(frozen=True, slots=True)
class ExpirePendingOrders(Story):
    """Cancel orders still awaiting reservation at the deadline."""

    I.find_overdue_orders
    I.cancel_orders

    @dataclass(kw_only=True)
    class State:
        overdue: list[Order] = field(init=False)
        result: None = field(init=False, default=None)

    def find_overdue_orders(self, state: State) -> None:
        state.overdue = self.orders.overdue(self.clock())

    def cancel_orders(self, state: State) -> None:
        for order in state.overdue:
            order.cancel(CancellationReason.TIMEOUT)
            self.orders.save(order)

    orders: OverdueOrders
    clock: Clock
