from __future__ import annotations

from asyncio import sleep
from collections.abc import Callable, Generator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, Inexact, localcontext
from pathlib import Path
from sqlite3 import Connection, IntegrityError, Row, connect
from typing import final

import pytest
from dddkit.pydantic import DomainEvent, EventBroker
from dddkit.stories import AwaitCall, Call
from dishka import Container, Provider, Scope
from pydantic import ValidationError

from app.container import build_container
from app.integrations.outbox import OutboxWorker
from app.integrations.transport import Transport
from app.order import ORDER_PICKED, OrderPicked, application, broker
from app.order.application import (
    AddToCart,
    CartChanged,
    Checkout,
    CheckoutAttempt,
    Clock,
    CompletePicking,
    ExpirePendingOrders,
    RepeatOrder,
)
from app.order.domain import (
    Adjustment,
    AdjustmentReason,
    CancellationReason,
    CartId,
    CartOffer,
    CustomerId,
    Order,
    OrderCancelled,
    OrderCreated,
    OrderDomainEvent,
    OrderId,
    OrderPlaced,
    ProductId,
    ShoppingCart,
    Shortage,
)
from app.order.infrastructure import CartRepository, Catalog, Conflict, MemoryStorage, OrderRepository
from app.order.infrastructure.integration.warehouse import receive_warehouse_replies
from app.payment.contracts import Currency, Money, OrderReference, PaymentRequest
from app.payment.simulator import Payment
from app.warehouse.contracts import PickingCompleted, StartPicking, StockReservationFailed, StockReserved, commands
from app.warehouse.simulator import Warehouse

BOOK = ProductId('book')
PEN = ProductId('pen')
PAPER = ProductId('paper')
GONE = ProductId('gone')
ALICE = CustomerId('alice')
BOB = CustomerId('bob')


@final
class Shop:
    """Expose the operations and test doubles of a single scenario."""

    def __init__(self, root: Container) -> None:
        self.root = root
        self.stock = root.get(Warehouse)
        self.catalog = root.get(Catalog)
        self.carts = root.get(CartRepository)
        self.orders = root.get(OrderRepository)
        self.payment = root.get(Payment)
        self.queue = root.get(Transport)
        self.add = root.get(AwaitCall[AddToCart])
        self.repeat = root.get(AwaitCall[RepeatOrder])
        self.checkout = root.get(AwaitCall[Checkout])
        self.apply_count = root.get(AwaitCall[CompletePicking])
        self.expire = root.get(AwaitCall[ExpirePendingOrders])
        self.worker = root.get(OutboxWorker[OrderDomainEvent])

    async def receive_replies(self) -> None:
        await receive_warehouse_replies(self.root)

    async def pick(self, order_id: OrderId, quantities: dict[ProductId, int]) -> Order:
        self.stock.complete(order_id, {str(k): v for k, v in quantities.items()})
        await self.receive_replies()
        return self.orders.by_id(order_id)

    async def dispatch(self) -> None:
        await self.expire()
        self.worker.dispatch()
        self.stock.process()
        await self.receive_replies()
        self.worker.dispatch()
        self.stock.process()
        await self.payment.process()


@pytest.fixture
def subscriptions() -> Generator[ExitStack, None, None]:
    with ExitStack() as stack:
        yield stack


def observe(stack: ExitStack, source: EventBroker, handler: Callable[[DomainEvent], None]) -> None:
    def matches(_event: DomainEvent) -> bool:
        return True

    source.subscribe(matches, handler)
    _ = stack.callback(source.unsubscribe, matches, handler)


@dataclass
class FakeClock:
    now: datetime

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime.now(timezone.utc))


@pytest.fixture
def shop(connection: Connection, clock: FakeClock) -> Generator[Shop, None, None]:
    def provide_clock() -> Clock:
        return clock

    overrides = Provider(scope=Scope.APP)
    _ = overrides.provide(provide_clock, override=True)
    prices = {BOOK: Decimal('2.25')}
    with closing(build_container(connection, connection, prices, overrides)) as root:
        shop = Shop(root)
        shop.stock.receive(BOOK, 5)
        yield shop


async def _checkout(shop: Shop, customer_id: CustomerId, quantity: int) -> Order:
    cart = (await shop.add(customer_id=customer_id, requested={BOOK: quantity})).cart
    return await shop.checkout(customer_id=customer_id, cart_id=cart.cart_id)


async def test_reservation_waits_for_both_receivers(shop: Shop) -> None:
    order = await _checkout(shop, ALICE, 2)
    shop.worker.dispatch()
    assert shop.orders.pending_events() == []
    assert shop.stock.available(BOOK) == 5
    assert shop.orders.by_id(order.order_id).placed_at is None

    shop.stock.process()
    assert shop.stock.available(BOOK) == 3
    assert shop.orders.by_id(order.order_id).placed_at is None
    await shop.receive_replies()
    assert shop.orders.by_id(order.order_id).placed_at is not None


async def test_repeat_uses_original_request_and_preserves_other_items(shop: Shop) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 5})).cart
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    await shop.dispatch()
    _ = await shop.pick(order_id=order.order_id, quantities={BOOK: 1})
    shop.stock.receive(BOOK, 5)
    shop.catalog.prices[PEN] = Decimal(1)
    shop.stock.receive(PEN, 1)
    other = (await shop.add(customer_id=ALICE, requested={BOOK: 2, PEN: 1})).cart
    repeated = await shop.repeat(customer_id=ALICE, order_id=order.order_id)
    assert repeated.cart.cart_id == other.cart_id != cart.cart_id
    assert repeated.cart.items == {BOOK: 5, PEN: 1}


