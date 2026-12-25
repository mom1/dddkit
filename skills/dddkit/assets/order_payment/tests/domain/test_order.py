from __future__ import annotations

import sys
from copy import deepcopy
from decimal import Decimal, Inexact, localcontext
from uuid import UUID

import pytest

import alternatives.dataclasses as dc
import alternatives.draft.order.domain as pd
from alternatives.draft.order.domain import AlreadyConfirmed, DuplicateProduct, EmptyOrder, OrderId, ProductId
from tests.factories import OrderFactory
from tests.orders import BOOK_PRICE, Order, S, add_book, change_book_quantity, overwrite_book_line, restore_order


def test_cannot_remove_a_missing_line(order: Order) -> None:
    with pytest.raises(pd.LineNotFound):
        order.remove_line(ProductId('missing'))


def test_cannot_remove_a_confirmed_line(order: Order) -> None:
    add_book(order)
    order.confirm()

    with pytest.raises(AlreadyConfirmed):
        order.remove_line(ProductId('book'))

    assert ProductId('book') in order.lines


@pytest.mark.parametrize('model', [pd.Order, dc.Order], ids=['pydantic', 'dataclasses'])
def test_default_order_id_is_fresh_and_shared_with_creation_event(model: type[pd.Order | dc.Order]) -> None:
    draft = model()
    created = model.new()
    expected_version = 7 if sys.version_info >= (3, 14) else 4
    assert UUID(draft.order_id).version == expected_version
    assert UUID(created.order_id).version == expected_version
    assert draft.order_id != created.order_id
    assert not draft.get_events()
    (event,) = created.get_events()
    assert isinstance(event, (pd.Order.Created, dc.Order.Created))
    assert event.order_id == created.order_id


@pytest.mark.parametrize('model', [pd.Order, dc.Order], ids=['pydantic', 'dataclasses'])
def test_creation_is_explicit(model: type[pd.Order | dc.Order]) -> None:
    created = model.new(OrderId('new'))
    assert created.order_id == OrderId('new')
    assert len(created.get_events()) == 1
    assert isinstance(created.get_events()[0], model.Created)
    assert not model(order_id=OrderId('loaded')).get_events()


@pytest.mark.parametrize('quantity', [pd.Quantity, dc.Quantity], ids=['pydantic', 'dataclasses'])
@pytest.mark.parametrize(
    'value', [0, -1, True, 1.5, 1.0, '1'], ids=['zero', 'negative', 'bool', 'fraction', 'whole-float', 'string']
)
def test_quantity_must_be_a_positive_integer(quantity: type[pd.Quantity | dc.Quantity], value: int) -> None:
    with pytest.raises(ValueError, match=r'greater_than|int_type|Quantity must be a positive integer'):
        _ = quantity(value=value)


def test_nonfinite_price_does_not_change_order(order: Order) -> None:
    pending = tuple(order.get_events())
    with pytest.raises(ValueError, match='finite'):
        add_book(order, count=1, price=Decimal('NaN'))
    assert not order.lines
    assert tuple(order.get_events()) == pending


def test_lines_are_indexed_by_product_and_belong_to_one_order(order: Order) -> None:
    other = type(order).new(OrderId('other'))
    add_book(order)
    assert list(order.lines) == ['book']
    add_book(order, count=3, product='pen')

    indexed = {key: (line.product_id, line.quantity.value, line.unit_price) for key, line in order.lines.items()}
    assert indexed == {'book': ('book', 2, BOOK_PRICE), 'pen': ('pen', 3, BOOK_PRICE)}
    assert not other.lines


@pytest.mark.parametrize('confirmed', [False, True])
def test_restore_keeps_lines_without_recording_changes(order: S, confirmed: bool) -> None:
    add_book(order)
    expected_lines = deepcopy(order.lines)

    restored = restore_order(order, confirmed=confirmed)

    assert type(restored) is type(order)
    assert restored.lines == expected_lines
    assert restored.lines[ProductId('book')].quantity.value == 2
    assert restored.confirmed is confirmed
    assert not restored.get_events()


def test_confirmation_freezes_the_amount(order: Order) -> None:
    add_book(order, count=2, price=Decimal('62.75'))

    order.confirm()
    created, added, confirmed = order.get_events()
    assert isinstance(created, (pd.Order.Created, dc.Order.Created))
    assert isinstance(added, (pd.Order.LineAdded, dc.Order.LineAdded))
    assert isinstance(confirmed, (pd.Order.Confirmed, dc.Order.Confirmed))
    overwrite_book_line(order, count=3, price=Decimal(0))

    assert added.quantity.value == 2
    assert added.unit_price == Decimal('62.75')
    assert (confirmed.order_id, confirmed.amount) == ('order-1', Decimal('125.50'))
    assert confirmed.currency is pd.Currency.USD


