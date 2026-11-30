# Worked fragments: what a filled spec looks like

Not a full spec, which runs to hundreds of pages at PoC depth. These are the sections whose texture is hardest to get right, filled on a deliberately generic example so the pattern is visible with zero real-world detail. The example: a reseller whose sales people build price quotes by hand and want a configurator. Codes are illustrative.

---

## The provenance marking in use (RUB-02)

> **SCOPE-06** Sync the quote to the CRM: the deal, its line items, the total, and the PDF [M].
> **SCOPE-12** Revisions of a quote, with an event log per quote [D] - without it there is no traceability once the quote has left for the customer. Reverses to "latest version only" if traceability is deferred.
> **DS-08** A price carries an effective date and keeps history; a quote takes the price valid at its own date [M].
> **DM-07** Money is held as a decimal and rounded explicitly to two places, with the same rounding in the client and in the query [I] - assumed because mixed rounding is the classic source of a one-cent mismatch; confirm the rounding rule with the requester.

The reader sees in one pass what was asked, what was decided and why, and what still needs a yes.

---

## The angles-beyond-the-happy-path table (RUB-07)

The ask described the happy path. This table is where completeness is won. Every row is a `[D]`, reversible.

| Situation | Decision | Code |
|---|---|---|
| The price changes between saving a draft and generating the quote | Generation stops and shows the differences; the user confirms before it proceeds | OF-PRET-02 |
| Two sellers edit the same draft at once | Autosave with conflict detection; the second save is warned, no line is lost silently | SAV-03 |
| A quote is generated, then the catalogue item is disabled | The issued quote keeps its own copy of the data; a change is a new revision, not an overwrite | ARH-06 |
| The CRM does not answer when the quote is generated | The PDF is produced anyway; the sync retries on its own | INT-LS-13 |
| The same webhook arrives twice | The downstream action is idempotent; it fires once | INT-LS-09 |
| A discount above the seller's ceiling | Saved in the draft; generation waits for a manager's approval; neither axis moves on its own | DSC-05 |

---

## An acceptance scenario with real values (RUB-11)

A boundary case designed to catch a specific bug, not a round number that proves nothing.

> **AC-52** Given one line of 10.01 at a 50% discount. When the line total is computed. Then 10.01 * 0.5 = 5.005, which in floating point is 5.00499...; with round-half-away-from-zero the line total is **5.01**. A naive round would give 5.00. This scenario exists precisely to catch that. The browser, the save query, the generation step, and the document must all return 5.01, within a tolerance of 0.005.

> **AC-40** Given a customer with no legal representative. When the seller opens the quote. Then the generate button is inactive and the missing item is listed, **and a direct call to the generation step is refused** with the same gate. The rule holds on the server, not only in the UI.

---

## An evolution-readiness row (RUB-12)

Each future feature is already seated in the model, so it adds without a migration.

| Evolution | What already exists in the build |
|---|---|
| Live ERP integration instead of the simulated store | The adapter already has the final call contract; the simulated store has the shape of the real request; only the adapter's interior changes |
| Multi-currency quotes | `currency` already sits on each price and on the quote; `exchange_rate` on the quote, empty for now |
| Margin visible to managers | `price_type` on the price store, always "list" for now, admits "purchase" without a schema change |

---

## Open questions, split by audience, tagged critical (RUB-13)

> **For the owner**
> M-01 Dedicated pipeline in the CRM, or the existing one? (INT-LS-02) Critical: yes.
> M-05 Sign-in only through the platform's own auth, no separate accounts? (SES-01) Critical: yes.
>
> **For the customer**
> N-01 The standard contract text and who signs it. (10.3) Critical: for the contract.
> N-05 The VAT rules for in-region and out-of-region customers, confirmed by their accountant. (9.4.8) Critical: yes.
>
> **For the integration partner**
> L-01 How are line items attached to a deal through the API? (SPIKE-01) Critical: yes.
>
> **Internal**
> P-01 Can a process launched from a public form read the caller's IP? (INT-SEM-03) Critical: no.

Each question points at the code it bites and says whether it blocks the build. The requester closes the whole set in one pass.

---

## The self-critique (RUB-14)

The spec argues against itself so the reader can cut with knowledge.

> - **Assumed the build should be near-production** (editable roles, logs, revisions). If the real goal is to win the next meeting, much of the administration can wait. Material: the priority column in the delivery plan is the lever.
> - **Reconstructed the data from public sources, not the real records.** The model holds either way, but the extraction effort changes when the real data arrives. Minor for the model, material for the populate step.
> - **Put in more traceability than a demo shows.** Cheap to build in from the start, expensive to add later, but the log screens can wait if time is short. Minor.
