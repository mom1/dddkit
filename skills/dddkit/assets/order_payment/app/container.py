from __future__ import annotations

from decimal import Decimal
from sqlite3 import Connection
from typing import TypeVar

from dddkit.stories import AwaitCall, Story
from dishka import Container, Provider, Scope, make_container

from app.integrations.transport import Transport
from app.order.domain import ProductId
from app.order.infrastructure import Catalog, MemoryStorage
from app.order.providers import order_provider
from app.payment.simulator import Payment
from app.warehouse.simulator import Warehouse

ST = TypeVar('ST', bound=Story)


def runner(story: ST) -> AwaitCall[ST]:
    return AwaitCall(story)


def build_container(
    storage: Connection | MemoryStorage, services: Connection, prices: dict[ProductId, Decimal], *overrides: Provider
) -> Container:
    def transport() -> Transport:
        return Transport(services)

    def catalog(stock: Warehouse) -> Catalog:
        return Catalog(prices, stock.available)

    app = Provider(scope=Scope.APP)
    _ = app.provide_all(transport, Warehouse, Payment, catalog, runner)
    return make_container(order_provider(storage), app, *overrides)
