from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, Overflow, localcontext
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.order.domain import (
    Adjustment,
    AdjustmentReason,
    CancellationReason,
    CartId,
    CartOffer,
    CartOfferItem,
    CustomerId,
    Offer,
    Order,
    OrderLine,
    ProductId,
    ShoppingCart,
    Shortage,
)

BOOK = ProductId('book')
PEN = ProductId('pen')
SOLD = ProductId('sold')
GONE = ProductId('gone')
CUSTOMER = CustomerId('customer')
CART = CartId('cart')
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def offers() -> dict[ProductId, Offer]:
    return {
        BOOK: Offer(price=Decimal('2.25'), available=3),
        PEN: Offer(price=Decimal('0.50'), available=8),
        SOLD: Offer(price=Decimal(1), available=0),
    }


@pytest.fixture
def cart() -> ShoppingCart:
    return ShoppingCart.new(CUSTOMER)


@pytest.fixture
def stocked_cart(cart: ShoppingCart, offers: dict[ProductId, Offer]) -> ShoppingCart:
    _ = cart.add({BOOK: 1}, offers)
    cart.clear_events()
    return cart


def test_new_cart_records_its_identity(cart: ShoppingCart) -> None:
    assert cart.cart_id == str(UUID(cart.cart_id))
    assert cart.cart_id != ShoppingCart.new(CUSTOMER).cart_id
    assert cart.customer_id == CUSTOMER
    assert cart.items == {}
    assert not cart.checked_out
    assert cart.modified_at is None
    (created,) = cart.get_events()
    assert isinstance(created, ShoppingCart.Created)
    assert created.cart_id == cart.cart_id
    assert 'cart_id' not in created.model_fields_set


def test_cart_restoration_requires_the_saved_id(cart: ShoppingCart) -> None:
    with pytest.raises(ValidationError) as error:
        _ = ShoppingCart.model_validate(cart.model_dump(exclude={'cart_id'}))
    assert error.value.errors()[0]['loc'] == ('cart_id',)


@pytest.mark.parametrize(
    ('price', 'available'),
    [(Decimal(-1), 1), (Decimal('NaN'), 1), (Decimal(1), -1), (Decimal(1), True)],
    ids=['negative-price', 'nonfinite-price', 'negative-stock', 'boolean-stock'],
)
def test_offer_rejects_invalid_price_or_stock(price: Decimal, available: int) -> None:
    with pytest.raises(ValidationError):
        _ = Offer(price=price, available=available)


@pytest.mark.parametrize('price', ['1.005', '0.001', '12.34001'])
def test_offer_rejects_fractional_cents_even_at_low_precision(price: str) -> None:
    with localcontext() as context:
        context.prec = 3
        with pytest.raises(ValidationError, match='price'):
            _ = Offer(price=Decimal(price), available=1)


def test_cart_sets_quantities_up_to_stock(stocked_cart: ShoppingCart, offers: dict[ProductId, Offer]) -> None:
    adjustments = stocked_cart.add({BOOK: 5, PEN: 2, SOLD: 1, GONE: 1}, offers)

    assert adjustments == {
        BOOK: Adjustment(reason=AdjustmentReason.QUANTITY_REDUCED, requested=5, accepted=3),
        SOLD: Adjustment(reason=AdjustmentReason.SOLD_OUT, requested=1, accepted=0),
        GONE: Adjustment(reason=AdjustmentReason.DISCONTINUED, requested=1, accepted=0),
    }
    assert {product: str(change) for product, change in adjustments.items()} == {
        BOOK: '5 -> 3',
        SOLD: 'sold out',
        GONE: 'discontinued',
    }
    assert stocked_cart.items == {BOOK: 3, PEN: 2}
    (changed,) = stocked_cart.get_events()
    assert isinstance(changed, ShoppingCart.ItemsSet)
    assert changed.items == {BOOK: 3, PEN: 2}
    assert stocked_cart.modified_at is None


