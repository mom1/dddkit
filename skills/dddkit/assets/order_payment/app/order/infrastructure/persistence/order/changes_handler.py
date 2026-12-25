from __future__ import annotations

from functools import singledispatchmethod

from dddkit.pydantic import AggregateEvent, ChangesHandler
from typing_extensions import override

from app.order.domain import Order, OrderCancelled, OrderCreated, OrderDomainEvent, OrderPicked, OrderPlaced, ProductId

from ..concurrency import stamp  # noqa: TID252 - stay within the infrastructure layer
from .records import LineRow, OrderChange, OrderWrite, OutboxRow, QuantityChange

# These codes also identify acknowledged transitions. Keep them stable across Python renames.
EVENT_KINDS: dict[type[OrderDomainEvent], str] = {
    OrderCreated: 'OrderCreated',
    OrderPlaced: 'OrderPlaced',
    OrderPicked: 'OrderPicked',
    OrderCancelled: 'OrderCancelled',
}


class OrderChangesHandler(ChangesHandler[Order, OrderWrite]):
    result_type: type[OrderWrite] = OrderWrite

    def __init__(self) -> None:
        self._root: OrderChange | None = None
        self.additions: list[LineRow] = []
        self.outbox: list[OutboxRow] = []
        self.quantities: dict[ProductId, int] = {}
        super().__init__()

    @override
    def _clear_state(self) -> None:
        self._root = None
        self.additions = []
        self.outbox = []
        self.quantities = {}

    @property
    def root(self) -> OrderChange:
        if self._root is None:
            raise ValueError('Expected an order event; a new order requires a creation event')
        return self._root

    @property
    def updates(self) -> list[QuantityChange]:
        return [
            QuantityChange(order_id=self.root['order_id'], product=product, quantity=count)
            for product, count in self.quantities.items()
        ]

    @singledispatchmethod
    @override
    def handle_changes(self, event: AggregateEvent, order: Order) -> None:
        raise NotImplementedError(f'Unmapped order event: {type(event).__name__}')

    @handle_changes.register(Order.Created)
    def created(self, event: Order.Created, order: Order) -> None:
        self._enqueue(order, OrderCreated(order_id=event.order_id, occurred_on=event.occurred_on))
        self._root = self._order_row(order)
        if order.modified_at is not None:
            return
        self.additions = [
            LineRow(
                order_id=event.order_id,
                product=product,
                requested=line.requested_quantity,
                quantity=line.actual_quantity,
                price=str(line.unit_price),
            )
            for product, line in order.lines.items()
        ]

    @handle_changes.register(Order.Placed)
    def placed(self, event: Order.Placed, order: Order) -> None:
        self._enqueue(order, OrderPlaced(order_id=event.order_id, occurred_on=event.occurred_on))
        self._update(order, event.changes)

    @handle_changes.register(Order.Cancelled)
    def cancelled(self, event: Order.Cancelled, order: Order) -> None:
        notification = OrderCancelled(order_id=event.order_id, occurred_on=event.occurred_on, reason=event.reason)
        self._enqueue(order, notification)
        self._update(order, event.changes)

    @handle_changes.register(Order.Picked)
    def picked(self, event: Order.Picked, order: Order) -> None:
        notification = OrderPicked(
            order_id=event.order_id, occurred_on=event.occurred_on, amount=event.amount, currency=event.currency
        )
        self._enqueue(order, notification)
        self._update(order, event.changes)

    def _update(self, order: Order, changes: dict[ProductId, int]) -> None:
        if order.modified_at is None:
            return
        if self._root is None:
            self._root = self._order_row(order)
        self.quantities.update(changes)

    @staticmethod
    def _order_row(order: Order) -> OrderChange:
        modified_at, expected = stamp(order.modified_at)
        return OrderChange(
            order_id=order.order_id,
            cart_id=order.cart_id,
            header=order.model_dump_json(exclude={'lines', 'modified_at'}),
            customer_id=order.customer_id,
            cart_stamp=None,
            modified_at=modified_at,
            expected=expected,
        )

    def _enqueue(self, order: Order, notification: OrderDomainEvent) -> None:
        if notification.order_id != order.order_id:
            raise ValueError('Mismatched order_id in order event')
        self.outbox.append(
            {
                'event_id': str(notification.id),
                'kind': EVENT_KINDS[type(notification)],
                'order_id': notification.order_id,
                'payload': notification.model_dump_json(),
            }
        )
