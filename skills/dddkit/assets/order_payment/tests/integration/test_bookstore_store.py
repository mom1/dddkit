from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from pathlib import Path
from sqlite3 import Connection, IntegrityError, OperationalError, connect
from subprocess import run
from sys import executable
from textwrap import dedent
from typing import cast
from uuid import UUID

import pytest
from dddkit.pydantic import AggregateEvent
from typing_extensions import Self, override

from app.order import OrderPicked
from app.order.domain import (
    Adjustment,
    AdjustmentReason,
    CancellationReason,
    CartId,
    CartOffer,
    CustomerId,
    Offer,
    Order,
    OrderCancelled,
    OrderCreated,
    OrderDomainEvent,
    OrderId,
    OrderPlaced,
    ProductId,
    ShoppingCart,
)
from app.order.infrastructure import (
    CartChangesHandler,
    CartDAO,
    CartRepository,
    Conflict,
    InMemoryCartDAO,
    InMemoryOrderDAO,
    MemoryStorage,
    OrderChangesHandler,
    OrderDAO,
    OrderRepository,
    create_schema,
    to_cart,
    to_order,
)
from app.order.infrastructure.persistence import concurrency

BOOK = ProductId('book')
PEN = ProductId('pen')
UNLISTED = ProductId('unlisted')
ALICE = CustomerId('alice')
BOB = CustomerId('bob')
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
OFFERS = {BOOK: Offer(price=Decimal(2), available=5)}


class Repositories:
    def __init__(self, db: Connection | MemoryStorage) -> None:
        if isinstance(db, Connection):
            create_schema(db)
            self.carts: CartRepository = CartRepository(CartDAO(db), CartChangesHandler())
            self.orders: OrderRepository = OrderRepository(OrderDAO(db), OrderChangesHandler())
        else:
            self.carts = CartRepository(InMemoryCartDAO(db), CartChangesHandler())
            self.orders = OrderRepository(InMemoryOrderDAO(db), OrderChangesHandler())

    def pending_keys(self) -> list[tuple[type[OrderDomainEvent], OrderId]]:
        return [(type(event), event.order_id) for event in self.orders.pending_events()]


@pytest.fixture
def bookstore_db(tmp_path: Path) -> Iterator[Connection]:
    with closing(connect(tmp_path / 'bookstore.sqlite')) as connection:
        yield connection


@pytest.fixture
def bookstore(bookstore_db: Connection) -> Repositories:
    return Repositories(bookstore_db)


@pytest.fixture
def saved_cart(bookstore: Repositories) -> ShoppingCart:
    cart = ShoppingCart.new(ALICE)
    requested = {BOOK: 2}
    _ = cart.add(requested, OFFERS)
    bookstore.carts.save(cart)
    return cart


def test_cart_is_readable_after_initializing_schema_again(bookstore_db: Connection, saved_cart: ShoppingCart) -> None:
    reopened = Repositories(bookstore_db)

    assert reopened.carts.current(ALICE) == saved_cart
    assert reopened.carts.by_id(saved_cart.cart_id).items == {BOOK: 2}
    assert reopened.carts.current(BOB) is None
    with pytest.raises(KeyError, match='not-a-cart'):
        _ = reopened.carts.by_id(CartId('not-a-cart'))


@pytest.mark.parametrize(
    ('requested', 'expected_adjustments'),
    [
        pytest.param({BOOK: 2}, {}, id='same-quantity'),
        pytest.param(
            {UNLISTED: 1},
            {UNLISTED: Adjustment(reason=AdjustmentReason.DISCONTINUED, requested=1, accepted=0)},
            id='discontinued',
        ),
        pytest.param(
            {BOOK: 9},
            {BOOK: Adjustment(reason=AdjustmentReason.QUANTITY_REDUCED, requested=9, accepted=2)},
            id='capped-to-current',
        ),
    ],
)
def test_unchanged_cart_does_not_write(
    bookstore_db: Connection,
    bookstore: Repositories,
    saved_cart: ShoppingCart,
    requested: dict[ProductId, int],
    expected_adjustments: dict[ProductId, Adjustment],
) -> None:
    stamp = saved_cart.modified_at
    offers = {BOOK: Offer(price=Decimal(2), available=2)}
    adjustments = saved_cart.add(requested, offers)
    writes = bookstore_db.total_changes

    bookstore.carts.save(saved_cart)

    assert bookstore_db.total_changes == writes
    assert saved_cart.modified_at == bookstore.carts.by_id(saved_cart.cart_id).modified_at == stamp
    assert adjustments == expected_adjustments


def test_no_change_on_a_stale_cart_does_not_report_success(bookstore: Repositories, saved_cart: ShoppingCart) -> None:
    stale = bookstore.carts.by_id(saved_cart.cart_id)
    _ = saved_cart.add({BOOK: 3}, OFFERS)
    bookstore.carts.save(saved_cart)
    requested = {BOOK: 2}
    _ = stale.add(requested, OFFERS)
    with pytest.raises(Conflict):
        bookstore.carts.save(stale)
    assert bookstore.carts.by_id(stale.cart_id).items == {BOOK: 3}


