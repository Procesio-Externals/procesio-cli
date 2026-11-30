# <Solution name> - specification (<month year>)

**Status:** <draft / revision N>. <nothing built yet / built and verified on <where>>.
**For:** <who asked for it, who reviews it>
**Sources:** <every input this spec was built from, traceable>
**Supersedes:** <prior draft if any; on conflict this document wins>

<!-- Revision diff: include from revision 2 onward. Delete on the first draft. -->
## Revision N: what changed after the feedback of <date>

| Feedback | What changed | Where (codes) |
|---|---|---|

**What I completed myself.** <where the requester's input was cut off or silent, and the assumption taken.>

---

## 0. How to read this

Every requirement has a code (`DS-05`, `P-07`, `UI-04.3`, `AC-21`) so feedback points exactly.

| Mark | Means |
|---|---|
| **[M]** | stated explicitly by the requester |
| **[D]** | a design decision where the ask was silent; reason beside it; reversible |
| **[I]** | an assumption to confirm before build |
| **[V]** | out of scope now; the model is prepared so it adds without migration |

Terms: <glossary of the words used throughout>.

---

## 1. The problem
<today's manual workflow, step by step, and what fails about it>

## 2. What we build
<the solution in one page>

## 3. Objectives and success criteria
**Objective:** <one sentence>

| Code | Criterion | How it is verified |
|---|---|---|
| SC-01 |  |  |

## 4. Scope
### 4.1 In
| Code | Area |
|---|---|
| SCOPE-01 |  |
### 4.2 Out (and why)
| Code | Area | Reason |
|---|---|---|
| OUT-01 |  |  |
### 4.3 Angles beyond the ask
| Situation | Decision | Code |
|---|---|---|

## 5. Actors
| Code | Actor | What they do | Default role |
|---|---|---|---|
| ACT-01 |  |  |  |

## 6. Architecture
Components. Principles. Source of truth per entity.

## 7. Data model
<every store, every field, types, keys, relations>

## 8. Processes and logic
<every process and step; the common save/validate algorithm>

## 9. Interface
<every screen, control, and gate>

## 10. Documents
<templates, if any>

## 11. Roles and permissions
<principle, permission list, default roles, data-visibility rules>

## 12. Integrations

## 13. Security and non-functional requirements

## 14. Initial data

## 15. Delivery plan
### 15.1 Phase 0: spikes and decisions
| Code | Spike | What it decides | If it fails |
|---|---|---|---|
| SPIKE-01 |  |  |  |
### 15.2 Build phases
| Phase | Content | Priority | Exit criterion |
|---|---|---|---|

## 16. Acceptance scenarios
| Code | Given | When | Then |
|---|---|---|---|
| AC-01 |  |  |  |
<include a rounding/boundary case; add "and by direct call" where a rule must hold on the server>

## 17. Demo / walkthrough scenario
<if client-facing>

## 18. Risks
<ordered by impact>

## 19. After the build: evolution
| Code | Evolution | What already exists |
|---|---|---|
| EVO-01 |  |  |

## 20. Open questions
### 20.1 For the owner
### 20.2 For the client
### 20.3 For the partner
### 20.4 Internal
<each: where it bites (code), critical yes/no>

## 21. What may be missing or over-weighted
<each: material or minor, and the lever to pull>

## Appendix A. Coverage of the original requirements
| Requirement | Covered in |
|---|---|

## Appendix B. Sources
