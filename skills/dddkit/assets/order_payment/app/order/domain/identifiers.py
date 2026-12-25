from __future__ import annotations

from typing import Annotated, NewType
from uuid import uuid4

from pydantic import Field

CartId = NewType('CartId', str)
CustomerId = NewType('CustomerId', str)
OrderId = NewType('OrderId', str)
ProductId = NewType('ProductId', str)
NonEmptyProductId = Annotated[ProductId, Field(min_length=1)]


def new_cart_id() -> CartId:
    return CartId(str(uuid4()))


def new_order_id() -> OrderId:
    return OrderId(str(uuid4()))