def test_cart_history_keeps_event_payloads_in_order(
    bookstore_db: Connection, bookstore: Repositories, saved_cart: ShoppingCart
) -> None:
    requested = {BOOK: 3}
    _ = saved_cart.add(requested, OFFERS)
    bookstore.carts.save(saved_cart)
    unavailable = {UNLISTED: 9}
    _ = saved_cart.add(unavailable, OFFERS)
    bookstore.carts.save(saved_cart)

    records = cast(
        'list[tuple[str, str]]',
        bookstore_db.execute(
            'SELECT kind, payload FROM bookstore_cart_changes WHERE cart_id = ? ORDER BY id', (saved_cart.cart_id,)
        ).fetchall(),
    )
    assert [kind for kind, _ in records] == ['Created', 'ItemsSet', 'ItemsSet']
    assert [ShoppingCart.ItemsSet.model_validate_json(payload).items for _, payload in records[1:]] == [
        {BOOK: 2},
        {BOOK: 3},
    ]
    assert not saved_cart.get_events()


def test_duplicate_open_cart_cannot_replace_current_cart(bookstore: Repositories, saved_cart: ShoppingCart) -> None:
    second = ShoppingCart.new(ALICE)
    requested = {BOOK: 3}

    _ = second.add(requested, OFFERS)
    with pytest.raises(Conflict):
        bookstore.carts.save(second)

    assert bookstore.carts.current(ALICE) == saved_cart


def test_stale_cart_write_cannot_overwrite_committed_items(
    tmp_path: Path, bookstore: Repositories, saved_cart: ShoppingCart
) -> None:
    with closing(connect(tmp_path / 'bookstore.sqlite')) as connection:
        other = Repositories(connection)
        stale = other.carts.by_id(saved_cart.cart_id)
        _ = saved_cart.add({BOOK: 3}, OFFERS)
        bookstore.carts.save(saved_cart)

        _ = stale.add({BOOK: 4}, OFFERS)
        with pytest.raises(Conflict):
            other.carts.save(stale)

        assert not stale.get_events()
        current = other.carts.by_id(saved_cart.cart_id)
        assert current.items == {BOOK: 3}

        _ = current.add({BOOK: 4}, OFFERS)
        other.carts.save(current)
        assert bookstore.carts.by_id(saved_cart.cart_id).items == {BOOK: 4}


def test_cart_token_advances_when_clock_stops(bookstore: Repositories, monkeypatch: pytest.MonkeyPatch) -> None:
    class FrozenClock(datetime):
        @classmethod
        @override
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(NOW.timestamp(), tz)

    monkeypatch.setattr(concurrency, 'datetime', FrozenClock)
    cart = ShoppingCart.new(ALICE)
    bookstore.carts.save(cart)
    assert cart.modified_at == NOW

    for quantity in (1, 2):
        requested = {BOOK: quantity}
        _ = cart.add(requested, OFFERS)
        bookstore.carts.save(cart)

    assert cart.modified_at == NOW + timedelta(microseconds=2)
    assert bookstore.carts.by_id(cart.cart_id).modified_at == cart.modified_at


def _new_order(cart: ShoppingCart, created_at: datetime | None = None) -> Order:
    order = Order.create(CartOffer.for_cart(cart, OFFERS))
    if created_at is not None:
        order.created_at = created_at
        order.clear_events()
        order.add_event(Order.Created(order_id=order.order_id, occurred_on=created_at))
    return order


@pytest.fixture
def accepted_order(bookstore: Repositories, saved_cart: ShoppingCart) -> Order:
    order = _new_order(saved_cart)
    bookstore.orders.create(order, saved_cart.modified_at)
    return order


def test_checkout_makes_accepted_order_findable_by_original_cart(
    bookstore: Repositories, saved_cart: ShoppingCart, accepted_order: Order
) -> None:
    assert bookstore.carts.current(ALICE) is None
    assert bookstore.carts.by_id(saved_cart.cart_id).checked_out
    assert bookstore.orders.by_cart(saved_cart.cart_id) == accepted_order
    assert bookstore.orders.by_id(accepted_order.order_id).total == Decimal(4)
    assert bookstore.pending_keys() == [(OrderCreated, accepted_order.order_id)]

    new_cart = ShoppingCart.new(ALICE)
    bookstore.carts.save(new_cart)
    assert bookstore.carts.current(ALICE) == new_cart
    assert bookstore.orders.by_cart(new_cart.cart_id) is None
    with pytest.raises(KeyError, match='not-an-order'):
        _ = bookstore.orders.by_id(OrderId('not-an-order'))


@contextmanager
def reject_outbox_insert(bookstore_db: Connection, resolution: str) -> Generator[None, None, None]:
    _ = bookstore_db.execute(
        f"""CREATE TRIGGER reject_outbox BEFORE INSERT ON bookstore_outbox
            BEGIN SELECT RAISE({resolution}, 'outbox unavailable'); END"""
    )
    try:
        yield
    finally:
        _ = bookstore_db.execute('DROP TRIGGER reject_outbox')


@pytest.mark.parametrize('resolution', ['ABORT', 'ROLLBACK'])
def test_checkout_rolls_back_when_outbox_insert_fails(
    bookstore_db: Connection, bookstore: Repositories, saved_cart: ShoppingCart, resolution: str
) -> None:
    order = _new_order(saved_cart)
    stamp = saved_cart.modified_at
    with reject_outbox_insert(bookstore_db, resolution), pytest.raises(IntegrityError, match='outbox unavailable'):
        bookstore.orders.create(order, saved_cart.modified_at)

    assert not bookstore.carts.by_id(saved_cart.cart_id).checked_out
    assert bookstore.orders.by_cart(saved_cart.cart_id) is None
    assert bookstore.orders.pending_events() == []
    assert saved_cart.modified_at == stamp
    assert order.modified_at is None
    assert not order.get_events()

    current = bookstore.carts.by_id(saved_cart.cart_id)
    retry = _new_order(current)
    bookstore.orders.create(retry, current.modified_at)
    assert bookstore.pending_keys() == [(OrderCreated, retry.order_id)]
    history = bookstore_db.execute('SELECT kind FROM bookstore_cart_changes ORDER BY id').fetchall()
    assert history == [('Created',), ('ItemsSet',)]


