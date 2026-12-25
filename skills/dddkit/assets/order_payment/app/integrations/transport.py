from __future__ import annotations

from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from sqlite3 import Connection, OperationalError
from typing import cast


class Transport:
    """One sequential consumer per recipient.

    Retain acknowledged IDs across restarts.
    """

    def __init__(self, db: Connection) -> None:
        self.db: Connection = db
        _ = db.execute(
            """CREATE TABLE IF NOT EXISTS messages (
                recipient TEXT, source TEXT, payload TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (recipient, source))"""
        )

    @contextmanager
    def transaction(self) -> Generator[None, None, None]:
        if self.db.in_transaction:
            raise RuntimeError('Transport needs an idle connection')
        try:
            with self.db:
                _ = self.db.execute('BEGIN IMMEDIATE')
                yield
        except OperationalError as error:
            if 'locked' in str(error):
                raise TimeoutError('Transport busy') from error
            raise

    def enqueue(self, recipient: str, source: str, payload: str) -> None:
        """Join the caller's transaction; an ID cannot be reused for a different decision."""
        _ = self.db.execute(
            'INSERT INTO messages (recipient, source, payload) VALUES (?, ?, ?) ON CONFLICT DO NOTHING',
            (recipient, source, payload),
        )
        cursor = self.db.execute('SELECT payload FROM messages WHERE recipient = ? AND source = ?', (recipient, source))
        stored = cast('tuple[str]', cursor.fetchone())
        if stored[0] != payload:
            raise ValueError('Conflicting message for the same source')

    def original(self, recipient: str, source: str) -> str:
        cursor = self.db.execute(
            'SELECT payload FROM messages WHERE recipient = ? AND source = ? AND done = 1', (recipient, source)
        )
        row = cast('tuple[str] | None', cursor.fetchone())
        if row is None:
            raise ValueError('Unknown response source')
        return row[0]

    def pending(self, recipient: str) -> list[tuple[str, str]]:
        cursor = self.db.execute(
            'SELECT source, payload FROM messages WHERE recipient = ? AND done = 0 ORDER BY rowid', (recipient,)
        )
        return cast('list[tuple[str, str]]', cursor.fetchall())

    async def consume(self, recipient: str, handler: Callable[[str, str], Awaitable[None]]) -> None:
        """Await each handler outside the acknowledgement transaction.

        Handlers must tolerate redelivery.
        """
        timeout = None
        for source, payload in self.pending(recipient):
            try:
                await handler(source, payload)
                with self.transaction():
                    self.acknowledge(recipient, source)
            except TimeoutError as error:  # noqa: PERF203 - one timeout must not block other messages
                timeout = error
        if timeout is not None:
            raise timeout

    def consume_atomic(self, recipient: str, handler: Callable[[str, str], None]) -> None:
        """Commit each handler's writes on this connection together with its acknowledgement."""
        timeout = None
        for source, payload in self.pending(recipient):
            try:
                with self.transaction():
                    handler(source, payload)
                    self.acknowledge(recipient, source)
            except TimeoutError as error:  # noqa: PERF203 - one timeout must not block other messages
                timeout = error
        if timeout is not None:
            raise timeout

    def acknowledge(self, recipient: str, source: str) -> None:
        _ = self.db.execute('UPDATE messages SET done = 1 WHERE recipient = ? AND source = ?', (recipient, source))
