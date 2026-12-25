# Domain events and EventBroker

Read this reference for outward facts, subscriptions, dispatch, or integrating a saved aggregate with local consumers.
An [AggregateEvent](domain.md#record-changes-at-the-root) records a change or request on the root. Derive a `DomainEvent`
when another participant needs to know what happened or what was requested. Neither implies event sourcing or a queue.

Record a change even when no subscriber needs it. In the checkout demo, cart edits update storage without notifying
Payment. `OrderCreated` starts fulfillment after checkout; `OrderPicked` carries the final amount to the
[payment adapter](../assets/order_payment/app/payment/simulator.py). The [write plan](changes-handler.md) keeps
storage changes separate from outward messages. Do not publish the root's pending list or have the Story reconstruct it.

`Basket.checkout()` only records `Basket.CheckoutBasket`, an imperative request to do work, not `BasketCheckedOut`.
The fold translates it to a local `CheckoutBasket` domain event. An outbound adapter maps that event to a separate
integration event with the same instruction: check out this basket. The plan has a message but no
basket write; [choose how to handle it](processes.md#reliable-outward-events) rather than skipping it or publishing the
pending list directly.

## In-process contract

Choose the contract based on how the contexts will evolve, not just where they run today.

- **One deployment, no planned split.** If the fact is safe to share as it stands, explicitly export the selected
  `DomainEvent` through the producer's public package. No second class or serialization is required. If the local
  event contains private data, publish a smaller snapshot instead. Only a private same-context notification may
  carry a live aggregate, and that reference is not a snapshot.
- **Planned service extraction or independent releases.** Define a versioned integration event now, even while
  the shared broker is in process. Give it its own name, schema and version. Map only agreed fields, not the whole
  domain object. Moving to a network transport still requires delivery, compatibility and retry decisions.

In the [saved-draft alternative](../assets/order_payment/README.md#alternative-confirm-a-saved-draft),
[alternatives.draft.order](../assets/order_payment/alternatives/draft/order/__init__.py) exports the same
[OrderConfirmed](../assets/order_payment/alternatives/draft/order/domain/order/events.py) that Order publishes locally.
Use `order_id: OrderId` here and in the [dataclass variant](../assets/order_payment/alternatives/dataclasses/events.py).
`OrderId` is a `NewType`: type checkers distinguish it from `ProductId` even though both are strings at runtime.
Only the [payment adapter](../assets/order_payment/alternatives/draft/payment.py) imports the event in Payment.
It converts the ID and currency code to Payment's `OrderReference` and `Currency`, then builds a local
[PaymentRequest](../assets/order_payment/app/payment/contracts.py). Repeated deliveries produce
identical immutable requests, not writes or charges.

In the [versioned variant of draft confirmation](../assets/order_payment/alternatives/integration/contracts.py), `OrderConfirmedV1` is an
application-defined integration event. It derives from `DomainEvent` to use the same in-process broker.
The [Order adapter](../assets/order_payment/alternatives/integration/order.py) preserves the event ID and time,
not the producer's internal version. It sends a string ID and currency code. Keep the amount in major units as
`Decimal('125.50')`; JSON carries it as a decimal string, never a float. The
[Payment adapter](../assets/order_payment/alternatives/integration/payment.py) rejects unsupported currency codes.
The [contract tests](../assets/order_payment/tests/integration/test_integration_events.py) exercise both adapters,
JSON round trips and rejection of an unknown schema version.

## Event contract

`DomainEvent` supplies `id` (UUID), `version=1`, and a UTC-aware `occurred_on`. Declare business identifiers and facts as
your own fields. Use immutable payloads such as an order ID, not an ORM row, mutable child, or entire aggregate snapshot.
Keep the event and broker in the same DDDKit model family.

In the draft alternative, derive the local domain event from `Order.Confirmed` in the
[fold](changes-handler.md#outward-facts), not from Story output. After commit, the [Order broker](../assets/order_payment/alternatives/draft/order/event_broker.py) forwards only the exact
`OrderConfirmed` type to the shared broker. An `instance` subscription would also match private subclasses.
Subscribe at the edge, with a [delivery scope](dependency-injection.md).
The [fold](changes-handler.md) consumes pending changes before the DAO writes. The repository publishes the local event
after confirmed commit. A broker returns no payment result; test the translation and the operation separately.

## Broker operations

| Operation | Purpose |
| --- | --- |
| `EventBroker(parallel=False)` | In-process dispatcher; sequential mode is the default |
| `broker.subscribe(predicate, handler)` | Subscribe using a `DomainEvent → bool` predicate |
| `broker.register(predicate)` | Predicate-based decorator |
| `broker.instance(EventType)` | Type-based decorator |
| `broker.unsubscribe(predicate, handler)` | Remove a handler using the original predicate object |
| `broker.publish(event)` | Synchronous handlers only; an awaitable result raises `TypeError` |
| `await broker.async_publish(event)` | Async path accepting sync and async handlers |
| `broker(event)` | Synchronous without a running loop, otherwise returns an awaitable |

Use explicit `publish` or `async_publish` when the calling context is known. There must be a matching subscriber;
otherwise dispatch raises `NotImplementedError`.

`async_publish` awaits the result of a callable instance or a synchronous wrapper if it returns an awaitable.
In parallel mode, instances with an async `__call__` run on the event loop. A synchronous wrapper runs in a
worker thread. Use an `async def` adapter if the wrapper itself needs the running loop. Check the subscriber's
effect, not just registration.

Subscribers are collected into a set, so `parallel=False` is not an ordering contract. The same handler matching several
predicates is called once per publish, but publishing the same event again calls it again. Register routes once per
application in the [composition root](../assets/order_payment/alternatives/draft/event_broker.py), not on each call.

In parallel mode, `asyncio.gather` schedules the handlers together. Synchronous handlers run in the event loop's
default executor. Cancelling publication cannot stop a running thread. If it later returns an unstarted native
coroutine, the broker closes it instead of running it. Use this mode only for independent, thread-safe work.
Subscriber failure does not undo other effects or prove that all other
subscribers stopped. There is no durable queue, retry policy, acknowledgement, or exactly-once delivery in `EventBroker`.

## Delivery and failure boundaries

The [outbox worker](../assets/order_payment/app/integrations/outbox.py) publishes committed
outbox entries to the [Order broker](../assets/order_payment/app/order/__init__.py). Local handlers enqueue
[warehouse commands](../assets/order_payment/app/order/infrastructure/integration/warehouse.py) in SQLite.
The [transport](../assets/order_payment/app/integrations/transport.py) delivers raw messages by recipient.
The Order adapter checks each warehouse reply against its command and awaits publication on the local broker
before acknowledgement. The [subscribers](../assets/order_payment/app/order/api/events.py)
translate identifiers and counts before calling the Stories. Only `OrderPicked` reaches the payment queue.
The [outbound adapter](../assets/order_payment/app/order/infrastructure/integration/events.py) owns this rule. Match the exact type
so a subclass cannot expose private fields. If enqueueing fails, the outbox entry stays pending. If Payment
fails after delivery, its queue entry stays pending and Order need not publish again.

The draft alternative uses local and shared brokers, but publishes after commit without a durable outbox:

- Domain rejection or save failure stops the application path before publication.
- Subscriber failure after a successful save leaves the saved order confirmed. It does not roll persistence back.
- If the notification policy allows retry, retry publication with the same event ID, not the confirmation command.
  Subscribers must tolerate duplicates: some may already have succeeded, and the broker does not remember deliveries.
- Holding an event in memory protects neither process crashes nor restart recovery. A crash between commit and publish
  loses the draft notification.
- When durable delivery is required, write an outbox record in the business transaction. An application-owned worker
  publishes committed records and tracks acknowledgement. See [Processes and consistency](processes.md#reliable-outward-events).

The draft tests cover both model families, synchronous subscribers, no publication after a failed save, and retry of
an existing fact after subscriber failure. The [checkout restart test](../assets/order_payment/tests/integration/test_bookstore_flow.py)
exercises redelivery across reopened databases. Neither example uses a production transport.
