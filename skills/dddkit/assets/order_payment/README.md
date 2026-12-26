# Check out a cart and fulfill an order

Copy the entire `assets/order_payment/` directory to a fresh working directory outside the skill and the DDDKit checkout.
Before running `uv sync`, check that the copy contains `app/`, `alternatives/`, `tests/`, [pyproject.toml](pyproject.toml)
and [uv.lock](uv.lock). If anything is missing, copy the complete example again.
Run the commands there, not in an installed skill. Reading or copying the skill never installs packages.
Use uv with Python 3.13 (the example targets Python 3.10+). `uv sync --locked` installs DDDKit from PyPI.
You don't need a DDDKit checkout.
No external service is required. On POSIX, the system time zone database must include `UTC` for event timestamps.
Minimal images may need the system `tzdata` package. Start in the copy with an unactivated shell and no custom Python path.
Tested with Python 3.13.7, Pydantic 2.14.4, Dishka 1.10.1, pytest 9.2.0 and pytest-bdd 9.0.1.

```sh
export UV_PYTHON=3.13
uv sync --locked --no-dev
.venv/bin/python -m app
```

Keep this shell for the checks below.

## Checkout, picking and repeat orders

`python -m app` runs the [main demo](app/__main__.py) with disposable SQLite databases, `AwaitCall`
runners and constructor injection. The CLI starts one event loop. Each parent Story awaits its nested runner.
The local SQLite calls still run synchronously on that loop. Use nonblocking adapters for concurrent I/O.

The Order context uses [distinct identifiers](app/order/domain/identifiers.py) for customers, carts, orders and products.
`NewType` lets a type checker catch swapped IDs, such as a customer ID passed to `OrderReader.by_id`.
At runtime the IDs remain strings in Python, JSON and SQLite. Payment maps the order ID to its own `OrderReference`.

```text
Accepted: 5 requested, processing
Placed: 4 reserved
Picked: 3 supplied, 37.50 USD held
Repeat: 5 requested, 2 in the new cart
```

1. [Checkout](app/order/application/order/checkout.py) receives an `AwaitCall[CheckoutAttempt]` runner from
   [Dishka](app/container.py). Each attempt loads the cart and requests a [CartOffer](app/order/domain/cart/offer.py)
   from the [catalog](app/order/infrastructure/integration/catalog.py). It covers every requested product, even
   discontinued ones. If stock falls short, the Story rereads the cart, then checks for an order. A competing
   checkout leaves `modified_at` unchanged, so the Story reports the committed order's status instead of a
   stale shortage. `Order.create(offer)` accepts only a nonempty offer with sufficient stock and a representable
   USD total. It records the creation event and uses that event's timestamp as `created_at`. The offer does not
   reserve stock.
   `Shortage.items` lists every affected product with requested and available quantities; a missing offer
   counts as zero. Correct the cart and submit again. The create operation checks the persisted source cart's
   customer and expected `modified_at`, then commits the order, its lines and the `OrderCreated` outbox entry
   together. It does not write the source cart. If creation rolls back, the cart is still current. If a
   competing edit invalidates the availability check or the guarded write, `Checkout` retries once with the
   original cart ID and fresh prices and availability. A second conflict raises `CartChanged`. A lost commit
   reply is not a conflict: look up the order by cart ID instead of automatically submitting again.
2. The [repository](app/order/infrastructure/persistence/order/repository.py) restores each committed event from
   its stable outbox code and JSON payload. The [worker](app/integrations/outbox.py) publishes
   each event to the [local Order broker](app/order/__init__.py). Its handlers reload the order for
   `OrderCreated` and `OrderPlaced` before [queuing commands](app/order/infrastructure/integration/warehouse.py).
   `ReserveStock` leaves the order pending. The [simulator](app/warehouse/simulator.py) processes it separately.
   [ApplyReservation](app/order/application/order/apply_reservation.py) consumes the result: a partial or full
   reservation places the order, zero stock cancels it. A refusal is distinct from a missing reply.
   `Order.cancel()` accepts `CancellationReason.TIMEOUT` and `CancellationReason.FAILED` for pending orders.
   Only reservation or picking can cancel an order with `CancellationReason.OUT_OF_STOCK`.
   The Story checks expiry on receipt. `Order.reserve()` and `Order.pick()` take only the counts.
   The order sets `placed_at`, `picked_at` and `cancelled_at` from the corresponding aggregate events.
   Each outbox event carries the same timestamp as its source event.