async def test_rejected_addition_returns_adjustments_without_writing(shop: Shop, connection: Connection) -> None:
    result = await shop.add(customer_id=ALICE, requested={BOOK: 7, GONE: 1})
    assert result.adjustments == {
        BOOK: Adjustment(reason=AdjustmentReason.QUANTITY_REDUCED, requested=7, accepted=5),
        GONE: Adjustment(reason=AdjustmentReason.DISCONTINUED, requested=1, accepted=0),
    }
    writes = connection.total_changes

    rejected = await shop.add(customer_id=ALICE, requested={GONE: 1})

    assert rejected.adjustments == {GONE: result.adjustments[GONE]}
    assert rejected.cart == result.cart
    assert connection.total_changes == writes


async def test_checkout_never_rewrites_the_cart(shop: Shop, connection: Connection) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 1})).cart
    _ = connection.execute(
        """CREATE TRIGGER immutable_cart BEFORE UPDATE ON bookstore_carts
           BEGIN SELECT RAISE(ABORT, 'unexpected cart write'); END"""
    )

    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert order.cart_id == cart.cart_id
    assert connection.execute('SELECT kind FROM bookstore_cart_changes ORDER BY id').fetchall() == [
        ('Created',),
        ('ItemsSet',),
    ]


async def test_same_cart_reports_processing_then_placed(shop: Shop) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 1})).cart
    shop.catalog.prices[BOOK] = Decimal(3)
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    assert order.total == Decimal(3)
    with pytest.raises(ValueError, match='processing'):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    await shop.dispatch()
    with pytest.raises(ValueError, match='already placed'):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)


async def test_customer_cannot_checkout_another_customers_cart(shop: Shop) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 1})).cart
    with pytest.raises(PermissionError):
        _ = await shop.checkout(customer_id=BOB, cart_id=cart.cart_id)
    assert shop.carts.by_id(cart.cart_id) == cart
    assert shop.orders.by_cart(cart.cart_id) is None
    assert shop.orders.pending_events() == []

    accepted = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    assert accepted.cart_id == cart.cart_id


async def test_customer_cannot_repeat_another_customers_order(shop: Shop) -> None:
    order = await _checkout(shop, ALICE, 1)

    with pytest.raises(PermissionError):
        _ = await shop.repeat(customer_id=BOB, order_id=order.order_id)
    assert shop.carts.current(BOB) is None
    assert shop.carts.current(ALICE) is None


async def test_checkout_rejects_an_incomplete_offer(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 1})).cart

    async def incomplete(source: ShoppingCart) -> CartOffer:
        return CartOffer(cart_id=source.cart_id, customer_id=source.customer_id, items=())

    monkeypatch.setattr(shop.catalog, 'for_cart', incomplete)
    with pytest.raises(ValueError, match='does not match'):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    assert shop.orders.by_cart(cart.cart_id) is None
    assert not shop.orders.pending_events()


@pytest.mark.parametrize(('price', 'quantity'), [('1e26', 1), ('5e25', 2)], ids=['unit-price', 'line-total'])
async def test_checkout_rejects_an_unrepresentable_total(shop: Shop, price: str, quantity: int) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: quantity})).cart
    shop.catalog.prices[BOOK] = Decimal(price)

    with pytest.raises(ValueError, match='Order total cannot be represented in USD cents'):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert shop.orders.by_cart(cart.cart_id) is None
    assert shop.carts.current(ALICE) == cart
    assert shop.orders.pending_events() == []
    assert shop.queue.pending('warehouse') == []
    await shop.dispatch()
    assert shop.stock.available(BOOK) == 5
    assert shop.payment.holds == []

    shop.catalog.prices[BOOK] = Decimal('12.50')
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    await shop.dispatch()
    _ = await shop.pick(order.order_id, {BOOK: 1})
    await shop.dispatch()
    assert shop.payment.holds == [PaymentRequest(OrderReference(order.order_id), Money(Decimal('12.50'), Currency.USD))]


async def test_checkout_reports_all_shortages_and_accepts_a_corrected_cart(shop: Shop) -> None:
    shop.catalog.prices.update({PEN: Decimal(1), PAPER: Decimal(2)})
    shop.stock.receive(PEN, 2)
    shop.stock.receive(PAPER, 1)
    requested = {BOOK: 5, PEN: 2, PAPER: 1}
    cart = (await shop.add(customer_id=ALICE, requested=requested)).cart
    _ = shop.stock.reserve(OrderId('competitor'), {BOOK: 1})
    del shop.catalog.prices[PEN]

    with pytest.raises(Shortage) as error:
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    shortages = error.value.items
    assert set(shortages) == {BOOK, PEN}
    assert (shortages[BOOK].requested, shortages[BOOK].available) == (5, 4)
    assert (shortages[PEN].requested, shortages[PEN].available) == (2, 0)
    saved = shop.carts.by_id(cart.cart_id)
    assert saved.items == requested
    assert not saved.checked_out
    assert shop.orders.by_cart(cart.cart_id) is None
    assert shop.orders.pending_events() == []

    saved.remove(PEN)
    shop.carts.save(saved)
    _ = await shop.add(customer_id=ALICE, requested={BOOK: 4})
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    assert order.requested == {BOOK: 4, PAPER: 1}


