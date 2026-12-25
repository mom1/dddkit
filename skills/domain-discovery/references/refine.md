# Refine an existing domain model

Complete the investigation needed to use this model. Start from the original request and the model you have,
not a fresh design. Pick a decision that could change the actor's outcome. What would prove the model wrong?

## Challenge the decision with examples (Knowledge Crunching)

Focus on concepts that affect the decision. Use the language of the bounded context that owns it.
Use the questions below to challenge your model, not as a questionnaire for the user.
Vary one property of the example at a time. Look for cases the model treats alike but the business might
distinguish, and cases it separates that the business might treat alike. Try this on the outcome as well as
the inputs. Hold technical success fixed. Could the recipient use one result but not the other? Follow each
to the next decision. If part of a result is unusable, what can the recipient still do with the rest?

For example, a shopper adds the same shirt twice, each time with a different inscription. The catalog identifies
one product. Does “add” increase the quantity of one cart line or create a separately editable line? If the shopper
must be able to edit each inscription independently, product ID alone cannot identify a cart line. Replay the edit:
can the shopper change one inscription without changing the other?

Now hold the business facts fixed and vary how the customer gets the promise. If a shop guarantees a quoted
price, would it honour the quote both online and at the counter after a price change? Different interfaces
alone do not establish different terms. If the answer differs, find the business condition that explains why.

When a model, implementation or test introduces a constraint, express it in business terms. What would change
for the actor if the rule were different? Which source establishes it, or which confirmed rules imply it?
A test you wrote for an assumption is not independent evidence.

For every outcome you require, including negative and boundary cases you introduce yourself, identify the
confirmed rules that imply it. When a condition fails, what exactly stops applying? Losing one reason to
allow an action does not establish a refusal. Check whether another rule settles the decision.

Which other cases share the decision you are changing? Identify observable effects at risk even if the
request omits them. Preserve those outside the requested change. Describe what the system does today
separately from what the business requires; an observation alone cannot establish policy.

Try an alternative model. Keep the facts fixed and change one assumption suggested by the wording or the
actual workflow. Discard alternatives that contradict confirmed rules. If the answer follows from those rules,
proceed without asking. Otherwise, find a case where the models disagree about an outcome, an obligation or who can decide.
If both fit the evidence, that case is a [Hot Spot](hot-spots.md). Ignore purely technical differences.

For example, “a substitute is allowed” does not say who chooses it. The ordered item is unavailable and the
shopper has not replied. May the picker ship a substitute now, or must the shopper approve it first?

Check whether the available sources resolve this specific case. Only if the answer is missing, ambiguous or
contradictory, raise the case and its consequences with the domain expert through the available customer channel
or directly with the user. Ask before implementing the affected branch,
not just in a list of future questions. Leave unanswered decisions open and continue independent work.
Resolve technical choices yourself. If the business rules are clear, proceed without requesting confirmation.

Use the answer to revise the model and replay the affected part of the process. Revisit decisions that now have
different consequences. Stop when the rules needed for this change are grounded or explicitly left open.

## Decide what is ready to implement

Check for an allowed action the model cannot express or an outcome it permits that a confirmed rule forbids.
When one fact stands for another, try to find an allowed case where the first is true
and the second is false. If the distinction changes no decision, keep the current model. If it matters, name
the missing fact and who can establish it. Check any constraints you introduced yourself.

Walk the actor through the distinguishing case. Name the decision, who owns it, what must hold together and
what can happen later. Explain why the answer changes and cite the source. If an expert answered only part of a
question, identify the remaining alternatives and which work depends on them. A confirmed example settles only
the distinction it covers.

Use [acceptance examples](acceptance-examples.md) to show what the actor can verify. Follow the project's
Gherkin conventions if present. Keep unresolved choices out of the affected implementation branch.

Return the smallest useful model in the requested format. Distinguish confirmed rules, deductions, proposals and
open cases. Link existing specs and definitions. Without permission to edit, respond in conversation. For discovery
alone, stop here. If implementation is also requested, hand off the settled behavior and examples. Reopen discovery
when a design choice changes what an actor can do or observe.
