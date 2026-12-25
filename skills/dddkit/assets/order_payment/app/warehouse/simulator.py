from __future__ import annotations

from collections.abc import Mapping
from sqlite3 import Connection
from typing import cast

from pydantic import TypeAdapter

from app.integrations.transport import Transport

from .contracts import (
    WAREHOUSE_COMMANDS,
    WAREHOUSE_REPLIES,
    Command,
    Counts,
    PickingCompleted,
    ReleaseStock,
    ReserveStock,
    StockReservationFailed,
    StockReserved,
    commands,
)

_quantities = TypeAdapter(Counts)


class Warehouse:
    """Simulate a single warehouse on the same connection as its queue."""

    def __init__(self, transport: Transport) -> None:
        self.transport: Transport = transport
        self.db: Connection = transport.db
        _ = self.db.execute('CREATE TABLE IF NOT EXISTS stock (sku TEXT PRIMARY KEY, qty INTEGER CHECK(qty >= 0))')
        _ = self.db.execute('CREATE TABLE IF NOT EXISTS claims (id TEXT PRIMARY KEY, items BLOB NOT NULL)')
        _ = self.db.execute('CREATE TABLE IF NOT EXISTS picking (id TEXT PRIMARY KEY, source TEXT NOT NULL)')

    def process(self, *, refuse: str | None = None) -> None:
        def handle(source: str, payload: str) -> None:
            self._apply(source, commands.validate_json(payload), refuse)

        self.transport.consume_atomic(WAREHOUSE_COMMANDS, handle)

    def _apply(self, source: str, command: Command, refuse: str | None) -> None:
        key = command.order_id
        if isinstance(command, ReleaseStock):
            self._release(key)
        elif isinstance(command, ReserveStock):
            if key == refuse:
                reply = StockReservationFailed(order_id=key, reason='refused')
            else:
                reply = StockReserved(order_id=key, quantities=self._reserve(key, command.items))
            self.transport.enqueue(WAREHOUSE_REPLIES, source, reply.model_dump_json())
        elif any(self._claim(key).values()):
            _ = self.db.execute('INSERT OR IGNORE INTO picking VALUES (?, ?)', (key, source))

    def complete(self, order_id: str, quantities: Mapping[str, int]) -> None:
        result = PickingCompleted(order_id=order_id, quantities=dict(quantities))
        with self.transport.transaction():
            cursor = self.db.execute('SELECT source FROM picking WHERE id = ?', (order_id,))
            job = cast('tuple[str] | None', cursor.fetchone())
            if job is None:
                raise ValueError('Picking has not started')
            held = self._claim(order_id)
            if any(count > held.get(sku, -1) for sku, count in result.quantities.items()):
                raise ValueError('Invalid picking count')
            self.transport.enqueue(WAREHOUSE_REPLIES, job[0], result.model_dump_json())
            _ = self.db.execute('DELETE FROM picking WHERE id = ?', (order_id,))
            if any(result.quantities.values()):
                # Close the claim. Missing units are not proof of sellable stock.
                _ = self.db.execute('UPDATE claims SET items = ? WHERE id = ?', (b'{}', order_id))

    def receive(self, product: str, quantity: int) -> None:
        with self.db:
            _ = self.db.execute(
                'INSERT INTO stock VALUES (?, ?) ON CONFLICT(sku) DO UPDATE SET qty = qty + excluded.qty',
                (product, quantity),
            )

    def available(self, product: str) -> int:
        cursor = self.db.execute('SELECT COALESCE(SUM(qty), 0) FROM stock WHERE sku = ?', (product,))
        return cast('tuple[int]', cursor.fetchone())[0]

    def _claim(self, order_id: str) -> Counts:
        cursor = self.db.execute('SELECT items FROM claims WHERE id = ?', (order_id,))
        row = cast('tuple[bytes] | None', cursor.fetchone())
        return _quantities.validate_json(row[0]) if row else {}

    def reserve(self, order_id: str, requested: Mapping[str, int]) -> Counts:
        """Seed a competing reservation outside the Order workflow."""
        command = ReserveStock(order_id=order_id, items=dict(requested))
        with self.transport.transaction():
            return self._reserve(command.order_id, command.items)

    def _reserve(self, order_id: str, requested: Mapping[str, int]) -> Counts:
        first = self.db.execute('INSERT OR IGNORE INTO claims VALUES (?, ?)', (order_id, b'{}'))
        if not first.rowcount:
            return self._claim(order_id)
        held = {sku: min(self.available(sku), qty) for sku, qty in requested.items()}
        _ = self.db.executemany('UPDATE stock SET qty = qty - ? WHERE sku = ?', ((n, k) for k, n in held.items()))
        _ = self.db.execute('UPDATE claims SET items = ? WHERE id = ?', (_quantities.dump_json(held), order_id))
        return held

    def _release(self, order_id: str) -> None:
        _ = self.db.execute('DELETE FROM picking WHERE id = ?', (order_id,))
        for sku, quantity in self._claim(order_id).items():
            _ = self.db.execute('UPDATE stock SET qty = qty + ? WHERE sku = ?', (quantity, sku))
        # A release before reserve also closes the ID permanently.
        _ = self.db.execute('INSERT OR REPLACE INTO claims VALUES (?, ?)', (order_id, b'{}'))