@pytest.mark.parametrize(
    ('reason', 'accepted'),
    [
        (AdjustmentReason.SOLD_OUT, 1),
        (AdjustmentReason.DISCONTINUED, 1),
        (AdjustmentReason.QUANTITY_REDUCED, 0),
        (AdjustmentReason.QUANTITY_REDUCED, 2),
        (AdjustmentReason.QUANTITY_REDUCED, 3),
    ],
)
def test_adjustment_rejects_inconsistent_quantity(reason: AdjustmentReason, accepted: int) -> None:
    with pytest.raises(ValidationError, match='Invalid accepted quantity'):
        _ = Adjustment(reason=reason, requested=2, accepted=accepted)


def test_cart_skips_unavailable_products_without_removing_existing_items(stocked_cart: ShoppingCart) -> None:
    assert stocked_cart.add({BOOK: 2}, {}) == {
        BOOK: Adjustment(reason=AdjustmentReason.DISCONTINUED, requested=2, accepted=0),
    }
    assert stocked_cart.items == {BOOK: 1}
    assert not stocked_cart.get_events()


def test_equal_cart_quantity_is_not_a_change(stocked_cart: ShoppingCart, offers: dict[ProductId, Offer]) -> None:
    assert stocked_cart.add({BOOK: 1}, offers) == {}
    assert not stocked_cart.get_events()


@pytest.mark.parametrize('invalid', [0, -1, True], ids=['zero', 'negative', 'boolean'])
def test_invalid_cart_request_changes_nothing(
    stocked_cart: ShoppingCart, offers: dict[ProductId, Offer], invalid: int
) -> None:
    with pytest.raises(ValidationError):
        _ = stocked_cart.add({PEN: 2, GONE: invalid}, offers)

    assert stocked_cart.items == {BOOK: 1}
    assert not stocked_cart.get_events()


def test_cart_removes_an_existing_product(stocked_cart: ShoppingCart) -> None:
    stocked_cart.remove(BOOK)

    assert stocked_cart.items == {}
    (removed,) = stocked_cart.get_events()
    assert isinstance(removed, ShoppingCart.ItemRemoved)
    assert removed.product == BOOK


def test_removing_an_absent_product_is_not_a_change(stocked_cart: ShoppingCart) -> None:
    stocked_cart.remove(GONE)

    assert stocked_cart.items == {BOOK: 1}
    assert not stocked_cart.get_events()


@pytest.fixture
def closed_cart(stocked_cart: ShoppingCart) -> ShoppingCart:
    return stocked_cart.model_copy(update={'checked_out': True, 'modified_at': NOW})


def test_closed_cart_round_trips_without_pending_events(closed_cart: ShoppingCart) -> None:
    restored = ShoppingCart.model_validate_json(closed_cart.model_dump_json())

    assert restored.model_dump() == closed_cart.model_dump()
    assert restored.checked_out
    assert restored.modified_at == NOW
    assert not restored.get_events()


def test_closed_cart_rejects_addition(closed_cart: ShoppingCart, offers: dict[ProductId, Offer]) -> None:
    with pytest.raises(ValueError, match='closed'):
        _ = closed_cart.add({PEN: 1}, offers)

    assert closed_cart.items == {BOOK: 1}
    assert closed_cart.checked_out
    assert not closed_cart.get_events()


def test_closed_cart_rejects_removal(closed_cart: ShoppingCart) -> None:
    with pytest.raises(ValueError, match='closed'):
        closed_cart.remove(BOOK)

    assert closed_cart.items == {BOOK: 1}
    assert closed_cart.checked_out
    assert not closed_cart.get_events()


def cart_offer(items: dict[ProductId, int], offers: dict[ProductId, Offer]) -> CartOffer:
    cart = ShoppingCart(cart_id=CART, customer_id=CUSTOMER, items=items)
    return CartOffer.for_cart(cart, offers)


def test_cart_offer_keeps_missing_products_and_ignores_unrequested_ones(offers: dict[ProductId, Offer]) -> None:
    offer = cart_offer({BOOK: 1, GONE: 2}, offers)

    assert {item.product_id for item in offer.items} == {BOOK, GONE}
    assert not offer.sufficient
    assert offer.shortages[GONE].available == 0
    assert offer.shortages[GONE].requested == 2


