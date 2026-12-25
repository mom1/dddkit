# Find who can make the promise

Start from a contested decision, not a list of nouns. Name the smallest set of facts that must agree when the
actor gets an answer. Try a second path to the same decision. If it bypasses a rule, reconsider the owner.

## Distinguish identity from equality

A shopper can edit one line in a basket even when another line refers to the same product. What identifies the
line across edits? If changing its quantity leaves it the same line, model the line as an entity. A quantity
of three is interchangeable with another quantity of three in the same unit: the quantity is a value object.
Would entering three again count as a change? Ask what consequence would distinguish the answers.

In the basket example, line items had behavior of their own. The basket root collected the events. Let the line
own changes it can decide locally; the basket still has to protect its total weight across all lines. A child
entity does not need its own aggregate just because it has methods or an identity. Conversely, an address book
entry can change without permission from an order. Compare [the order destination](evolution.md#discover-a-new-concept-a-saved-address-and-an-orders-destination).

## Try to break the invariant

A clinic promises the last place to at most one patient. Both patients can see one place left and each can book
a different appointment. Checking each appointment in isolation cannot protect the promise. Find the shared
fact: is it an exclusive slot or the remaining capacity of a session? That answer changes who can accept a booking.

An aggregate groups facts that must change together. Name its root by asking who can refuse the action on every
entry path.
Do not group a whole process into one aggregate merely because it has one business goal. A domain service can
express a business calculation that belongs to no single object, such as comparing eligible carrier offers.
Fetching offers and arranging shipment are different work. Do not invent a service to move a decision off its owner.

## Follow a refusal

What does the actor need to try again? Take a [shortage](repeat-order.md#move-the-same-shortage-across-confirmation)
affecting two products. Is the first problem enough, or should the shopper be able to fix both in one pass?
Which quantities would they need to see for each product?

Now keep the final basket the same. Who, if anyone, needs to know about the attempt? Compare a shopper who asked for
two and got two with one who asked for five and got two. Would anyone act differently on the unmet demand?

## Pause the successful path

For each disputed boundary, describe a specific moment when one change has happened and the next has not.
For example, a clinic has set aside the last place but the patient has no appointment yet. May another patient
still book it? What does the first patient see? Ask whether the gap itself is acceptable during normal operation,
not just how to recover from a crash.

If a gap is allowed, find out how long it may last, who completes the transition and what they do if it never
completes. Leave unknown limits open. If a gap is forbidden, name the promise it breaks and which facts must
change together to protect it. Reconsider the aggregate boundary using that evidence. Permission to wait does
not require a delay, and one business process does not imply one transaction.

## Test for hidden knowledge

Keep the stated contract fixed and change one policy. Suppose notifications stop for some confirmed orders.
If those orders now appear unconfirmed, recording the decision depended on another team's publication policy.
A fact, a decision to notify and the delivery of a notification can vary independently. Change one and check
that the order status, version and line totals still reflect the same business action.

Look for decisions hidden in selecting the latest record, replacing missing data with false, treating an outage
as absence or repeating a failed call. Swap the storage or transport without changing its promised behavior.
Can the caller still distinguish a conflict from a missing order? The caller needs those outcomes, not the name
of a database index or when to flush a write. Keep shared meaning explicit; moving code alone changes nothing.

Across bounded contexts, name the producer, the fact it owns and what the consumer can infer. Test the reverse:
if one rule changes, who else must understand the change? Compare [Cart and Orders](evolution.md#question-a-boundary-cart-and-orders)
with Payments before proposing a new boundary. Keep untested alternatives separate from observed outcomes.
