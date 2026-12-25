from __future__ import annotations

from typing import Protocol

import pytest

import alternatives.dataclasses as dc
import alternatives.draft.order.domain as pd
from alternatives.draft.order.domain import OrderId
from tests.orders import Order


class ModelRequest(Protocol):
    param: type[Order]


@pytest.fixture(params=[pd.Order, dc.Order], ids=['pydantic', 'dataclasses'])
def order(request: ModelRequest) -> Order:
    return request.param.new(OrderId('order-1'))