@pytest.mark.parametrize('product', [GONE, SOLD], ids=['discontinued', 'out-of-stock'])
def test_order_line_requires_a_fulfillable_offer(product: ProductId, offers: dict[ProductId, Offer]) -> None:
    item = CartOfferItem(product_id=product, requested=1, offer=offers.get(product))
    with pytest.raises(Shortage) as error:
        _ = OrderLine.from_offer(item)
    assert error.value.items[product].available == 0


@pytest.mark.parametrize(
    ('cart_id', 'customer_id', 'quantity'),
    [
        pytest.param(CartId('other'), CUSTOMER, 1, id='cart'),
        pytest.param(CART, CustomerId('other'), 1, id='customer'),
        pytest.param(CART, CUSTOMER, 2, id='quantity'),
    ],
)
def test_cart_offer_rejects_another_request(
    cart_id: CartId, customer_id: CustomerId, quantity: int, offers: dict[ProductId, Offer]
) -> None:
    offer = cart_offer({BOOK: 1}, offers)
    cart = ShoppingCart(cart_id=cart_id, customer_id=customer_id, items={BOOK: quantity})

    with pytest.raises(ValueError, match='does not match'):
        offer.require_match(cart)


def test_cart_offer_rejects_duplicate_products(offers: dict[ProductId, Offer]) -> None:
    item = CartOfferItem(product_id=BOOK, requested=1, offer=offers[BOOK])
    with pytest.raises(ValidationError, match='Duplicate product'):
        _ = CartOffer(cart_id=CART, customer_id=CUSTOMER, items=(item, item))


@pytest.fixture
def pending_order(offers: dict[ProductId, Offer]) -> Order:
    return Order.create(cart_offer({BOOK: 3, PEN: 2}, offers))


def test_order_acceptance_records_identity_at_creation(pending_order: Order) -> None:
    assert pending_order.order_id == str(UUID(pending_order.order_id))
    assert (pending_order.cart_id, pending_order.customer_id) == (CART, CUSTOMER)
    assert pending_order.created_at.utcoffset() == timedelta(0)
    assert pending_order.modified_at is None
    (created,) = pending_order.get_events()
    assert isinstance(created, Order.Created)
    assert created.order_id == pending_order.order_id
    assert 'order_id' not in created.model_fields_set
    assert 'occurred_on' not in created.model_fields_set
    assert created.occurred_on == pending_order.created_at


def test_order_restoration_requires_the_saved_id(pending_order: Order) -> None:
    with pytest.raises(ValidationError) as error:
        _ = Order.model_validate(pending_order.model_dump(exclude={'order_id'}))
    assert error.value.errors()[0]['loc'] == ('order_id',)


def test_order_acceptance_copies_request_and_price(offers: dict[ProductId, Offer]) -> None:
    items = {BOOK: 3, PEN: 2}
    cart = ShoppingCart(cart_id=CART, customer_id=CUSTOMER, items=items)
    offer = CartOffer.for_cart(cart, offers)
    cart.items[BOOK] = 1
    offers[BOOK] = Offer(price=Decimal(5), available=3)
    order = Order.create(offer)

    assert order.requested == {BOOK: 3, PEN: 2}
    assert order.actual == {BOOK: 3, PEN: 2}
    assert order.lines[BOOK].unit_price == Decimal('2.25')
    assert order.total == Decimal('7.75')


@pytest.mark.parametrize('items', [{BOOK: 4}, {GONE: 1}, {SOLD: 1}], ids=['partial-stock', 'discontinued', 'sold-out'])
def test_order_acceptance_never_caps_a_shortage(items: dict[ProductId, int], offers: dict[ProductId, Offer]) -> None:
    with pytest.raises(Shortage):
        _ = Order.create(cart_offer(items, offers))


def test_order_acceptance_rejects_an_empty_cart(offers: dict[ProductId, Offer]) -> None:
    with pytest.raises(ValueError, match=r'^Cannot create an empty order$') as error:
        _ = Order.create(cart_offer({}, offers))

    assert not isinstance(error.value, Shortage)


@pytest.mark.parametrize(
    ('quantity', 'expected_error'),
    [
        pytest.param(0, 'greater_than', id='zero'),
        pytest.param(-2, 'greater_than', id='negative'),
        pytest.param(True, 'int_type', id='boolean'),
    ],
)
def test_cart_offer_rejects_invalid_quantity(
    quantity: int, expected_error: str, offers: dict[ProductId, Offer]
) -> None:
    with pytest.raises(ValidationError) as error:
        _ = CartOfferItem(product_id=BOOK, requested=quantity, offer=offers[BOOK])

    (issue,) = error.value.errors()
    assert issue['loc'] == ('requested',)
    assert issue['type'] == expected_error


