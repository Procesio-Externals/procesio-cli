# The spec rubric

The structure a complete spec has. Enforce it at the write step. Each item is a `RUB-*` the persona drives (see `references/procesio-persona.md`). Not every build needs every item at full depth: scale with RUB-16.

---

## The sixteen properties

- **RUB-01 Requirement coding.** Every requirement, store, process, screen, scenario, decision carries a stable short code (`DS-05`, `P-07`, `UI-04.3`, `AC-21`, `M-10`). Feedback and cross-references point at a code, never a paragraph. Assign codes from the first draft; keep them stable across revisions.
- **RUB-02 Provenance marking.** Every non-obvious line is one of four: `[M]` stated explicitly by the requester; `[D]` a design decision taken where the ask was silent, with the reason beside it and where it reverses; `[I]` an assumption needing confirmation before build; `[V]` out of scope now but the model is prepared so it adds without migration. This is what makes gap-filling honest instead of invisible.
- **RUB-03 Revision diff (second pass and later).** A table at the top: each feedback point, what changed, where (by code). The reader verifies their feedback landed without re-reading. Add a "what I completed myself" note for anything the requester's input left cut off or silent, stating the assumption taken.
- **RUB-04 Problem before solution.** The manual "today" workflow, concretely, step by step, and what specifically fails about it. Never solution-first.
- **RUB-05 Objectives and success criteria.** The objective in one sentence. Then `SC-*` criteria, each with a one-line "how it is verified" pointing to acceptance scenarios. Numeric targets are labelled targets, not measurements, until measured.
- **RUB-06 Scope in and out.** In-scope items coded. Out-of-scope items coded AND given a reason AND, where relevant, `[V]` with one sentence on what already exists so it is added later without migration.
- **RUB-07 Angles beyond the happy path.** A table of the unhappy paths the ask did not mention, each with the decision taken, all `[D]`, all reversible. Concurrency, data changing mid-flight, a refused or abandoned step, a duplicate or lost event, a bad-data record, an actor acting out of order, an identity or permission edge. This section is most of what separates complete from plausible.
- **RUB-08 Actors, architecture, source of truth.** Who acts (`ACT-*`), the component map, the design principles, and for each entity the single authoritative layer with the others derived. Naming the source of truth is what makes drift structurally impossible.
- **RUB-09 The substance layers.** As deep as the build warrants: data model (every store, every field, types, keys), processes and logic (every step, the common algorithm), interface (every screen, every control, every gate), documents, roles and permissions, integrations, security and non-functional requirements, initial data. A small build collapses several of these to a line; say which you collapsed.
- **RUB-10 Delivery plan.** A Phase 0 of spikes: each spike decides a named requirement and has a fallback if it fails; nothing downstream is built over an undecided spike. Then phases in dependency order, each with a verifiable exit criterion, a priority split (core vs full), and explicit parallelization notes. If time is short, the priority column says what gets cut.
- **RUB-11 Acceptance scenarios.** Given / When / Then. Numeric checks computed, including at least one rounding or boundary case designed to catch a specific bug. "And by direct call" wherever a rule must hold on the server, not only in the UI. Idempotency where an action can fire twice.
- **RUB-12 Evolution-readiness.** A table mapping each likely post-build feature to what ALREADY exists in the model so it needs no migration. This is how a proof becomes a product without a rebuild.
- **RUB-13 Open questions, split by audience, tagged critical.** Separate lists per audience (owner, client, partner, internal team). Each question says WHERE it bites (by code) and whether it is critical (blocks build or changes design) or can close later.
- **RUB-14 Self-critique.** What might be missing or over-weighted, each labelled material or minor, each with the lever to pull. The spec argues against itself.
- **RUB-15 Sources and coverage.** An appendix tracing every input the spec was built from, and a coverage table mapping each original requirement to where it is addressed, so nothing the requester asked for is silently dropped.
- **RUB-16 Depth scaling.** Size the spec to the build. A one-action tool keeps RUB-01, 02, 04, 06, 07, 10, 11, 13, 14 and collapses 08/09/12 to a few lines. A client PoC uses all sixteen. State the depth chosen and which sections you collapsed and why (RUB-14 applied to the spec itself).

---

## The spec skeleton

Fill this order. Keep codes stable. Prose runs through `human-voice-writing` before saving; identity assets (signature, links) come from the `identity` tool, never hand-written.

```
# <Solution name> - specification (<month year>)

**Status:** <draft / revision N>. Nothing is built / built and verified on <where>.
**For:** <who asked, who reviews>
**Sources:** <every input, traceable>
**Supersedes:** <prior draft, if any; this one wins on conflict>

## Revision N: what changed            (RUB-03, second pass on)
| Feedback | What changed | Where (codes) |
What I completed myself: <where the ask was cut off / silent, the assumption>

## 0. How to read this                 (RUB-01, RUB-02)
Codes explained. The four marks [M]/[D]/[I]/[V]. Glossary of terms.

## 1. The problem                      (RUB-04)
Today's manual workflow, step by step. What fails about it.

## 2. What we build                    (one-page solution)

## 3. Objectives and success criteria  (RUB-05)
Objective in one sentence. SC-* table with "how verified".

## 4. Scope: in and out                 (RUB-06)
SCOPE-* in. OUT-* out, each with a reason, [V] where prepared.
### Angles added beyond the ask        (RUB-07)
The unhappy-path table. Each row a [D], reversible.

## 5. Actors                            (RUB-08)
ACT-* table.

## 6. Architecture                      (RUB-08)
Components. Principles. Source of truth per entity.

## 7. Data model                        (RUB-09)
Every store, every field, types, keys, relations.

## 8. Processes and logic               (RUB-09)
Every process/step. The common save/validate algorithm.

## 9. Interface                         (RUB-09)
Every screen, control, and gate.

## 10. Documents                        (RUB-09, if any)

## 11. Roles and permissions            (RUB-09)
Principle, permission list, default roles, data-visibility rules.

## 12. Integrations                     (RUB-09)

## 13. Security and non-functional      (RUB-09)

## 14. Initial data                     (RUB-09)

## 15. Delivery plan                    (RUB-10)
### 15.1 Phase 0: spikes and decisions  (each decides a code, has a fallback)
### 15.2 Build phases                   (dependency order, exit criterion, priority, parallelism)

## 16. Acceptance scenarios             (RUB-11)
Given/When/Then. Real numbers. "And by direct call". Idempotency.

## 17. Demo / walkthrough scenario      (if client-facing)

## 18. Risks                            (ordered by impact)

## 19. After the build: evolution       (RUB-12)
Each future feature mapped to what already exists.

## 20. Open questions                   (RUB-13)
### 20.1 For the owner   ### 20.2 For the client   ### 20.3 For the partner   ### 20.4 Internal
Each: where it bites (code), critical yes/no.

## 21. What may be missing or over-weighted  (RUB-14)
Each: material or minor, and the lever.

## Appendix A. Coverage of the original requirements  (RUB-15)
## Appendix B. Sources                                (RUB-15)
```

For a small build (a tool, one action): collapse sections 5-14 into a short "Design" block, keep 0, 1, 3, 4 (with the angles table), 15, 16, 20, 21, and the coverage appendix. The marks, the codes, the angles, the acceptance values, the open questions and the self-critique are never dropped; they are what make it complete at any size.