@pytest.mark.parametrize(('reserve', 'status', 'pending'), [(False, 'processing', 1), (True, 'already placed', 0)])
async def test_second_submit_during_price_lookup_reports_existing_order(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, reserve: bool, status: str, pending: int
) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 5})).cart
    lookup = shop.catalog.for_cart

    async def submit_first(source: ShoppingCart) -> CartOffer:
        monkeypatch.setattr(shop.catalog, 'for_cart', lookup)
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
        if reserve:
            await shop.dispatch()
        return await lookup(source)

    monkeypatch.setattr(shop.catalog, 'for_cart', submit_first)
    with pytest.raises(ValueError, match=status):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    assert len(shop.orders.pending_events()) == pending


@pytest.mark.parametrize(
    ('status', 'message'),
    [('pending', 'Order is processing'), ('placed', 'Order already placed'), ('cancelled', 'Order cancelled: failed')],
)
async def test_checkout_reports_a_competing_order_committed_during_shortage_recheck(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, status: str, message: str
) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 5})).cart
    quote, read_cart = shop.catalog.for_cart, shop.carts.by_id
    winner = Order.create(await quote(cart))
    _ = shop.stock.reserve(OrderId('competitor'), {BOOK: 1})

    def read_after_commit(cart_id: CartId) -> ShoppingCart:
        monkeypatch.setattr(shop.carts, 'by_id', read_cart)
        shop.orders.create(winner, cart.modified_at)
        if status == 'placed':
            winner.reserve({BOOK: 4})
            shop.orders.save(winner)
        elif status == 'cancelled':
            winner.cancel(CancellationReason.FAILED)
            shop.orders.save(winner)
        return read_cart(cart_id)

    async def quote_before_commit(source: ShoppingCart) -> CartOffer:
        offer = await quote(source)
        assert not offer.sufficient
        monkeypatch.setattr(shop.carts, 'by_id', read_after_commit)
        return offer

    monkeypatch.setattr(shop.catalog, 'for_cart', quote_before_commit)
    with pytest.raises(ValueError, match=message):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    saved = shop.carts.by_id(cart.cart_id)
    assert saved.checked_out
    assert saved.modified_at == cart.modified_at
    assert shop.orders.by_cart(cart.cart_id) == shop.orders.by_id(winner.order_id)
    assert sum(isinstance(event, OrderCreated) for event in shop.orders.pending_events()) == 1


def test_checkout_attempt_is_available_for_wiring() -> None:
    assert 'CheckoutAttempt' in application.__all__


@pytest.mark.parametrize('direct', [True, False], ids=['story', 'bookstore'])
@pytest.mark.parametrize('initial', [1, 5], ids=['original-fits', 'original-would-be-short'])
async def test_concurrent_edit_rechecks_latest_cart(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, initial: int, direct: bool
) -> None:
    attempt = AwaitCall(CheckoutAttempt(shop.carts, shop.orders, shop.catalog))
    checkout = AwaitCall(Checkout(attempt)) if direct else shop.checkout
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: initial})).cart
    _ = shop.stock.reserve(OrderId('competitor'), {BOOK: 2})
    lookup = shop.catalog.for_cart

    async def change_quantity(source: ShoppingCart) -> CartOffer:
        monkeypatch.setattr(shop.catalog, 'for_cart', lookup)
        _ = await shop.add(customer_id=ALICE, requested={BOOK: 3})
        return await lookup(source)

    monkeypatch.setattr(shop.catalog, 'for_cart', change_quantity)
    order = await checkout(customer_id=ALICE, cart_id=cart.cart_id)
    assert order.requested == {BOOK: 3}
    assert order.cart_id == cart.cart_id
    assert len(shop.orders.pending_events()) == 1


def test_sync_checkout_rejects_an_async_attempt_before_writing(shop: Shop) -> None:
    cart = Call(AddToCart(shop.carts, shop.catalog.for_items))(customer_id=ALICE, requested={BOOK: 1}).cart
    attempt = AwaitCall(CheckoutAttempt(shop.carts, shop.orders, shop.catalog))
    checkout = Call(Checkout(attempt))

    with pytest.raises(TypeError, match='synchronous Story steps'):
        _ = checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert shop.orders.by_cart(cart.cart_id) is None
    assert shop.orders.pending_events() == []


async def test_awaited_checkout_retries_a_rejected_write(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    add = AwaitCall(AddToCart(shop.carts, shop.catalog.for_items))
    cart = (await add(customer_id=ALICE, requested={BOOK: 1})).cart
    commit = shop.orders.create

    def reject_once(order: Order, _cart_stamp: datetime | None) -> None:
        monkeypatch.setattr(shop.orders, 'create', commit)
        raise Conflict(order.cart_id)

    monkeypatch.setattr(shop.orders, 'create', reject_once)
    attempt = AwaitCall(CheckoutAttempt(shop.carts, shop.orders, shop.catalog))
    checkout = AwaitCall(Checkout(attempt))
    accepted = await checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert accepted.cart_id == cart.cart_id
    assert len(shop.orders.pending_events()) == 1


@pytest.fixture
def rejected_writes(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> list[CartId]:
    attempts: list[CartId] = []

    def reject(order: Order, _cart_stamp: datetime | None) -> None:
        attempts.append(order.cart_id)
        raise Conflict(order.cart_id)

    monkeypatch.setattr(shop.orders, 'create', reject)
    return attempts


async def test_checkout_stops_after_two_conflicting_writes(shop: Shop, rejected_writes: list[CartId]) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 1})).cart

    with pytest.raises(CartChanged):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert rejected_writes == [cart.cart_id, cart.cart_id]
    assert shop.orders.pending_events() == []


