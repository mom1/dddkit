from __future__ import annotations

from sqlite3 import Connection

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS bookstore_carts (
           cart_id TEXT NOT NULL PRIMARY KEY, customer_id TEXT NOT NULL,
           modified_at TEXT NOT NULL
       )""",
    'CREATE INDEX IF NOT EXISTS bookstore_customer ON bookstore_carts (customer_id)',
    """CREATE TABLE IF NOT EXISTS bookstore_cart_changes (
           id INTEGER PRIMARY KEY, cart_id TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS bookstore_items (
           cart_id TEXT NOT NULL, product TEXT NOT NULL, quantity INTEGER NOT NULL, PRIMARY KEY(cart_id, product)
       )""",
)


def create_cart_schema(db: Connection) -> None:
    legacy = "SELECT 1 FROM pragma_table_info('bookstore_carts') WHERE name = 'closed_at'"
    if db.execute(legacy).fetchone() is not None:
        raise RuntimeError('Legacy cart schema: use a fresh database for this example')
    for statement in _SCHEMA:
        _ = db.execute(statement)
