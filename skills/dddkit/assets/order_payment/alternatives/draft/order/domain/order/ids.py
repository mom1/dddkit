from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import NewType

OrderId = NewType('OrderId', str)
ProductId = NewType('ProductId', str)

_uuid_factory: Callable[[], uuid.UUID] = getattr(uuid, 'uuid7', uuid.uuid4)


def new_order_id() -> OrderId:
    return OrderId(str(_uuid_factory()))