def test_confirmation_ignores_the_callers_decimal_context(order: Order) -> None:
    add_book(order)
    add_book(order, count=1, product='pen')
    with localcontext() as context:
        context.prec = 3
        context.traps[Inexact] = True
        order.confirm()
        assert context.prec == 3

    confirmed = order.get_events()[-1]
    assert isinstance(confirmed, (pd.Order.Confirmed, dc.Order.Confirmed))
    assert confirmed.amount == Decimal('188.25')


@pytest.mark.parametrize(
    ('price', 'other_price'),
    [
        pytest.param('-0.01', None, id='negative'),
        pytest.param('1.005', None, id='fractional-cent'),
        pytest.param('1.0000000000000000000000000001', None, id='fraction-lost-in-product'),
        pytest.param('1', '1e-28', id='fraction-lost-in-sum'),
    ],
)
def test_confirmation_rejects_invalid_usd_total_without_changes(
    order: Order, price: str, other_price: str | None
) -> None:
    add_book(order, count=1, price=Decimal(price))
    if other_price is not None:
        add_book(order, count=1, price=Decimal(other_price), product='pen')
    lines = deepcopy(order.lines)
    pending = tuple(order.get_events())
    stamp = order.modified_at

    with localcontext() as context:
        context.clear_flags()
        with pytest.raises(ValueError, match='USD total'):
            order.confirm()
        assert not any(context.flags.values())

    assert not order.confirmed
    assert order.lines == lines
    assert order.modified_at == stamp
    assert tuple(order.get_events()) == pending


@pytest.mark.parametrize('price', ['NaN', 'sNaN', 'Infinity', '-Infinity', '1e1000000'])
def test_confirmation_rejects_nonfinite_usd_total_without_changes(order: Order, price: str) -> None:
    add_book(order, count=1)
    book = ProductId('book')
    line = order.lines[book]
    line.unit_price = Decimal(price)
    pending = tuple(order.get_events())

    with pytest.raises(ValueError, match='USD total must be finite'):
        order.confirm()

    assert not order.confirmed
    assert order.lines == {book: line}
    assert line.quantity.value == 1
    assert line.unit_price.as_tuple() == Decimal(price).as_tuple()
    assert tuple(order.get_events()) == pending


@pytest.mark.parametrize(
    ('price', 'count', 'expected_total'),
    [
        pytest.param('0.000', 1, '0', id='zero'),
        pytest.param('1.2300', 1, '1.23', id='trailing-zeros'),
        pytest.param('0.005', 2, '0.01', id='whole-cent-total-from-fractional-unit-price'),
        pytest.param('1234567890123456789012345678.99', 2, '2469135780246913578024691357.98', id='large-product'),
    ],
)
def test_confirmation_accepts_whole_cent_usd_total(order: Order, price: str, count: int, expected_total: str) -> None:
    add_book(order, count=count, price=Decimal(price))

    order.confirm()

    assert order.confirmed
    confirmed = order.get_events()[-1]
    assert isinstance(confirmed, (pd.Order.Confirmed, dc.Order.Confirmed))
    assert (confirmed.amount, confirmed.currency) == (Decimal(expected_total), pd.Currency.USD)


@pytest.mark.parametrize(
    ('price', 'other_price', 'amount'),
    [
        pytest.param('1000000000000000000000000000', '0.01', '1000000000000000000000000000.01', id='large-sum'),
        pytest.param('0.004', '0.006', '0.01', id='fractional-lines-add-to-whole-cent'),
    ],
)
def test_confirmation_checks_the_exact_sum_of_lines(order: Order, price: str, other_price: str, amount: str) -> None:
    add_book(order, count=1, price=Decimal(price))
    add_book(order, count=1, price=Decimal(other_price), product='pen')

    order.confirm()

    confirmed = order.get_events()[-1]
    assert isinstance(confirmed, (pd.Order.Confirmed, dc.Order.Confirmed))
    assert confirmed.amount == Decimal(amount)


def test_duplicate_has_both_ids_and_preserves_pending_changes(order: Order) -> None:
    add_book(order)
    pending = tuple(order.get_events())
    with pytest.raises(DuplicateProduct, match='already in the order') as error:
        add_book(order, 3)
    assert error.value.order_id == order.order_id
    assert error.value.product_id == 'book'
    assert len(order.lines) == 1
    assert order.lines[ProductId('book')].quantity.value == 2
    assert tuple(order.get_events()) == pending