def test_stale_checkout_leaves_winning_cart_open(
    tmp_path: Path, bookstore: Repositories, saved_cart: ShoppingCart
) -> None:
    with closing(connect(tmp_path / 'bookstore.sqlite')) as connection:
        other = Repositories(connection)
        stale = other.carts.by_id(saved_cart.cart_id)
        order = _new_order(stale)
        _ = saved_cart.add({BOOK: 3}, OFFERS)
        bookstore.carts.save(saved_cart)

        with pytest.raises(Conflict):
            other.orders.create(order, stale.modified_at)

    assert bookstore.carts.current(ALICE) == saved_cart
    assert bookstore.orders.by_cart(saved_cart.cart_id) is None
    assert bookstore.orders.pending_events() == []


def test_second_order_for_same_cart_cannot_replace_the_first(bookstore: Repositories, saved_cart: ShoppingCart) -> None:
    existing = _new_order(saved_cart)
    bookstore.orders.create(existing, saved_cart.modified_at)
    existing = bookstore.orders.by_id(existing.order_id)
    duplicate = _new_order(saved_cart)

    with pytest.raises(Conflict):
        bookstore.orders.create(duplicate, saved_cart.modified_at)

    assert bookstore.orders.by_cart(saved_cart.cart_id) == existing
    assert bookstore.carts.by_id(saved_cart.cart_id).checked_out
    assert bookstore.pending_keys() == [(OrderCreated, existing.order_id)]


def test_outbox_follows_commit_order_across_orders(bookstore: Repositories, accepted_order: Order) -> None:
    other_cart = ShoppingCart.new(BOB)
    _ = other_cart.add({BOOK: 1}, OFFERS)
    earlier = _new_order(other_cart, accepted_order.created_at - timedelta(minutes=1))
    bookstore.carts.save(other_cart)
    bookstore.orders.create(earlier, other_cart.modified_at)

    accepted_order.reserve({BOOK: 1})
    accepted_order.pick({BOOK: 1})
    bookstore.orders.save(accepted_order)
    earlier.cancel(CancellationReason.TIMEOUT)
    bookstore.orders.save(earlier)

    assert [(row['kind'], row['order_id']) for row in bookstore.orders.dao.pending()] == [
        ('OrderCreated', accepted_order.order_id),
        ('OrderCreated', earlier.order_id),
        ('OrderPlaced', accepted_order.order_id),
        ('OrderPicked', accepted_order.order_id),
        ('OrderCancelled', earlier.order_id),
    ]
    assert bookstore.pending_keys() == [
        (OrderCreated, accepted_order.order_id),
        (OrderCreated, earlier.order_id),
        (OrderPlaced, accepted_order.order_id),
        (OrderPicked, accepted_order.order_id),
        (OrderCancelled, earlier.order_id),
    ]
    assert bookstore.orders.by_id(accepted_order.order_id).actual == {BOOK: 1}
    cancelled = bookstore.orders.pending_events()[-1]
    assert isinstance(cancelled, OrderCancelled)
    assert cancelled.reason is CancellationReason.TIMEOUT
    restored = bookstore.orders.by_id(earlier.order_id)
    assert restored.cancellation_reason is CancellationReason.TIMEOUT
    assert restored.cancelled_at == cancelled.occurred_on == earlier.cancelled_at


@pytest.fixture
def enqueued_order(repository: Repositories) -> Order:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 2}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart)
    repository.orders.create(order, cart.modified_at)
    return order


def test_outbox_preserves_domain_facts_without_storage_changes(repository: Repositories, enqueued_order: Order) -> None:
    enqueued_order.reserve({BOOK: 1})
    enqueued_order.pick({BOOK: 1})
    repository.orders.save(enqueued_order)

    events = repository.orders.pending_events()
    assert [type(event) for event in events] == [OrderCreated, OrderPlaced, OrderPicked]
    assert len({event.id for event in events}) == 3
    assert all('changes' not in event.model_dump() for event in events)
    restored = repository.orders.by_id(enqueued_order.order_id)
    assert [event.occurred_on for event in events] == [restored.created_at, restored.placed_at, restored.picked_at]
    _, _, picked = events
    assert isinstance(picked, OrderPicked)
    assert (picked.order_id, picked.amount, picked.currency) == (enqueued_order.order_id, Decimal(2), 'USD')
    assert repository.orders.pending_events() == events


def test_ack_only_matches_the_original_event_id(repository: Repositories, enqueued_order: Order) -> None:
    (created,) = repository.orders.pending_events()

    repository.orders.ack_event(OrderCreated(order_id=enqueued_order.order_id, occurred_on=created.occurred_on))
    assert repository.orders.pending_events() == [created]
    repository.orders.ack_event(created)
    assert not repository.orders.pending_events()