def test_order_restoration_requires_an_aware_time(pending_order: Order) -> None:
    with pytest.raises(ValueError, match='timezone_aware'):
        _ = Order.model_validate({**pending_order.model_dump(), 'created_at': NOW.replace(tzinfo=None)})


@pytest.mark.parametrize(
    ('requested', 'actual'), [(1, 2), (1, -1), (0, 0)], ids=['excess', 'negative', 'zero-requested']
)
def test_order_line_validates_snapshot_quantities(requested: int, actual: int) -> None:
    with pytest.raises(ValidationError):
        _ = OrderLine(requested_quantity=requested, actual_quantity=actual, unit_price=Decimal(1))


def test_pending_order_expires_at_exactly_one_hour(pending_order: Order) -> None:
    assert not pending_order.expired(pending_order.created_at + timedelta(minutes=59, seconds=59))
    assert pending_order.expired(pending_order.created_at + timedelta(hours=1))


def test_order_expiry_measures_elapsed_time_across_clock_changes(pending_order: Order) -> None:
    zone = ZoneInfo('America/New_York')
    accepted = datetime(2026, 11, 1, 1, 15, tzinfo=zone)
    order = pending_order.model_copy(update={'created_at': accepted})

    assert order.expired(accepted.replace(fold=1))


def test_order_expiry_requires_an_aware_time(pending_order: Order) -> None:
    with pytest.raises(ValueError, match='timezone-aware datetime'):
        _ = pending_order.expired(NOW.replace(tzinfo=None))


@pytest.fixture
def placed_order(pending_order: Order) -> Order:
    pending_order.reserve({BOOK: 2, PEN: 2})
    pending_order.clear_events()
    return pending_order


def test_reservation_reuses_unchanged_lines_and_records_only_changes(pending_order: Order) -> None:
    original = pending_order.lines

    pending_order.reserve({BOOK: 3})

    assert pending_order.lines[BOOK] is original[BOOK]
    assert original[PEN].actual_quantity == 2
    assert pending_order.lines[PEN].actual_quantity == 0
    _, placed = pending_order.get_events()
    assert isinstance(placed, Order.Placed)
    assert placed.changes == {PEN: 0}


def test_partial_reservation_places_order_without_losing_requested_quantities(pending_order: Order) -> None:
    pending_order.reserve({BOOK: 2})

    assert pending_order.actual == {BOOK: 2, PEN: 0}
    assert pending_order.requested == {BOOK: 3, PEN: 2}
    assert pending_order.total == Decimal('4.50')
    assert not pending_order.expired(pending_order.created_at + timedelta(hours=2))
    _, placed = pending_order.get_events()
    assert isinstance(placed, Order.Placed)
    assert placed.order_id == pending_order.order_id
    assert 'occurred_on' not in placed.model_fields_set
    assert pending_order.placed_at == placed.occurred_on


def test_partial_picking_records_the_final_amount(placed_order: Order) -> None:
    placed_order.pick({BOOK: 1})

    assert placed_order.actual == {BOOK: 1, PEN: 0}
    assert placed_order.requested == {BOOK: 3, PEN: 2}
    assert placed_order.total == Decimal('2.25')
    (picked,) = placed_order.get_events()
    assert isinstance(picked, Order.Picked)
    assert picked.order_id == placed_order.order_id
    assert 'occurred_on' not in picked.model_fields_set
    assert placed_order.picked_at == picked.occurred_on
    assert (picked.amount, picked.currency) == (Decimal('2.25'), 'USD')
    assert 'id' not in picked.model_dump()


def reserved_books(price: Decimal) -> Order:
    offers = {BOOK: Offer(price=price, available=2)}
    order = Order.create(cart_offer({BOOK: 2}, offers))
    order.reserve({BOOK: 2})
    return order


