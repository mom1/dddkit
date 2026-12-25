# Processes and consistency

Use when deciding where a process ends, coordinating several owners or recovering from partial failure.

## Find process boundaries

Start with one concrete outcome. If an Event Storming timeline exists, take the relevant stretch. Otherwise walk
through the example in the actors' words. No board is required. For each fact, trace the command or external cause,
who could refuse it, and what the next participant can now do. Separate a new choice from an automatic response.

Suppose a customer selects a seat, changes the selection or cancels it. These are alternatives, not three mandatory
steps. Does selection already hold the seat for that customer? If not, who requests a reservation, and when can it
fail? The answer changes both the promise to the customer and where to enforce availability. Resolve that
[Hot Spot](hot-spots.md) before turning the timeline into code.

Use the failure of the next action to test a proposed boundary. In the [checkout example](../assets/order_payment/README.md),
acceptance creates a processing order. That order makes its source cart no longer current without writing the cart.
Acceptance does not reserve stock. The fulfillment worker requests stock after commit, and a partial or empty
reservation changes the order's later outcome. Payment reacts only to successful picking.

If the next decision requires an answer now, call the operation directly. If it has an ordered workflow of its own,
inject its [runner](story-runners.md). If a participant reacts independently, agree on the fact it receives and its
failure policy. Neither a separate process nor an event implies a separate service, queue or database.

## Follow the outcome through failure

For checkout, distinguish a failed acceptance from a failed follow-up. After a conflict or unknown commit outcome,
look up the order by the original cart ID. If no order exists and replay is safe, reload that cart and re-evaluate.
After a delivery fault, retry the committed outbox work with the same order identity; do not check out the cart again.

