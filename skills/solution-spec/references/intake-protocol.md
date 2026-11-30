# Intake and clarify protocol

The standalone clarify logic. In the Agents-and-Tools environment the richer `prompt-maximizer` front door runs this step; this file is the self-contained version so the skill works the same where `prompt-maximizer` is not installed (the procesio-cli distribution). Both reach the same place: the pivotal few asked, the rest decided and flagged.

---

## Step 0: bypass check

Is the request already a fully specified atomic change with every decision stated and located? If yes, there is no spec to write. Say so and hand straight to implementation. A build/design request almost never passes this check; a one-line edit does.

## Step 1: classify the build

Silently classify. The class sets the rubric depth (RUB-16) and which substance layers (RUB-09) apply.

| Class | Looks like | Depth |
|---|---|---|
| One-action tool / one new action | "a tool that files invoices", "add an export action" | Small: Design block, not full layers |
| Agent | "an agent that chases overdue payments" | Medium: actors, logic, decisions, data it reads/writes |
| PROCESIO process or feature | "a process that syncs offers to the CRM" | Medium to full, per blast radius |
| Client solution / PoC | "a quote configurator for this client" | Full: all sixteen |

State the chosen depth and the output location in one line to the user, so they can correct either before you write.

## Step 2: surface the candidate gaps

Read everything first: the request, the loaded context (what the orchestrator already knows, files named, the target system), and the existing codebase or workspace. Do not ask for what is already available. Then list every value gap that would change what gets built or how it is delivered. This is the superset of what could be asked. Do not ask it yet.

Typical gap families: the real user and their today-workflow; the success bar and how it is judged; scope edges (what is deliberately out); the data's true shape and source of truth; the unhappy paths; constraints (time, environment, who operates it); the acceptance values; who answers the things you cannot decide.

## Step 3: apply the ASK-vs-DECIDE gate

For each candidate gap, apply the gate (the persona, section 6):

- **Ask live, before writing, only if BOTH:** the answer changes the design or blocks the build (pivotal), AND it cannot be decided by logical inference and no reversible default is safe.
- **Otherwise:** decide as the persona in Step 4; do not ask.

Cap the live set at three to five. If a single blocker needs the owner and stops the whole design, ask that one question and stop; do not guess past it.

Format the live questions as a compact numbered list, no preamble. End with:

> "Answer any you know. Skip the rest and I will decide them as the persona and flag each one in the spec."

## Step 4: decide and flag the rest

For every gap not asked: decide the most complete, most reversible option the context implies; mark it `[D]` or `[I]`; write the one-line reason and where it reverses; and if material, record it in the spec's Open Questions (RUB-13), tagged critical-or-not and by audience. Spike anything that could change the design (a Phase 0 entry) rather than assume it settled.

## Step 5: determine the output location

Infer the spec's home from the user context: an engagement or project work folder already in play, a stated preference, or the current working directory. The spec is user data; never write it under `tools/`, `agents/`, `skills/`, `scripts/`. If the location cannot be inferred with confidence, ask the user for it in one line (it is a per-user choice, not a fixed folder). Where a context store is available, register the file as a resource so a later session finds it, and keep the durable decisions there too, not only in the document.

## Step 6: iteration

After the spec is delivered, do not re-run the whole question flow on a correction. A specific correction changes only that element. A follow-up "now also do X" is a new request: re-run the bypass check before asking anything. A revision opens with the RUB-03 revision diff.
