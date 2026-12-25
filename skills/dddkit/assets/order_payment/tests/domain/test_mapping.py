from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
from sqlite3 import Row, connect
from typing import cast

import pytest

from alternatives.dataclasses import to_order as to_dataclass_order
from alternatives.draft.order.domain import ProductId
from alternatives.draft.order.infrastructure import to_order
from tests.orders import Order

MODIFIED_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)

RestoreOrder = Callable[[object], Order]
both_mappers = pytest.mark.parametrize('restore', [to_order, to_dataclass_order], ids=['pydantic', 'dataclasses'])


def order_row(price: str = '62.75', *, order_id: str = 'order-1') -> Row:
    with closing(connect(':memory:')) as db:
        db.row_factory = Row
        return cast(
            'Row',
            db.execute(
                """SELECT ? AS order_id, 1 AS confirmed, ? AS modified_at,
                          'book' AS product_id, 2 AS quantity, ? AS price""",
                (order_id, MODIFIED_AT.isoformat(), price),
            ).fetchone(),
        )


@both_mappers
@pytest.mark.parametrize('price', ['NaN', 'Infinity', '-Infinity'])
def test_mapping_rejects_nonfinite_price(restore: RestoreOrder, price: str) -> None:
    with pytest.raises(ValueError, match='finite'):
        _ = restore([order_row(price)])


@both_mappers
def test_mapping_rejects_duplicate_rows(restore: RestoreOrder) -> None:
    row = order_row()
    with pytest.raises(ValueError, match='Duplicate stored product'):
        _ = restore([row, row])


@both_mappers
def test_mapping_restores_confirmed_lines_without_events(restore: RestoreOrder) -> None:
    restored = restore([order_row()])
    assert restored.modified_at == MODIFIED_AT
    assert restored.confirmed
    assert restored.lines[ProductId('book')].subtotal() == Decimal('125.50')
    assert not restored.get_events()


@both_mappers
def test_mapping_rejects_rows_from_different_orders(restore: RestoreOrder) -> None:
    with pytest.raises(ValueError, match='Different order'):
        _ = restore([order_row(), order_row(order_id='order-2')])


@both_mappers
def test_mapping_requires_a_root_row(restore: RestoreOrder) -> None:
    with pytest.raises(ValueError, match='Missing order'):
        _ = restore([])


@both_mappers
def test_same_mapper_restores_a_dictionary_and_sqlite_rows(restore: RestoreOrder) -> None:
    record = {
        'order_id': 'order-1',
        'modified_at': MODIFIED_AT.isoformat(),
        'confirmed': True,
        'lines': {'book': {'product_id': 'book', 'quantity': 2, 'price': '62.75'}},
    }

    restored = restore(record)

    assert restored == restore([order_row()])
    assert not restored.get_events()


@both_mappers
def test_order_mapper_rejects_a_line_instead_of_an_order(restore: RestoreOrder) -> None:
    with pytest.raises(TypeError, match='dict'):
        _ = restore({'product_id': 'book', 'quantity': 1, 'price': '5.00'})


@both_mappers
def test_order_mapper_rejects_unsupported_sources(restore: RestoreOrder) -> None:
    with pytest.raises(TypeError, match='Cannot map tuple to Order'):
        _ = restore((order_row(),))


def test_order_mapper_rejects_an_untyped_nested_line() -> None:
    malformed = ('book', 1, '5.00')

    with pytest.raises(TypeError, match='Cannot map tuple to Line'):
        _ = to_order([order_row(), malformed])
