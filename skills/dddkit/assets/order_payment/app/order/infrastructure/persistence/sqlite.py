from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from sqlite3 import Connection, Cursor, Row
from typing import cast

from .concurrency import Conflict


@contextmanager
def transaction(db: Connection) -> Generator[Connection, None, None]:
    if db.in_transaction:
        raise RuntimeError('SQLite transaction requires an idle connection')
    # Serialize eligibility checks with writes, including the first cart after an order.
    _ = db.execute('BEGIN IMMEDIATE')
    try:
        yield db
        _ = db.execute('COMMIT')
    except BaseException:
        if db.in_transaction:
            _ = db.execute('ROLLBACK')
        raise


def fetch_rows(db: Connection, query: str, params: tuple[str | None, ...]) -> list[Row]:
    cursor = db.cursor()
    cursor.row_factory = cast('Callable[..., Row]', Row)
    return cast('list[Row]', cursor.execute(query, params).fetchall())


def check_count(cursor: Cursor, key: str, expected: int = 1) -> None:
    if cursor.rowcount != expected:
        raise Conflict(key)
