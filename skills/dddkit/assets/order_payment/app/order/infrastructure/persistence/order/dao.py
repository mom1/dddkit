from __future__ import annotations

from collections.abc import Iterator
from itertools import groupby
from sqlite3 import Connection, Row
from typing import cast

from typing_extensions import override

from ..concurrency import Conflict  # noqa: TID252 - stay within the infrastructure layer
from ..sqlite import check_count, fetch_rows, transaction  # noqa: TID252 - stay within the infrastructure layer
from .records import OrderWrite, OutboxRow
from .repository import OrderStore

_ORDER = """SELECT o.*, l.product, l.quantity, l.requested, l.price FROM bookstore_orders o
            LEFT JOIN bookstore_lines l ON l.order_id = o.order_id"""


def _write_order(db: Connection, plan: OrderWrite) -> None:
    root = plan.root
    key = root['order_id']
    if root['expected'] is None:
        check_count(
            db.execute(
                """INSERT INTO bookstore_orders (order_id, cart_id, header, modified_at)
            VALUES (:order_id, :cart_id, :header, :modified_at) ON CONFLICT DO NOTHING""",
                root,
            ),
            key,
        )
    else:
        check_count(
            db.execute(
                """UPDATE bookstore_orders SET header = :header, modified_at = :modified_at
            WHERE order_id = :order_id AND cart_id = :cart_id AND modified_at = :expected""",
                root,
            ),
            key,
        )
    check_count(
        db.executemany(
            """INSERT INTO bookstore_lines (order_id, product, requested, quantity, price)
        VALUES (:order_id, :product, :requested, :quantity, :price) ON CONFLICT DO NOTHING""",
            plan.additions,
        ),
        key,
        len(plan.additions),
    )
    check_count(
        db.executemany(
            """UPDATE bookstore_lines SET quantity = :quantity
        WHERE order_id = :order_id AND product = :product""",
            plan.updates,
        ),
        key,
        len(plan.updates),
    )
    _ = db.executemany(
        """INSERT INTO bookstore_outbox (event_id, kind, order_id, payload)
        VALUES (:event_id, :kind, :order_id, :payload)
        ON CONFLICT (kind, order_id) DO NOTHING""",
        plan.outbox,
    )


class OrderDAO(OrderStore):
    def __init__(self, connection: Connection) -> None:
        self._connection: Connection = connection

    @override
    def by_id(self, order_id: str) -> list[Row]:
        rows = fetch_rows(self._connection, _ORDER + ' WHERE o.order_id = ?', (order_id,))
        if not rows:
            raise KeyError(order_id)
        return rows

    @override
    def by_cart(self, cart_id: str) -> list[Row] | None:
        return fetch_rows(self._connection, _ORDER + ' WHERE o.cart_id = ?', (cart_id,)) or None

    @override
    def orders(self) -> Iterator[list[Row]]:
        rows = fetch_rows(self._connection, _ORDER + ' ORDER BY o.order_id', ())
        for _, group in groupby(rows, key=lambda row: cast('str', row['order_id'])):
            yield list(group)

    @override
    def save(self, order: OrderWrite) -> None:
        order.validate_owner()
        with transaction(self._connection) as db:
            if order.root['expected'] is None:
                rows = fetch_rows(
                    db,
                    """SELECT i.product, i.quantity FROM bookstore_carts c
                       JOIN bookstore_items i ON i.cart_id = c.cart_id
                       WHERE c.cart_id = ? AND c.customer_id = ? AND c.modified_at = ?""",
                    (order.root['cart_id'], order.root['customer_id'], order.root['cart_stamp']),
                )
                if not rows or {row['product']: row['quantity'] for row in rows} != {
                    line['product']: line['requested'] for line in order.additions
                }:
                    raise Conflict(order.root['cart_id'])
            _write_order(db, order)

    @override
    def pending(self) -> list[OutboxRow]:
        # A separate transport can commit delivery before this connection rolls back.
        if self._connection.in_transaction:
            raise RuntimeError('Outbox dispatch requires an idle connection')
        rows = fetch_rows(
            self._connection,
            'SELECT event_id, kind, order_id, payload FROM bookstore_outbox WHERE acknowledged = 0 ORDER BY id',
            (),
        )
        return [
            OutboxRow(
                event_id=cast('str', row['event_id']),
                kind=cast('str', row['kind']),
                order_id=cast('str', row['order_id']),
                payload=cast('str', row['payload']),
            )
            for row in rows
        ]

    @override
    def ack(self, event_id: str) -> None:
        # Keep the row so acknowledging a message does not remove its deduplication key.
        with transaction(self._connection) as db:
            _ = db.execute('UPDATE bookstore_outbox SET acknowledged = 1 WHERE event_id = ?', (event_id,))
