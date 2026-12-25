from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Generic, Protocol, TypeVar

from typing_extensions import override

from alternatives.draft.order.application import Orders, Snapshot
from alternatives.draft.order.domain import OrderId

from .changes_handler import OrderChanges, OrderParams, delete_params
from .line_changes import LineWrites

S = TypeVar('S', bound=Snapshot)
E = TypeVar('E')
R = TypeVar('R')
R_co = TypeVar('R_co', covariant=True)


class SaveConflict(Exception):
    """The stored order no longer matches the snapshot."""


class OrderStore(Protocol[R_co]):
    def load(self, key: str) -> R_co | None: ...

    def create(self, order: OrderParams, lines: LineWrites) -> None: ...

    def save(self, order: OrderParams, lines: LineWrites) -> None: ...

    def delete(self, order: dict[str, str]) -> None: ...


@dataclass(frozen=True, slots=True)
class OrderRepository(Orders[S], Generic[S, E, R]):
    dao: OrderStore[R]
    restore: Callable[[R], S]
    fold: Callable[[S], OrderChanges[E]]
    publish: Callable[[E], None]

    @override
    def get(self, aggregate_id: OrderId) -> S | None:
        record = self.dao.load(aggregate_id)
        return self.restore(record) if record is not None else None

    @override
    def save(self, aggregate: S) -> None:
        """The fold consumes events.

        Discard this instance if the write fails.
        """
        changes = self.fold(aggregate)
        if changes.order is not None:
            if changes.create_order:
                self.dao.create(changes.order, changes.lines)
            else:
                self.dao.save(changes.order, changes.lines)
            aggregate.modified_at = datetime.fromisoformat(changes.order['modified_at'])
        for event in changes.domain_events:
            self.publish(event)

    def delete(self, aggregate: S) -> None:
        if aggregate.modified_at is None:
            aggregate.clear_events()
            return
        self.dao.delete(delete_params(aggregate.order_id, aggregate.modified_at))
