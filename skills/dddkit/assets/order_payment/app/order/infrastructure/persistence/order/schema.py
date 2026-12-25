from __future__ import annotations

from sqlite3 import Connection

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS bookstore_orders (
           order_id TEXT NOT NULL PRIMARY KEY, cart_id TEXT NOT NULL UNIQUE,
           header TEXT NOT NULL, modified_at TEXT NOT NULL
       )""",
    """CREATE TABLE IF NOT EXISTS bookstore_lines (
           order_id TEXT NOT NULL, product TEXT NOT NULL, requested INTEGER NOT NULL, quantity INTEGER NOT NULL,
           price TEXT NOT NULL, PRIMARY KEY(order_id, product)
       )""",
    """CREATE TABLE IF NOT EXISTS bookstore_outbox (
           id INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, order_id TEXT NOT NULL,
           payload TEXT NOT NULL, acknowledged INTEGER NOT NULL DEFAULT 0, UNIQUE (kind, order_id)
       )""",
)


def create_order_schema(db: Connection) -> None:
    for statement in _SCHEMA:
        _ = db.execute(statement)
    column = "SELECT 1 FROM pragma_table_info('bookstore_outbox') WHERE name = ?"
    if any(db.execute(column, (name,)).fetchone() is None for name in ('event_id', 'payload')):
        raise RuntimeError('Legacy outbox schema: use a fresh database for this example')