async def test_awaited_checkout_stops_after_two_conflicting_writes(shop: Shop, rejected_writes: list[CartId]) -> None:
    add = AwaitCall(AddToCart(shop.carts, shop.catalog.for_items))
    cart = (await add(customer_id=ALICE, requested={BOOK: 1})).cart
    attempt = AwaitCall(CheckoutAttempt(shop.carts, shop.orders, shop.catalog))
    checkout = AwaitCall(Checkout(attempt))

    with pytest.raises(CartChanged):
        _ = await checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert rejected_writes == [cart.cart_id, cart.cart_id]
    assert shop.orders.pending_events() == []


async def test_checkout_does_not_retry_an_offer_conflict(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 1})).cart
    calls: list[ProductId] = []

    def unavailable(product: ProductId) -> int:
        calls.append(product)
        raise Conflict('inventory')

    monkeypatch.setattr(shop.catalog, 'available', unavailable)
    with pytest.raises(Conflict, match='inventory'):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert calls == [BOOK]


async def test_checkout_does_not_retry_a_lost_reply(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 1})).cart
    commit = shop.orders.create

    def lose_reply(order: Order, cart_stamp: datetime | None) -> None:
        commit(order, cart_stamp)
        raise TimeoutError('lost reply')

    monkeypatch.setattr(shop.orders, 'create', lose_reply)
    with pytest.raises(TimeoutError, match='lost reply'):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    assert shop.orders.by_cart(cart.cart_id) is not None
    assert len(shop.orders.pending_events()) == 1


async def test_timeout_releases_lost_reservation_and_never_reopens(shop: Shop, clock: FakeClock) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 5})).cart
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    _ = shop.stock.reserve(order.order_id, {BOOK: 5})
    clock.now = order.created_at + timedelta(hours=1)
    await shop.expire()
    assert shop.orders.by_id(order.order_id).cancellation_reason is CancellationReason.TIMEOUT
    assert shop.stock.available(BOOK) == 0
    pending = shop.orders.pending_events()
    assert [type(event) for event in pending] == [OrderCreated, OrderCancelled]

    await shop.expire()
    assert shop.orders.pending_events() == pending
    shop.worker.dispatch()
    shop.stock.process()
    assert shop.stock.available(BOOK) == 5
    with pytest.raises(ValueError, match='Order cancelled: timeout'):
        _ = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)


@pytest.fixture
async def expired_claim(shop: Shop, clock: FakeClock) -> Order:
    expired = await _checkout(shop, ALICE, 1)
    # The warehouse committed Alice's reservation, but checkout never saw the reply.
    assert shop.stock.reserve(expired.order_id, {BOOK: 1}) == {BOOK: 1}
    clock.now = expired.created_at + timedelta(hours=1)
    return expired


@contextmanager
def reservation_timeout(shop: Shop, blocked: Order) -> Generator[list[OrderId], None, None]:
    original = shop.worker.publish
    timeouts: list[OrderId] = []

    def publish(event: OrderDomainEvent) -> None:
        if event.order_id == blocked.order_id:
            if timeouts:
                pytest.fail('A timed-out reservation was retried in the same dispatch')
            timeouts.append(event.order_id)
            raise TimeoutError('reservation reply timed out')
        original(event)

    shop.worker.publish = publish
    try:
        yield timeouts
    finally:
        shop.worker.publish = original


async def test_row_factory_preserves_timeout_until_next_dispatch(shop: Shop, connection: Connection) -> None:
    blocked = await _checkout(shop, ALICE, 1)
    connection.row_factory = Row

    with reservation_timeout(shop, blocked), pytest.raises(TimeoutError, match='reservation reply timed out'):
        await shop.dispatch()

    assert isinstance(connection.execute('SELECT 1').fetchone(), Row)
    (created,) = shop.orders.pending_events()
    assert isinstance(created, OrderCreated)
    assert (created.order_id, created.occurred_on) == (blocked.order_id, blocked.created_at)
    await shop.dispatch()
    assert shop.orders.by_id(blocked.order_id).placed_at is not None
    assert shop.orders.pending_events() == []


async def test_reservation_timeout_does_not_block_other_deliveries(
    shop: Shop, connection: Connection, expired_claim: Order
) -> None:
    blocked = await _checkout(shop, BOB, 1)
    ready = await _checkout(shop, CustomerId('carol'), 2)

    with (
        reservation_timeout(shop, blocked) as timeouts,
        pytest.raises(TimeoutError, match='reservation reply timed out'),
    ):
        await shop.dispatch()

    shop.stock.process()
    await shop.receive_replies()
    assert shop.orders.by_id(expired_claim.order_id).cancellation_reason is CancellationReason.TIMEOUT
    assert shop.stock.available(BOOK) == 3  # Alice released one; Carol reserved two.
    assert timeouts == [blocked.order_id]
    created, placed = shop.orders.pending_events()
    assert isinstance(placed, OrderPlaced)
    assert placed.order_id == ready.order_id
    assert isinstance(created, OrderCreated)
    assert (created.order_id, created.occurred_on) == (blocked.order_id, blocked.created_at)

    await shop.dispatch()
    assert shop.orders.by_id(blocked.order_id).placed_at is not None
    assert shop.orders.pending_events() == []
    jobs = connection.execute('SELECT id FROM picking WHERE id = ?', (ready.order_id,)).fetchall()
    assert jobs == [(ready.order_id,)]


