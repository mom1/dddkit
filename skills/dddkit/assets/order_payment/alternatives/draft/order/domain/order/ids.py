from __future__ import annotations

import sys
import uuid
from collections.abc import Callable
from typing import NewType

OrderId = NewType('OrderId', str)
ProductId = NewType('ProductId', str)

_uuid_factory: Callable[[], uuid.UUID] = uuid.uuid7 if sys.version_info >= (3, 14) else uuid.uuid4


def new_order_id() -> OrderId:
    return OrderId(str(_uuid_factory()))
