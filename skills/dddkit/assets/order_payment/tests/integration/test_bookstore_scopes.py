from __future__ import annotations

from contextlib import closing
from decimal import Decimal
from sqlite3 import Connection, connect

import pytest
from dddkit.pydantic import EventBroker
from dddkit.stories import AwaitCall
from dishka import Container, FromDishka

from app.container import build_container
from app.integrations.dishka import dishka_context, inject
from app.integrations.outbox import OutboxWorker
from app.integrations.transport import Transport
from app.order import ORDER_PICKED, OrderPicked, broker
from app.order.application import AddToCart, CartReader, Carts, NewOrders, Orders, OverdueOrders, RepeatOrder
from app.order.domain import OrderDomainEvent, OrderId
from app.order.infrastructure import CartRepository, MemoryStorage, OrderRepository


def test_order_dependencies_are_shared_only_within_one_app(connection: Connection) -> None:
    with closing(build_container(MemoryStorage(), connection, {})) as root:
        orders = root.get(OrderRepository)
        carts = root.get(CartRepository)
        add = root.get(AwaitCall[AddToCart])
        worker = root.get(OutboxWorker[OrderDomainEvent])
        assert root.get(RepeatOrder).add is add
        assert root.get(AddToCart).carts is carts
        assert root.get(CartReader) is root.get(Carts) is carts
        assert root.get(NewOrders) is root.get(Orders) is root.get(OverdueOrders) is orders
        assert worker.outbox is orders
        with root() as first, root() as second:
            assert first.get(OrderRepository) is second.get(OrderRepository) is orders
            assert first.get(CartRepository) is second.get(CartRepository) is carts
            assert first.get(AddToCart) is second.get(AddToCart) is root.get(AddToCart)
            assert first.get(AwaitCall[AddToCart]) is second.get(AwaitCall[AddToCart]) is add
            assert first.get(OutboxWorker[OrderDomainEvent]) is second.get(OutboxWorker[OrderDomainEvent]) is worker

    with closing(build_container(MemoryStorage(), connection, {})) as other:
        assert other.get(OrderRepository).changes_handler is not orders.changes_handler
        assert other.get(CartRepository).changes_handler is not carts.changes_handler
        assert other.get(AwaitCall[AddToCart]) is not add


def test_nested_delivery_restores_the_outer_container(connection: Connection) -> None:
    outer_event = OrderPicked(order_id=OrderId('outer'), amount=Decimal(1), currency='USD')
    inner_event = OrderPicked(order_id=OrderId('inner'), amount=Decimal(2), currency='USD')
    with (
        closing(build_container(MemoryStorage(), connection, {})) as outer,
        closing(connect(':memory:')) as separate,
        closing(build_container(MemoryStorage(), separate, {})) as inner,
    ):
        with dishka_context(outer):
            inner.get(OutboxWorker[OrderDomainEvent]).publish(inner_event)
            broker.publish(outer_event)
        assert outer.get(Transport).pending(ORDER_PICKED) == [(str(outer_event.id), outer_event.model_dump_json())]
        assert inner.get(Transport).pending(ORDER_PICKED) == [(str(inner_event.id), inner_event.model_dump_json())]
    with pytest.raises(RuntimeError, match='dishka_context'):
        broker.publish(outer_event)


def test_failed_export_restores_container_context(connection: Connection) -> None:
    event = OrderPicked(order_id=OrderId('one'), amount=Decimal(1), currency='USD')
    with closing(build_container(MemoryStorage(), connection, {})) as root:
        publish = root.get(OutboxWorker[OrderDomainEvent]).publish
        publish(event)
        with pytest.raises(ValueError, match='Conflicting message'):
            publish(event.model_copy(update={'amount': Decimal(2)}))
        with pytest.raises(RuntimeError, match='dishka_context'):
            broker.publish(event)


async def test_sync_and_async_handlers_use_the_app_container(connection: Connection) -> None:
    local = EventBroker()
    seen: list[Container] = []

    @local.instance(OrderPicked)
    @inject
    def record(_event: OrderPicked, container: FromDishka[Container]) -> None:
        seen.append(container)

    event = OrderPicked(order_id=OrderId('one'), amount=Decimal(1), currency='USD')
    with closing(build_container(MemoryStorage(), connection, {})) as root, dishka_context(root):
        local.publish(event)

        @local.instance(OrderPicked)
        @inject
        async def record_async(_event: OrderPicked, container: FromDishka[Container]) -> None:
            seen.append(container)

        await local.async_publish(event)
        assert seen == [root, root, root]
