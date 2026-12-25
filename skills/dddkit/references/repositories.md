# Choose how to save and read

Use when choosing between a DAO and a repository, defining transaction ownership or handling concurrent aggregate writes.
Use a DAO for raw data or read models that need no domain behavior. Use a repository when the caller works with
aggregates. Keep projections read-only if they overlap an aggregate's write model; distinguish query and command
methods without requiring separate interfaces or CQRS.

Name a repository dependency after the collection it represents. Let the method name describe the selection or
operation: `carts.current(customer_id)`, `orders.by_cart(cart_id)`, `orders.by_id(order_id)` and `orders.save(order)`.
Keep the object in Story step names such as `I.save_order`, where the collection name is not visible.

## Checkout: one atomic operation

[CheckoutAttempt](../assets/order_payment/app/order/application/order/checkout.py) reads through
[`CartReader`](../assets/order_payment/app/order/application/cart/ports.py) and uses
[`NewOrders`](../assets/order_payment/app/order/application/order/ports.py) to look up an order by source cart ID
and create a new order. [CartRepository](../assets/order_payment/app/order/infrastructure/persistence/cart/repository.py)
and [OrderRepository](../assets/order_payment/app/order/infrastructure/persistence/order/repository.py)
use separate DAOs over the same database.

Assign writes by aggregate. A DAO may need to read another aggregate's rows to guard its own write.
That read does not give it permission to change them.

- `OrderRepository` folds creation changes into a write plan. On creation, the DAO checks the persisted cart's
  customer, expected `modified_at` and requested items, then inserts the order, its lines and `OrderCreated`
  outbox entry in one transaction. The unique `cart_id` on orders prevents a second submission. Updating an
  existing order through `Orders.save` does not recheck the source cart.
- `CartRepository` finds the customer's current cart by excluding carts referenced by any order, including
  cancelled orders. The DAO rejects saves of those historical carts, even when the caller's stamp still matches.
  For edits to a current cart, update changed product rows rather than rewriting the entire collection.

A lookup by cart ID can still restore a historical cart. Its in-memory `checked_out` value comes from the order
lookup, not a stored cart flag. It can reject an edit to a freshly loaded historical cart, but the DAO guard
still has to reject edits from snapshots loaded before checkout.