3. Only `OrderPlaced` requests `StartPicking`. The simulator accepts a manual count after processing the command.
   [CompletePicking](app/order/application/order/complete_picking.py) applies `PickingCompleted`. The
   [order](app/order/domain/order/aggregate.py) keeps the original five copies for repeat orders. Only `OrderPicked`
   reaches the [simulated payment gateway](app/payment/simulator.py), which holds the final amount once. If
   nothing remains, the order cancels instead. There is no charge.
4. [RepeatOrder](app/order/application/cart/repeat_order.py) calls the same
   [AddToCart](app/order/application/cart/add_to_cart.py) runner as the catalog. Only two new copies are
   available. `CartUpdate.adjustments` returns an [Adjustment](app/order/domain/cart/adjustment.py) for each
   rejected or reduced request. The caller can display `5 -> 2` without storing the adjustment in the cart.
   The order's unique `cart_id` makes the historical cart ineligible for further saves, even if the
   order is cancelled. The next addition uses a new cart. If a saved cart has no pending events, the repository
   checks its version without writing any rows or advancing `modified_at`. Adding never reserves stock.

Cart items, offers and order lines require nonempty product IDs, just like warehouse commands.
The bookstore accepts USD prices in whole cents. It rejects `1.005` rather than rounding the unit price.
`Order.create()`, `Order.total` and `Order.pick()` use the same calculation with 28 significant digits,
independent of the caller's decimal context. Only the final sum is rounded to two decimal places using
`ROUND_HALF_UP`. If the full requested amount cannot fit at that scale, checkout rejects it before saving
the order or requesting stock. Picking still calculates the actual amount before changing the order.

The [composition root](app/container.py) gives Stories narrow [cart](app/order/application/cart/ports.py) and
[order](app/order/application/order/ports.py) ports.
`AddToCart` asks for [individual offers](app/order/application/ports.py).
`CheckoutAttempt` uses `CartOffers.for_cart` to get a snapshot for one customer and cart.
The [Order provider](app/order/providers.py) injects a separate changes handler into each repository.
The [CLI](app/__main__.py) resolves typed `AwaitCall` runners and the outbox worker from the root container.
Order reuses its Stories, repositories, DAOs and changes handlers within one app. Handler calls must not overlap.
The CLI runs [ExpirePendingOrders](app/order/application/order/expire_pending_orders.py) before `OutboxWorker.dispatch()`.
The Story checks one cutoff for the batch and saves each timeout cancellation separately. It does not deliver events.
On cancellation, dispatch queues `ReleaseStock`. The simulator releases the claim when it processes the command.
The CLI closes the root container before the connections.
The [Order broker](app/order/__init__.py) registers handlers at import without capturing a container.
The outbox callback sets the [Dishka context](app/integrations/dishka.py) for synchronous delivery.
The [outgoing command handlers](app/order/infrastructure/integration/warehouse.py) enqueue warehouse commands.
Each [warehouse reply handler](app/order/api/events.py) reuses the app-scoped runner across deliveries.
The [outbound adapter](app/order/infrastructure/integration/events.py) selects which events reach Payment.
Each save that translates
pending events uses the handler as a context manager. The DAO runs after the context exits.
The cart and order handlers consume pending events before writing. If translation or persistence fails, discard
that instance. After a known rollback, reload and repeat the command only if safe. If the commit outcome is
unknown, reconcile with stored state first. Do not retry a save on the same instance.

Each repository uses its own DAO. The two SQLite DAOs share a connection, not a transaction spanning two saves.

- [CartRepository](app/order/infrastructure/persistence/cart/repository.py) passes cart changes to
  [CartDAO](app/order/infrastructure/persistence/cart/dao.py). It reads orders to identify the current cart.
- [OrderRepository](app/order/infrastructure/persistence/order/repository.py) passes the
  [order write plan](app/order/infrastructure/persistence/order/changes_handler.py) to
  [OrderDAO](app/order/infrastructure/persistence/order/dao.py). It checks the source cart before creating an order.
  Both backends check `modified_at` and update only lines whose quantities changed.
  If a line targeted by an update is missing, the entire save fails with `Conflict`.

Compare the [cart records](app/order/infrastructure/persistence/cart/records.py) with the
[order records](app/order/infrastructure/persistence/order/records.py). Only cart writes remove items and record
cart history. Only order writes enqueue fulfillment events.