@pytest.mark.parametrize('collision', ['stored', 'same-batch'])
def test_duplicate_event_id_rolls_back_the_whole_write(
    repository: Repositories, enqueued_order: Order, collision: str
) -> None:
    (created,) = repository.orders.pending_events()
    original = repository.orders.by_id(enqueued_order.order_id)
    enqueued_order.reserve({BOOK: 1})
    enqueued_order.pick({BOOK: 1})
    with OrderChangesHandler() as handle_changes:
        plan = handle_changes(enqueued_order)
    placed, picked = plan.outbox
    duplicate = str(created.id) if collision == 'stored' else placed['event_id']
    picked['event_id'] = duplicate
    picked['payload'] = OrderPicked(
        id=UUID(duplicate), order_id=enqueued_order.order_id, amount=Decimal(2), currency='USD', occurred_on=NOW
    ).model_dump_json()

    with pytest.raises((Conflict, IntegrityError), match='event_id'):
        repository.orders.dao.save(plan)

    assert repository.orders.by_id(enqueued_order.order_id) == original
    assert repository.orders.pending_events() == [created]


def test_memory_ack_preserves_the_picked_payload() -> None:
    storage = MemoryStorage()
    repository = Repositories(storage)
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart)
    repository.orders.create(order, cart.modified_at)
    order.reserve({BOOK: 1})
    order.pick({BOOK: 1})
    repository.orders.save(order)
    _, _, picked = repository.orders.pending_events()

    repository.orders.ack_event(picked)

    assert storage.outbox['OrderPicked', order.order_id]['payload'] == picked.model_dump_json()
    assert picked not in repository.orders.pending_events()


@contextmanager
def renamed_creation_event() -> Generator[None, None, None]:
    original = OrderCreated.__name__
    try:
        OrderCreated.__name__ = 'OrderAccepted'
        yield
    finally:
        OrderCreated.__name__ = original


def test_renaming_creation_event_preserves_stored_kind(bookstore: Repositories, saved_cart: ShoppingCart) -> None:
    order = _new_order(saved_cart)

    with renamed_creation_event():
        bookstore.orders.create(order, saved_cart.modified_at)

    assert bookstore.orders.dao.pending()[0]['kind'] == 'OrderCreated'
    assert bookstore.pending_keys() == [(OrderCreated, order.order_id)]


def test_renamed_event_reads_existing_outbox_after_restart(
    bookstore: Repositories, saved_cart: ShoppingCart, tmp_path: Path
) -> None:
    order = _new_order(saved_cart)
    bookstore.orders.create(order, saved_cart.modified_at)
    # Rename before importing persistence so even an import-time decoder sees the new class name.
    reader = dedent("""
        from sqlite3 import connect
        from sys import argv
        from app.order.domain import OrderCreated

        OrderCreated.__name__ = 'OrderAccepted'
        from app.order.infrastructure import OrderChangesHandler, OrderDAO, OrderRepository

        db = connect(argv[1])
        event, = OrderRepository(OrderDAO(db), OrderChangesHandler()).pending_events()
        db.close()
        assert type(event) is OrderCreated
        print(event.order_id)
    """)

    result = run(
        [executable, '-c', reader, tmp_path / 'bookstore.sqlite'],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.stdout.strip() == order.order_id


def test_acknowledged_outbox_event_cannot_be_enqueued_again(repository: Repositories, enqueued_order: Order) -> None:
    enqueued_order.reserve({BOOK: 2})
    repository.orders.save(enqueued_order)

    created, _ = repository.orders.pending_events()
    for _ in range(2):
        repository.orders.ack_event(created)
    enqueued_order.add_event(Order.Created(order_id=enqueued_order.order_id, occurred_on=NOW))
    with renamed_creation_event():
        repository.orders.save(enqueued_order)

    assert repository.pending_keys() == [(OrderPlaced, enqueued_order.order_id)]


def test_stale_order_write_cannot_enqueue_cancelled_event(
    tmp_path: Path, bookstore: Repositories, accepted_order: Order
) -> None:
    with closing(connect(tmp_path / 'bookstore.sqlite')) as connection:
        other = Repositories(connection)
        stale = other.orders.by_id(accepted_order.order_id)
        accepted_order.reserve({BOOK: 1})
        bookstore.orders.save(accepted_order)
        stale.cancel(CancellationReason.TIMEOUT)

        with pytest.raises(Conflict):
            other.orders.save(stale)

        assert other.orders.by_id(accepted_order.order_id) == accepted_order
        assert other.pending_keys() == [
            (OrderCreated, accepted_order.order_id),
            (OrderPlaced, accepted_order.order_id),
        ]


def test_overdue_uses_expiration_of_still_pending_orders(bookstore: Repositories) -> None:
    old = NOW - timedelta(hours=2)
    pending = _new_order(ShoppingCart(cart_id=CartId('cart-pending'), customer_id=ALICE, items={BOOK: 2}), old)
    recent = _new_order(ShoppingCart(cart_id=CartId('cart-recent'), customer_id=ALICE, items={BOOK: 2}), NOW)
    placed = _new_order(ShoppingCart(cart_id=CartId('cart-placed'), customer_id=ALICE, items={BOOK: 2}), old)
    placed.reserve({BOOK: 2})
    cancelled = _new_order(ShoppingCart(cart_id=CartId('cart-cancelled'), customer_id=ALICE, items={BOOK: 2}), old)
    cancelled.cancel(CancellationReason.TIMEOUT)
    for order in (recent, placed, pending, cancelled):
        cart = ShoppingCart(cart_id=order.cart_id, customer_id=order.customer_id)
        cart.add_event(ShoppingCart.Created(cart_id=cart.cart_id))
        _ = cart.add(order.requested, OFFERS)
        bookstore.carts.save(cart)
        bookstore.orders.create(order, cart.modified_at)
    delivery = next(event for event in bookstore.orders.pending_events() if event.order_id == pending.order_id)
    bookstore.orders.ack_event(delivery)

    assert bookstore.orders.overdue(NOW) == [pending]


def test_unmapped_order_event_is_not_silently_discarded(bookstore: Repositories, accepted_order: Order) -> None:
    event = AggregateEvent()
    accepted_order.add_event(event)

    with pytest.raises(NotImplementedError, match='AggregateEvent'):
        bookstore.orders.save(accepted_order)

    assert accepted_order.get_events() == [event]
    assert bookstore.pending_keys() == [(OrderCreated, accepted_order.order_id)]


def test_store_does_not_commit_caller_transaction(bookstore_db: Connection) -> None:
    _ = bookstore_db.execute('CREATE TABLE caller_work (id INTEGER)')
    _ = bookstore_db.execute('INSERT INTO caller_work VALUES (1)')

    with pytest.raises(RuntimeError, match='idle connection'):
        _ = Repositories(bookstore_db)

    bookstore_db.rollback()
    assert bookstore_db.execute('SELECT id FROM caller_work').fetchall() == []


@pytest.fixture(params=['sqlite', 'memory'])
def repository(request: pytest.FixtureRequest) -> Repositories:
    if cast('str', request.param) == 'sqlite':
        return cast('Repositories', request.getfixturevalue('bookstore'))
    return Repositories(MemoryStorage())


def test_rejected_addition_preserves_the_saved_cart(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 2}, OFFERS)
    repository.carts.save(cart)
    original = repository.carts.by_id(cart.cart_id)

    adjustments = cart.add({BOOK: 3}, {})
    repository.carts.save(cart)

    assert adjustments[BOOK].reason is AdjustmentReason.DISCONTINUED
    assert repository.carts.current(ALICE) == original


