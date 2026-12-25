# Stories: structure, state, and execution

Read this reference when implementing or reviewing an ordered business process with DDDKit `Story`.
Use a Story when named steps make a process easier to understand or observe. Keep a single action or ordinary CRUD
as an application function when it has no distinct workflow of its own.

See [where to put a Story](structure.md#group-processes-by-outcome) for the `RepeatOrder` and `Checkout` examples.

## Read the declaration without the methods

Imagine a developer looking for the place to change a rule. The class name identifies the action. Its docstring
should distinguish the promised outcome from those of nearby Stories. Read only the `I` lines in order. Compare
`I.get`, `I.process`, `I.save` with `I.load_order`, `I.confirm_order`, `I.save_order`. Both lists suggest the same
sequence, but only the second tells the reader what the process does.

Try a concrete change against [Checkout](../assets/order_payment/app/order/application/order/checkout.py) first.
`I.submit_cart` calls the injected `CheckoutAttempt` runner. The [composition root](dependency-injection.md)
chooses the runner, not the Story. `I.retry_if_cart_changed` repeats the call only after `CartChanged`,
with fresh state and the same customer and cart IDs. A stale availability check can raise it, as can a `WriteConflict`
from `NewOrders.create`. Do not retry an uncertain commit or a failure to load offers.

Inside the attempt, read `I.load_cart`, `I.get_cart_offer`, `I.recheck_cart_on_shortage`, `I.create_order`
and `I.save_order` in order. The offer describes availability. Only a shortage triggers a second lookup for an
existing order and a changed cart. `Order.create` rejects an unfulfillable offer. `NewOrders.create` checks the
cart version again when it writes the order, lines and outbox entry atomically. No step writes the cart.
See [why the order alone is enough](repeat-order.md#why-checkout-only-writes-the-order).

For a shorter example, use the saved-draft [ConfirmOrder](../assets/order_payment/alternatives/draft/order/application/stories/confirm_order.py):

| Question | First step to inspect | Follow it to |
| --- | --- | --- |
| What does the caller get if the order is missing? | `load_order` | The Story translates absence into `OrderNotFound`. |
| Can we confirm an empty order? | `confirm_order` | `Order.confirm()` checks the order before changing it. |
| What if a concurrent writer confirmed it after loading? | `save_order` | The DAO checks the expected `modified_at`. |

Name the action and its object at the level of the process. A repository's `get` may be clear on `orders`, but
`I.get` loses that context. If a step says `get_event`, ask which fact the process needs and why. If it looks up
the last reservation refusal, `load_last_reservation_refusal` gives the reader a place to investigate that lookup.
Keep decoding, SQL and assignments to `State` inside the implementation.

Make a condition visible when it changes the path through this process. For example, `offer_refund_if_eligible`
signals that the offer is conditional. Do not lift `Order.check_nonempty()` into a separate Story step for
visibility. The rule must still hold when another caller confirms an order.

## Choose between a step, a helper and another Story

Suppose a booking flow needs a seat reservation before it can issue an invoice. Read the declaration from the
perspective of someone changing invoicing. They need to see that reservation comes first, not how seats are counted.

- **Step or branch:** if the customer can choose a seat or accept an assigned one, both paths may supply the seat
  for the same reservation. Keep that choice in the booking flow if it has no separate outcome.
- **Helper:** extracting a seat number from two input formats is reusable work, but it does not reserve anything.
- **Domain operation:** if holding a seat must reduce availability atomically, keep that invariant with its owner.
  A successful availability check in an earlier step cannot guarantee the seat is still free.
- **Separate Story:** if reservation has its own inputs, ordered work, refusal and result, expose that process even
  for a single caller. The booking step can ask for a reservation through a runner and pass the result to invoicing.
  If reservation is just one domain operation, call it directly instead.

Read the parent declaration again. Can you tell what must succeed before invoicing? Can you find the reservation
rules without reading invoice code? Check the [process boundary](processes.md#find-process-boundaries) if not.

## Class layout

Name the Story for its business action, for example `Checkout`, and give it a short docstring naming the outcome.
Use `@dataclass(frozen=True, slots=True)` for the Story. Import `I` and `Story` from `dddkit.stories`.
The metaclass supplies a fresh step collector for each class. Write `I.record` directly, without calling it.
Lay out the class in workflow order:

1. Declare the steps as class-body `I.<method_name>` expressions that read like actions in order.
2. Define the nested `State` type or bind a generic state class to `State` when the Story supplies its type argument.
3. Define step methods taking `(self, state: State)` and any helpers.
4. Declare the injected dependencies last.

Steps load data, invoke domain behavior, and coordinate application ports. Keep invariants in the domain.
Do not call one declared step from another: that bypasses normal execution and hooks. Extract a helper for shared
logic. If the next step needs the outcome of a separate business process, call its injected [runner](story-runners.md).
If the other process reacts independently to a fact, use a [domain event](events.md). A subscriber's return value
is not an answer to the publishing Story.

## State and failure

Keep dependencies on the Story and execution data in a fresh mutable `State` per call. Order its fields as inputs,
intermediate values, then the result. Give mutable defaults a factory. Freezing a Story does not make its injected
repositories or clients safe to share across concurrent calls.

Read a `State` field directly if a step uses it once. For repeated reads of a stable field, bind it to a local
at the start of the step or branch that needs it. Group related fields in one assignment, as in
`cart, requested = state.cart, state.requested`. Read the field again if its value may have changed.

Design the call from the consumer's perspective. Checkout takes the customer and cart IDs, not an already loaded
cart or a repository, and returns the order accepted for processing. Expose that outcome
through the [runner contract](story-runners.md#library-runners-define-the-contract-on-state).
Do not add a `run` method to each Story.

For data guaranteed by an earlier mandatory step, use the post-validation type. In a dataclass, declare that field
with `field(init=False, repr=False)` and assign it only when the step succeeds. If the step instead raises, the field
remains uninitialized and subsequent steps do not run. Do not repeat `None` checks for such a field; handle truly
optional results explicitly.

Let domain errors propagate to the caller unless the process defines how to handle them. Translate them to HTTP or
message outcomes at the external adapter. Failure stops later steps but does not roll back prior mutations or I/O.
If the business requires compensation, model what should happen and when in the process, not in a generic runner.
A Story is not a transaction manager or durable workflow; see [Processes and consistency](processes.md).

## Execution and hooks

`Story` and `I` come from `dddkit.stories`. Without a running loop, `story(state)` runs synchronously; use that path
only with synchronous steps. In a running loop, `await story(state)` executes both synchronous and asynchronous steps
in order. The Story mutates the supplied state; it does not return it. For callers that should not construct state
or reach into it, use a [Story runner](story-runners.md).

Async execution awaits a step's result even when a synchronous decorator returns the coroutine. Synchronous
execution raises `TypeError` at that step. Prefer `async def` wrappers so `Call` can reject them before execution.

Use `StoryType.register_hook(hook_type, callback)` or `inject_hooks(StoryType, hooks=[...])` to observe execution.
Hooks are synchronous and receive `StoryExecutionContext` and `StepExecutionInfo`. The `after` hook runs even on
failure, so it is not a success or commit notification. Omitting hooks or passing an empty list to `inject_hooks`
installs `StatusTracker`, `ExecutionTimeTracker`, and `LoggingHook`. Check isolation before registering hooks across
Story types: the base registry is inherited mutable class state. Stateful hook instances also need a concurrency check.
Verify runtime details against the installed package and [API reference](dddkit-api.md).

## Checkout and its follow-up Stories

[`Checkout`](../assets/order_payment/app/order/application/order/checkout.py) returns acceptance, not a promise
that the warehouse reserved stock. `CompletePicking` handles a later count. `RepeatOrder` is another customer
request: it delegates to `AddToCart` and returns the resulting cart adjustments. See
[when to call a Story and when to react to an event](repeat-order.md).

## Alternative: confirm a saved draft

[`ConfirmOrder`](../assets/order_payment/alternatives/draft/order/application/stories/confirm_order.py) runs
`I.load_order`, `I.confirm_order`, then `I.save_order`. `load_order` raises `OrderNotFound` on a repository miss;
otherwise it initializes `State.order`. `Order.confirm()` owns the rules for empty and already confirmed orders.
Only after those checks succeed does the Story save. Its nested `State` marks `order` as the result, so the runner
returns the same [Pydantic `Order`](../assets/order_payment/alternatives/draft/order/domain/order/aggregate.py) it just saved.
The [generic alternative](../assets/order_payment/alternatives/shared_confirmation.py) also supports the
[dataclass `Order`](../assets/order_payment/alternatives/dataclasses/aggregate.py).

The [Story test helpers](../assets/order_payment/tests/orders.py) pair `OrderRepository` with `InMemoryOrderDAO`
and `to_order`. The mapper, changes handler and broker are the same as for SQLite within each model family.
Use a recording subscriber to assert delivery. Story tests that ignore notifications still register a subscriber.
Start with the [example setup](../assets/order_payment/README.md) and
[confirmation tests](../assets/order_payment/tests/application/test_confirmation.py). Check the saved aggregate on
success and verify that rejection prevents saving. Test aggregate rules directly, and test fresh state and result
selection at the runner boundary.
