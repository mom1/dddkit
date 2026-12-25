from __future__ import annotations

from decimal import Decimal
from sqlite3 import Connection

import pytest
from dddkit.pydantic import DomainEvent

from app.integrations.outbox import OutboxWorker
from app.order import OrderPicked
from app.order.domain import OrderId
from app.order.infrastructure import OrderChangesHandler, OrderDAO, OrderRepository, create_schema


class Pending:
    def __init__(self, *events: DomainEvent) -> None:
        self.events: list[DomainEvent] = list(events)

    def pending_events(self) -> list[DomainEvent]:
        return self.events.copy()

    def ack_event(self, event: DomainEvent) -> None:
        self.events.remove(event)


def test_dispatch_drains_new_events_but_defers_timeouts_until_next_run() -> None:
    blocked, ready, follow_up = DomainEvent(), DomainEvent(), DomainEvent()
    outbox = Pending(blocked, ready)
    attempts: list[DomainEvent] = []

    def publish(event: DomainEvent) -> None:
        attempts.append(event)
        if attempts == [blocked]:
            raise TimeoutError('busy')
        if event == ready:
            outbox.events.append(follow_up)

    worker = OutboxWorker(outbox, publish)
    with pytest.raises(TimeoutError, match='busy'):
        worker.dispatch()
    assert attempts == [blocked, ready, follow_up]
    assert outbox.pending_events() == [blocked]

    worker.dispatch()
    assert attempts == [blocked, ready, follow_up, blocked]
    assert not outbox.pending_events()


def test_outbox_restores_the_exact_json_string_amount(connection: Connection) -> None:
    amount = Decimal('9007199254740992.01')
    event = OrderPicked(order_id=OrderId('order-1'), amount=amount, currency='USD')
    create_schema(connection)
    _ = connection.execute(
        'INSERT INTO bookstore_outbox (event_id, kind, order_id, payload) VALUES (?, ?, ?, ?)',
        (str(event.id), 'OrderPicked', event.order_id, event.model_dump_json()),
    )
    connection.commit()
    outbox = OrderRepository(OrderDAO(connection), OrderChangesHandler())

    (restored,) = outbox.pending_events()

    assert restored == event
    assert isinstance(restored, OrderPicked)
    assert restored.amount == amount