Both DAOs use the same [SQLite context manager](app/order/infrastructure/persistence/sqlite.py) to serialize writes.
The [in-memory cart DAO](app/order/infrastructure/persistence/cart/memory.py) and
[in-memory order DAO](app/order/infrastructure/persistence/order/memory.py) share one
[MemoryStorage](app/order/infrastructure/persistence/memory.py) for sequential tests. It holds collections only.
Each DAO runs its own queries against those collections, just as each SQLite DAO runs its own SQL. The
[`to_order` dispatcher](app/order/infrastructure/persistence/order/mappers.py) restores orders from either backend.
The [changes handler](app/order/infrastructure/persistence/order/changes_handler.py) uses aggregate events to
update line quantities and derive [domain events](app/order/domain/order/events.py). Only the latter go
into the outbox. For example, `Order.Picked` supplies the amount, currency and timestamp for `OrderPicked`.
The line changes stay private. The local `EventBroker` routes `OrderCreated` to reservation, `OrderPlaced` to
picking and `OrderCancelled` to stock release. Order publishes only the exact `OrderPicked` type to the
`order.picked` queue. The JSON includes the original event ID, timestamp, order ID, amount and currency.

SQLite outbox reads require an idle connection. Dispatch during an open transaction fails before any handler
can deliver an uncommitted event to another database. The worker calls `ack_event` after all local handlers
return, not after Payment runs. Acknowledgements and retries use the stored event ID. The separate unique
`(kind, order_id)` key prevents a repeated transition from enqueuing another notification, even after acknowledgement.

The [changes handler](app/order/infrastructure/persistence/order/changes_handler.py) maps event types to stable
`kind` codes in `EVENT_KINDS`. Keep each code when renaming a class: existing rows and deduplication depend on it.
The repository reverses the mapping when reading. An unknown code or invalid payload stops the entire pending
batch before delivery. Restore compatibility or migrate the affected rows before retrying.

For file-backed runs, start with a fresh SQLite database. [create_schema](app/order/infrastructure/persistence/schema.py)
initializes the [cart tables](app/order/infrastructure/persistence/cart/schema.py) and
[order tables](app/order/infrastructure/persistence/order/schema.py) in one transaction. Initialization rejects
legacy carts with `closed_at` and outboxes missing `event_id` or `payload`. It does not migrate or delete data.

### Warehouse and Payment delivery and restart

The CLI uses two in-memory connections. The [restart tests](tests/integration/test_bookstore_flow.py) reopen
`orders.db` (orders and outbox) and `services.db` (messages, simulated stock and payments).
Start with fresh files for this version. No migration from an older picking table is provided.

1. Order commits a [command](app/warehouse/contracts.py) to the [queue](app/integrations/transport.py) before
   acknowledging the outbox event. Its ID identifies one command and at most one reply, by recipient. The queue
   retains acknowledged rows. Retrying the same payload is safe; reusing the key with different bytes fails.
2. `Warehouse.process()` uses [Transport.consume_atomic](app/integrations/transport.py) to commit each command's
   stock changes, any reservation reply and its acknowledgement in one transaction.
   `Warehouse.reserve()` seeds a competing reservation and validates the same `ReserveStock` contract before writing.
   `StartPicking` creates a job. `complete()` closes the job and queues its result together. For partial picks
   the simulator closes the claim without assuming missing units can be sold. Order only sees the count.
3. [Transport.consume](app/integrations/transport.py) passes the source ID and payload to the
   [Order adapter](app/order/infrastructure/integration/warehouse.py). It checks the reply against its command
   and awaits `broker.async_publish()` before the transport acknowledges delivery.
   Replies must supply both `id` and `occurred_on`. A missing field prevents publication and acknowledgement.
   Only successful completion of all subscribers permits acknowledgement.
   Order commits its transition and outbox before acknowledging the reply. A retry reloads the committed order.
4. `Payment.process()` reads `order.picked` separately. The simulator translates the event into a
   [PaymentRequest](app/payment/contracts.py) and commits a hold before acknowledging delivery. A replay for
   the same order and total reuses that hold. A different total raises an error and leaves the message pending.
   `OrderPicked` serializes `amount` as a decimal string to preserve precision.
   Payment independently rejects negative, nonfinite and fractional-cent USD amounts without rounding.

Each queue has one consumer. This is not a broadcast transport. No distributed transaction or exactly-once
delivery is assumed.

Run the failed step again. Each recipient tries a snapshot, skips individual timeouts until the end of the batch
and reports the timeout. A malformed message stops processing without acknowledgement. Fix it before resuming.
Schedule expiry separately for orders still pending after one hour. Both backends process overdue orders
in ascending `order_id` order. This does not reorder existing outbox entries. No background scheduler runs here.
The simulations use dedicated SQLite connections with default transaction settings, a single worker, a local
price list and manual picking results. They do not model changing price quotes during commit, real fulfillment,
card refusals or production retry scheduling.

