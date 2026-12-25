from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Protocol

from typing_extensions import override

from app.integrations.outbox import Outbox
from app.order.application import NewOrders, Orders, OverdueOrders
from app.order.domain import CartId, Order, OrderDomainEvent, OrderId

from .changes_handler import EVENT_KINDS, OrderChangesHandler
from .mappers import to_order
from .records import OrderSource, OrderWrite, OutboxRow

EVENT_TYPES = {kind: event_type for event_type, kind in EVENT_KINDS.items()}


class OrderStore(Protocol):
    def by_id(self, order_id: str) -> OrderSource: ...
    def by_cart(self, cart_id: str) -> OrderSource | None: ...
    def save(self, order: OrderWrite) -> None: ...
    def orders(self) -> Iterable[OrderSource]: ...
    def pending(self) -> list[OutboxRow]: ...
    def ack(self, event_id: str) -> None: ...


class OrderRepository(NewOrders, Orders, Outbox[OrderDomainEvent], OverdueOrders):
    def __init__(self, dao: OrderStore, changes_handler: OrderChangesHandler) -> None:
        self.dao: OrderStore = dao
        self.changes_handler: OrderChangesHandler = changes_handler

    @override
    def by_id(self, order_id: OrderId) -> Order:
        return to_order(self.dao.by_id(order_id))

    @override
    def by_cart(self, cart_id: CartId) -> Order | None:
        record = self.dao.by_cart(cart_id)
        return to_order(record) if record is not None else None

    @override
    def create(self, order: Order, cart_stamp: datetime | None) -> None:
        if order.modified_at is not None or cart_stamp is None:
            raise ValueError('Expected a new order from a saved cart')
        with self.changes_handler as handle_changes:
            plan = handle_changes(order)
        plan.root['cart_stamp'] = cart_stamp.isoformat()
        self._save(order, plan)

    @override
    def save(self, order: Order) -> None:
        if order.modified_at is None:
            raise ValueError('New orders require checkout')
        if not order.get_events():
            return
        with self.changes_handler as handle_changes:
            plan = handle_changes(order)
        self._save(order, plan)

    def _save(self, order: Order, plan: OrderWrite) -> None:
        self.dao.save(plan)
        order.modified_at = datetime.fromisoformat(plan.root['modified_at'])

    @override
    def overdue(self, now: datetime) -> list[Order]:
        return [order for order in map(to_order, self.dao.orders()) if order.expired(now)]

    @override
    def pending_events(self) -> list[OrderDomainEvent]:
        events: list[OrderDomainEvent] = []
        for row in self.dao.pending():
            kind = row['kind']
            if (event_type := EVENT_TYPES.get(kind)) is None:
                raise ValueError(f'Unknown delivery: {kind}')
            event = event_type.model_validate_json(row['payload'])
            if str(event.id) != row['event_id']:
                raise ValueError('Mismatched event_id in outbox payload')
            if 'occurred_on' not in event.model_fields_set:
                raise ValueError('Missing occurred_on in outbox payload')
            if event.order_id != row['order_id']:
                raise ValueError('Mismatched order_id in outbox payload')
            events.append(event)
        return events

    @override
    def ack_event(self, event: OrderDomainEvent) -> None:
        self.dao.ack(str(event.id))
