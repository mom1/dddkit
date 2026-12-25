# Find the owner of the rule

## Identity and change

Name the participant's role and type its ID at the boundary. For example, distinguish a buyer's `CustomerId`
from a seller's `ShopId` through the command, aggregate and events. Keep the source representation; a string ID
does not imply a UUID. Compare stable IDs explicitly. `NewType` distinguishes
[OrderId and ProductId](../assets/order_payment/alternatives/draft/order/domain/order/ids.py)
for static checking; an alias does not. Use a frozen value object for behavior or validation, such as positive `Quantity`.
Immutability is shallow: events keep values, not mutable child references.

In the [saved-draft alternative](../assets/order_payment/README.md#alternative-confirm-a-saved-draft), a line is
identified by product within its order. Give each order its own dictionary, reject duplicates before insertion,
and check keys against child identities on restore. Let the line compute its own subtotal.

To set a new quantity, call `Order.change_quantity(product_id, quantity)`. The root rejects a confirmed order or
a missing line. `Line.change_quantity` compares the requested quantity with its own and reports whether it changed.
Only then does the root record `Order.LineQuantityChanged`. Repeating the current quantity on a draft succeeds
without another event. Any earlier pending changes still need saving. Zero is not a request to remove the line.
Use `Order.remove_line(product_id)` to remove an existing draft line. The root records `Order.LineRemoved`.

## Make calculation rules explicit

For the same business inputs, changing the caller's settings should not change the result. If a deadline depends
on local time, supply the instant and name the business time zone instead of using the host's clock and zone.
For money, agree on precision, rounding mode and when to round (per line or after summing). Apply that policy to
both subtotals and totals. [Test confirmation](../assets/order_payment/tests/domain/test_order.py) with a caller
that lowers `Decimal` precision and traps inexact operations. An isolated context alone cannot decide the policy.

## Record changes at the root

For every change the aggregate initiates that must persist, record an `AggregateEvent` on the root. Define the event
as a nested class of the root. After checking preconditions, apply any state change in place and call `add_event`.
DDDKit does not detect assignments. Changing a child directly can leave the repository with nothing to save.

Test refusal before calling the repository: a rejected confirmation must leave no new `Confirmed` event.
`AggregateEvent` supplies UTC `occurred_on`. If confirmation time means the same instant, use that timestamp
rather than reading the clock twice. Preserve an earlier business time separately when recording a delayed fact.

Start with one event per meaningful operation, not one per attribute or database row. Split changes when they need
independent handling. Choose the payload by asking what the [ChangesHandler](changes-handler.md) will need at save time:

- Use a marker when the final state suffices. After several renames, a `Renamed` marker lets the handler read the
  current name if the business needs only the final value.
- Capture immutable values when the operation matters in its own right. `Order.LineAdded` carries the product ID,
  quantity and unit price, not a reference to the mutable line. `Order.Confirmed` fixes the amount at confirmation.

Keep storage bookkeeping separate. The repository setting `modified_at` after commit does not record an event.

In the draft alternative, `Order.new()` uses a per-instance `default_factory` for `OrderId`:
UUIDv7 when available, otherwise UUIDv4.
Only `new` emits `Created`, using the actual ID of the new order. An explicit ID bypasses the factory.
Always pass the stored ID on restore; never generate a replacement for a missing key. If storage generates an ID,
model the unassigned state explicitly and obtain the ID before writing dependants or exporting a reference. Decide how
to handle a rolled-back allocation. A generated ID alone is not evidence of commit.

## Decisions and failures

Name even a single significant guard for what it requires (`check_nonempty`). Call side-effect-free checks inside the
operation before mutation. In the draft alternative, restoring a confirmed order is valid; confirming it again is
not. These rejections preserve state and pending events. An empty draft is valid, but `confirm()` rejects it with
`EmptyOrder`. An already confirmed
order with no lines is invalid data: reconstruction fails validation before anyone requests confirmation. Do not
report corrupt storage as a rejected command. If an operation fails after partial mutation, discard the instance.
Do not save or publish. There is no general in-memory rollback.

Use [DomainError → OrderError](../assets/order_payment/alternatives/draft/order/domain/order/exceptions.py) and specific errors with
readable messages and structured fields. `DuplicateProduct` identifies both order and product. `OrderNotFound` can be
raised by the Story and still mean a business rejection. Translate only known constraint violations; let ambiguous
storage failures surface. Map business errors to transport responses at the edge, not in the domain or runner.

If no object owns a decision, look for a missing concept before creating a Domain Service. Start with a typed pure
function taking domain values, not repositories or clients. The process loads inputs; the aggregate checks and applies
the result. Several inputs or a complex calculation alone do not imply another aggregate.
