from __future__ import annotations

from uuid import UUID

from dishka import Container, FromDishka

from app.integrations.dishka import dishka_context, inject
from app.integrations.transport import Transport
from app.order import broker
from app.order.domain import OrderCancelled, OrderCreated, OrderPlaced
from app.warehouse.contracts import (
    WAREHOUSE_COMMANDS,
    WAREHOUSE_REPLIES,
    Command,
    PickingCompleted,
    ReleaseStock,
    ReserveStock,
    StartPicking,
    commands,
    responses,
)

from ..persistence.order.repository import OrderRepository  # noqa: TID252 - stay within infrastructure


def _send(transport: Transport, source: UUID, command: Command) -> None:
    with transport.transaction():
        transport.enqueue(WAREHOUSE_COMMANDS, str(source), command.model_dump_json())


@broker.instance(OrderCreated)
@inject
def request_stock(event: OrderCreated, orders: FromDishka[OrderRepository], transport: FromDishka[Transport]) -> None:
    order = orders.by_id(event.order_id)
    if order.placed_at is None and order.cancelled_at is None:
        items = {str(sku): qty for sku, qty in sorted(order.requested.items())}
        _send(transport, event.id, ReserveStock(order_id=event.order_id, items=items))


@broker.instance(OrderPlaced)
@inject
def start_picking(event: OrderPlaced, orders: FromDishka[OrderRepository], transport: FromDishka[Transport]) -> None:
    order = orders.by_id(event.order_id)
    if order.cancelled_at is None and order.picked_at is None:
        _send(transport, event.id, StartPicking(order_id=event.order_id))


@broker.instance(OrderCancelled)
@inject
def release_reservation(event: OrderCancelled, transport: FromDishka[Transport]) -> None:
    _send(transport, event.id, ReleaseStock(order_id=event.order_id))


async def receive_warehouse_replies(root: Container) -> None:
    transport = root.get(Transport)

    async def publish(source: str, payload: str) -> None:
        command = commands.validate_json(transport.original(WAREHOUSE_COMMANDS, source))
        event = responses.validate_json(payload)
        expected = StartPicking if isinstance(event, PickingCompleted) else ReserveStock
        if command.order_id != event.order_id or not isinstance(command, expected):
            raise ValueError('Response does not match command')
        with dishka_context(root):
            await broker.async_publish(event)

    await transport.consume(WAREHOUSE_REPLIES, publish)
