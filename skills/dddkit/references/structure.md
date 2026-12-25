# Place code by business ownership

Use when locating a business decision, adding a context, exposing a fact or checking import boundaries.
[The main composition root](../assets/order_payment/app/container.py) connects Order and Payment through an explicit event contract.

- Give each context its own domain, application, infrastructure and entry points as needed. Group the domain around
  aggregates rather than technical kinds. Keep small children beside their root. Do not introduce a Shared Kernel,
  a generic `core` or parallel folder trees just because two types look similar.
- Group [processes by outcome](#group-processes-by-outcome). Define [ports for their consumers](#place-ports-beside-their-consumers).
  Infrastructure implements those ports and depends on domain contracts, not vice versa.
- Export [OrderPicked](../assets/order_payment/app/order/__init__.py) from the producer's public surface, never
  the order aggregate, ID constructors, errors or Story. Only payment's
  [event entry point](../assets/order_payment/app/payment/simulator.py) imports the public fact. It translates
  it into consumer-owned values. For direct calls, use a public command, facade or protocol instead of internal imports.
- Put HTTP handlers, consumers, subscribers, background jobs and CLI entry points under `api/` when needed.
  Assemble [runners and their dependencies](dependency-injection.md) at the composition root. Let each context
  register its own exports and subscriptions there, not in a Story. If using a container, keep providers with
  the context owning them. Choose an HTTP framework, database, ORM and migrations to suit the application.

## Group processes by outcome

Ask what changes for the customer when the operation succeeds. Use that answer to choose the application
package, even when the Story reads another aggregate or its name suggests a different owner.

- `application/cart/`: [RepeatOrder](../assets/order_payment/app/order/application/cart/repeat_order.py) reads
  the previous order but calls [AddToCart](../assets/order_payment/app/order/application/cart/add_to_cart.py)
  to fill the current cart. The old order stays unchanged and no new order exists yet.
- `application/order/`: [Checkout](../assets/order_payment/app/order/application/order/checkout.py) owns the retry.
  Its injected `CheckoutAttempt` runner reads the cart and saves a new order without changing the cart. Keep
  [ApplyReservation](../assets/order_payment/app/order/application/order/apply_reservation.py) and
  [CompletePicking](../assets/order_payment/app/order/application/order/complete_picking.py) here too:
  both Stories apply warehouse replies to the order.

The package names happen to match the domain here. Do not mirror aggregate folders mechanically or put
all Stories in one folder just because they use the same base class.

## Place ports beside their consumers

Start with the operations a process calls, not the methods a repository happens to offer.

- [`cart/ports.py`](../assets/order_payment/app/order/application/cart/ports.py): `AddToCart` needs `Carts` to
  find and save the current cart. `CheckoutAttempt` reads the source cart by ID through `CartReader`.
- [`order/ports.py`](../assets/order_payment/app/order/application/order/ports.py): `RepeatOrder` reads through `OrderReader`
  and delegates the cart update to `AddToCart`. `Orders` adds `save` for `CompletePicking` and `ApplyReservation`.
  [ExpirePendingOrders](../assets/order_payment/app/order/application/order/expire_pending_orders.py) uses
  `OverdueOrders` to find and save overdue orders.
  `CheckoutAttempt` uses a separate `NewOrders` port for `by_cart` and `create`.
- The [outbox worker](../assets/order_payment/app/integrations/outbox.py) defines its own `Outbox` protocol.
  The [Order provider](../assets/order_payment/app/order/providers.py) binds it to the local Order broker.

When several processes read the same aggregate, keep their shared reader with that aggregate's application ports.
Have concrete adapters inherit the protocols they implement and mark the implementing methods with `@override`.
List only the most specific bases: `OrderRepository` inherits `NewOrders`, `Orders`,
`Outbox[OrderDomainEvent]` and `OverdueOrders`.
`Orders` already includes `OrderReader`.
`CartRepository` inherits both `CartReader` and `Carts` because neither extends the other.
The SQLite and in-memory DAOs inherit the corresponding repository's store protocol. Keep dependencies pointing
inward: a domain model must not import an application protocol just to satisfy a structural type.

Share a port only when consumers need the same contract. `AddToCart` uses
[Offers](../assets/order_payment/app/order/application/ports.py) for individual products. `CheckoutAttempt` needs
`CartOffers` for the whole cart.
The same [catalog](../assets/order_payment/app/order/infrastructure/integration/catalog.py)
serves both.
`ExpirePendingOrders` and `ApplyReservation` use `Clock` to check expiry. `CompletePicking` needs just `Orders`.
The [composition root](../assets/order_payment/app/container.py) gives callers `CartRepository` and `OrderRepository`
through their ports. Each [write owner](repositories.md#checkout-one-atomic-operation) can read across the
aggregate boundary without taking over the other aggregate's writes.

## Keep persistence contracts with their owners

Group code by what makes it change, not by technical similarity. If a new cart field changes the table,
record type, mapper, changes handler and DAO, keep those definitions beside the cart repository in
`persistence/cart/`. A field used only by the cart should not require editing the order schema.

For example, the [cart schema](../assets/order_payment/app/order/infrastructure/persistence/cart/schema.py)
owns the customer index and the check for legacy carts. The
[order schema](../assets/order_payment/app/order/infrastructure/persistence/order/schema.py) owns the unique
`cart_id` constraint and outbox table. The shared
[initializer](../assets/order_payment/app/order/infrastructure/persistence/schema.py) runs both sets of statements
in one transaction. If either fails, SQLite rolls back all changes made during setup. Neither module commits on its own.

Similar fields do not imply a shared contract. Ask what would have to change if one aggregate gained a new
operation. Removing a book from a cart needs a product key, not a quantity. Supplying zero copies of a book
keeps the order line and its original quantity. A shared removal list would suggest that both operations delete rows.

Keep [write plans and read records](changes-handler.md#type-the-write-plan-for-each-aggregate) local to each
aggregate. Share an infrastructure mechanism only if it needs no knowledge of specific aggregates, contains
no rules unique to either one and can change independently of their business behavior.

For example, [concurrency.py](../assets/order_payment/app/order/infrastructure/persistence/concurrency.py)
defines `Conflict` and computes a `modified_at` value later than the previous one even if the clock moves back.
The [cart handler](../assets/order_payment/app/order/infrastructure/persistence/cart/changes_handler.py) decides
when to keep the previous value: edits that cancel each other leave the stamp unchanged.
If that policy changes, edit the cart handler, not the shared `stamp()` function.

## Protect the model at context boundaries

Translate meanings as well as payload shapes. Keep foreign types, codes and defaults at the edge:

- **Inbound:** put event or HTTP adapters in `api/events` or `api/http`. Validate the foreign contract and map it to
  local commands and values. Translate local outcomes back to the caller's contract. Payment's subscriber turns the
  public order ID and amount into its own reference and money.
- **Outbound:** put external clients in `infrastructure/integration`. Map local port inputs or events to the external
  request or message, and map replies and failures back to locally meaningful outcomes. Do not pass an SDK type or
  another context's model into the application or domain.

These adapters form an anti-corruption layer. Keep translation in the existing adapter; no separate services layer is needed.

## Find hidden business decisions

Pick two cases that should produce different answers. Follow each from the input to the observable outcome.
Stop at the first place that treats them as the same. State the assumption in business language and check it
against the agreed rule. If the answer is unclear, raise the [specific case](hot-spots.md) before choosing a default.

For example, the address book stores a new address B after the customer placed an order for delivery to A. A query
that joins the order to the latest address silently decides that editing the address book redirects an existing order.
No method named `redirect` needs to exist for that decision to take effect. In the
[delivery example](evolution.md#discover-a-new-concept-a-saved-address-and-an-orders-destination), Orders owns the
agreed destination. Read it from the order snapshot. The same lookup of B may be correct when the
customer chooses an address for a new order.

Look for the same loss of meaning elsewhere:

- **Query:** Does “latest” mean last recorded or already effective? Try a price entered today for next week.
  The pricing rules define which price applies. SQL can select it. Test the query with both prices present.
- **Mapping:** Does an omitted flag mean “leave unchanged” or “turn off”? If it differs from explicit `false`,
  preserve the distinction through [decoding and mapping](mapping.md) until the operation can act on it.
- **Lookup:** An absent order and an unavailable database both leave the caller without an order. Only the former
  justifies `OrderNotFound`. The [repository](repositories.md#contract) distinguishes the outcomes; the Story decides
  whether absence prevents this operation.
- **Recovery:** A refusal and a lost reply can both leave the caller without a reservation confirmation. Treating
  both as refusal could trigger an unnecessary cancellation. [Reconcile the outcome](processes.md#irreversible-side-effects)
  before repeating an effect or starting compensation.

Separate the owner of the meaning from the mechanism that enforces it. A useful test names the two cases, the
answers each should produce and the effect that must not happen. Exercise the boundary that could lose the distinction.

## Check semantic coupling

Ask what one component must know about another for its answer to stay correct. Keep the signatures fixed and vary
one policy. If payment no longer needs a notification, should the order stop being saved? Using the draft
alternative's `OrderConfirmed` as the DAO's confirmation flag would tie those decisions together. Instead, the
[repository](../assets/order_payment/alternatives/draft/order/infrastructure/persistence/order/repository.py) passes the prepared
order parameters independently of the notification.
The [storage test](../assets/order_payment/tests/integration/test_storage.py) removes only the
notification and verifies that the saved order is still confirmed.

Try the reverse change too: replace the storage adapter. The Story may need to distinguish a conflict from a missing
order. It should not need to know a SQLite index name or when to flush a session. A `Protocol` alone does not remove
that dependency. State the observable outcomes on the port and let the adapter translate storage details.

Some shared meaning is essential. Orders and Payments must agree on what “picking complete” means. Only Payments
needs to know that this fact now triggers reservation. Its event handler translates the outside fact into a local
request; the reservation operation need not know the name of the triggering event. If the trigger changes again,
check which participants would have to change and [why](evolution.md#move-the-trigger-reserve-funds-after-picking).

## Import boundaries

Expose only the names other layers need in each layer's `__init__.py`. List them in `__all__` and keep initialization
free of I/O. A layer's public names are not automatically public to other contexts.

- **Within a layer**, use relative imports from the defining module. A Story in `application.cart` can import
  its own protocols from `.ports` and `Offers` from `..ports`. Avoid importing back through the
  layer's own `__init__.py` while it is still loading.
- **Across layers of one context**, import from the public layer package by its absolute name. For example,
  [Checkout](../assets/order_payment/app/order/application/order/checkout.py) imports domain types from
  [app.order.domain](../assets/order_payment/app/order/domain/__init__.py), which hides the aggregate subpackages.
- **Across contexts**, import only the agreed contract. Payment imports `ORDER_PICKED` and `OrderPicked` from `app.order`.
  Keep the cart and order aggregates inside Order. The composition root can wire layer interfaces directly;
  it does not make them public to Payment.
