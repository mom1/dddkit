from __future__ import annotations

from dishka import FromDishka

from app.integrations.dishka import inject
from app.integrations.transport import Transport
from app.order import ORDER_PICKED, broker
from app.order.domain import OrderPicked


# Subclasses may carry private fields outside the public contract.
@broker.register(lambda event: type(event) is OrderPicked)
@inject
def publish_picked(event: OrderPicked, transport: FromDishka[Transport]) -> None:
    with transport.transaction():
        transport.enqueue(ORDER_PICKED, str(event.id), event.model_dump_json())