async def test_picking_nothing_cancels_without_payment(shop: Shop, subscriptions: ExitStack) -> None:
    local: list[DomainEvent] = []
    observe(subscriptions, broker, local.append)
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 2})).cart
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    await shop.dispatch()
    result = await shop.pick(order_id=order.order_id, quantities={})
    assert result.cancellation_reason is CancellationReason.OUT_OF_STOCK
    await shop.dispatch()
    assert [event.order_id for event in local if isinstance(event, OrderCancelled)] == [order.order_id]
    assert not shop.queue.pending(ORDER_PICKED)
    assert shop.stock.available(BOOK) == 5
    assert shop.payment.holds == []


@pytest.mark.parametrize('quantities', [pytest.param({}, id='cancelled'), pytest.param({BOOK: 1}, id='picked')])
async def test_late_placement_is_acknowledged_without_enqueuing_picking(
    shop: Shop, connection: Connection, quantities: dict[ProductId, int]
) -> None:
    order = await _checkout(shop, ALICE, 1)
    (created,) = shop.orders.pending_events()
    shop.worker.publish(created)
    shop.stock.process()
    await shop.receive_replies()
    _ = await shop.apply_count(order_id=order.order_id, quantities=quantities)
    assert any(
        isinstance(event, OrderPlaced) and event.order_id == order.order_id for event in shop.orders.pending_events()
    )

    shop.worker.dispatch()
    # ReleaseStock could erase an incorrectly scheduled job before we inspect the warehouse.
    queued = [commands.validate_json(payload) for _, payload in shop.queue.pending('warehouse')]
    assert not any(isinstance(command, StartPicking) for command in queued)
    shop.stock.process()

    assert connection.execute('SELECT id FROM picking').fetchall() == []
    assert shop.orders.pending_events() == []


@pytest.mark.parametrize('memory', [False, True], ids=['sqlite', 'memory'])
async def test_payment_waits_for_the_picked_amount(
    connection: Connection, memory: bool, subscriptions: ExitStack
) -> None:
    storage = MemoryStorage() if memory else connection
    with closing(build_container(storage, connection, {BOOK: Decimal('2.25')})) as root:
        shop = Shop(root)
        shop.stock.receive(BOOK, 5)
        local: list[DomainEvent] = []
        observe(subscriptions, broker, local.append)
        cart = (await shop.add(customer_id=ALICE, requested={BOOK: 3})).cart
        order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
        await shop.dispatch()
        _ = await shop.pick(order_id=order.order_id, quantities={BOOK: 2})
        assert shop.payment.holds == []
        assert not shop.queue.pending(ORDER_PICKED)
        (picked,) = shop.orders.pending_events()
        assert isinstance(picked, OrderPicked)
        await shop.dispatch()
        assert [type(event) for event in local] == [
            OrderCreated,
            StockReserved,
            OrderPlaced,
            PickingCompleted,
            OrderPicked,
        ]
        expected = PaymentRequest(OrderReference(order.order_id), Money(Decimal('4.50'), Currency.USD))
        assert shop.payment.holds == [expected]
        event = OrderPicked.model_validate_json(shop.queue.original(ORDER_PICKED, str(picked.id)))
        assert event == local[-1] == picked
        assert (event.id, event.occurred_on) == (picked.id, picked.occurred_on)
        assert (event.order_id, event.amount, event.currency) == (order.order_id, Decimal('4.50'), 'USD')


@pytest.fixture
async def pending_pick(shop: Shop) -> OrderDomainEvent:
    order = await _checkout(shop, ALICE, 1)
    await shop.dispatch()
    _ = await shop.pick(order_id=order.order_id, quantities={BOOK: 1})
    (event,) = shop.orders.pending_events()
    return event


@pytest.mark.usefixtures('pending_pick')
async def test_payment_waits_for_its_own_delivery(shop: Shop) -> None:
    shop.worker.dispatch()
    assert shop.orders.pending_events() == []
    assert shop.payment.holds == []
    assert shop.queue.pending(ORDER_PICKED)
    await shop.payment.process()
    assert len(shop.payment.holds) == 1
    assert not shop.queue.pending(ORDER_PICKED)


async def test_failed_export_keeps_the_picked_event_pending(
    shop: Shop, connection: Connection, pending_pick: OrderDomainEvent
) -> None:
    _ = connection.execute(
        """CREATE TEMP TRIGGER reject_export BEFORE INSERT ON messages WHEN NEW.recipient = 'order.picked'
           BEGIN SELECT RAISE(ABORT, 'queue unavailable'); END"""
    )
    with pytest.raises(IntegrityError, match='queue unavailable'):
        shop.worker.dispatch()
    assert shop.orders.pending_events() == [pending_pick]
    assert not shop.queue.pending(ORDER_PICKED)


async def test_picking_calculates_payment_without_ambient_rounding(shop: Shop) -> None:
    shop.catalog.prices[BOOK] = Decimal('12.34')
    order = await _checkout(shop, ALICE, 2)
    await shop.dispatch()

    with localcontext() as context:
        context.prec = 3
        context.traps[Inexact] = True
        _ = await shop.pick(order_id=order.order_id, quantities={BOOK: 2})
        await shop.dispatch()
        assert shop.orders.by_id(order.order_id).total == Decimal('24.68')

    (hold,) = shop.payment.holds
    assert hold == PaymentRequest(OrderReference(order.order_id), Money(Decimal('24.68'), Currency.USD))


