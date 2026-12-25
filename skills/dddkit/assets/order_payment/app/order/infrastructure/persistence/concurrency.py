from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.order.application import WriteConflict


class Conflict(WriteConflict):
    """The stored aggregate no longer matches the proposed write."""


def stamp(previous: datetime | None) -> tuple[str, str | None]:
    now = datetime.now(timezone.utc)
    if previous is not None and now <= previous:
        now = previous + timedelta(microseconds=1)
    return now.isoformat(), previous.isoformat() if previous else None
