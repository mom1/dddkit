from __future__ import annotations

from typing import Annotated, ClassVar, Literal

from dddkit.pydantic import DomainEvent
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter

WAREHOUSE_COMMANDS = 'warehouse'
WAREHOUSE_REPLIES = 'order'

Identifier = Annotated[str, Field(min_length=1)]
Counts = dict[Identifier, Annotated[int, Field(ge=0, strict=True)]]


class Message(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra='forbid', frozen=True, strict=True)

    order_id: Identifier


class ReserveStock(Message):
    kind: Literal['ReserveStock'] = 'ReserveStock'
    items: dict[Identifier, Annotated[int, Field(gt=0)]] = Field(min_length=1)


class StartPicking(Message):
    kind: Literal['StartPicking'] = 'StartPicking'


class ReleaseStock(Message):
    kind: Literal['ReleaseStock'] = 'ReleaseStock'


class StockReserved(Message, DomainEvent):
    kind: Literal['StockReserved'] = 'StockReserved'
    quantities: Counts


class StockReservationFailed(Message, DomainEvent):
    kind: Literal['StockReservationFailed'] = 'StockReservationFailed'
    reason: Literal['refused']


class PickingCompleted(Message, DomainEvent):
    kind: Literal['PickingCompleted'] = 'PickingCompleted'
    quantities: Counts


Command = ReserveStock | StartPicking | ReleaseStock
Response = StockReserved | StockReservationFailed | PickingCompleted
commands = TypeAdapter(Annotated[Command, Field(discriminator='kind')])


def _require_delivery_metadata(event: Response) -> Response:
    # DomainEvent defaults are for new events, never for reconstructing a delivery.
    for field in ('id', 'occurred_on'):
        if field not in event.model_fields_set:
            raise ValueError(f'Missing {field} in warehouse reply')
    return event


responses = TypeAdapter(Annotated[Response, Field(discriminator='kind'), AfterValidator(_require_delivery_metadata)])
