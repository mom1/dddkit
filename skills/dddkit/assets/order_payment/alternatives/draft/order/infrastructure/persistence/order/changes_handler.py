from __future__ import annotations

from datetime import datetime
from functools import singledispatchmethod
from typing import TYPE_CHECKING, Generic, TypedDict, TypeVar

from dddkit.pydantic import AggregateEvent, ChangesHandler, DomainEvent
from typing_extensions import NotRequired, override

from alternatives.draft.order.application import Snapshot
from alternatives.draft.order.domain import Order, OrderConfirmed

from .line_changes import LineChanges, LineWrites
from .timestamps import next_modified_at

if TYPE_CHECKING:
    from typing import NamedTuple
else:
    from typing_extensions import NamedTuple  # Generic NamedTuple support on Python 3.10.

E = TypeVar('E')


class OrderParams(TypedDict):
    order_id: str
    confirmed: bool
    modified_at: str
    expected_modified_at: NotRequired[str | None]


def order_params(aggregate: Snapshot, *, create: bool, confirmed: bool) -> OrderParams:
    previous = aggregate.modified_at
    params: OrderParams = {
        'order_id': aggregate.order_id,
        'confirmed': confirmed,
        'modified_at': next_modified_at(previous).isoformat(),
    }
    if not create:
        params['expected_modified_at'] = previous.isoformat() if previous is not None else None
    return params


def delete_params(order_id: str, expected: datetime) -> dict[str, str]:
    return {'order_id': order_id, 'expected_modified_at': expected.isoformat()}


class OrderChanges(NamedTuple, Generic[E]):
    create_order: bool
    lines: LineWrites
    order: OrderParams | None
    domain_events: tuple[E, ...]


class OrderChangesHandler(ChangesHandler[Order, OrderChanges[DomainEvent]]):
    result_type: type[OrderChanges[DomainEvent]] = OrderChanges
    create_order: bool = False
    order: OrderParams | None = None
    _confirmed: bool = False

    def __init__(self) -> None:
        self._domain_events: list[DomainEvent] = []
        self._lines: LineChanges = LineChanges()
        super().__init__()

    @override
    def __call__(self, aggregate: Order) -> OrderChanges[DomainEvent]:
        plan = super().__call__(aggregate)
        if not (plan.create_order or self._confirmed or plan.lines):
            return plan
        params = order_params(aggregate, create=plan.create_order, confirmed=self._confirmed)
        return plan._replace(order=params)

    @property
    def lines(self) -> LineWrites:
        return self._lines.snapshot()

    @property
    def domain_events(self) -> tuple[DomainEvent, ...]:
        return tuple(self._domain_events)

    @override
    def _clear_state(self) -> None:
        self.create_order = False
        self._confirmed = False
        self._lines = LineChanges()
        self._domain_events.clear()

    @singledispatchmethod
    @override
    def handle_changes(self, event: AggregateEvent, _: Order) -> None:
        raise NotImplementedError(f'Unhandled change: {event!r}')

    @handle_changes.register(Order.Created)
    def create(self, _event: Order.Created, _: Order) -> None:
        self.create_order = True

    @handle_changes.register(Order.LineAdded)
    def add_line(self, event: Order.LineAdded, order: Order) -> None:
        self._lines.add(order.order_id, event.product_id, event.quantity.value, str(event.unit_price))

    @handle_changes.register(Order.LineRemoved)
    def remove_line(self, event: Order.LineRemoved, order: Order) -> None:
        self._lines.remove(order.order_id, event.product_id)

    @handle_changes.register(Order.LineQuantityChanged)
    def change_quantity(self, event: Order.LineQuantityChanged, order: Order) -> None:
        self._lines.change_quantity(order.order_id, event.product_id, event.quantity.value)

    @handle_changes.register(Order.Confirmed)
    def confirm(self, event: Order.Confirmed, _: Order) -> None:
        self._confirmed = True
        self._domain_events.append(
            OrderConfirmed(
                order_id=event.order_id, amount=event.amount, currency=event.currency, occurred_on=event.occurred_on
            )
        )


def fold(order: Order) -> OrderChanges[DomainEvent]:
    with OrderChangesHandler() as handler:
        return handler(order)
