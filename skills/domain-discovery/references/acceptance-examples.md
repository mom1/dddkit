# Test the boundary that makes the promise

Use an example to settle the intended behavior before designing the implementation. Keep it as a regression case.

## From Event Storming to an acceptance example

Pick one decision on the [process timeline](event-storming.md#find-process-boundaries). Work back from the expected fact
to the action that could produce it. What had to be true beforehand? When could the same action be refused?
Do not assume the success event happened just because someone issued the command.

Check each `Then` against the rule, especially in negative examples you add. Suppose members get free
delivery. For a nonmember, the membership benefit does not apply. Must the shopper pay for delivery?
The rule alone cannot tell you. Leave the charge open unless the delivery terms settle it.

If the existing checkout waives delivery fees for a nonmember collecting an order in store, record that
observation separately when changing the shared fee calculation. It can guard against a regression without
becoming an acceptance rule for all nonmembers.

Consider a shopper adding a product by its PLU code. The basket must not exceed 30 kg. Suppose the basket already
weighs 29 kg and all other conditions for adding the product hold. Compare two requests:

| Given | When | Then |
| --- | --- | --- |
| The basket weighs 29 kg | The shopper adds a 1 kg item by PLU | The item is added and the basket weighs 30 kg. |
| The basket weighs 29 kg | The shopper adds a 2 kg item by PLU | Rejected for excess weight. The basket is unchanged. |

The first case distinguishes “at most” from “less than”. In the second, an unchanged basket alone could mean the
product was missing. Establish that the PLU resolves and check the reason for refusal as well as the contents.
If the weight is not known until picking, [clarify which weight counts](hot-spots.md) before encoding the rule.

Use those examples to locate the decision. The product catalog resolves the PLU. The basket enforces the limit
even when another workflow adds an item. The shopper makes one
request, so keep one `When`. Do not turn the lookup, weight check and save into separate Gherkin steps.

## Keep the example useful across workflows

Use the project's Gherkin conventions where present. Otherwise, a short example in the actor's words is enough.
Keep the distinguishing facts when the example becomes a specification or an executable scenario. Link an existing
scenario instead of creating a second version. If the task is discovery only, stop before writing executable tests.

For example, confirming an empty draft fails because it is empty. Confirming an already confirmed order also
fails, but for another reason. Neither case should produce a fresh confirmation. A successful confirmation stands
if a later payment request fails. Verify those promises separately: success in one process is not proof of success
in the next. If a later rule changes one promise, replay the other cases before updating their expected outcomes.