def test_quantity_change_preserves_line_identity_and_records_each_new_value(order: Order) -> None:
    add_book(order)
    line = order.lines[ProductId('book')]

    change_book_quantity(order, 3)
    change_book_quantity(order, 3)
    change_book_quantity(order, 1)

    assert order.lines[ProductId('book')] is line
    assert line.quantity.value == 1
    _, added, increased, decreased = order.get_events()
    assert isinstance(added, (pd.Order.LineAdded, dc.Order.LineAdded))
    assert added.quantity.value == 2
    assert isinstance(increased, (pd.Order.LineQuantityChanged, dc.Order.LineQuantityChanged))
    assert isinstance(decreased, (pd.Order.LineQuantityChanged, dc.Order.LineQuantityChanged))
    assert (increased.product_id, increased.quantity.value) == (line.product_id, 3)
    assert (decreased.product_id, decreased.quantity.value) == (line.product_id, 1)


def test_quantity_change_requires_an_existing_line(order: Order) -> None:
    pending = tuple(order.get_events())
    with pytest.raises(pd.LineNotFound) as error:
        change_book_quantity(order, 1)
    assert error.value.order_id == order.order_id
    assert error.value.product_id == 'book'
    assert not order.lines
    assert tuple(order.get_events()) == pending


@pytest.mark.parametrize('check', ['check_nonempty', 'check_not_confirmed'])
def test_successful_check_does_not_change_the_order(order: Order, check: str) -> None:
    add_book(order)
    lines = deepcopy(order.lines)
    pending = tuple(order.get_events())
    getattr(order, check)()
    assert not order.confirmed
    assert order.lines == lines
    assert tuple(order.get_events()) == pending


@pytest.mark.parametrize('operation', ['check_nonempty', 'confirm'])
def test_empty_order_rejects_confirmation_without_new_events(order: Order, operation: str) -> None:
    pending = tuple(order.get_events())

    with pytest.raises(EmptyOrder, match='empty order') as error:
        getattr(order, operation)()

    assert error.value.order_id == order.order_id
    assert not order.confirmed
    assert not order.lines
    assert tuple(order.get_events()) == pending


@pytest.fixture
def confirmed_order(order: Order) -> Order:
    add_book(order)
    order.confirm()
    return order


@pytest.mark.parametrize('operation', ['check_not_confirmed', 'confirm'])
def test_repeated_confirmation_preserves_pending_events(confirmed_order: Order, operation: str) -> None:
    lines = deepcopy(confirmed_order.lines)
    pending = tuple(confirmed_order.get_events())

    with pytest.raises(AlreadyConfirmed, match='already confirmed') as error:
        getattr(confirmed_order, operation)()

    assert confirmed_order.lines == lines
    assert error.value.order_id == confirmed_order.order_id
    assert confirmed_order.confirmed
    assert tuple(confirmed_order.get_events()) == pending


@pytest.mark.parametrize('product', ['book', 'pen'])
def test_confirmed_order_rejects_adding_a_book(confirmed_order: Order, product: str) -> None:
    pending = tuple(confirmed_order.get_events())

    with pytest.raises(AlreadyConfirmed, match='already confirmed'):
        add_book(confirmed_order, product=product)

    assert confirmed_order.confirmed
    assert len(confirmed_order.lines) == 1
    assert confirmed_order.lines[ProductId('book')].quantity.value == 2
    assert tuple(confirmed_order.get_events()) == pending


@pytest.mark.parametrize('quantity', [3, 2], ids=['different-quantity', 'same-quantity'])
def test_confirmed_order_rejects_setting_quantity(confirmed_order: Order, quantity: int) -> None:
    pending = tuple(confirmed_order.get_events())

    with pytest.raises(AlreadyConfirmed):
        change_book_quantity(confirmed_order, quantity)

    assert confirmed_order.lines[ProductId('book')].quantity.value == 2
    assert tuple(confirmed_order.get_events()) == pending


def test_pydantic_round_trip_does_not_create_events() -> None:
    order = pd.Order.new(OrderId('existing'))
    add_book(order)
    order.confirm()
    for restored in (
        pd.Order.model_validate(order.model_dump()),
        pd.Order.model_validate_json(order.model_dump_json()),
    ):
        assert restored.confirmed
        assert restored.lines == order.lines
        assert not restored.get_events()


def test_pydantic_line_key_must_match_the_product() -> None:
    order = OrderFactory.build(OrderId('existing'))
    assert not order.get_events()
    add_book(order)
    book = order.lines[ProductId('book')]

    with pytest.raises(ValueError, match='Line key must match its product ID'):
        _ = pd.Order(order_id=order.order_id, lines={ProductId('pen'): book})


def test_dataclass_line_key_must_match_the_product() -> None:
    order = dc.Order.new(OrderId('existing'))
    add_book(order)
    book = order.lines[ProductId('book')]

    with pytest.raises(ValueError, match='Line key must match its product ID'):
        _ = dc.Order(order_id=order.order_id, lines={ProductId('pen'): book})


def test_an_empty_confirmed_snapshot_is_invalid(order: Order) -> None:
    with pytest.raises(ValueError, match='Confirmed order must contain a line'):
        _ = type(order)(order_id=order.order_id, confirmed=True)
