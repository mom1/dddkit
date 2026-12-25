from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from sqlite3 import Connection

from dishka import Container, Provider, Scope

from app.integrations.dishka import dishka_context
from app.integrations.outbox import OutboxWorker
from app.order import broker
from app.order.api import events as order_handlers
from app.order.application import (
    AddToCart,
    ApplyReservation,
    CartOffers,
    CartReader,
    Carts,
    Checkout,
    CheckoutAttempt,
    Clock,
    CompletePicking,
    ExpirePendingOrders,
    NewOrders,
    Offers,
    OrderReader,
    Orders,
    OverdueOrders,
    RepeatOrder,
)
from app.order.domain import OrderDomainEvent
from app.order.infrastructure import (
    CartChangesHandler,
    CartDAO,
    CartRepository,
    Catalog,
    InMemoryCartDAO,
    InMemoryOrderDAO,
    MemoryStorage,
    OrderChangesHandler,
    OrderDAO,
    OrderRepository,
    create_schema,
)
from app.order.infrastructure.integration import events as order_exports, warehouse as warehouse_adapter

# Import the static subscriptions once, independently of the number of containers.
_ = order_handlers, order_exports, warehouse_adapter

Publish = Callable[[OrderDomainEvent], None]


def utc_clock() -> Clock:
    return lambda: datetime.now(timezone.utc)


def offers(catalog: Catalog) -> Offers:
    return catalog.for_items


def delivery(container: Container) -> Publish:
    def publish(event: OrderDomainEvent) -> None:
        with dishka_context(container):
            broker.publish(event)

    return publish


def worker(orders: OrderRepository, publish: Publish) -> OutboxWorker[OrderDomainEvent]:
    return OutboxWorker(orders, publish)


def order_provider(storage: Connection | MemoryStorage) -> Provider:
    if isinstance(storage, Connection):
        create_schema(storage)

    def carts(handler: CartChangesHandler) -> CartRepository:
        dao = CartDAO(storage) if isinstance(storage, Connection) else InMemoryCartDAO(storage)
        return CartRepository(dao, handler)

    def orders(handler: OrderChangesHandler) -> OrderRepository:
        dao = OrderDAO(storage) if isinstance(storage, Connection) else InMemoryOrderDAO(storage)
        return OrderRepository(dao, handler)

    provider = Provider(scope=Scope.APP)
    _ = provider.provide_all(utc_clock, offers, delivery)
    _ = provider.alias(Catalog, provides=CartOffers)
    _ = provider.provide_all(CartChangesHandler, OrderChangesHandler, carts, orders)
    for port in (CartReader, Carts):
        _ = provider.alias(CartRepository, provides=port)
    for port in (OrderReader, Orders, NewOrders, OverdueOrders):
        _ = provider.alias(OrderRepository, provides=port)
    _ = provider.provide_all(AddToCart, RepeatOrder, CheckoutAttempt, Checkout, CompletePicking, ApplyReservation)
    _ = provider.provide_all(ExpirePendingOrders, worker)
    return provider