## Alternative: confirm a saved draft

Run `.venv/bin/python -m alternatives.draft` from the same external copy. The
[draft CLI](alternatives/draft/__main__.py) runs a separate workflow with synchronous Dishka scopes and `Call`:

```text
Confirmed order-1: 125.50 USD
Rejected: Cannot confirm an empty order: order-2
```

### Follow order-1 from draft to payment request

1. The demo saves a draft with two books at $62.75 each. It passes only `order_id` to the library's `Call`.
   The runner creates fresh state for [ConfirmOrder](alternatives/draft/order/application/stories/confirm_order.py). The Story
   loads the saved draft through the
   [Orders port](alternatives/draft/order/application/repositories.py). Restoring it does not record another `Order.Created`.
2. [Order.confirm()](alternatives/draft/order/domain/order/aggregate.py) checks that the order is still a draft and has lines.
   It multiplies and adds without rounding in a fresh decimal context, independent of the caller's precision and traps.
   Both draft models check the resulting USD total, not each unit price: a negative, nonfinite or fractional-cent total
   leaves the draft and its pending events unchanged.
   Here the order is marked confirmed and records `Order.Confirmed` for 125.50 USD in major units.
3. The Story saves the order. The [repository](alternatives/draft/order/infrastructure/persistence/order/repository.py) runs
   [OrderChangesHandler](alternatives/draft/order/infrastructure/persistence/order/changes_handler.py) on the original order,
   consuming its pending events. The handler prepares named SQL parameters for the order and its lines, and
   collects `OrderConfirmed` separately. Even without a notification, the write confirms the order and advances
   `modified_at`.
4. [OrderDAO](alternatives/draft/order/infrastructure/persistence/order/dao.py) checks the expected `modified_at` and commits the write.
   Only then does the repository assign the committed stamp to the order and publish the facts in order, best effort.
5. The [Order broker](alternatives/draft/order/event_broker.py) forwards the same `OrderConfirmed` to the shared broker. The
   [payment subscriber](alternatives/draft/payment.py) converts the ID and currency to its own `OrderReference`
   and `Currency`, prepares a request and discards it. There is no charge, durable notification or automatic retry.
6. On success, the runner returns the loaded order via `state.result`. `Result[T]` marks `order` as the answer;
   `field(init=False)` keeps it out of the inputs. The caller never constructs state or selects an attribute by name.

Call `create_schema` on an idle connection to a fresh database. There is no migration for an older demo database.
Schema creation rejects an active transaction so SQLite cannot commit the caller's work. The DAO enables and verifies
foreign keys on each connection. It requires an idle connection and uses explicit
SQL `BEGIN`, `COMMIT` and `ROLLBACK`, including with `autocommit=True`.

### Change a line through the order

Suppose the customer wants three books instead of two. Pass the new total, not the difference, to
[`Order.change_quantity`](alternatives/draft/order/domain/order/aggregate.py). The order checks that it is still a draft and
contains the product. The line changes in place. The order records `LineQuantityChanged` for storage, not payment.
Asking for three again succeeds without another event. If nothing else is pending, the repository skips the write and
`modified_at` stays the same. A confirmed order rejects edits even if the requested quantity matches.

The order's `modified_at` is a UTC-aware `datetime`, `None` until the first save. The stamp strictly advances on
every write, including child-only edits, even if the clock repeats or goes backwards. Deletes compare the expected
stamp too. Updating it records no aggregate event and does not change the domain event's version.

`OrderRepository.save` chooses `dao.create` for a pending creation and `dao.save` for edits.
Deleting an order before its first save cancels creation in both stores. Even if the order already has
lines and a pending confirmation, no rows are written and payment receives no notification.

The [storage tests](tests/integration/test_storage.py) cover an existing line and a line added, edited twice and
confirmed before the first save. In the latter case the stored quantity and the amount sent to payment must agree.
The SQLite DAO inserts the line once with its final quantity. Calling `Order.remove_line` instead cancels
a pending addition. Removing a stored line and adding the same product again replaces its price and quantity
in one update. A missing stored line causes the entire batch to roll back.

### What if confirmation fails?

For `order-2`, the draft exists but has no lines. `Order.confirm()` raises `EmptyOrder` before changing state.
For a missing ID, the Story raises `OrderNotFound` during loading. Neither path reaches `save_order`.
See the [Story rejection tests](tests/application/test_confirmation.py).

