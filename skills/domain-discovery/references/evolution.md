# Evolution of processes, models and boundaries

Compare the same case before and after the change. Use the existing Event Storming model if available.
Where did one fact let someone infer another? What had to be true for that inference to hold?

When every order shipped in one parcel, a delivery receipt meant the order was complete. Now orders can ship
in parts. Compare a receipt for the first of two parcels with a receipt for the last outstanding parcel. In both
cases the carrier succeeded. Can the shop tell the customer that the whole order arrived? What tells the shop
whether anything is outstanding? A receipt alone may no longer answer that question.

If the carrier only changed the wording on the receipt and the same evidence still
settles the decision, keep the distinction out of the model.

If the change links decisions, [revisit aggregate boundaries](domain-modeling.md#pause-the-successful-path).
Walk through each new handoff with the expert: one change has happened, the next has not, and nothing has failed.
Is that acceptable? Check what the actor sees before assuming the changes must happen together.

## Move the trigger: reserve funds after picking

A retailer reserved funds when the customer placed an order. Pickers weighed goods and removed unavailable items.
Each adjustment to the total could mean another card operation. Customers wanted fewer adjustments.

On the process map, the reservation itself still did the right thing. The total became reliable later. Instead of
reacting to **Order Created**, Payments could react to **Order Picked**, once picking was complete.

In this modular monolith, only the event handler in the Payments anti-corruption layer knew which order event
triggered reservation. It translated that event into a request to reserve funds. Orders reported what happened.
Payments already knew whether it had reserved funds for a given order. Neither the order nor the reservation
operation needed to know both versions of the trigger rule.

Now replay the refusal. The goods are already packed when reservation fails. Payments reported the failure to the
picking system. That system notified the customer and allowed 15 minutes to top up the card. If the time ran out,
staff unpacked the order. The resulting event triggered cancellation in Orders. The waiting period belonged to the
picking system, not Payments. A failed reservation alone did not mean the order was cancelled.

**Check the transition.** What if an order already has a reservation when picking finishes under the new rule?
The team deployed while all stores were closed and there were no such orders. That fact removed the need to migrate
in-flight orders. In another system, verify the actual backlog, including delayed events. A quiet deployment window
alone proves neither that the backlog is empty nor that duplicate delivery is safe.

Test which event now starts the operation, what amount it uses and what happens on refusal. Distinguish a known
refusal from an [unknown payment outcome](event-storming.md#when-the-outcome-is-unknown).

## Question a boundary: Cart and Orders

The team originally gave Cart and Orders separate bounded contexts. Later, business changes repeatedly required
coordinated edits to both modules. Workflows crossed the boundary and the modules overlapped in the aggregates
they modeled. The split made routine changes expensive. The project moved to another codebase before the team
could try a different design. A merger was never validated.

Contrast this with Payments. Both workflows crossed module boundaries. The difference was how many participants
had to understand and change the same rule. Inspect a recent change on both sides. Could one side state the outcome
and the other react to it? Or must both reconstruct the same decision to remain correct?

Trace the [shared knowledge](domain-modeling.md#test-for-hidden-knowledge) before moving code. A clearer contract may be
enough if one participant owns the decision. If the same volatile rule must keep changing in both places, reconsider
where that responsibility belongs. Compare the alternatives against an actual past change. Even if two aggregates
belong in one context, that does not make them one consistency boundary.

## Discover a new concept: a saved address and an order's destination

An order stored its delivery address as text. Later customers needed to choose, edit and delete saved addresses
and see them on a map. The retailer also wanted to notify customers when a store opened within 20 km of a saved
address. That last process could run without an order. Saved addresses acquired their own lifecycle and, in this
system, their own bounded context.

The order still stored a string. It answered “Where did we agree to deliver this order?” The address book answered
“Which addresses can the customer choose now?” Replacing the order's text with a lookup of the current address
would couple a past agreement to future edits. Copying a value here preserves two distinct meanings.

Test the distinction: place an order using address A, edit the saved entry to B, then delete it. The original order
still shows A. Whether the customer can redirect an open order is a [separate decision](hot-spots.md). Do not infer
it from permission to edit the address book. Nor does an old order prove that its destination should become a saved
address or qualify for notifications.

## Decide what happens to existing objects

A new rule for future actions does not automatically settle the fate of earlier decisions. Suppose the payment window
shrinks from a day to two hours. An unpaid order is already three hours old. Has it expired, does its original deadline
stand, or does the new window start now? Resolve the case before choosing a stored deadline, a rule version or a migration.

Check a new object, an existing one and an operation already underway where those cases can differ. Verify that
restoring old data preserves the agreed meaning. Distinguish a storage conversion from a business
transition: rewriting a row does not by itself mean an order expired or that a customer should be notified.
Keep the existing representation, process or boundary wherever it still gives the right answer.