async def test_picking_rolls_back_if_outbox_write_fails(shop: Shop, connection: Connection) -> None:
    order = await _checkout(shop, ALICE, 2)
    await shop.dispatch()
    _ = connection.execute(
        """CREATE TRIGGER reject_picked BEFORE INSERT ON bookstore_outbox WHEN NEW.kind = 'OrderPicked'
            BEGIN SELECT RAISE(ABORT, 'outbox unavailable'); END"""
    )

    with pytest.raises(IntegrityError, match='outbox unavailable'):
        _ = await shop.pick(order_id=order.order_id, quantities={BOOK: 1})

    saved = shop.orders.by_id(order.order_id)
    assert saved.actual == {BOOK: 2}
    assert saved.picked_at is None
    assert saved.total == Decimal('4.50')
    assert shop.orders.pending_events() == []


async def test_unknown_reservation_outcome_is_reconciled(shop: Shop) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 3})).cart
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)
    shop.worker.dispatch()
    shop.stock.process()
    assert shop.orders.by_id(order.order_id).placed_at is None
    assert shop.stock.available(BOOK) == 2
    await shop.receive_replies()
    assert shop.orders.by_id(order.order_id).placed_at is not None


async def test_unrecoverable_failure_ends_checkout(shop: Shop, subscriptions: ExitStack) -> None:
    local: list[DomainEvent] = []
    observe(subscriptions, broker, local.append)
    order = await _checkout(shop, ALICE, 2)
    shop.worker.dispatch()
    shop.stock.process(refuse=order.order_id)
    await shop.receive_replies()
    assert [type(event) for event in local] == [OrderCreated, StockReservationFailed]
    assert shop.orders.by_id(order.order_id).cancellation_reason is CancellationReason.FAILED


@contextmanager
def lost_ack(db: Connection, recipient: str) -> Generator[None, None, None]:
    # SQLite trigger definitions do not accept bound parameters.
    target = {'order': "'order'", ORDER_PICKED: "'order.picked'"}[recipient]
    _ = db.execute(
        f"""CREATE TEMP TRIGGER lose_ack BEFORE UPDATE OF done ON messages
            WHEN NEW.recipient = {target} AND NEW.done = 1
            BEGIN SELECT RAISE(ABORT, 'ack lost'); END"""
    )
    try:
        yield
    finally:
        _ = db.execute('DROP TRIGGER lose_ack')


@contextmanager
def open_bookstore(path: Path, prices: dict[ProductId, Decimal]) -> Generator[tuple[Shop, Connection], None, None]:
    orders = path / 'orders.db'
    services = path / 'services.db'
    with (
        closing(connect(orders)) as db,
        closing(connect(services)) as external,
        closing(build_container(db, external, prices)) as root,
    ):
        yield Shop(root), external


async def test_restart_after_commit_before_ack_does_not_reserve_twice(tmp_path: Path) -> None:
    with open_bookstore(tmp_path, {BOOK: Decimal(5)}) as (first, _):
        first.stock.receive(BOOK, 3)
        order = await _checkout(first, ALICE, 2)
        (created,) = first.orders.pending_events()
        first.worker.publish(created)

    with open_bookstore(tmp_path, {}) as (second, _):
        await second.dispatch()
        assert second.orders.by_id(order.order_id).placed_at is not None
        assert second.stock.available(BOOK) == 1
        assert second.orders.pending_events() == []


async def test_restart_after_hold_before_ack_does_not_hold_twice(tmp_path: Path) -> None:
    with open_bookstore(tmp_path, {BOOK: Decimal('12.34')}) as (first, _):
        first.stock.receive(BOOK, 3)
        order = await _checkout(first, ALICE, 2)
        await first.dispatch()
        _ = await first.pick(order_id=order.order_id, quantities={BOOK: 2})
        (picked,) = first.orders.pending_events()
        first.worker.publish(picked)  # Stop before acknowledging the order outbox.
        assert first.payment.holds == []
        assert first.queue.pending(ORDER_PICKED) == [(str(picked.id), picked.model_dump_json())]

    with open_bookstore(tmp_path, {}) as (second, external):
        second.worker.dispatch()
        assert not second.orders.pending_events()
        assert len(second.queue.pending(ORDER_PICKED)) == 1
        with lost_ack(external, ORDER_PICKED), pytest.raises(IntegrityError, match='ack lost'):
            await second.payment.process()
        hold = (order.order_id, '24.68', 'USD')
        assert external.execute('SELECT id, amount, currency FROM holds').fetchall() == [hold]
        assert second.queue.pending(ORDER_PICKED)

    with open_bookstore(tmp_path, {}) as (third, external):
        with localcontext() as context:
            context.prec = 3
            await third.payment.process()
        assert not third.queue.pending(ORDER_PICKED)
        assert external.execute('SELECT id, amount, currency FROM holds').fetchall() == [hold]
        assert third.orders.pending_events() == []


def test_uncommitted_pick_never_reaches_payment(connection: Connection) -> None:
    with closing(connect(':memory:')) as services, closing(build_container(connection, services, {})) as root:
        shop = Shop(root)
        event = OrderPicked(order_id=OrderId('pending'), amount=Decimal('12.50'), currency='USD')
        _ = connection.execute(
            "INSERT INTO bookstore_outbox (event_id, kind, order_id, payload) VALUES (?, 'OrderPicked', ?, ?)",
            (str(event.id), event.order_id, event.model_dump_json()),
        )

        with pytest.raises(RuntimeError, match='idle connection'):
            shop.worker.dispatch()

        assert connection.in_transaction
        connection.rollback()
        assert not shop.orders.pending_events()
        assert not shop.queue.pending(ORDER_PICKED)