def test_reused_handlers_keep_sequential_writes_separate(repository: Repositories) -> None:
    for customer in (ALICE, BOB):
        cart = ShoppingCart.new(customer)
        _ = cart.add({BOOK: 2}, OFFERS)
        repository.carts.save(cart)
        order = _new_order(cart)
        repository.orders.create(order, cart.modified_at)
        order.reserve({BOOK: 1})
        repository.orders.save(order)

        assert repository.orders.by_id(order.order_id).actual == {BOOK: 1}
        assert not repository.carts.changes_handler.history
        assert not repository.orders.changes_handler.outbox

    assert [kind for kind, _ in repository.pending_keys()] == [OrderCreated, OrderPlaced, OrderCreated, OrderPlaced]


def test_cart_handler_does_not_invent_a_write_without_events(saved_cart: ShoppingCart) -> None:
    with CartChangesHandler() as handle_changes, pytest.raises(ValueError, match='cart event'):
        _ = handle_changes(saved_cart)


def test_order_handler_does_not_invent_a_write_without_events(accepted_order: Order) -> None:
    with OrderChangesHandler() as handle_changes, pytest.raises(ValueError, match='order event'):
        _ = handle_changes(accepted_order)


def test_cart_handler_keeps_history_when_edits_cancel_out(saved_cart: ShoppingCart) -> None:
    _ = saved_cart.add({BOOK: 3}, OFFERS)
    _ = saved_cart.add({BOOK: 2}, OFFERS)

    with CartChangesHandler() as handle_changes:
        plan = handle_changes(saved_cart)

    assert plan.root['modified_at'] == plan.root['expected']
    assert not plan.additions
    assert not plan.updates
    assert not plan.removals
    assert [row['kind'] for row in plan.history] == ['ItemsSet', 'ItemsSet']


def test_placement_cannot_replace_creation_for_a_new_order(saved_cart: ShoppingCart) -> None:
    order = _new_order(saved_cart)
    order.clear_events()
    order.reserve({BOOK: 1})

    with OrderChangesHandler() as handle_changes, pytest.raises(ValueError, match='creation'):
        _ = handle_changes(order)


def test_order_handler_inserts_final_quantities_and_keeps_both_events(saved_cart: ShoppingCart) -> None:
    order = _new_order(saved_cart)
    order.reserve({BOOK: 1})

    with OrderChangesHandler() as handle_changes:
        plan = handle_changes(order)

    assert plan.root['cart_stamp'] is None
    assert [(row['product'], row['requested'], row['quantity']) for row in plan.additions] == [(BOOK, 2, 1)]
    assert not plan.updates
    assert [row['kind'] for row in plan.outbox] == ['OrderCreated', 'OrderPlaced']


