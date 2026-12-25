# Implement or review a business decision with DDDKit

Work from the agreed outcome and contrasting case. Read only the sections and references needed for the task.
For design or review, leave the application unchanged. If a technical choice changes what an actor can do or
observe, return to [the business decision](../SKILL.md#start-from-a-business-decision) before making that choice.

Capture an [acceptance example](testing.md#from-event-storming-to-an-acceptance-example) in the actor's
words. When rules change, compare [old and new behavior](evolution.md) for existing and new cases. If the
code gives the same answer where the business now needs two, trace both cases to the first decision that
must differ. Test the distinction alongside a case whose outcome must stay the same.

Trace each entry point that can make the same promise, including older APIs still in use. Distinguish new
commitments made through an old API from commitments made before the rule changed. Where the same rule
applies, trace each path to its owner and test the same business outcome through each entry point.
Keep confirmed exceptions explicit rather than forcing every path through one workflow.

Check what an invariant, default, filter or error branch would decide for the actor, especially before an
irreversible action. Could another model fit the same rules but allow a different outcome or give
someone else the decision? If so, take that case back to discovery before implementing the affected branch.
Continue independent work. A test that enforces your choice does not confirm the policy.

## Where does one process end?

Before choosing a [Story](stories.md), name the outcome the actor can rely on. Trace what caused each
event, not just what came before it. If the next action fails, does the first outcome still stand? Use that case to
[find process boundaries](processes.md#find-process-boundaries). A timeline is not a list of Story steps.

For example, [CheckoutAttempt](../assets/order_payment/app/order/application/order/checkout.py) loads the cart and
gets a `CartOffer`. The order accepts its prices only if stock covers every item. A refusal stops before
saving. On acceptance, the order, its lines and the outbox entry commit atomically. The cart stays unchanged.
The returned order is processing, not placed. The fulfillment worker requests stock after commit; Payment
holds funds only after successful picking.

Use a Story for a self-contained process with meaningful ordered steps. A single action or ordinary CRUD needs no
Story. Never split one action to manufacture steps. Keep business responses to failure, including compensation,
in the process that owns them.

Find an existing Story by its name and docstring. Read the
[step declarations](stories.md#read-the-declaration-without-the-methods) before the methods. Can you tell
where to look for the requested change? Follow that step to the rule's owner, even if the Story itself needs no edit.

When a caller needs the outcome directly, inject a [runner](story-runners.md). It creates fresh `State`,
executes the Story and returns the agreed result. Callers need not know the intermediate state. Assemble dependencies
at the [composition root](dependency-injection.md): give the Story its ports, the runner its Story and
the caller its runner. If another process reacts independently to a fact, decide which event it should receive.
Compare [repeating an order with reserving funds after picking](repeat-order.md) when choosing between the two.

## What must remain true, and who decides?

Start with the [domain rules](domain.md). Name the smallest aggregate that can enforce each invariant
atomically. [Challenge that choice](processes.md#try-to-break-the-boundary) with two commands that are
valid separately but could break the rule together. Start with one aggregate per transaction.
If several appear necessary, [try deriving state from existing facts](processes.md#derive-state-before-coordinating-writes)
before widening the transaction. An order with the cart's ID already makes the cart no longer current.
If separate commits are acceptable, describe the intermediate states, failure and recovery.

Put a value's rules on an immutable `ValueObject`. For a child with identity inside the same consistency boundary,
prefer an `Entity` over a nested aggregate. Let the child own its behavior, but change and save it through the root.
Use distinct ID types for participants and related objects, even when the API represents them all as strings.
The root is mutable: check preconditions inside domain operations, then change the existing instance in place.
Before recording a fact, ask what could still cause a business refusal. Resolve that condition first. A pending
event can precede commit, but a request to do something is not proof that it happened. Use the event's default
`occurred_on` unless the business supplies a different time.
Record every aggregate-initiated change that must persist as an `AggregateEvent` on the root, including child changes.

Look for a missing domain concept before extracting a pure Domain Service for an ownerless decision. A Story gathers
inputs and coordinates work; domain rules must hold even when another process calls the same operation.

Look for [hidden decisions](structure.md#find-hidden-business-decisions) in query filters, defaults and
error handling. Which cases become indistinguishable before the owner can decide? Check
[semantic coupling](structure.md#check-semantic-coupling) by changing one rule at a time. Could a
notification policy silently change which orders get saved?

Use [context boundaries](structure.md) to place modules, without scaffolding unused layers.
Prefer relative imports within a layer. Across layers, import from the layer's public package using its absolute name.
Across contexts, import only from the context's public package, not its layers.

Check the installed [DDDKit API](dddkit-api.md), not just an example. Prefer [Pydantic](pydantic.md)
for new projects because validation, parsing and serialization take less code. [Dataclasses](dataclasses.md)
are a full alternative without the extra dependency. Preserve the existing choice. Never mix families in one pipeline.
The draft alternative uses application generics to share code across both families. Use concrete application types
for a single family.

## What must be saved?

Use a DAO for data and a [repository](repositories.md) for domain objects. Restore existing objects via
[mapping](mapping.md), never by replaying creation. Loading an order must not record a new change.

Use a [ChangesHandler](changes-handler.md) to fold all pending events into writes and optional messages.
Prepare the fields and serialized values there or in a mapper it calls. The repository applies the resulting
plan without dispatching on the same events again. Neither the repository nor the DAO initiates a domain
operation during a save. Could another storage adapter persist the same decisions without rediscovering a rule?
Skip an empty plan, not a plan that only has messages. Decide separately how to apply the writes: the same
operation may update selected columns or replace a snapshot. The handler performs neither writes nor delivery.

When a repository uses a DAO, inject it and keep connection and transaction handling there. Choose the DAO operation
that matches the atomic write, not one call per row. Name the commit owner and concurrency rule. The draft
alternative also shows cancellation of creation and deletion of a new aggregate in one pending batch.
Both examples fold the original aggregate before writing. Discard the instance if the fold or write fails.
Follow the [recovery rules](processes.md#follow-the-outcome-through-failure) before replaying or retrying delivery.

## Who needs the result?

Returning the processing order answers checkout's caller. Recording aggregate changes tells the repository what
changed. Neither notifies Payment. If another process needs the fact, distinguish a local [domain event](events.md),
an explicitly exported fact and an external message. Keep typed identifiers in domain events. Use protective
[translation in both directions](structure.md#protect-the-model-at-context-boundaries). For each delivery, choose
appropriate [dependency scopes](dependency-injection.md) and a [delivery policy](processes.md#reliable-outward-events).
EventBroker dispatches in memory; durability, retries and outbox storage belong to the application.

## How will you know?

Implement one complete scenario before expanding. [Test the owner](testing.md): exercise the rule on the
aggregate, absence of writes on Story rejection and transaction outcomes with the real storage adapter. Verify each
promised outcome and forbidden effect. The [order example](../assets/order_payment/README.md) requires the matching
DDDKit checkout with typed runners. Run it only in a separate copy. Loading the skill does not require execution.

Report the decision, owner, verification and remaining uncertainty. In reviews, cite the location and a concrete
violating scenario. For lost events, trace fold → write → commit → delivery. Test safe process replay after known
rollback separately from retry of the same fact after commit. Distinguish application policy from library guarantees.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Loading emits `Created` | Check the [mapper](mapping.md). Only the creation factory should emit it. |
| Fold consumed events before rollback | [Discard the instance](processes.md#follow-the-outcome-through-failure). Reload and replay only if safe. |
| Story failed after commit | Check [delivery](processes.md). Retry delivery, not the command. |
| Broker raises `NotImplementedError` | Check [subscriber matching](events.md) on the publishing broker. |
| Async step on the sync path | Call the Story inside an [async runner](story-runners.md). |
| Child edit missing after save | Trace the root event to the [write plan](changes-handler.md) and storage. |