async def test_unknown_delivery_is_not_silently_acknowledged(shop: Shop, connection: Connection) -> None:
    _ = await _checkout(shop, ALICE, 1)
    _ = connection.execute("UPDATE bookstore_outbox SET kind = 'Unknown'")
    connection.commit()

    with pytest.raises(ValueError, match='Unknown delivery: Unknown'):
        await shop.dispatch()

    assert connection.execute('SELECT acknowledged FROM bookstore_outbox').fetchone()[0] == 0


@pytest.mark.parametrize('missing', ['amount', 'id', 'occurred_on'])
async def test_incomplete_picked_delivery_is_rejected(
    shop: Shop, connection: Connection, missing: str, pending_pick: OrderDomainEvent
) -> None:
    payload = pending_pick.model_dump_json(exclude={missing})
    _ = connection.execute('UPDATE bookstore_outbox SET payload = ? WHERE acknowledged = 0', (payload,))
    connection.commit()

    with pytest.raises(ValueError, match=missing):
        await shop.dispatch()

    assert shop.payment.holds == []


async def test_outbox_rejects_a_mismatched_event_id(shop: Shop, connection: Connection) -> None:
    _ = await _checkout(shop, ALICE, 1)
    _ = connection.execute("UPDATE bookstore_outbox SET event_id = 'other'")
    connection.commit()

    with pytest.raises(ValueError, match='Mismatched event_id'):
        await shop.dispatch()

    assert shop.stock.available(BOOK) == 5


async def test_outbox_rejects_another_orders_payload(shop: Shop, connection: Connection) -> None:
    _ = await _checkout(shop, ALICE, 1)
    _ = connection.execute("UPDATE bookstore_outbox SET order_id = 'other'")
    connection.commit()

    with pytest.raises(ValueError, match='Mismatched order_id'):
        await shop.dispatch()

    assert shop.stock.available(BOOK) == 5


def test_private_picking_details_never_reach_payment(shop: Shop) -> None:
    class InternalPick(OrderPicked):
        picker_note: str

    internal = InternalPick(order_id=OrderId('private'), amount=Decimal(2), currency='USD', picker_note='damaged')
    with pytest.raises(NotImplementedError):
        shop.worker.publish(internal)

    assert not shop.payment.holds
    assert not shop.queue.pending(ORDER_PICKED)


def test_order_broker_rejects_unhandled_events() -> None:
    with pytest.raises(NotImplementedError, match='DomainEvent'):
        broker.publish(DomainEvent())


async def test_delayed_reply_crossing_deadline_cannot_place_order(shop: Shop, clock: FakeClock) -> None:
    cart = (await shop.add(customer_id=ALICE, requested={BOOK: 2})).cart
    order = await shop.checkout(customer_id=ALICE, cart_id=cart.cart_id)

    shop.worker.dispatch()
    shop.stock.process()
    clock.now = order.created_at + timedelta(hours=1)
    await shop.receive_replies()
    assert shop.orders.by_id(order.order_id).cancellation_reason is CancellationReason.TIMEOUT
    await shop.dispatch()
    assert shop.stock.available(BOOK) == 5


async def test_late_stock_reply_after_release_never_reopens(shop: Shop, clock: FakeClock) -> None:
    order = await _checkout(shop, ALICE, 2)
    shop.worker.dispatch()
    shop.stock.process()
    clock.now = order.created_at + timedelta(hours=1)
    await shop.expire()
    shop.worker.dispatch()
    shop.stock.process()
    await shop.receive_replies()
    assert shop.orders.by_id(order.order_id).placed_at is None
    assert shop.orders.pending_events() == []
    assert shop.stock.available(BOOK) == 5


@pytest.mark.parametrize(
    ('count', 'expected_event', 'holds', 'available'),
    [
        pytest.param(0, OrderCancelled, 0, 2, id='0'),
        pytest.param(1, OrderPicked, 1, 0, id='1'),
    ],
)
async def test_restart_after_reply_commit_before_ack(
    tmp_path: Path, count: int, expected_event: type[OrderDomainEvent], holds: int, available: int
) -> None:
    with open_bookstore(tmp_path, {BOOK: Decimal(5)}) as (first, external):
        first.stock.receive(BOOK, 2)
        order = await _checkout(first, ALICE, 2)
        first.worker.dispatch()
        first.stock.process()
        with lost_ack(external, 'order'), pytest.raises(IntegrityError, match='ack lost'):
            await first.receive_replies()
        assert first.orders.by_id(order.order_id).placed_at is not None
        reservation_reply = first.queue.pending('order')
        assert len(reservation_reply) == 1

    with open_bookstore(tmp_path, {}) as (second, external):
        assert second.queue.pending('order') == reservation_reply
        await second.receive_replies()
        assert [type(e) for e in second.orders.pending_events()] == [OrderPlaced]
        second.worker.dispatch()
        second.stock.process()
        second.stock.complete(order.order_id, {BOOK: count})
        with lost_ack(external, 'order'), pytest.raises(IntegrityError, match='ack lost'):
            await second.receive_replies()
        (committed,) = second.orders.pending_events()
        assert type(committed) is expected_event
        picking_reply = second.queue.pending('order')
        assert len(picking_reply) == 1

    with open_bookstore(tmp_path, {}) as (third, _):
        assert third.queue.pending('order') == picking_reply
        await third.receive_replies()
        assert not third.queue.pending('order')
        (replayed,) = third.orders.pending_events()
        assert type(replayed) is expected_event
        assert replayed.id == committed.id
        await third.dispatch()
        assert len(third.payment.holds) == holds
        assert third.stock.available(BOOK) == available