Once saving starts, the [storage tests](tests/integration/test_storage.py) distinguish four outcomes:

- **Known rollback:** discard the attempted instance. After a transient failure, replay the whole process only if safe:
  reload the order, validate confirmation again and save the new attempt. Do not rely on retained events.
- **Competing write:** `SaveConflict` means the instance is stale. Discard it, reload and re-evaluate the command.
- **Unknown commit:** `CommitUnknown` can mean a successful commit with a lost reply or a blocked commit. Do not infer
  rollback from the error or lack of publication. Discard the suspect connection and reconcile on a fresh one.
- **Subscriber failure:** the order is already confirmed. If the event is available, retry delivery with the same ID,
  not the command.

### Alternative: keep draft events until commit

Compare the [functional fold](alternatives/functional/changes.py) with the draft handler. Both prepare line writes
and confirmation messages in one pass. The function leaves events on the Pydantic order. Its
[save function](alternatives/functional/repository.py) clears them after a successful write or an empty plan,
before publishing. Do not plug this fold into the original draft repository: it expects a consuming handler.

In the external copy, run `uv sync --locked` to install the development dependencies, including pytest.
Then run `.venv/bin/python -m pytest -q tests/integration/test_functional.py` to check repeated saves,
failed writes and delivery after commit.

### One process, two model families

[OrderRepository](alternatives/draft/order/infrastructure/persistence/order/repository.py) uses the same `to_order`, changes
handler and broker for both stores within a model family. Only the DAO changes: `OrderDAO` returns SQLite rows,
while [InMemoryOrderDAO](alternatives/draft/order/infrastructure/persistence/order/memory.py) returns a dictionary.
The memory adapter checks stale writes and applies each batch as a unit. It does not simulate database isolation.

The [draft model](alternatives/draft/order/domain/order/aggregate.py)
uses Pydantic for parsing. The [dataclass alternative](alternatives/dataclasses/aggregate.py) takes typed inputs and
checks rules explicitly. Both require positive integer quantities without coercing strings, floats or booleans.
They share order identifiers, errors and workflow, not DDDKit model bases or event buffers.
The draft `ConfirmOrder` works with the Pydantic `Order`. Its nested `State` exposes the loaded order as the result.
[SharedConfirmation](alternatives/shared_confirmation.py) shows how to share a workflow across both model families
when callers need the repository's exact order type back. Start with the
[ConfirmOrder tests](tests/application/test_confirmation.py). The
[alternative tests](tests/application/test_shared_confirmation.py) check interchangeability separately.
The SQLite tests use `ConfirmOrder` for Pydantic orders and `SharedConfirmation` for dataclass orders.

### Imports

Inside a layer, import relatively from the defining module. For example, `ConfirmOrder` imports its port from
`..repositories` but gets `OrderNotFound` from [alternatives.draft.order.domain](alternatives/draft/order/domain/__init__.py), the public interface
of another layer. Only [alternatives.draft.order](alternatives/draft/order/__init__.py) defines what payment may import: `OrderConfirmed`.
The [domain event](alternatives/draft/order/domain/order/events.py) is the public contract in this modular monolith.
The [composition root](alternatives/draft/event_broker.py) connects the brokers; Order chooses what to export.
Keep inbound translation in `api/events` or `api/http`; put external clients and their outbound translation in
`infrastructure/integration`. The demo's broker bridge is in-process; it does not call an external client.

### When splitting the application into services

If Order and Payment will deploy independently, introduce a [versioned message](alternatives/integration/contracts.py)
before moving either context. The [exporter](alternatives/integration/order.py) converts the local fact into
`OrderConfirmedV1`. The [subscriber](alternatives/integration/payment.py) needs only that contract and Payment types.
The broker still runs in process. This alternative changes the contract, not the delivery guarantees.
After installing the development tools below, run `.venv/bin/python -m pytest tests/integration/test_integration_events.py`
in the external copy to exercise it.

## Verify the example

```sh
uv sync --locked
.venv/bin/ruff check --no-fix --no-cache .
.venv/bin/ruff format --check --no-cache .
.venv/bin/ty check --error-on-warning
.venv/bin/python -m pytest --cov --cov-branch
```

Expect clean checks, passing tests, zero warnings and full line and branch coverage. The draft SQL, fold and
publication tests run against both draft models. The [draft runner wiring tests](tests/integration/test_runner_wiring.py)
show how to expose `Call[ConfirmOrder]` through a callable port while keeping generic resolution for the
dataclass alternative.
