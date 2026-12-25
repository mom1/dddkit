# Assemble the dependency graph

Start with the operation the caller needs. Assemble its dependencies outside the business process, at the composition
root. Plain constructors are enough for a small graph. Use Dishka when explicit scopes, resource cleanup or provider
overrides help. DDDKit does not require a container.

## Trace one command

The [main container](../assets/order_payment/app/container.py) registers a generic `AwaitCall` factory.
The [Order provider](../assets/order_payment/app/order/providers.py) builds separate cart and order repositories
and gives each its own DAO and changes handler. `CartRepository` receives `CartChangesHandler` and
`OrderRepository` receives `OrderChangesHandler`. Each repository reuses its handler sequentially, with one
[handler context](changes-handler.md#responsibility-and-lifecycle) per translation.

Call [create_schema](../assets/order_payment/app/order/infrastructure/persistence/schema.py)
once before passing the connection to `CartDAO` and `OrderDAO`. For sequential tests, give `InMemoryCartDAO` and
`InMemoryOrderDAO` the same `MemoryStorage` instance. The composition root wraps the Stories
in `AwaitCall` runners. `RepeatOrder` and the entry point share the `AddToCart` runner.

Build `CheckoutAttempt` with both repositories and the catalog as `CartOffers`. Wrap it in `AwaitCall`, inject it into
`Checkout`, then wrap `Checkout` in `AwaitCall` for the caller,
as in the [checkout tests](../assets/order_payment/tests/integration/test_bookstore_flow.py). Each retry reuses
the runner, not its previous state. The outbox worker runs separately from checkout.

The warehouse, catalog and payment simulator live in `APP`. The CLI owns both SQLite connections.
The main demo also keeps Order repositories, their DAOs and changes handlers, Stories, `AwaitCall` runners
and the outbox worker in `APP`. Each runner creates a new Story state per call. Each repository enters its
changes handler for one synchronous translation, with no `await` inside. Entry and exit reset the accumulators.
This assumes sequential, non-reentrant use. For overlapping translations, isolate the handlers instead of
sharing them across threads or nested saves.
The Order provider uses `alias` to expose one repository under several ports and `provide_all` to construct
Stories from their annotations. It also binds `OutboxWorker[OrderDomainEvent]` to the local broker.
The [Order provider](../assets/order_payment/app/order/providers.py) supplies a UTC `Clock` in `APP` scope.
The [flow tests](../assets/order_payment/tests/integration/test_bookstore_flow.py) override it with one `FakeClock`
per scenario so expiry and reservation replies see the same time across deliveries.

## Inject dependencies into event handlers

The main demo uses [Dishka integration code](../assets/order_payment/app/integrations/dishka.py) in the application,
not in DDDKit. The [Order provider](../assets/order_payment/app/order/providers.py) imports the handler modules
and outbound adapters explicitly. This registers functions once on the module-level Order broker. Do not register
callbacks that capture a particular container, repository or test double on this shared instance.

Put `@broker.instance(OrderCreated)` above `@inject` so the broker receives the wrapped function.
The [command handlers](../assets/order_payment/app/order/infrastructure/integration/warehouse.py) inject
`Transport` with `FromDishka`. Only the reservation and picking handlers also inject `OrderRepository`.
The outbox callback sets `dishka_context(root)` for synchronous publication. Payment consumes the queued event
independently. `wrap_injection` resolves handler dependencies from the active `APP` container without opening
a `REQUEST` scope. The context manager restores the previous root even when delivery raises.

The [warehouse reply handlers](../assets/order_payment/app/order/api/events.py) use the same decorators.
The container resolves dependencies synchronously, but `broker.async_publish()` awaits the handlers and their
`AwaitCall` runners before the delivery context exits. Do not start background tasks inside it: they can inherit
an already closed container. The [scope tests](../assets/order_payment/tests/integration/test_bookstore_scopes.py)
cover nested roots, missing context and cleanup on failure.

## Saved-draft alternative: scoped wiring

Follow the [draft CLI](../assets/order_payment/alternatives/draft/__main__.py) from storage to caller:

1. The entry point owns the SQLite connection and gives it to `OrderDAO`.
2. `OrderRepository` receives the DAO, the restore and fold functions, and the local broker's publish operation. It
   implements the [Orders port](../assets/order_payment/alternatives/draft/order/application/repositories.py) the Story needs.
3. The CLI passes that instance under `Orders[Order]` when opening a request scope. The
   [order provider](../assets/order_payment/alternatives/draft/order/containers.py) takes the port from the request context and
   constructs `ConfirmOrder`. The Story knows neither Dishka nor SQLite.
4. The CLI asks for `Call[ConfirmOrder]`. Dishka specializes the generic runner factory for that Story.
   The caller supplies an order ID at invocation. The two calls share a runner but each gets fresh `State`.

For the [in-memory setup](../assets/order_payment/tests/integration/conftest.py), replace only `OrderDAO` with
`InMemoryOrderDAO`. Keep the model family's `to_order`, `fold` and `broker.publish` unchanged.

Keep the container out of aggregates, Stories and repositories. Inject a port when a consumer needs a capability,
not the entire graph. Put providers in each context's `containers.py` and compose them in the application's
[`containers.py`](../assets/order_payment/alternatives/draft/containers.py). Respect [import boundaries](structure.md#import-boundaries):
the composition root can see concrete adapters without exposing them to another context.

The CLI still owns the connection. Passing its repository into the scope does not transfer cleanup to Dishka.
Payment opens its own scope and does not need the order repository.

## Choose the lifetime before registering a provider

Keep a consumer's lifetime no longer than the shortest-lived dependency it retains. An application-scoped broker can
hold a callback for the life of the application. It must not hold a runner backed by a request-scoped session.
If the session belongs to one request, resolve the DAO, repository, Story and runner in that request too.

Let the resource owner release it on success, error and cancellation. For a Dishka-managed resource, yield it from
a provider and release it in `finally`. A request scope determines reuse and cleanup, not transaction ownership.
Name the [commit owner](repositories.md#transaction-ownership) independently.

## Story runners

Use the concrete [runner](story-runners.md) type as the dependency key, for example `Call[ConfirmOrder]`.
Register the concrete Story with its ports first. A generic factory with input `story: ST` and return annotation
`Call[ST]` returns `Call(story)`, where `ST` is a type variable bound to `Story`. Request the specialized
key, not bare `Call`. Register other execution modes only if a caller needs them.

`State.result` defines the answer. Do not override a provider just to select a field. `ConfirmOrder` needs no
model parameter. For the [generic alternative](../assets/order_payment/alternatives/shared_confirmation.py),
include the model in the key: `Call[SharedConfirmation[AlternativeOrder]]`.

If a consumer already depends on a callable port, expose the same runner under both keys. For example, annotate a
concrete factory with `AnyOf[Call[ConfirmOrder], ConfirmPort]` if the call signatures match. A second key
does not convert arguments or results. In Dishka 1.10.1, an alias targeting a specialization supplied only by a
generic factory can fail graph validation. Register the concrete factory with `AnyOf` rather than disabling validation.

## One scope per independent delivery

In the draft alternative, the [container](../assets/order_payment/alternatives/draft/containers.py) registers
an empty list of payment requests at `Scope.REQUEST`.
[wire](../assets/order_payment/alternatives/draft/event_broker.py) creates the shared broker.
[Order](../assets/order_payment/alternatives/draft/order/event_broker.py) forwards only its public event.
The shared broker holds [subscribe](../assets/order_payment/alternatives/draft/payment.py)'s callback, not a
request-scoped list. Each delivery uses `with container() as scope:` and appends the translated request to
its own list. Nothing is charged or saved. If the subscriber needs a Story, resolve its runner inside that
block and call it before leaving. Reuse an existing scope when the entry point explicitly
supplies it for the same workflow. Close the root container at application shutdown, even on failure.

## Verify the graph

[Test the wiring](../assets/order_payment/tests/integration/test_wiring.py) with real brokers and a real container.
Observe arguments at the operation boundary, not a broker return value. Override the provider with a tracked resource:
check release before the next delivery and verify distinct instances. This test needs neither SQL nor a payment client.

The [runner tests](../assets/order_payment/tests/integration/test_runner_wiring.py) register a concrete `AnyOf`
binding for the Pydantic Story and leave the dataclass Story to the generic factory. Both repositories contain the
same order ID with different quantities. Check that the port and its typed runner share an instance and that each
call updates the right repository. A separate test raises `CancelledError` during lookup and checks that it reaches
the caller and the request provider releases its repository before the root container closes.
