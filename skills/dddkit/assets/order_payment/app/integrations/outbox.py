from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar
from uuid import UUID

from dddkit.pydantic import DomainEvent

EventT = TypeVar('EventT', bound=DomainEvent)


class Outbox(Protocol[EventT]):
    def pending_events(self) -> list[EventT]: ...
    def ack_event(self, event: EventT) -> None: ...


@dataclass(slots=True)
class OutboxWorker(Generic[EventT]):
    outbox: Outbox[EventT]
    publish: Callable[[EventT], None]

    def dispatch(self) -> None:
        """Retry timed-out entries only on the next tick, without blocking other events."""
        timed_out: dict[UUID, TimeoutError] = {}
        while batch := [event for event in self.outbox.pending_events() if event.id not in timed_out]:
            for event in batch:
                event_id = event.id
                try:
                    self.publish(event)
                except TimeoutError as error:
                    timed_out[event_id] = error
                else:
                    self.outbox.ack_event(event)
        if timed_out:
            raise next(iter(timed_out.values()))
