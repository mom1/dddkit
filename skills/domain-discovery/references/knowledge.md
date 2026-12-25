# Keep domain knowledge in the project

## Choose the owner before writing

Follow project instructions and links from the affected capability. Look for an existing glossary, context map,
`CONTEXT.md`, `GLOSSARY.md`, `glossary/business.md` or terms defined in a spec. If several exist, check their
scope. Ask which owns a disputed definition only when the project does not settle it. Do not create a second
vocabulary, a companion file for every document or a new spec system by default.

## Test a term with a decision

When two labels seem interchangeable, ask for a case where substituting one changes what somebody can do.
When one word covers different decisions, propose distinct names in the expert's language. Confirm the distinction
before treating a new name as canonical. Different contexts may legitimately use the same word differently.

A library member asks to renew a book. Can another member borrow it today? The answer depends on whether “book”
means a title or a particular copy. A second copy can circulate while the first is on loan. In circulation, the
loan identifies a copy. In catalog search, readers may still search by title. Do not rename every “book” globally.

When authorized, record confirmed vocabulary as it becomes clear. Reuse the local format. With no existing format,
start with a term, a one-sentence meaning in its context and the distinction that matters. For example:

> Copy (circulation): an individual item that can be lent independently. A title alone cannot identify a return.

Keep implementation names, exploratory notes and unresolved aliases out of the canonical glossary. If the project
separates technical and business terms, keep that separation. Create a file only for durable knowledge that needs
one. Link to the owning rule instead of copying it into every definition.

## Work with specifications

The glossary owns meaning. The applicable requirement owns expected behavior. Examples distinguish cases; a
design explains implementation choices. Follow local conventions where those responsibilities share a document.

For example, a proposal to allow renewal during a hold needs a scenario distinguishing a hold on the same copy
from a hold on another copy. Does the hold apply to a title or a copy? Resolve that question before treating the
proposal as a rule. Check outstanding loans as well as future ones.

In OpenSpec, compare the relevant `openspec/specs/` capability with the active `openspec/changes/<name>/` delta.
Keep proposed terms and behavior with the change, not in the current glossary or baseline. Use the project's
normal review and synchronization process. When a change takes effect, reconcile affected definitions and links;
if withdrawn, do not promote its assumptions. Discovery itself does not authorize syncing or archiving a change.

For another spec system, locate the equivalent accepted and proposed records. Without one, return a short model
or update the requested document. Do not require a fixed filename or a permanent record of every interview.