@pytest.mark.parametrize('price', ['12', '12.0', '12.000'])
def test_usd_total_and_picked_amount_have_two_decimal_places(price: str) -> None:
    order = reserved_books(Decimal(price))

    order.pick({BOOK: 1})

    picked = order.get_events()[-1]
    assert isinstance(picked, Order.Picked)
    assert str(order.total) == str(picked.amount) == '12.00'


@pytest.mark.parametrize(('price', 'error'), [('1e26', InvalidOperation), ('1e1000000', Overflow)])
def test_legacy_order_with_unrepresentable_amount_is_not_changed_by_picking(
    price: str, error: type[InvalidOperation | Overflow]
) -> None:
    snapshot = reserved_books(Decimal('12.50')).model_dump()
    snapshot['lines'] = {BOOK: {'requested_quantity': 2, 'actual_quantity': 2, 'unit_price': price}}
    order = Order.model_validate(snapshot)
    with pytest.raises(error):
        _ = order.total
    with pytest.raises(error):
        order.pick({BOOK: 1})

    assert order.picked_at is None
    assert order.actual == {BOOK: 2}
    assert not order.get_events()


def test_picked_order_round_trips_without_pending_events(placed_order: Order) -> None:
    placed_order.modified_at = NOW
    placed_order.pick({BOOK: 1})

    restored = Order.model_validate_json(placed_order.model_dump_json())

    assert restored.model_dump() == placed_order.model_dump()
    assert restored.actual == {BOOK: 1, PEN: 0}
    assert restored.total == Decimal('2.25')
    assert 'picked_payment' not in restored.model_dump()
    assert restored.modified_at == NOW
    assert placed_order.get_events()
    assert not restored.get_events()


def assert_cancelled_for_no_stock(order: Order) -> None:
    assert order.actual == {BOOK: 0, PEN: 0}
    assert order.requested == {BOOK: 3, PEN: 2}
    assert order.total == Decimal(0)
    assert order.cancellation_reason is CancellationReason.OUT_OF_STOCK
    (cancelled,) = order.get_events()
    assert isinstance(cancelled, Order.Cancelled)
    assert cancelled.reason is CancellationReason.OUT_OF_STOCK
    assert cancelled.order_id == order.order_id
    assert 'occurred_on' not in cancelled.model_fields_set
    assert order.cancelled_at == cancelled.occurred_on


def test_reservation_without_stock_cancels_instead_of_placing(pending_order: Order) -> None:
    pending_order.clear_events()

    pending_order.reserve({})

    assert_cancelled_for_no_stock(pending_order)
    assert pending_order.placed_at is None


def test_picking_without_stock_cancels_instead_of_picking(placed_order: Order) -> None:
    placed_at = placed_order.placed_at
    placed_order.pick({BOOK: 0, PEN: 0})

    assert_cancelled_for_no_stock(placed_order)
    assert placed_order.placed_at == placed_at
    assert placed_order.picked_at is None


def assert_reservation_unchanged(order: Order) -> None:
    assert order.actual == {BOOK: 3, PEN: 2}
    assert order.placed_at is None
    assert order.cancelled_at is None
    assert not order.get_events()


@pytest.mark.parametrize(
    ('quantities', 'product'),
    [
        pytest.param({PEN: 2, BOOK: 4}, BOOK, id='more-than-requested'),
        pytest.param({GONE: 0}, GONE, id='unknown-product'),
    ],
)
def test_invalid_reservation_rejects_unexpected_stock(
    pending_order: Order, quantities: dict[ProductId, int], product: ProductId
) -> None:
    pending_order.clear_events()

    with pytest.raises(ValueError, match=rf'^Unexpected stock quantity for {product}$'):
        pending_order.reserve(quantities)

    assert_reservation_unchanged(pending_order)


@pytest.mark.parametrize(
    ('quantity', 'expected_error'),
    [
        pytest.param(-1, 'greater_than_equal', id='negative'),
        pytest.param(True, 'int_type', id='boolean'),
    ],
)
def test_invalid_reservation_rejects_malformed_quantity(
    pending_order: Order, quantity: int, expected_error: str
) -> None:
    pending_order.clear_events()

    with pytest.raises(ValidationError) as error:
        pending_order.reserve({BOOK: quantity})

    (issue,) = error.value.errors()
    assert issue['loc'] == (BOOK,)
    assert issue['type'] == expected_error
    assert_reservation_unchanged(pending_order)


