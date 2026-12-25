from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol, TypeVar

from alternatives.draft.order.domain import OrderId

T = TypeVar('T')


class Orders(Protocol[T]):
    def get(self, aggregate_id: OrderId) -> T | None: ...

    def save(self, aggregate: T) -> None: ...


class Snapshot(Protocol):
    order_id: OrderId
    modified_at: datetime | None

    def get_events(self) -> Sequence[object]: ...

    def clear_events(self) -> None: ...
