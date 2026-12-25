# ChangesHandler: translate local changes

Use `ChangesHandler` by default to translate the [root's pending events](domain.md#record-changes-at-the-root) into
an application-defined `NamedTuple` with writes and optional messages. The handler processes events in order. It does
not execute SQL, call an ORM, publish events or commit.

Separate **what changed** from **how to write it**. For a quantity change, the plan might identify a line to update
or request replacement of the order snapshot. Both start from the same aggregate operation. An empty plan has
neither writes nor messages. A message-only plan still needs a delivery policy.

## Responsibility and lifecycle

Keep the fold synchronous and free of I/O. Pass the completed plan to the repository, which
coordinates the write with its DAO. Keep `await` outside the handler context.

Subclass `ChangesHandler[Order, OrderChanges[DomainEvent]]` from the same model family as the aggregate:

1. Set `result_type` to a concrete `NamedTuple`. Its field names must match handler attributes.
2. Reset the accumulators in `_clear_state()`. Use fresh containers or immutable values, not shared defaults.
3. Dispatch `handle_changes(event, aggregate)` by event type, normally with `singledispatchmethod`.
4. Reject unknown events rather than silently losing persistence changes.
5. Inherit `ChangesHandler.__call__` when the accumulated changes suffice. Use properties for fields that depend
   on the complete event sequence. If the final plan also needs the aggregate, follow the draft example below.

Inject the handler through the repository constructor. For each translation, enter
`with self.changes_handler as handle_changes:` and build the plan with `handle_changes(aggregate)`.
Leave the context before calling the DAO. Keep exclusive access to
both the aggregate and the handler. Context entry resets state; it does not prevent concurrent or nested use.
If saves can overlap, inject a factory and allocate a fresh handler per save instead.

`OrderChanges[E]` is generic only so the example can share the plan type across two event families. With one family,
use a concrete `OrderChanges` result; keep the library's `ChangesHandler[AggregateType, ResultType]` specialization.

`singledispatchmethod` uses the nearest registered parent for a subclass. An imported `LineAdded` can reuse the
regular insert. If a promotional line also needs its promotion ID stored, register a handler for that subtype.
[Test both inherited behavior and unknown changes](../assets/order_payment/tests/contracts/test_changes.py).
A change with no matching handler must remain pending when dispatch fails.

Construction and context entry call `_clear_state()`. Calling `handle_changes(aggregate)` does three things in order:

1. Dispatch each pending event. If dispatch raises, the handler has not yet cleared the list.
2. Clear the input aggregate's events.
3. Build the result from handler attributes. If this fails, the input events are already gone.

Context exit resets the handler on success or failure. It neither restores events nor undoes writes. If the result
shares a list or dictionary with the handler, replace the container on reset. Clearing it in place would erase
part of the plan before the DAO sees it. Test sequential saves and cleanup after a failed translation.

**Translation is not persistence.** Fold the original aggregate. Do not copy it just to keep pending events or
clear them again after saving. Discard the instance on a failed fold or write.

## Combine changes before writing

Return the data the DAO needs, not a single event for the repository to interpret. Use a mapper from the handler
for conversions such as encoding a collection into a JSON field. Leave SQL, driver binding and locking to the DAO.

For example, a basket plan can group new rows, changed fields and deleted IDs by line ID. For a new line edited
before saving, insert its final values. If the shopper removes it instead, omit both writes. Removing a stored line
supersedes a pending quantity update. Keep any required audit records or notifications even when no row remains.
Test these sequences in one save. A new event that changes an existing field should not need a repository branch.

## Map order changes

[OrderChangesHandler](../assets/order_payment/alternatives/draft/order/infrastructure/persistence/order/changes_handler.py)
maps the root's events to `OrderChanges`:

| Pending event | Effect on the plan |
| --- | --- |
| `Order.Created` | Set `create_order` so the repository selects `OrderDAO.create` instead of `OrderDAO.save`. |
| `Order.LineAdded` | Prepare an insert, or replace a stored line removed earlier in this batch. |
| `Order.LineQuantityChanged` | Amend a pending insert or replacement. Otherwise keep the last quantity per product. |
| `Order.LineRemoved` | Cancel a pending insert. For a stored line, discard any pending edit and keep only the delete. |
| `Order.Confirmed` | Set `confirmed` in the order parameters. Append `OrderConfirmed` to `domain_events`. |

The two draft model families use [LineChanges](../assets/order_payment/alternatives/draft/order/infrastructure/persistence/order/line_changes.py).
For each product, the first event tells you whether a row existed before this save. Keep the final values from
the events, not from mutable order lines. A quantity change after a remove and re-add needs the price from the
intervening addition. A quantity change alone keeps the stored price.

Each product ends up in at most one batch: insert, update or delete. If all line changes cancel and the root has
no other writes, skip the DAO and leave `modified_at` unchanged.

Both draft handlers override `__call__` to read `order_id` and `modified_at` after the fold. They call
`super().__call__(aggregate)` once. If a write remains, they return `plan._replace(order=params)`.
Without that step, the repository could publish `OrderConfirmed` without saving the confirmation.

`OrderChanges.order` is `None` for an empty or message-only plan. An insert needs `order_id`, `confirmed`
and the proposed `modified_at`.
An update also needs `expected_modified_at` from the loaded snapshot, even for a line-only edit. The DAO passes
the dictionary directly to `execute` with named parameters. The repository applies the new stamp only after commit.

Each line dictionary includes `order_id` and `product_id`. Inserts and updates also carry `quantity` and `price`.
On update, a null price keeps the stored price. Deletes need only the keys. The DAO checks that every row
belongs to the order being saved and passes
each batch directly to `executemany` without relying on column order.

The DAO writes the root and all nonempty batches in the same transaction. For updates and
deletes, check the affected row count against the batch size. A missing row raises `SaveConflict` and rolls back
the entire write, including the stamp change. An upsert would hide that conflict.
Event order determines the plan; it need not dictate SQL statement order.
The [dataclass handler](../assets/order_payment/alternatives/dataclasses/changes_handler.py) dispatches on its own
family. Repeated assignments may collapse to one write only if intermediate values do not matter. Batch child changes
when ordering permits. Compose smaller folds for independent parts, not separate commits for one aggregate.

## Outward facts

In the draft alternative, the confirmation contains a frozen price total, currency and ID. During the fold, create a local
OrderConfirmed with the original `OrderId`, not a total recalculated from current lines after the Story.
The repository passes the order parameters to the DAO even when `domain_events` is empty. After a successful write
it publishes the events in order, without branching on their types. Order can forward each fact or
translate it. If publication fails, later events are not attempted; the write
remains committed. This is best-effort delivery, not an outbox.

Test that two line additions survive the fold, that only confirmation produces a notification and that an unchanged
order produces an empty plan. Check results after context exit, handler reuse and unknown events. Test
rollback and delivery recovery at their own boundaries.