def test_picking_cannot_increase_the_reserved_quantity(placed_order: Order) -> None:
    with pytest.raises(ValueError, match='Unexpected stock quantity for book'):
        placed_order.pick({BOOK: 3})

    assert placed_order.actual == {BOOK: 2, PEN: 2}
    assert placed_order.picked_at is None
    assert not placed_order.get_events()


def test_order_rejects_unknown_stored_cancellation_reason(pending_order: Order) -> None:
    stored = pending_order.model_dump()
    stored.update(cancelled_at=NOW, cancellation_reason='unknown')

    with pytest.raises(ValidationError, match='cancellation_reason'):
        _ = Order.model_validate(stored)


@pytest.mark.parametrize('reason', [CancellationReason.FAILED, CancellationReason.TIMEOUT])
def test_pending_order_records_why_it_was_cancelled(pending_order: Order, reason: CancellationReason) -> None:
    pending_order.cancel(reason)

    _, cancelled = pending_order.get_events()
    assert isinstance(cancelled, Order.Cancelled)
    assert (cancelled.order_id, cancelled.reason) == (pending_order.order_id, reason)
    assert 'occurred_on' not in cancelled.model_fields_set
    assert pending_order.cancelled_at == cancelled.occurred_on
    assert pending_order.cancellation_reason is reason
    assert not pending_order.expired(pending_order.created_at + timedelta(hours=1))


def test_cancellation_rejects_an_unsupported_reason(pending_order: Order) -> None:
    pending_order.clear_events()

    with pytest.raises(ValueError, match='Expected timeout or failed cancellation reason'):
        pending_order.cancel(CancellationReason.OUT_OF_STOCK)

    assert pending_order.cancelled_at is None
    assert pending_order.cancellation_reason is None
    assert not pending_order.get_events()


def test_picking_requires_placement(pending_order: Order) -> None:
    with pytest.raises(ValueError, match='Only a placed order awaiting picking'):
        pending_order.pick({BOOK: 1})


def test_placed_order_rejects_another_placement_attempt(placed_order: Order) -> None:
    placed_at = placed_order.placed_at
    with pytest.raises(ValueError, match='Only a pending order can be placed'):
        placed_order.reserve({BOOK: 1})

    assert placed_order.placed_at == placed_at
    assert not placed_order.get_events()


def test_placed_order_rejects_timeout(placed_order: Order) -> None:
    placed_at = placed_order.placed_at
    with pytest.raises(ValueError, match='Only a pending order can be cancelled'):
        placed_order.cancel(CancellationReason.TIMEOUT)

    assert placed_order.placed_at == placed_at
    assert not placed_order.get_events()


def test_picked_order_rejects_a_second_picking_result(placed_order: Order) -> None:
    placed_order.pick({BOOK: 1})

    with pytest.raises(ValueError, match='Only a placed order awaiting picking'):
        placed_order.pick({})

    assert placed_order.actual == {BOOK: 1, PEN: 0}


def test_cancelled_order_rejects_late_reservation(pending_order: Order) -> None:
    pending_order.cancel(CancellationReason.FAILED)
    pending_order.clear_events()

    with pytest.raises(ValueError, match='Only a pending order can be placed'):
        pending_order.reserve({BOOK: 1})

    assert pending_order.cancellation_reason is CancellationReason.FAILED
    assert not pending_order.get_events()


def test_cancelled_order_rejects_timeout(pending_order: Order) -> None:
    pending_order.cancel(CancellationReason.FAILED)
    pending_order.clear_events()

    with pytest.raises(ValueError, match='Only a pending order can be cancelled'):
        pending_order.cancel(CancellationReason.TIMEOUT)

    assert pending_order.cancellation_reason is CancellationReason.FAILED
    assert not pending_order.get_events()


def test_cancelled_picking_cannot_be_reopened(placed_order: Order) -> None:
    placed_order.pick({})

    with pytest.raises(ValueError, match='Only a placed order awaiting picking'):
        placed_order.pick({BOOK: 1})

    assert placed_order.cancellation_reason is CancellationReason.OUT_OF_STOCK
