from __future__ import annotations

from dataclasses import dataclass, field
from functools import singledispatch

from dddkit.pydantic import AggregateEvent, DomainEvent

from alternatives.draft.order.domain import Order, OrderConfirmed
from alternatives.draft.order.infrastructure import LineChanges, OrderChanges, order_params


@dataclass(slots=True)
class OrderState:
    created: bool = False
    confirmed: bool = False
    lines: LineChanges = field(default_factory=LineChanges)
    notifications: list[DomainEvent] = field(default_factory=list)


@singledispatch
def handle(event: AggregateEvent, order: Order, state: OrderState) -> None:
    raise NotImplementedError(f'Unhandled change: {event!r}')


@handle.register(Order.Created)
def create(event: Order.Created, order: Order, state: OrderState) -> None:
    state.created = True


@handle.register(Order.LineAdded)
def add_line(event: Order.LineAdded, order: Order, state: OrderState) -> None:
    state.lines.add(order.order_id, event.product_id, event.quantity.value, str(event.unit_price))


@handle.register(Order.LineRemoved)
def remove_line(event: Order.LineRemoved, order: Order, state: OrderState) -> None:
    state.lines.remove(order.order_id, event.product_id)


@handle.register(Order.LineQuantityChanged)
def change_quantity(event: Order.LineQuantityChanged, order: Order, state: OrderState) -> None:
    state.lines.change_quantity(order.order_id, event.product_id, event.quantity.value)


@handle.register(Order.Confirmed)
def confirm(event: Order.Confirmed, order: Order, state: OrderState) -> None:
    state.confirmed = True
    state.notifications.append(
        OrderConfirmed(
            order_id=event.order_id, amount=event.amount, currency=event.currency, occurred_on=event.occurred_on
        )
    )


def fold(order: Order) -> OrderChanges[DomainEvent]:
    state = OrderState()
    for event in order.get_events():
        handle(event, order, state)

    lines = state.lines.snapshot()
    params = None
    if state.created or state.confirmed or lines:
        params = order_params(order, create=state.created, confirmed=state.confirmed)
    return OrderChanges(state.created, lines, params, tuple(state.notifications))
