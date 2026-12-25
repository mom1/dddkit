from __future__ import annotations

from datetime import datetime, timedelta, timezone


def next_modified_at(previous: datetime | None) -> datetime:
    """Keep the lock token moving even if two writes share a clock tick."""
    now = datetime.now(timezone.utc)
    if previous is not None and now <= previous:
        return previous + timedelta(microseconds=1)
    return now
