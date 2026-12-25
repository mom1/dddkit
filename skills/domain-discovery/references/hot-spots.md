# Finding Hot Spots in a business process

Use these examples to decide when to involve a domain expert. The policies below illustrate choices,
not defaults for another project.

## When sources disagree

A clinic's code and acceptance tests block rescheduling less than a day before an appointment. A policy document
allows rescheduling until the appointment starts. A patient asks to move tomorrow's appointment tonight.
The code and test may reflect the same old decision. They show current behavior, not two independent votes.

Check who approved the policy, which clinics and appointment types it covers, when it takes effect and whether
it applies to existing bookings. Follow references to the decision that introduced the old cutoff. A newer file
may be a draft; a local exception can still apply.

- If the policy owner explicitly replaced the cutoff for this booking, use the new rule. Update the old scenario
  and check the boundary at the start of the appointment. Do not ask the expert to repeat a settled decision.
- If existing bookings are not covered clearly, ask: “This appointment was booked before the change and starts in
  six hours. Can the patient still move it?” Explain what each answer permits. Continue work on unambiguous cases.

## Ask about the cancellation deadline

“Customers can cancel orders.” One store stops accepting cancellations at dispatch. Another accepts them until
delivery. Both accept a cancellation before dispatch, so testing only that case hides the missing rule.

Ask: “The carrier has picked up the parcel, but the customer hasn't received it. Can they still cancel?”

If the expert says dispatch closes the cancellation window, enforce that rule in the order's cancellation
operation. Test that cancelling a shipped order leaves its state unchanged and emits no cancellation event.

## Choose how to read order history

“Customers can see their order history.” A repository and a dedicated read model can show the same orders to
the same customer with identical sorting and freshness guarantees. Choose the simpler fit for the project.

If a delayed update could hide a purchase the customer just made, the business question is how soon the order
must appear. Don't ask the customer to choose a storage pattern.

## Revisit cart edits when introducing promo codes

Customers can already remove items from their cart. A new promo code offers a discount on purchases of at least
$50. A customer applies it to a $60 cart, then removes a $20 item.

The cart qualified when the customer applied the code. It no longer qualifies if the store checks the subtotal
again after each edit. The new requirement changes what removing an item can mean, even though it never mentions
cart edits.

Ask: “What discount should the customer see at $40? If they bring the cart back above the threshold, do they
need to enter the code again?”

Suppose the expert says the discount pauses but the code stays applied. The cart must then distinguish the applied
code from the current discount. Test the whole sequence, including restoration without re-entering the code.

## Use the carrier's pricing contract

“Calculate the carrier's shipping charge.” Summing item weights and weighing the packed parcel give different
prices when the packaging pushes the parcel into a higher weight band.

The applicable carrier contract says: “Use the actual weight of the shipment, including packaging.” That settles
the question. Use the packed weight in the rate calculation and test a parcel that crosses a band because of its
packaging. No clarification is needed.
