from __future__ import annotations

from dddkit.stories import AwaitCall
from dishka import FromDishka

from app.integrations.dishka import inject
from app.order import broker
from app.order.application import ApplyReservation, CompletePicking
from app.order.domain import OrderId, ProductId
from app.warehouse.contracts import Counts, PickingCompleted, StockReservationFailed, StockReserved


def _quantities(counts: Counts) -> dict[ProductId, int]:
    return {ProductId(sku): quantity for sku, quantity in counts.items()}


@broker.instance(StockReserved)
@inject
async def stock_reserved(event: StockReserved, apply: FromDishka[AwaitCall[ApplyReservation]]) -> None:
    _ = await apply(order_id=OrderId(event.order_id), quantities=_quantities(event.quantities))


@broker.instance(StockReservationFailed)
@inject
async def reservation_failed(event: StockReservationFailed, apply: FromDishka[AwaitCall[ApplyReservation]]) -> None:
    _ = await apply(order_id=OrderId(event.order_id), quantities=None)


@broker.instance(PickingCompleted)
@inject
async def picking_completed(event: PickingCompleted, complete: FromDishka[AwaitCall[CompletePicking]]) -> None:
    _ = await complete(order_id=OrderId(event.order_id), quantities=_quantities(event.quantities))