def test_cart_write_rejects_another_carts_item(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    other = ShoppingCart.new(BOB)
    for source in (cart, other):
        _ = source.add({BOOK: 1}, OFFERS)
        repository.carts.save(source)
    original = repository.carts.by_id(cart.cart_id)
    _ = cart.add({BOOK: 2}, OFFERS)
    with CartChangesHandler() as handle_changes:
        plan = handle_changes(cart)
    plan.updates[0]['cart_id'] = other.cart_id

    with pytest.raises(ValueError, match='cart_id'):
        repository.carts.dao.save(plan)

    assert repository.carts.by_id(cart.cart_id) == original
    assert repository.carts.by_id(other.cart_id) == other


def test_order_write_rejects_quantity_for_an_unlisted_product(repository: Repositories, enqueued_order: Order) -> None:
    original = repository.orders.by_id(enqueued_order.order_id)
    enqueued_order.reserve({BOOK: 1})
    with OrderChangesHandler() as handle_changes:
        plan = handle_changes(enqueued_order)
    plan.updates[0]['product'] = UNLISTED

    with pytest.raises(Conflict):
        repository.orders.dao.save(plan)

    assert repository.orders.by_id(original.order_id) == original
    assert repository.pending_keys() == [(OrderCreated, original.order_id)]


def test_order_write_rejects_another_orders_outbox_entry(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    assert cart.modified_at is not None
    with OrderChangesHandler() as handle_changes:
        plan = handle_changes(_new_order(cart))
    plan.root['cart_stamp'] = cart.modified_at.isoformat()
    plan.outbox[0]['order_id'] = 'another-order'

    with pytest.raises(ValueError, match='order_id'):
        repository.orders.dao.save(plan)

    assert repository.orders.by_cart(cart.cart_id) is None
    assert not repository.orders.pending_events()
    assert repository.carts.current(ALICE) == cart


@pytest.mark.parametrize('with_creation', [False, True], ids=['no-events', 'missing-item-event'])
def test_new_cart_requires_events_for_its_contents(repository: Repositories, with_creation: bool) -> None:
    cart = ShoppingCart.new(ALICE) if with_creation else ShoppingCart(cart_id=CartId('direct'), customer_id=ALICE)
    cart.items[BOOK] = 1

    with pytest.raises(ValueError, match='new cart'):
        repository.carts.save(cart)

    assert cart.modified_at is None
    assert not cart.get_events()
    assert repository.carts.current(ALICE) is None


def test_new_cart_rejects_another_carts_event(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    cart.items[BOOK] = 1
    cart.add_event(ShoppingCart.ItemsSet(cart_id=CartId('other'), items={BOOK: 1}))
    events = list(cart.get_events())

    with pytest.raises(ValueError, match='cart_id'):
        repository.carts.save(cart)

    assert cart.modified_at is None
    assert not repository.carts.changes_handler.history
    assert cart.get_events() == events
    assert repository.carts.current(ALICE) is None


def test_new_order_rejects_another_orders_event(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart)
    order.add_event(Order.Cancelled(order_id=OrderId('other'), reason=CancellationReason.TIMEOUT))
    events = list(order.get_events())

    with pytest.raises(ValueError, match='order_id'):
        repository.orders.create(order, cart.modified_at)

    assert not repository.orders.changes_handler.outbox
    assert order.get_events() == events
    assert repository.orders.by_cart(cart.cart_id) is None
    assert not repository.orders.pending_events()


def test_overdue_cancellations_follow_order_id_not_insertion_order(repository: Repositories) -> None:
    for key in ('z', 'a'):
        cart = ShoppingCart.new(CustomerId(key))
        _ = cart.add({BOOK: 1}, OFFERS)
        repository.carts.save(cart)
        order = _new_order(cart)
        order.created_at = NOW
        order.order_id = OrderId(key)
        order.clear_events()
        order.add_event(Order.Created(order_id=order.order_id, occurred_on=NOW))
        repository.orders.create(order, cart.modified_at)

    now = NOW + timedelta(hours=2)
    for expired in repository.orders.overdue(now):
        expired.cancel(CancellationReason.TIMEOUT)
        repository.orders.save(expired)

    assert repository.pending_keys() == [
        (OrderCreated, 'z'),
        (OrderCreated, 'a'),
        (OrderCancelled, 'a'),
        (OrderCancelled, 'z'),
    ]


def test_folded_cart_edits_and_checkout_share_one_store(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    offers = {**OFFERS, PEN: OFFERS[BOOK]}
    _ = cart.add({BOOK: 1, PEN: 2}, offers)
    _ = cart.add({BOOK: 3}, offers)
    cart.remove(PEN)
    repository.carts.save(cart)
    assert repository.carts.current(ALICE) == cart
    stale = repository.carts.by_id(cart.cart_id)
    cart.remove(BOOK)
    _ = cart.add({BOOK: 2, PEN: 1}, offers)
    repository.carts.save(cart)
    cart.remove(PEN)
    repository.carts.save(cart)
    assert repository.carts.by_id(cart.cart_id).items == {BOOK: 2}
    with pytest.raises(Conflict):
        repository.carts.save(stale)

    order = _new_order(cart)
    repository.orders.create(order, cart.modified_at)
    assert repository.carts.current(ALICE) is None
    assert repository.orders.by_cart(cart.cart_id) == order
    assert repository.orders.overdue(order.created_at + timedelta(hours=2)) == [order]
    losing = repository.orders.by_id(order.order_id)
    order.reserve({BOOK: 1})
    repository.orders.save(order)
    losing.cancel(CancellationReason.FAILED)
    with pytest.raises(Conflict):
        repository.orders.save(losing)
    order.pick({BOOK: 1})
    repository.orders.save(order)
    assert repository.orders.by_id(order.order_id) == order
    created, _, _ = repository.orders.pending_events()
    repository.orders.ack_event(created)
    assert repository.pending_keys() == [(OrderPlaced, order.order_id), (OrderPicked, order.order_id)]


def test_duplicate_order_leaves_the_cart_unchanged(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 2}, OFFERS)
    repository.carts.save(cart)
    with pytest.raises(Conflict):
        repository.carts.save(ShoppingCart.new(ALICE))
    repository.orders.create(_new_order(cart), cart.modified_at)
    duplicate = _new_order(cart)
    with pytest.raises(Conflict):
        repository.orders.create(duplicate, cart.modified_at)
    assert repository.carts.by_id(cart.cart_id).checked_out
    assert not duplicate.get_events()
    assert not cart.get_events()


def test_only_changed_product_rows_are_written(bookstore_db: Connection, bookstore: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    offers = {**OFFERS, PEN: OFFERS[BOOK]}
    _ = cart.add({BOOK: 1, PEN: 2}, offers)
    _ = cart.add({BOOK: 3}, offers)
    bookstore.carts.save(cart)
    _ = bookstore_db.execute(
        """CREATE TRIGGER protect_pen BEFORE UPDATE ON bookstore_items WHEN OLD.product = 'pen'
           BEGIN SELECT RAISE(ABORT, 'unexpected cart write'); END"""
    )
    _ = cart.add({BOOK: 2}, offers)
    bookstore.carts.save(cart)
    order = Order.create(CartOffer.for_cart(cart, offers))
    bookstore.orders.create(order, cart.modified_at)
    _ = bookstore_db.execute(
        """CREATE TRIGGER protect_order_pen BEFORE UPDATE ON bookstore_lines WHEN OLD.product = 'pen'
           BEGIN SELECT RAISE(ABORT, 'unexpected order write'); END"""
    )
    order.reserve({BOOK: 1, PEN: 2})
    bookstore.orders.save(order)
    assert bookstore.orders.by_id(order.order_id).actual == {BOOK: 1, PEN: 2}


@pytest.mark.parametrize('memory', [False, True], ids=['sqlite', 'memory'])
def test_missing_updated_line_rolls_back_placement(bookstore_db: Connection, memory: bool) -> None:
    storage = MemoryStorage()
    bookstore = Repositories(storage if memory else bookstore_db)
    cart = ShoppingCart.new(ALICE)
    offers = {**OFFERS, PEN: OFFERS[BOOK]}
    _ = cart.add({BOOK: 2, PEN: 1}, offers)
    bookstore.carts.save(cart)
    created = Order.create(CartOffer.for_cart(cart, offers))
    bookstore.orders.create(created, cart.modified_at)
    order = bookstore.orders.by_id(created.order_id)
    if memory:
        del storage.orders[order.order_id]['lines'][BOOK]
    else:
        with bookstore_db:
            _ = bookstore_db.execute(
                'DELETE FROM bookstore_lines WHERE order_id = ? AND product = ?', (order.order_id, BOOK)
            )
    original = bookstore.orders.by_id(order.order_id)
    assert original.actual == {PEN: 1}
    assert original.modified_at == order.modified_at

    order.reserve({BOOK: 1, PEN: 1})
    with pytest.raises(Conflict):
        bookstore.orders.save(order)

    assert bookstore.orders.by_id(order.order_id) == original
    assert order.modified_at == original.modified_at
    assert bookstore.pending_keys() == [(OrderCreated, order.order_id)]
    assert not order.get_events()


def test_checkout_rejects_different_items_even_with_matching_stamp(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart.model_copy(update={'items': {BOOK: 2}}))
    with pytest.raises(Conflict):
        repository.orders.create(order, cart.modified_at)
    assert repository.orders.by_cart(cart.cart_id) is None
    assert repository.carts.current(ALICE) == cart
    assert not repository.orders.pending_events()


def test_cancelled_line_edit_does_not_touch_the_cart(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    repository.carts.save(cart)
    stamp = cart.modified_at
    _ = cart.add({BOOK: 1}, OFFERS)
    cart.remove(BOOK)
    repository.carts.save(cart)
    assert repository.carts.by_id(cart.cart_id).modified_at == cart.modified_at == stamp
    assert not cart.get_events()


def test_missing_or_unexpected_cart_rows_are_conflicts(repository: Repositories) -> None:
    cart = ShoppingCart.new(BOB)
    repository.carts.save(cart)
    cart.items[BOOK] = 1
    cart.remove(BOOK)
    with pytest.raises(Conflict):
        repository.carts.save(cart)
    cart = repository.carts.by_id(cart.cart_id)
    cart.items[BOOK] = 1
    _ = cart.add({BOOK: 2}, OFFERS)
    with pytest.raises(Conflict):
        repository.carts.save(cart)
    cart = repository.carts.by_id(cart.cart_id)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    cart.items.clear()
    _ = cart.add({BOOK: 3}, OFFERS)
    with pytest.raises(Conflict):
        repository.carts.save(cart)
    assert repository.carts.by_id(cart.cart_id).items == {BOOK: 1}


def test_an_order_without_pending_events_does_not_write(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart)
    repository.orders.create(order, cart.modified_at)
    original = order.modified_at
    repository.orders.save(order)
    repository.orders.ack_event(OrderCreated(order_id=order.order_id, occurred_on=NOW))
    assert order.modified_at == original
    assert repository.pending_keys() == [(OrderCreated, order.order_id)]


def test_unknown_cart_stamp_cannot_create_a_cart(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    cart.modified_at = NOW
    with pytest.raises(Conflict):
        repository.carts.save(cart)
    assert repository.carts.current(ALICE) is None


def test_mappers_reject_unsupported_sources() -> None:
    with pytest.raises(TypeError, match='tuple'):
        _ = to_cart(())
    with pytest.raises(TypeError, match='tuple'):
        _ = to_order(())


def test_order_requires_the_source_carts_owner(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart.model_copy(update={'customer_id': BOB}))

    with pytest.raises(Conflict):
        repository.orders.create(order, cart.modified_at)

    assert repository.orders.by_cart(cart.cart_id) is None
    assert repository.carts.current(ALICE) == cart
    assert not repository.orders.pending_events()


def test_cancelled_order_still_excludes_its_cart(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart)
    stamp = cart.modified_at
    repository.orders.create(order, stamp)
    order.cancel(CancellationReason.FAILED)
    repository.orders.save(order)

    assert repository.carts.current(ALICE) is None
    historical = repository.carts.by_id(cart.cart_id)
    assert historical.checked_out
    assert historical.modified_at == stamp
    with pytest.raises(ValueError, match='closed'):
        historical.remove(BOOK)
    with pytest.raises(Conflict):
        repository.carts.save(cart)
    cart.remove(BOOK)
    with pytest.raises(Conflict):
        repository.carts.save(cart)
    current = ShoppingCart.new(ALICE)
    repository.carts.save(current)
    assert repository.carts.current(ALICE) == current
    assert repository.carts.by_id(cart.cart_id).items == {BOOK: 1}
    assert repository.orders.by_cart(cart.cart_id) == order
    assert repository.orders.by_cart(current.cart_id) is None


def test_unknown_cart_event_is_not_acknowledged(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    repository.carts.save(cart)
    event = AggregateEvent()
    cart.add_event(event)

    with pytest.raises(NotImplementedError, match='AggregateEvent'):
        repository.carts.save(cart)

    assert cart.get_events() == [event]


def test_empty_order_cannot_consume_an_empty_cart(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    repository.carts.save(cart)
    order = Order(order_id=OrderId('empty'), cart_id=cart.cart_id, customer_id=ALICE, lines={}, created_at=NOW)
    created = Order.Created(order_id=order.order_id, occurred_on=NOW)
    order.add_event(created)

    with pytest.raises(Conflict):
        repository.orders.create(order, cart.modified_at)

    assert repository.carts.current(ALICE) == cart
    assert repository.orders.by_cart(cart.cart_id) is None
    assert not repository.orders.pending_events()
    assert order.modified_at is None
    assert not order.get_events()


def test_new_order_requires_checkout(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 2}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart)
    with pytest.raises(ValueError, match='checkout'):
        repository.orders.save(order)
    with pytest.raises(ValueError, match='saved cart'):
        repository.orders.create(order, None)
    order.clear_events()
    with pytest.raises(ValueError, match='creation'):
        repository.orders.create(order, cart.modified_at)
    assert repository.orders.by_cart(cart.cart_id) is None
    assert not repository.orders.pending_events()


def test_unknown_order_cannot_be_updated(repository: Repositories) -> None:
    order = _new_order(ShoppingCart(cart_id=CartId('missing'), customer_id=ALICE, items={BOOK: 1}), NOW)
    order.modified_at = NOW
    order.clear_events()
    order.cancel(CancellationReason.FAILED)

    with pytest.raises(Conflict):
        repository.orders.save(order)

    assert not order.get_events()
    assert not repository.orders.pending_events()


def test_order_cannot_be_reassigned_to_a_new_cart(repository: Repositories) -> None:
    cart = ShoppingCart.new(ALICE)
    _ = cart.add({BOOK: 1}, OFFERS)
    repository.carts.save(cart)
    order = _new_order(cart)
    repository.orders.create(order, cart.modified_at)
    current = ShoppingCart.new(ALICE)
    repository.carts.save(current)
    order.cart_id = current.cart_id
    order.cancel(CancellationReason.FAILED)

    with pytest.raises(Conflict):
        repository.orders.save(order)

    assert repository.carts.current(ALICE) == current
    assert repository.carts.by_id(cart.cart_id).checked_out
    assert repository.orders.by_id(order.order_id).cart_id == cart.cart_id


def test_order_schema_failure_rolls_back_cart_schema(bookstore_db: Connection) -> None:
    # SQLite tables and indexes share a namespace. Force a failure late in initialization.
    _ = bookstore_db.execute('CREATE TABLE existing (id INTEGER)')
    _ = bookstore_db.execute('CREATE INDEX bookstore_outbox ON existing (id)')
    schema = 'SELECT type, name FROM sqlite_master ORDER BY type, name'
    before = bookstore_db.execute(schema).fetchall()

    with pytest.raises(OperationalError, match='bookstore_outbox'):
        create_schema(bookstore_db)

    assert not bookstore_db.in_transaction
    assert bookstore_db.execute(schema).fetchall() == before


def test_legacy_cart_schema_is_not_silently_reinterpreted(bookstore_db: Connection) -> None:
    _ = bookstore_db.execute(
        'CREATE TABLE bookstore_carts (cart_id TEXT PRIMARY KEY, customer_id TEXT, closed_at TEXT, modified_at TEXT)'
    )
    with pytest.raises(RuntimeError, match='fresh database'):
        create_schema(bookstore_db)


def test_legacy_outbox_without_event_id_is_rejected(bookstore_db: Connection) -> None:
    _ = bookstore_db.execute('CREATE TABLE bookstore_outbox (kind TEXT, order_id TEXT, payload TEXT)')
    with pytest.raises(RuntimeError, match='fresh database'):
        create_schema(bookstore_db)


def test_legacy_outbox_without_payload_is_left_intact(bookstore_db: Connection) -> None:
    _ = bookstore_db.execute('CREATE TABLE bookstore_outbox (kind TEXT, order_id TEXT)')
    _ = bookstore_db.execute("INSERT INTO bookstore_outbox VALUES ('OrderPicked', 'old')")
    bookstore_db.commit()

    with pytest.raises(RuntimeError, match='fresh database'):
        create_schema(bookstore_db)

    assert bookstore_db.execute('SELECT * FROM bookstore_outbox').fetchall() == [('OrderPicked', 'old')]