async def test_conflicting_count_cannot_change_payment(shop: Shop) -> None:
    order = await _checkout(shop, ALICE, 2)
    await shop.dispatch()
    _ = await shop.pick(order.order_id, {BOOK: 1})
    with pytest.raises(ValueError, match='Conflicting picking'):
        _ = await shop.apply_count(order_id=order.order_id, quantities={BOOK: 2})
    assert shop.orders.by_id(order.order_id).actual == {BOOK: 1}


async def test_reject_unrelated_reply(shop: Shop) -> None:
    order = await _checkout(shop, ALICE, 1)
    shop.worker.dispatch()
    queue = shop.stock.transport
    ((source, _),) = queue.pending('warehouse')
    with queue.transaction():
        queue.acknowledge('warehouse', source)
        queue.enqueue('order', source, StockReserved(order_id='wrong', quantities={}).model_dump_json())
    with pytest.raises(ValueError, match='does not match'):
        await shop.receive_replies()
    assert queue.pending('order')
    assert shop.orders.by_id(order.order_id).cancelled_at is None


@contextmanager
def reject_warehouse_reply(connection: Connection) -> Generator[None, None, None]:
    _ = connection.execute(
        """CREATE TEMP TRIGGER reject_reply BEFORE INSERT ON messages WHEN NEW.recipient = 'order'
           BEGIN SELECT RAISE(ABORT, 'no reply'); END"""
    )
    try:
        yield
    finally:
        _ = connection.execute('DROP TRIGGER reject_reply')


async def test_warehouse_failure_rolls_back_stock_and_delivery(shop: Shop, connection: Connection) -> None:
    _ = await _checkout(shop, ALICE, 2)
    shop.worker.dispatch()

    with reject_warehouse_reply(connection), pytest.raises(IntegrityError, match='no reply'):
        shop.stock.process()
    assert shop.stock.available(BOOK) == 5
    assert shop.stock.transport.pending('warehouse')

    shop.stock.process()
    assert shop.stock.available(BOOK) == 3
    assert not shop.stock.transport.pending('warehouse')


@pytest.fixture
def reservation_attempts(shop: Shop, subscriptions: ExitStack) -> list[DomainEvent]:
    attempts: list[DomainEvent] = []

    def matches(event: DomainEvent) -> bool:
        return isinstance(event, StockReserved)

    async def delayed(event: DomainEvent) -> None:
        await sleep(0)
        assert shop.stock.transport.pending('order')
        attempts.append(event)
        if len(attempts) == 1:
            raise TimeoutError('subscriber busy')

    broker.subscribe(matches, delayed)
    _ = subscriptions.callback(broker.unsubscribe, matches, delayed)
    return attempts


async def test_reply_waits_for_async_subscribers_and_retries_with_same_id(
    shop: Shop, reservation_attempts: list[DomainEvent]
) -> None:
    order = await _checkout(shop, ALICE, 1)
    shop.worker.dispatch()
    shop.stock.process()

    with pytest.raises(TimeoutError, match='subscriber busy'):
        await shop.receive_replies()
    assert shop.stock.transport.pending('order')
    with pytest.raises(RuntimeError, match='dishka_context'):
        await broker.async_publish(StockReservationFailed(order_id=order.order_id, reason='refused'))
    await shop.receive_replies()

    first, retry = reservation_attempts
    assert first.id == retry.id
    assert not shop.stock.transport.pending('order')
    assert [type(event) for event in shop.orders.pending_events()] == [OrderPlaced]


async def test_empty_product_id_cannot_block_other_orders(shop: Shop) -> None:
    empty = ProductId('')
    shop.catalog.prices[empty] = Decimal('1.50')
    shop.stock.receive(empty, 1)
    with pytest.raises(ValidationError, match='at least 1 character'):
        _ = await shop.add(customer_id=ALICE, requested={BOOK: 1, empty: 1})
    assert shop.carts.current(ALICE) is None
    order = await _checkout(shop, BOB, 1)
    await shop.dispatch()
    assert shop.orders.by_id(order.order_id).placed_at is not None


@pytest.mark.parametrize('missing', ['id', 'occurred_on'])
async def test_incomplete_warehouse_reply_stays_pending(shop: Shop, missing: str) -> None:
    order = await _checkout(shop, ALICE, 1)
    shop.worker.dispatch()
    shop.stock.process()
    ((source, payload),) = shop.queue.pending('order')
    event = StockReserved.model_validate_json(payload)
    incomplete = event.model_dump_json(exclude={missing})
    with shop.queue.transaction():
        _ = shop.queue.db.execute("UPDATE messages SET payload = ? WHERE recipient = 'order'", (incomplete,))
    with pytest.raises(ValueError, match=missing):
        await shop.receive_replies()
    assert shop.queue.pending('order') == [(source, incomplete)]
    assert shop.orders.by_id(order.order_id).placed_at is None
    assert not shop.orders.pending_events()
