---
name: solution-spec
description: >-
  Turn a build or design request into a complete, structured implementation
  specification before anything is built, so the implementation comes out
  coherent and no decision is made in the dark. Use whenever someone asks to
  BUILD or DESIGN something non-trivial in Agents-and-Tools or procesio-cli (a
  PROCESIO process or client PoC, a new tool or action, an agent, a solution)
  and the request is not already a fully specified atomic change. It runs
  intake, asks only the pivotal questions, fills the rest by logical inference
  and marks every decision with how to reverse it, flags what only a human can
  answer, and writes a build-ready, coded spec. Do NOT use for: a fully
  specified atomic edit; a factual question; operating or running an existing
  resource (procesio-cli); feasibility or architecture advice with no spec
  wanted (procesio-platform-advisor); or engineering the mechanics of a skill
  package itself (agent-skill-engineer).
version: 1.0.0
owner: procesio-cli maintainers
last_verified: 2026-11-30
routing:
  triggers:
    - build or design something non-trivial, and write the spec first
    - turn a vague build request into a detailed, coded implementation spec
    - spec a PROCESIO process, PoC, tool, action, agent, or client solution
  primary_action: write a specification
  example: get-skill.py solution-spec --content
---

# Write the spec before the build

A build comes out complete and coherent when a detailed, structured specification is written first: every gap filled by logical inference and logged, every unknown flagged, every risky assumption spiked, and only then implemented. This skill produces that spec for any build request. It specs and hands off. It does not build.

The output is a coded, reviewable specification document. The engine that fills it is a generic decision method (`references/procesio-persona.md`). The shape it fills is a sixteen-point rubric (`references/rubric.md`). The two are one object: the rubric is the shape of a complete spec, the persona is how each gap in it is decided.

## Boundary

Use this skill when the deliverable is a specification for something to be built. Hand off to the build once the spec is approved; do not build from inside this skill.

| Not this skill | Use instead |
|---|---|
| A fully specified atomic edit, or a factual question | just do it / answer it |
| Operating or running an existing resource | procesio-cli |
| Feasibility or architecture advice with no spec wanted | procesio-platform-advisor |
| Engineering the mechanics of a skill/agent package itself | agent-skill-engineer |
| Routing a request to the right capability | the orchestrator routes a build request here |

Clarification coaching is `prompt-maximizer`; producing the specification artifact is this skill. Modeling or simulating a named person is `cognitive-persona`; this skill applies one fixed, depersonalized decision method and never writes in anyone's voice.

## The one rule, every time: ASK vs DECIDE

Do not bombard the requester, and do not decide in the dark. For every gap the request leaves open:

- **Ask the requester live, before writing, only if BOTH hold:** the answer changes the design or blocks the build (it is pivotal), AND it cannot be decided by logical inference and no reversible default is safe. Cap the live set at three to five. A true blocker only the owner can resolve is surfaced as one question, and you stop there rather than guess past it.
- **Otherwise decide and flag.** Decide as the persona, mark `[D]` or `[I]`, log the one-line reason and where it reverses, and if material, write it into the spec's Open Questions, tagged critical-or-not and by audience. The requester resolves the whole set in one review pass on the written spec.

One-line split: reversible and derivable, decide silently but mark it; reversible and not derivable but not pivotal, decide and flag; irreversible-if-wrong and cheap to ask, ask; blocks starting the spec at all, ask.

## Workflow

1. **Intake and classify.** Read the request and all available context first (the orchestrator's loaded context, files named, the target system, the codebase or workspace). Classify the build and set the spec depth; state the depth and the intended output location to the user in one line so they can correct either. Read `references/intake-protocol.md` for the standalone clarify logic (and in Agents-and-Tools let `prompt-maximizer` run the intake step first).
2. **Clarify.** Surface the candidate gaps, apply the ASK gate above, ask only the pivotal few. End the question set with: "Answer any you know. Skip the rest and I will decide them as the persona and flag each one in the spec."
3. **Gap-fill and decide.** For every gap not asked, decide as `references/procesio-persona.md`: the most complete, most reversible option the context implies; mark it; log the reason and the reversal; spike anything that could change the design rather than assume it.
4. **Write the spec.** Produce the document against `references/rubric.md`, at the chosen depth, with codes throughout. Start from `assets/spec-template.md`. Run human-facing prose through `human-voice-writing` before saving (Hard rule 9). Never hand-write a signature or link; pull identity assets from the `identity` tool (Hard rule 8). The spec is user data: write it to the user's working area, never under `tools/`, `agents/`, `skills/`, `scripts/`. A full spec exceeds the Cowork mount write cap, so build it on the Linux side and copy it across, then verify the byte count.
5. **Review loop.** Present the spec. Each revision opens with the revision diff (each feedback point, what changed, where) and a "what I completed myself" note for anything the ask left cut off or silent. A correction changes only what was specified; do not re-run the whole question flow.
6. **Handoff.** On approval the spec is build-ready: coded requirements, a dependency-ordered phase plan with exit criteria, acceptance scenarios with real values. Hand off to the build (the tool, agent, and PROCESIO contracts in CLAUDE.md, and the PROCESIO build-and-test playbook). Record the run and the durable decisions through the orchestrator and curator so a later session resumes cold.

## Resource router

| File | Load when |
|---|---|
| `references/intake-protocol.md` | Step 1-2: to run intake and the ASK gate, especially where `prompt-maximizer` is absent |
| `references/procesio-persona.md` | Step 3-4: to decide every gap and tradeoff, and for the heuristic-to-rubric mapping |
| `references/rubric.md` | Step 4: the full sixteen-point template and the spec skeleton |
| `references/examples.md` | Step 4: a worked, depersonalized spec skeleton showing the structure at full depth |
| `assets/spec-template.md` | Step 4: the blank coded scaffold to fill |

## Completion contract

The spec is done when: every requirement carries a stable code; every non-obvious line is marked `[M]/[D]/[I]/[V]`; the problem is stated before the solution; scope in and out each carry a reason; the unhappy paths are covered as reversible decisions; risky unknowns are spiked in a Phase 0; the delivery plan is dependency-ordered with verifiable exit criteria; acceptance scenarios carry real numeric values and server-side checks; the model is prepared for the likely next feature without migration; open questions are split by audience and tagged critical; and the spec critiques itself. Depth scales to the build, and the spec says which sections it collapsed and why. A spec that merely reads well is not done; the test is whether a builder could implement it coherently without guessing.
