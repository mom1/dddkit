# Follow the facts that matter to an actor

Use an existing Event Storming board when available. For a local change, a short timeline in words is enough.
For a wider investigation, collect facts across participants before imposing modules or a single happy path.

## Reconstruct the process

Start with an outcome a participant can recognize. Name events in the past tense. Work backwards: who wanted
what, what did they see at the time, what did they request, who could refuse and what actually happened?
Separate information used to decide from the rule that authorizes the action. A seat map showing availability
is evidence for the customer, not a promise that a seat is held.

Follow each fact forward. Who can act now? Who must react automatically, under which policy? Include deadlines
and outside systems when they change the outcome. Mark a [Hot Spot](hot-spots.md) on the specific transition
whose cause or effect is uncertain. Distinguish an observed sequence from an agreed causal relationship.

## Find process boundaries

A customer selects a seat, changes the selection or cancels it. These are alternatives, not three mandatory
steps before reserving, invoicing and paying. Can somebody else reserve the selected seat? If yes, selection
expresses preference. If no, find when the hold begins, who releases it and what the customer sees on expiry.

Now suppose a reservation succeeds but invoicing fails. Does the seat remain reserved? Can invoicing resume
without reserving again? If the reservation stands, name that outcome and the participant responsible for the
next decision. If it must be released, identify the policy and the fact that confirms release. Do not equate
asking for release with getting it. A later payment notification may start another process with a new initiator.

## When the outcome is unknown

A payment provider refusing a charge and the provider failing to reply are different facts. In the latter case,
who can establish whether money moved? What can the customer see while waiting? What would a second request risk?
Trace a delayed success as well as a refusal. Do not invent a retry rule or treat silence as proof of failure.

Take the promise at each boundary into [domain modeling](domain-modeling.md). If a new distinction changes what
someone can do, put it back on the timeline. See [the picking example](evolution.md#move-the-trigger-reserve-funds-after-picking)
for a change in the trigger that left the operation itself intact.
