from __future__ import annotations

from decimal import Decimal
from typing import cast

from app.integrations.transport import Transport
from app.order import ORDER_PICKED, OrderPicked

from .contracts import Currency, Money, OrderReference, PaymentRequest


class Payment:
    """Simulate a durable hold per order, without charging a card."""

    def __init__(self, transport: Transport) -> None:
        self.transport: Transport = transport
        _ = transport.db.execute('CREATE TABLE IF NOT EXISTS holds (id TEXT PRIMARY KEY, amount TEXT, currency TEXT)')

    async def process(self) -> None:
        await self.transport.consume(ORDER_PICKED, self._hold)

    async def _hold(self, source: str, payload: str) -> None:
        event = OrderPicked.model_validate_json(payload)
        if str(event.id) != source or 'occurred_on' not in event.model_fields_set:
            raise ValueError('Invalid OrderPicked identity')
        request = PaymentRequest(OrderReference(event.order_id), Money(event.amount, Currency(event.currency)))
        total = request.total
        # A crash after this commit but before the queue ack must not create another hold.
        with self.transport.transaction():
            _ = self.transport.db.execute(
                'INSERT INTO holds VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING',
                (request.reference, str(total.amount), total.currency.value),
            )
            cursor = self.transport.db.execute('SELECT amount, currency FROM holds WHERE id = ?', (request.reference,))
            amount, currency = cast('tuple[str, str]', cursor.fetchone())
            if Money(Decimal(amount), Currency(currency)) != total:
                raise ValueError('Existing reservation has a different amount')

    @property
    def holds(self) -> list[PaymentRequest]:
        cursor = self.transport.db.execute('SELECT id, amount, currency FROM holds ORDER BY rowid')
        rows = cast('list[tuple[str, str, str]]', cursor.fetchall())
        return [
            PaymentRequest(OrderReference(key), Money(Decimal(amount), Currency(code))) for key, amount, code in rows
        ]