[CartDAO](../assets/order_payment/app/order/infrastructure/persistence/cart/dao.py) writes cart rows, items
and change history. [OrderDAO](../assets/order_payment/app/order/infrastructure/persistence/order/dao.py)
writes orders, lines and outbox entries. Each write uses the same
[transaction context manager](../assets/order_payment/app/order/infrastructure/persistence/sqlite.py).
It rejects an already active transaction and rolls back on failure. The Story never manages the connection.
SQLite uses `BEGIN IMMEDIATE` to serialize writers before checking the source cart or its order: if an edit wins
first, creation sees a stale stamp; if order creation wins first, the cart save sees the order and fails. An
in-memory test can verify the same outcomes in sequence but does not prove isolation. See
[checkout recovery](repeat-order.md#why-checkout-only-writes-the-order).

Share the data, not the queries. In sequential tests, give both DAOs one
[MemoryStorage](../assets/order_payment/app/order/infrastructure/persistence/memory.py) containing only collections.
The [cart DAO](../assets/order_payment/app/order/infrastructure/persistence/cart/memory.py) finds the customer's
current cart by excluding carts referenced by orders. The
[order DAO](../assets/order_payment/app/order/infrastructure/persistence/order/memory.py) looks up an order by
`cart_id`. When creating an order, it checks that exact cart, not whichever cart is current now. Neither DAO
calls the other. Return copies so editing a loaded aggregate cannot change stored data before a successful save.

`AddToCart` returns adjustments to the caller and passes only the cart to `carts.save(cart)`. Even when there
are no pending changes, check for concurrent edits: a request to keep two copies may need a write if another
tab just changed the count to three.

## Contract

The rest of this reference uses [saved-draft confirmation](../assets/order_payment/README.md#alternative-confirm-a-saved-draft)
to illustrate single-root writes and best-effort publication.

DDDKit's family-specific async `Repository` protocol takes an aggregate for `save` and `delete` and an ID for `get`.
The draft CLI uses its own synchronous
[Orders port](../assets/order_payment/alternatives/draft/order/application/repositories.py).
`OrderRepository` implements `Orders[S]` for both stores. `OrderStore` describes the DAO operations it needs.
Mark `get` and `save` with `@override`. The extra `delete` method is not part of this port.
Keep `Snapshot` limited to identity, the concurrency stamp and pending events. The repository never calls
`confirm()`. Only the Story needs an order that supports that operation.
Return `None` for absence. A required lookup becomes `OrderNotFound` in the Story; do not convert connection errors
into absence. Restore complete objects with [mappers](mapping.md), not lazy rows or a business factory.

On `save`, translate [recorded changes](changes-handler.md) into a plan before choosing which rows to write.
Let the repository choose a distinct DAO operation for creation, update or deletion. The method names are local.
If the same new aggregate is created and deleted before its first save, cancel the pending creation. Do not
insert the root or its children even temporarily. In the example, `delete` sees `modified_at is None`, clears
the pending events and skips the DAO. A later save of that unchanged instance cannot recreate the order or
notify payment. This rule applies within one pending batch, not across concurrent transactions.

Skip an empty plan. Verify that a second save without another operation leaves `modified_at` unchanged and publishes
nothing. A plan with messages but no aggregate writes still follows the chosen
[delivery policy](processes.md#reliable-outward-events); do not bump `modified_at` just to send a message.
The draft example checks for writes independently of publication. A message-only plan skips the DAO and publishes
directly. A failed write stops publication.

When switching stores for the same model, swap only the DAO. Keep the repository, changes handler, event broker
and [to_order](mapping.md#restore-a-complete-order) dispatcher. The repository passes the same write plan
to either DAO and publishes only after a successful write. A message-only plan still publishes without a write.

[InMemoryOrderDAO](../assets/order_payment/alternatives/draft/order/infrastructure/persistence/order/memory.py) applies the plan
to a private copy and replaces the stored order only if the entire batch succeeds. It checks the expected stamp
on updates and deletes. Run the same tests for cancelled edits, stale snapshots and publication with both stores.
The memory adapter models sequential calls in one process, not database isolation, durability or thread safety.

Trace each business change in a write back to the operation that requested it. If inserting an order also makes
the DAO decide to allocate stock, move the allocation decision to the domain and coordinate it in the application.
The DAO can still enforce a conditional write against concurrent changes. A conflict calls for re-evaluation,
not permission for the adapter to choose a different business outcome.

Keep a single writer for each invariant. A uniqueness precheck can race: enforce it
in storage and map only an identified constraint with known business meaning to a domain error.

## Transaction ownership

When a repository uses a DAO, keep the connection, transaction context manager and driver errors in the DAO.
The repository prepares one plan and never reaches through the DAO to the connection.
In the example, `OrderDAO.create`, `save` and `delete` each use `_transaction` to reject an existing transaction,
begin a new one, roll back a failed write and commit on success. A failed commit raises `CommitUnknown`.
The handler prepares the order and line parameters before the write. Explicit deletion needs no event fold:
`delete_params` prepares just the order ID and expected stamp. The repository assigns `modified_at` only after
`create` or `save` returns and before publishing any local event. Assigning the stamp records no aggregate event.

The DAO uses synchronous SQLite with bound parameters, unique product keys, foreign keys and one joined snapshot read.
If several writes must commit together, let the DAO participate in the outer transaction instead of committing each
write. Let the commit owner coordinate post-commit updates and publication. Neither ORM flush nor savepoint release is commit.

## Optimistic concurrency

`modified_at` is a UTC-aware `datetime`, `None` until the first save. On each write, including a child-only change,
store a stamp in the same transaction that is strictly greater than the previous stamp at the database's precision,
even if the clock repeats or goes backwards. The DAO compares the expected stamp on updates and deletes. Do not reuse
order IDs. This stamp is unrelated to the [domain event version](events.md#event-contract).

Zero affected rows on a guarded write means `SaveConflict`: discard that instance, reload and re-evaluate the command.
After `CommitUnknown`, discard the suspect connection and reconcile on a fresh one. A blocked commit can leave writes
visible to the writer alone; a lost reply can hide a successful commit. Neither the writer's view nor the pending events
prove what committed. See the [storage tests](../assets/order_payment/tests/integration/test_storage.py).
