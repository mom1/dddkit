from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from sqlite3 import Connection, connect
from typing import Protocol

import pytest
from dddkit.dataclasses import DomainEvent as DataclassEvent, EventBroker as DataclassBroker
from dddkit.pydantic import DomainEvent, EventBroker
from dddkit.stories import Call
from typing_extensions import TypeIs

import alternatives.dataclasses as dc
import alternatives.draft.order.domain as pd
from alternatives.dataclasses import fold as fold_dataclass, to_order as to_dataclass_order
from alternatives.draft.order.application import ConfirmOrder
from alternatives.draft.order.infrastructure import OrderDAO, OrderRepository, create_schema, fold, to_order
from alternatives.shared_confirmation import SharedConfirmation
from tests.orders import (
    ConfirmOrderCall,
    E,
    Order,
    Repository,
    S,
    SqliteOrders,
    add_book,
    dataclass_orders,
    memory_orders,
)

Broker = EventBroker | DataclassBroker
SqliteRepository = SqliteOrders[pd.Order, DomainEvent] | SqliteOrders[dc.Order, DataclassEvent]


@contextmanager
def open_database() -> Generator[Connection, None, None]:
    with closing(connect(':memory:')) as db:
        create_schema(db)
        yield db


@pytest.fixture
def connection() -> Iterator[Connection]:
    with open_database() as db:
        yield db


class StorageRequest(Protocol):
    param: str


@pytest.fixture(params=['legacy', 'autocommit'] if hasattr(Connection, 'autocommit') else ['legacy'])
def dao(connection: Connection, request: StorageRequest, monkeypatch: pytest.MonkeyPatch) -> OrderDAO:
    if request.param == 'autocommit':
        monkeypatch.setattr(connection, 'autocommit', True)
    return OrderDAO(connection)


def build_broker(order: Order, received: list[DomainEvent | DataclassEvent]) -> Broker:
    if isinstance(order, pd.Order):
        events = EventBroker()
        _ = events.instance(DomainEvent)(received.append)
        return events
    alternative = DataclassBroker()
    _ = alternative.instance(DataclassEvent)(received.append)
    return alternative


def build_orders(connection: Connection, broker: Broker) -> SqliteRepository:
    dao = OrderDAO(connection)
    if isinstance(broker, EventBroker):
        return OrderRepository(dao, to_order, fold, broker.publish)
    return OrderRepository(dao, to_dataclass_order, fold_dataclass, broker.publish)


@pytest.fixture(params=['sqlite', 'memory'])
def repository(
    request: StorageRequest, broker: Broker
) -> Iterator[Repository[pd.Order, DomainEvent] | Repository[dc.Order, DataclassEvent]]:
    if request.param == 'memory':
        yield memory_orders(broker) if isinstance(broker, EventBroker) else dataclass_orders(broker)
        return
    with open_database() as db:
        yield build_orders(db, broker)


@pytest.fixture
def received() -> list[DomainEvent | DataclassEvent]:
    return []


@pytest.fixture
def broker(order: Order, received: list[DomainEvent | DataclassEvent]) -> Broker:
    return build_broker(order, received)


@pytest.fixture
def sqlite_orders(connection: Connection, broker: Broker) -> SqliteRepository:
    return build_orders(connection, broker)


def restores_pydantic(orders: SqliteRepository) -> TypeIs[SqliteOrders[pd.Order, DomainEvent]]:
    return orders.restore is to_order


@pytest.fixture
def confirm_order(sqlite_orders: SqliteRepository) -> ConfirmOrderCall:
    if restores_pydantic(sqlite_orders):
        run = Call(ConfirmOrder(sqlite_orders))
    else:
        run = Call(SharedConfirmation(sqlite_orders))

    def confirm(*, order_id: pd.OrderId) -> Order:
        return run(order_id=order_id)

    return confirm


@pytest.fixture
def saved_confirmation(repository: Repository[S, E], order: S) -> S:
    repository.save(order)
    add_book(order)
    repository.save(order)
    order.confirm()
    repository.save(order)
    return order


@pytest.fixture
def saved_draft(order: S, sqlite_orders: SqliteOrders[S, E]) -> S:
    add_book(order)
    sqlite_orders.save(order)
    return order


@pytest.fixture
def second_draft(sqlite_orders: SqliteOrders[S, E], saved_draft: S) -> S:
    other = sqlite_orders.get(saved_draft.order_id)
    assert other is not None
    return other


@pytest.fixture
def pending_confirmation(order: S) -> S:
    add_book(order)
    order.confirm()
    return order


@pytest.fixture
def fail_first_delivery(broker: Broker, connection: Connection) -> list[DomainEvent | DataclassEvent]:
    attempts: list[DomainEvent | DataclassEvent] = []

    def notify(event: DomainEvent | DataclassEvent) -> None:
        assert not connection.in_transaction
        attempts.append(event)
        if len(attempts) == 1:
            raise RuntimeError('delivery failed')

    if isinstance(broker, EventBroker):
        _ = broker.instance(DomainEvent)(notify)
    else:
        _ = broker.instance(DataclassEvent)(notify)
    return attempts
