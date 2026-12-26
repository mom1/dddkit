# Story runners: callable application operations

Give a handler, worker, CLI or parent Story a callable business operation. For example, checkout takes a customer
and cart ID and returns the new processing order through `AwaitCall[Checkout]`. The caller does not construct
`Checkout.State` or invoke steps. The [Story](stories.md) defines the process; the runner handles invocation.

Check the installed `dddkit.stories` exports first. The [example](../assets/order_payment/README.md) uses
`AwaitCall` for checkout and `Call` for draft confirmation.

## Core runners

Default to `AwaitCall` for the main workflow. Inject the same mode for nested calls such as
`Checkout` → `CheckoutAttempt` and `RepeatOrder` → `AddToCart`. Await those calls in `async def` steps.
Keep ordinary calculations synchronous. Do not branch on the runner type inside a Story.

Choose by the caller's execution context and the steps the Story must run:

| Runner | Use when | Event loop |
| --- | --- | --- |
| `Call` | A synchronous caller runs a Story with only synchronous steps | Rejects an already running loop and async steps |
| `AwaitCall` | An async caller runs a Story with sync or async steps | Uses the caller's running loop; leaves it open |
| `AsyncCall` | A synchronous entry point, such as a CLI, must run async steps | Rejects an already running loop; owns and closes a loop per call |

`Call` rejects recognizable async steps before the first step runs. A synchronous wrapper returning an awaitable
raises `TypeError` only when reached. For an async caller, use `AwaitCall` even when all steps are synchronous.
Running them in the caller's loop does not move blocking I/O off that loop.

## Library runners: define the contract on State

Bind the Story once within its [dependency scope](dependency-injection.md). In the saved-draft alternative, inject
`Call[ConfirmOrder]` as `confirm_order` and call `confirm_order(order_id=order_id)`. Each call forwards
its arguments to the Story's `State` constructor, runs the Story with its hooks and reads `state.result` on success.
The constructor defines the accepted arguments. The type of `result` defines the answer. Preserve the concrete Story
type at the injection site so a type checker can infer both.

Choose one outcome: the aggregate already in hand, an ID, a DTO or an explicit `None`. For a concrete order model:

- Prefer `State(Output[Order])` when a named field supplies the result. Mark the input `order_id: Input[OrderId]`
  and the field `order: Result[Order]`. In a dataclass, use `field(init=False, repr=False)` for `order`. The load
  step assigns it; later steps confirm and save that same instance. Do not copy it into a second result field.
- `Input` is metadata, not validation or an argument filter. `Output[T]` reserves `result` and checks at class
  definition that exactly one field is marked `Result[T]` with the same type. Annotations must resolve then.
  This checks the declaration, not the value a step assigns.
- With Pydantic v2, a private field such as `_order: Result[Order] = PrivateAttr()` keeps step output out of the
  constructor. The library uses the normal constructor and does not require Pydantic.
- Without `Output`, use a typed `result` property for a computed answer or a plain `result` field for direct storage.
  Use a property returning `None` when success has no payload. `None`, `False` and zero are valid results.

An unset result can raise `AttributeError` after a successful save. Fix the contract rather than retrying the command.
The library never falls back to returning the whole state. Validate untrusted inputs at the entry point.

## One Story for two order types

The saved-draft [ConfirmOrder](../assets/order_payment/alternatives/draft/order/application/stories/confirm_order.py) uses a nested
`State(Output[Order])`. Callers get a Pydantic `Order` from `Call[ConfirmOrder]`.

Only introduce a type parameter if the same workflow must support multiple models. In the
[alternative](../assets/order_payment/alternatives/shared_confirmation.py), `SharedConfirmation[T]` binds
`Orders[T]` and `Confirmation[T]` to the same type. A nested class with an independent type variable would
lose that link. The runner constructs the state through the Story instance.

## Loop ownership and cancellation

DDDKit selects sync or async execution when `story(state)` is called. In `asyncio.run(story(state))` that call happens
before the loop runs and takes the sync path. `AsyncCall` instead passes the `AwaitCall` coroutine to `asyncio.run`, so
it invokes `story(state)` from inside the loop.

`AwaitCall` propagates cancellation and exceptions without closing the caller's loop. `AsyncCall` closes its own loop
on success, failure, or cancellation. This does not guarantee bounded shutdown for a blocking thread or a task that
ignores cancellation. Do not reuse a loop-bound client across per-call loops. Instead, create and close those resources
within one async entry point and use `AwaitCall` inside it.

## Retry only at a safe boundary

A retry repeats the entire Story, including earlier steps that may have succeeded. Fresh state does not undo a save or a
remote effect. After a transient storage failure with known rollback, replay only if the whole process is safe to repeat.
Reload and validate again with bounded attempts and a stable command identity. Do not retry validation or domain
rejection. Use async backoff rather than blocking a caller's loop. See
[process recovery](processes.md#follow-the-outcome-through-failure) for conflict, unknown commit and subscriber failure.

## Verify the callable boundary

Test the operation through the injected runner. Check that callers supply only inputs, receive the promised type and
never see state from a previous call. Verify a missing result separately from an explicit `None`. A rejected order must
not be saved. The [draft tests](../assets/order_payment/tests/application/test_runners.py) check confirmation
with the concrete Pydantic `Order` and compare the returned order to the saved one. Test
[model interchangeability](../assets/order_payment/tests/application/test_shared_confirmation.py) separately.
Check that blocking runners reject a running loop, cancellation reaches the caller, and the bridge closes its own loops
rather than closing the caller's. Verify DI lifetimes and retry policy separately if the application adds them.
