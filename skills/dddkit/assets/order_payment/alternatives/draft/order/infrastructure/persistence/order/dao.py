from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from sqlite3 import Connection, Error, Row
from typing import cast

from typing_extensions import override

from .changes_handler import OrderParams
from .line_changes import LineWrites
from .repository import OrderStore, SaveConflict


class CommitUnknown(Exception):
    """Reconcile storage before issuing another command."""


def configure_connection(connection: Connection) -> None:
    _ = connection.execute('PRAGMA foreign_keys = ON')
    if connection.execute('PRAGMA foreign_keys').fetchone() != (1,):
        raise RuntimeError('OrderDAO requires SQLite foreign keys')


def create_schema(connection: Connection) -> None:
    # In legacy transaction mode, executescript commits pending work before running the script.
    if connection.in_transaction:
        raise RuntimeError('Schema creation requires an idle connection')
    _ = connection.executescript(
        """
        CREATE TABLE orders (
            order_id TEXT PRIMARY KEY NOT NULL, confirmed INTEGER NOT NULL CHECK(confirmed IN (0,1)),
            modified_at TEXT NOT NULL
        );
        CREATE TABLE order_lines (
            order_id TEXT NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
            product_id TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0), price TEXT NOT NULL,
            PRIMARY KEY (order_id, product_id)
        );
        """
    )


class OrderDAO(OrderStore[list[Row]]):
    def __init__(self, connection: Connection) -> None:
        configure_connection(connection)
        self._connection: Connection = connection

    @contextmanager
    def _transaction(self) -> Generator[Connection, None, None]:
        connection = self._connection
        if connection.in_transaction:
            raise RuntimeError('DAO owns its transaction')
        _ = connection.execute('BEGIN')
        try:
            yield connection
        except BaseException:
            if connection.in_transaction:
                _ = connection.execute('ROLLBACK')
            raise
        try:
            _ = connection.execute('COMMIT')
        except Error as error:
            raise CommitUnknown('Check the stored order before retrying') from error

    @override
    def load(self, key: str) -> list[Row] | None:
        cursor = self._connection.cursor()
        # The cursor stub types the factory input as Row, but SQLite passes a tuple.
        cursor.row_factory = cast('Callable[..., Row]', Row)
        _ = cursor.execute(
            """SELECT order_id, confirmed, modified_at, product_id, quantity, price FROM orders
               LEFT JOIN order_lines USING (order_id) WHERE order_id = ?""",
            (key,),
        )
        return cast('list[Row]', cursor.fetchall()) or None

    @override
    def create(self, order: OrderParams, lines: LineWrites) -> None:
        with self._transaction() as connection:
            _ = connection.execute(
                """INSERT INTO orders (order_id, confirmed, modified_at)
                   VALUES (:order_id, :confirmed, :modified_at)""",
                order,
            )
            self._write_lines(order['order_id'], lines)

    @override
    def save(self, order: OrderParams, lines: LineWrites) -> None:
        with self._transaction() as connection:
            result = connection.execute(
                """UPDATE orders SET confirmed = :confirmed, modified_at = :modified_at
                   WHERE order_id = :order_id AND modified_at = :expected_modified_at AND confirmed = 0""",
                order,
            )
            if result.rowcount != 1:
                raise SaveConflict(order['order_id'])
            self._write_lines(order['order_id'], lines)

    def _write_lines(self, key: str, lines: LineWrites) -> None:
        lines.check_order(key)
        if lines.additions:
            _ = self._connection.executemany(
                """INSERT INTO order_lines (order_id, product_id, quantity, price)
                   VALUES (:order_id, :product_id, :quantity, :price)""",
                lines.additions,
            )
        if lines.updates:
            updated = self._connection.executemany(
                """UPDATE order_lines SET quantity = :quantity, price = COALESCE(:price, price)
                   WHERE order_id = :order_id AND product_id = :product_id""",
                lines.updates,
            )
            if updated.rowcount != len(lines.updates):
                raise SaveConflict(key)
        if lines.removals:
            deleted = self._connection.executemany(
                'DELETE FROM order_lines WHERE order_id = :order_id AND product_id = :product_id',
                lines.removals,
            )
            if deleted.rowcount != len(lines.removals):
                raise SaveConflict(key)

    @override
    def delete(self, order: dict[str, str]) -> None:
        with self._transaction() as connection:
            result = connection.execute(
                'DELETE FROM orders WHERE order_id = :order_id AND modified_at = :expected_modified_at',
                order,
            )
            if result.rowcount != 1:
                raise SaveConflict(order['order_id'])
