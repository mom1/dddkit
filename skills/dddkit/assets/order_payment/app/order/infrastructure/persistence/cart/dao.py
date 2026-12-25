from __future__ import annotations

from sqlite3 import Connection, Row

from typing_extensions import override

from ..concurrency import Conflict  # noqa: TID252 - stay within the infrastructure layer
from ..sqlite import check_count, fetch_rows, transaction  # noqa: TID252 - stay within the infrastructure layer
from .records import CartWrite
from .repository import CartStore

_CART = """SELECT c.*, o.cart_id IS NOT NULL AS checked_out, i.product, i.quantity
           FROM bookstore_carts c LEFT JOIN bookstore_orders o ON o.cart_id = c.cart_id
           LEFT JOIN bookstore_items i ON i.cart_id = c.cart_id"""


def _write_cart(db: Connection, plan: CartWrite) -> None:
    root = plan.root
    key = root['cart_id']
    if root['expected'] is None:
        check_count(
            db.execute(
                """INSERT INTO bookstore_carts (cart_id, customer_id, modified_at)
                   SELECT :cart_id, :customer_id, :modified_at WHERE NOT EXISTS (
                       SELECT 1 FROM bookstore_carts c LEFT JOIN bookstore_orders o ON o.cart_id = c.cart_id
                       WHERE c.customer_id = :customer_id AND o.cart_id IS NULL
                   ) ON CONFLICT DO NOTHING""",
                root,
            ),
            key,
        )
    else:
        current = """WHERE cart_id = :cart_id AND customer_id = :customer_id AND modified_at = :expected
                     AND NOT EXISTS (SELECT 1 FROM bookstore_orders WHERE cart_id = :cart_id)"""
        if root['modified_at'] == root['expected']:
            if db.execute('SELECT 1 FROM bookstore_carts ' + current, root).fetchone() is None:
                raise Conflict(key)
        else:
            check_count(db.execute('UPDATE bookstore_carts SET modified_at = :modified_at ' + current, root), key)
    check_count(
        db.executemany(
            """INSERT INTO bookstore_items (cart_id, product, quantity)
        VALUES (:cart_id, :product, :quantity) ON CONFLICT DO NOTHING""",
            plan.additions,
        ),
        key,
        len(plan.additions),
    )
    check_count(
        db.executemany(
            """UPDATE bookstore_items SET quantity = :quantity
        WHERE cart_id = :cart_id AND product = :product""",
            plan.updates,
        ),
        key,
        len(plan.updates),
    )
    check_count(
        db.executemany('DELETE FROM bookstore_items WHERE cart_id = :cart_id AND product = :product', plan.removals),
        key,
        len(plan.removals),
    )
    _ = db.executemany(
        'INSERT INTO bookstore_cart_changes (cart_id, kind, payload) VALUES (:cart_id, :kind, :payload)', plan.history
    )


class CartDAO(CartStore):
    def __init__(self, connection: Connection) -> None:
        self._connection: Connection = connection

    @override
    def current(self, customer_id: str) -> list[Row] | None:
        return (
            fetch_rows(self._connection, _CART + ' WHERE c.customer_id = ? AND o.cart_id IS NULL', (customer_id,))
            or None
        )

    @override
    def by_id(self, cart_id: str) -> list[Row]:
        rows = fetch_rows(self._connection, _CART + ' WHERE c.cart_id = ?', (cart_id,))
        if not rows:
            raise KeyError(cart_id)
        return rows

    @override
    def save(self, cart: CartWrite) -> None:
        cart.validate_owner()
        with transaction(self._connection) as db:
            _write_cart(db, cart)
