from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy

from typing_extensions import override

from ..concurrency import Conflict  # noqa: TID252 - stay within the infrastructure layer
from ..memory import MemoryStorage  # noqa: TID252 - stay within the infrastructure layer
from .records import OrderRecord, OrderWrite, OutboxRow
from .repository import OrderStore


class InMemoryOrderDAO(OrderStore):
    def __init__(self, storage: MemoryStorage) -> None:
        self._storage: MemoryStorage = storage

    @override
    def by_id(self, order_id: str) -> OrderRecord:
        return deepcopy(self._storage.orders[order_id])

    def _order_for_cart(self, cart_id: str) -> OrderRecord | None:
        return next((order for order in self._storage.orders.values() if order['cart_id'] == cart_id), None)

    @override
    def by_cart(self, cart_id: str) -> OrderRecord | None:
        return deepcopy(self._order_for_cart(cart_id))

    @override
    def orders(self) -> Iterable[OrderRecord]:
        return [self.by_id(key) for key in sorted(self._storage.orders)]

    @override
    def save(self, order: OrderWrite) -> None:
        order.validate_owner()
        root = order.root
        key = root['order_id']
        stored = self._storage.orders.get(key)
        if root['expected'] is None:
            cart = self._storage.carts.get(root['cart_id'])
            if (
                stored is not None
                or cart is None
                or not order.additions
                or cart['customer_id'] != root['customer_id']
                or self._order_for_cart(root['cart_id']) is not None
                or cart['modified_at'] != root['cart_stamp']
                or cart['items'] != {row['product']: row['requested'] for row in order.additions}
            ):
                raise Conflict(key)
            lines = {row['product']: row.copy() for row in order.additions}
        else:
            if stored is None or stored['cart_id'] != root['cart_id'] or stored['modified_at'] != root['expected']:
                raise Conflict(key)
            lines = stored['lines'].copy()
            for update in order.updates:
                product = update['product']
                if product not in lines:
                    raise Conflict(key)
                lines[product] = {**lines[product], 'quantity': update['quantity']}
        additions = self._new_deliveries(order.outbox)
        self._storage.orders[key] = OrderRecord(
            order_id=key, cart_id=root['cart_id'], header=root['header'], modified_at=root['modified_at'], lines=lines
        )
        self._storage.outbox.update(additions)
        self._storage.event_ids.update(row['event_id'] for row in additions.values())

    def _new_deliveries(self, rows: list[OutboxRow]) -> dict[tuple[str, str], OutboxRow]:
        additions: dict[tuple[str, str], OutboxRow] = {}
        ids: set[str] = set()
        for row in rows:
            key = (row['kind'], row['order_id'])
            if key in self._storage.outbox or key in additions:
                continue
            event_id = row['event_id']
            if event_id in self._storage.event_ids or event_id in ids:
                raise Conflict(f'Duplicate event_id: {event_id}')
            ids.add(event_id)
            additions[key] = row.copy()
        return additions

    @override
    def pending(self) -> list[OutboxRow]:
        acknowledged = self._storage.acknowledged
        return [row.copy() for row in self._storage.outbox.values() if row['event_id'] not in acknowledged]

    @override
    def ack(self, event_id: str) -> None:
        if event_id in self._storage.event_ids:
            self._storage.acknowledged.add(event_id)