In the [draft alternative](../assets/order_payment/README.md#alternative-confirm-a-saved-draft),
[OrderRepository.save](../assets/order_payment/alternatives/draft/order/infrastructure/persistence/order/repository.py)
folds the original aggregate and publishes only after the DAO commits. Recover according to what failed:

- **Known rollback, transient fault:** discard the attempted instance. If the whole process is safe to replay, rerun it
  from the original command with a fresh load and validation. Do not retry `save` on a consumed instance.
- **Stale write conflict:** discard the stale instance, reload and re-evaluate the command. Do not blindly retry it.
- **Unknown commit outcome:** reconcile against durable state before deciding what to do. A missing notification does
  not prove rollback.
- **Subscriber failure after commit:** retry delivery only, with the same event ID if the fact is available. The error
  can escape through the Story and runner, but confirmation already committed. The draft example can lose the notification.

If the application explicitly needs to retry saving the same instance, it can fold a working copy and clear the
exclusively owned original's events only after confirmed commit. That alternative preserves the pending changes,
not the validity of stale state. Still check concurrency, reconcile unknown commits and never resave for a delivery fault.

A DDDKit Story coordinates application work in one execution. Persistence, transaction ownership, retries,
compensation, and durable process state belong to the application and its adapters.

## Within one aggregate

Start from the invariant and trace the complete write path:

1. Load the aggregate through a repository.
2. Let the root validate the operation. Record any changes, including child changes, or a request without a state change.
3. Fold the events into a plan. Skip only a plan with neither writes nor messages.
4. Apply the writes atomically. Handle planned messages at the boundary required by the delivery policy below.

Choose one transaction owner: an application service/Unit of Work or an atomic repository operation.
Do not allow each repository method to commit independently when the use case requires one transaction.
A domain model validated in memory is not protection against two writers. Use a database constraint, an
[optimistic check](repositories.md#optimistic-concurrency), or locking where needed.

DDDKit does not implement those mechanisms. Check the real adapter, not just an in-memory fake, for transaction guarantees.

## Try to break the boundary

Suppose a clinic promises the last available place to at most one patient. Two patients request it at the same time.
Both read “one left”. Each creates an appointment with a different ID. Optimistic checks on those appointments never
conflict. Which write would prevent the second promise?

Compare two designs against this interleaving. For one exclusive slot, a uniqueness constraint on the slot for
active reservations can protect the promise. For a shared quota, a session that owns capacity could reserve a place
with an update guarded by an expected stamp. The reservation and capacity change must succeed together. Identify the
shared state or constraint, then test two independent writers against the real adapter. Only one may receive confirmation.

If the clinic accepts a waiting list, distinguish accepting a request from confirming a place. Both requests might
succeed, but the capacity rule still applies to confirmations. Revisit the promised outcome before expanding an
aggregate or introducing a new Story.

## Change-driven persistence

The [ChangesHandler example](changes-handler.md) translates events to persistence instructions without I/O.
The [repository](repositories.md) passes the plan to its DAO, which executes the SQL.
`ChangesHandler` can also produce outbound facts, but must not perform remote calls.
It clears the aggregate's event list during translation, before a surrounding transaction commits.

Specify what happens if translation, writing, or commit fails. A handler context manager does not provide rollback.
Do not share a mutable handler across concurrent saves or one changing aggregate across requests.

Keep `AggregateEvent` objects on the root. Derive a local `DomainEvent` only when another participant needs the fact
or request. [Export it or translate it](events.md#in-process-contract) before crossing contexts. Do not expose ORM rows
or mutable children.

## Derive state before coordinating writes

Before adding a second write, name the fact the new field would record. Compare two cases in which the existing
facts are the same. Can the proposed field differ in a way that changes a legitimate business answer? If not,
derive the answer from its existing owner. Still enforce any rule that depends on that answer at the write boundary:
a correct read alone does not protect against a competing write.

- **Checkout:** cart A is current before acceptance. Once order O exists with `cart_id = A`, A is no longer
  current, even if O is later cancelled. There is no separate cart transition to persist. Enforce the unique
  source cart on the order; make the cart save reject A once O exists. The next addition creates a different cart.
  See [checkout's write boundary](repeat-order.md#why-checkout-only-writes-the-order).
- **Promo code:** a shopper applies a code at $60, drops to $40, then returns to $60. If the code stays applied
  and the threshold is $50, derive the current discount from the code and subtotal. Saving a second “discount
  active” flag on every edit adds no business fact. If the shopper can remove the code independently, that
  removal is a real change to the cart. See
  [the promo-code scenario](hot-spots.md#revisit-cart-edits-when-introducing-promo-codes).

## Across aggregates or external systems

Name the operation that makes the promise and distinguish facts that must be recorded together from work that
can happen later. Checkout must commit the order and its outbox entry together. Reserving inventory is a separate
operation: the customer can already see a processing order before Inventory responds.

Use this decision order:

- First [derive state from existing facts](#derive-state-before-coordinating-writes). A read of another aggregate
  can require a guarded write without requiring a second aggregate to change.
- If there is no atomic cross-aggregate rule, prefer separate aggregate transactions for independent changes.
- Before spanning aggregates, name the invariant and reconsider ownership. A missing concept may own the rule.
- If an invariant genuinely requires atomic changes across aggregates in one store, use an explicit application-owned
  transaction/Unit of Work and justify the boundary.
- If consistency spans stores or external systems, model the intermediate states and failure outcomes explicitly.
  Use a process manager/saga only when coordination and recovery require it.

There is no built-in `UnitOfWork`, `Saga`, `Outbox`, or `Specification` import in DDDKit.
Do not mistake a design pattern recommendation for a library feature.

## Across contexts

Use a public command or facade when the caller needs an immediate answer. For an in-process reaction, export
only the public [event](events.md). When planning a service split, define a minimal integration event with its own
name, version and schema. CloudEvents is an envelope, not that schema. For data synchronization consider a CDC
stream and a consumer-owned projection. Specify acceptable staleness per operation and how to rebuild. Send writes
to the owner through its public contract, never to its tables. If separate commits are acceptable, name the visible
intermediate states and how each failure is recovered. Keep [translation in the adapters](structure.md#protect-the-model-at-context-boundaries).

## Reliable outward events

- **Before commit:** use local handlers when their effects must succeed or roll back with the write. They must use the
  same transaction and have no effects that survive rollback. A handler error aborts the transaction; do not make
  external calls or publish to a broker whose consumers can observe uncommitted state.
- **After commit, best effort:** use for noncritical notifications when loss is acceptable. A crash can lose the message
  between commit and publish. A subscriber error does not undo the write. [Draft confirmation](events.md#delivery-and-failure-boundaries) uses this policy.
- **Durable delivery:** store an outbox record in the same transaction as the business write. A separate worker publishes
  committed records and tracks acknowledgement. A crash after send can cause duplicates; use stable event IDs and
  idempotent consumers. The [checkout demo](../assets/order_payment/README.md#checkout-picking-and-repeat-orders)
  uses this policy. `EventBroker` is an in-process dispatcher, not that worker or its durable transport.

A plan with only messages still needs this choice. Run rollback-safe work in its transaction, publish best-effort messages
after any required transaction succeeds, or commit the outbox record even when there are no aggregate fields to write.
If the request depends on current state, check that state at the consistency boundary before accepting it.

## Irreversible side effects

For charging, booking, or other effects that may succeed remotely before a timeout:

- Persist an explicit attempt/process state and stable idempotency key before issuing the operation.
- Check the provider's actual idempotency and status-query contract; do not invent guarantees from an endpoint name.
- Distinguish known failure, known success, and unknown outcome. Reconcile unknown outcomes before retrying an unsafe call.
- Retry according to that contract, retaining the same logical operation identity where required.
- Model compensation as another business action with its own possible failure, not as an automatic database rollback.

A field such as `next_payment_date` should not double as a delivery marker. A Story exception does not prove the earlier
remote call failed. Do not blindly roll back domain state and charge again.

## Verification scenarios

Pick the relevant boundaries and assert observable outcomes:

- rejected transition: neither state nor pending facts changes;
- confirmed rollback: a fresh load shows no committed change; safe replay reloads and validates again;
- unknown commit outcome: reconcile using committed state on a new connection before deciding whether to retry;
- handler failure before commit: both the original write and the handler's writes roll back;
- subscriber failure after commit: the order remains confirmed and recovery does not repeat the command;
- message-only plan: the chosen handler or delivery path runs without an aggregate write;
- concurrent saves: one writer conflicts or the invariant remains true under the chosen locking rule;
- Story failure: later steps do not run, and earlier committed effects remain visible;
- worker crash after publish: redelivery does not duplicate the business effect;
- external timeout: process remains reconcilable without an unsafe duplicate operation.

Use real transactions for database isolation tests and documented provider behavior for remote guarantees.
Do not report tests of doubles as proof of production delivery or consistency.
