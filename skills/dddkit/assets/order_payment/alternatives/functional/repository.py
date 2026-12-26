from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from dddkit.pydantic import DomainEvent

from alternatives.draft.order.domain import Order
from alternatives.draft.order.infrastructure import OrderChanges, OrderDAO

from .changes import fold


def save(
    order: Order,
    dao: OrderDAO,
    publish: Callable[[DomainEvent], None],
    collect: Callable[[Order], OrderChanges[DomainEvent]] = fold,
) -> None:
    plan = collect(order)
    if plan.order is not None:
        write = dao.create if plan.create_order else dao.save
        write(plan.order, plan.lines)
        order.modified_at = datetime.fromisoformat(plan.order['modified_at'])

    # The DAO commits before returning. A delivery failure must not replay the write.
    order.clear_events()
    for event in plan.domain_events:
        publish(event)
