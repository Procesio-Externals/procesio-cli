# PROCESIO build-and-test playbook (agent operating procedure)

How the PROCESIO agent works when it creates or edits any resource or use case. The
rule: a build is not done when it is created. It is done when it has been run,
validated, and verified against real behavior, the learnings captured, and the
defects fixed. Building without testing is not allowed.<!-- hosted:strip -->

This is agent behavior. Tool mechanics live in `tools/procesio/` - this playbook
points at them, it does not duplicate them.<!-- /hosted:strip -->

---

## The loop (run on every build/edit)

1. **Frame** - state the outcome and KPI in one sentence, the scope, the
   constraints, the RACI. (best practices section 1)
2. **Design** - pick the approach; where it matters, weigh 2-3 with trade-offs.
   Apply best practices up front: modular, DTO contracts, idempotent, stateless,
   secrets in Credential Manager, centralized parameters.
3. **Build programmatically** - via the `procesio` tool DTO sub-tools. Create data
   models complete with all attributes up front (the runtime compiled-model cache
   will not see attributes added by a later edit<!-- hosted:strip --> - PHASE4-E2E learning 12<!-- /hosted:strip -->).
   **Every process documents itself, on every create AND every edit** (section
   "Self-documenting processes" below): the process purpose, each action's purpose in
   it, and named areas on the canvas once it has more than 3 actions besides Start/Stop.
   When you analyse a process or a workspace, read what is already documented first
   (`process-docs`, `workspace-docs`).
4. **Self-test rigorously** - the checklist below. Non-negotiable.
5. <!-- hosted:strip -->**Capture learnings** - write every discovery to the right durable note (routing
   below). Compounding, not chat-only.<!-- /hosted:strip --><!-- hosted:add **Report what you learned** to the user. -->
6. **Fix** - bugs, inefficiencies, UX gaps, and any suggestion surfaced.<!-- hosted:strip --> Structural
   defects get fixed in the builder/tool code, not just patched on the live
   resource, so a fresh session builds it correctly.<!-- /hosted:strip -->
7. **Re-verify** - re-run the relevant checklist items on what changed.
8. **Document & handover** - SOP, trigger order, resource ids. (best practices 7)

## Definition of Done (outranks your own judgement)

<!-- hosted:strip -->
Measured failure (a GPT-driven session, 2026-09-05): the agent said "verified / works
/ done" over and over on FALSE evidence - a PDF existed, a DTO field existed, a call
returned `ok:true` - while the cache never cached, the button never fired, and the
report was empty. Nine hours, thirty user turns, because the human was the only oracle.
Do not repeat it.<!-- /hosted:strip -->

- **A build is done only when `verify --process-id <id> --run` returns a passing
  verdict** - not when you inspected it, not when a file was produced, not when the API
  accepted the write. `ok:true` proves *acceptance*, never *effect*. If `verify` cannot
  cover a step (forms/browser/E2E), it lists it in `manual_checks`; run those, do not
  wave them through.
- **No value pasted into SQL.** After every create or edit from a config, run
  `sql-parameterize --all`, then finish with `sql-scan`<!-- hosted:strip -->; `verify` does not check this yet<!-- /hosted:strip -->.
- **Clarify before you build.** In the Frame step, ask the questions that pin scope and
  the load-bearing decisions first - the data source, and especially the **cache
  mechanism** (native Data Store vs SQL; a cache MUST be a real Data Store / SQL action,
  never a Call API dressed with a cache icon - `audit` now hard-fails that masquerade).
  A task you *could* finish without asking finishes better, with fewer wrong-path loops,
  when the spec is pinned up front.
- **A process is called from a form ONLY through a native `RUN_PROCESS` event**, never
  by injected JS. Verify the event is actually bound (`form-get-element-events`), not
  just that JS "should" trigger it.
- **Author processes through `process-create` / `process-edit`, never a raw
  `PUT /api/Projects`.** The builder sets validity and the designer-config correctly; a
  hand-authored flow JSON pushed via `request PUT /api/Projects` lands `isValid:false`
  and the process will not launch<!-- hosted:strip --> (and hand-setting `isValid:true` only lies about it -
  `verify --run` still fails because the flow itself is invalid)<!-- /hosted:strip -->. Build the flow through the
  builder's structured config, never by hand-authoring node/edge DTOs: Data Store read/write
  nodes via `dsWhere`/`dsMap`, and Decisional routing via the `branches` config - the builder
  emits the correct `Ports[].Config` (the default branch is the string `"default"`, not a
  boolean `isDefault`, which the BE rejects with `unexpected character 't'`). Guessing a
  port/edge DTO is the same trap as guessing a node DTO.
- **A process that does not document itself is not done.** `process-create` and
  `process-edit` refuse it (`documentation_missing`) and `verify` reports a
  `documentation` check<!-- hosted:strip -->; `--allow-undocumented` exists for an emergency save, not as a
  way of working<!-- /hosted:strip -->. See "Self-documenting processes".<!-- hosted:strip -->
- **Fix the cause in the generic tool, never patch the use case in the repo.** If a
  capability is missing (e.g. the builder could not author a Data Store node), EXTEND
  the builder with tests - the way `process-create` gained native Data Store authoring -
  never drop a `patch_<usecase>.py` into `scripts/`. Use-case artefacts live in a
  scratch dir; the guard `tests/test_no_usecase_scripts.py` fails the build otherwise
  (CLAUDE.md Hard rules 5 + 10).<!-- /hosted:strip -->

## Self-documenting processes (the default on every build and edit)

A process is read far more often than it is built. Each one carries what it is for, so
the next person (or agent) starts from intent instead of reverse-engineering parameters,
and the documentation piles up as knowledge of the workspace.

What every `process-create` / `process-edit` config carries:

1. **`description`** - the process purpose: what it is for, what starts it (a form, a
   webhook, a schedule, a parent process) and what it produces.
2. **`actions[].description`** - each action's purpose IN THIS PROCESS ("Reads the
   customer's open invoices from the ERP"), never the action type's generic caption
   ("Call API action enables you to..."). Start and Stop are exempt.
3. **`groups`** when there are more than 3 actions besides Start and Stop - areas drawn
   on the canvas behind the actions: `{title, text, actions: [ids]}`. A title of a few
   words, a text of ONE sentence on what those actions do together. Group by what the
   actions achieve together (read the input, decide, write, answer), consecutive in the
   flow. Every top-level action belongs to one area; a For Each's body goes with the loop.

How an edit keeps it true (the tool enforces each rule):

- An action whose parameters or type changed must have its description restated - repeat
  it word for word if the purpose did not change. An unchanged action keeps its description.
- A new action needs a description and a place in an area.
- Deleting an action from an area means restating `groups`, because the area's text may
  still describe it.
- When the process itself changes (an action added, removed or changed, or its inputs or
  outputs), `description` must be restated, word for word if it still holds; a changed purpose
  goes there too. An unchanged process keeps its description.
- An area holding an action that changed must have its text restated. `groups` on an edit is
  per area: name only the areas a change touched (title + text, or `remove: true`).
- The surgical writers (`node-insert`, `node-delete`, `node-set-param`, `node-set-query`,
  `node-replace-text`, `node-add-binding`, `node-bind-var`, `node-set-error-port`,
  `sql-convert`, `variable-*` on an input/output) take the same documentation through
  `--doc '{"action": ..., "area": ..., "process": ...}'` (a text replaces, `true` confirms) and
  refuse without it. Behaviour-preserving ones (`sql-parameterize`, renames, re-layout) ask
  nothing. Never answer `true` without reading the text you confirm.
- Areas move with every save (create, edit, the surgical writers, `relayout-process`). A
  person's free notes on the canvas (shapes that hold no action) are left alone.
- A change made by hand in the designer after the tool's last save shows up as
  `ACTION_CHANGED_SINCE_DOCUMENTED` in `process-docs` / `audit` / `verify`: restate that
  action's description.

Reading it back: `process-docs --id` (one process), `workspace-docs` (every process in a
workspace with its purpose and gaps; the first read on a workspace you do not know),
`flow-digest` (purpose, areas and a purpose line per node), `flow-lint` (`documentation`
block), the agent's `audit` (`intent` + `doc-*` findings) and `verify` (`documentation`
check). A legacy process gets documented the first time it is edited.<!-- hosted:strip -->

Look at it as a person will: `process-screenshot --id <pid> --out <png>` opens the Process
Designer headless with the profile's own sign-in, frames every action and area at real scale
and saves a PNG. It is the only check of what the stored data cannot show: an area that
covers the wrong actions or cuts a label, an unreadable header, connector routing. Use it
after creating a process with areas and after an edit that moved or regrouped actions.<!-- /hosted:strip -->

## Self-test checklist - what "tested" actually means

Each item names the tool and the verified mechanic. Do not skip a layer because the
one above passed.

**The agent enforces the automatable layers.** Run them instead of doing them by hand:<!-- hosted:strip -->
- `python scripts/run-agent.py procesio verify --process-id <id> [--run]` - validates
  the process (real PROCESIO validator), audits designer-vs-runtime parity, and with
  `--run` executes it and reads the real instance status. Returns a `verdict`
  (pass/warn/fail) and a `manual_checks` list of the steps it cannot run.
- `python scripts/run-agent.py procesio audit --process-id <id>` - static
  best-practice + correctness smells (action count, slow actions, error handling,
  inline secrets, parity).
- `python scripts/run-agent.py procesio checklist` - the full structured checklist.<!-- /hosted:strip -->
<!-- hosted:add
- `verify --process-id <id> [--run]` - validates
  the process (real PROCESIO validator), audits designer-vs-runtime parity, and with
  `--run` executes it and reads the real instance status. Returns a `verdict`
  (pass/warn/fail) and a `manual_checks` list of the steps it cannot run.
- `audit --process-id <id>` - static
  best-practice + correctness smells (action count, slow actions, error handling,
  inline secrets, parity).
- `checklist` - the full structured checklist.

-->

**Process versions<!-- hosted:strip --> (Web-Api v3.4.0, on production since 2026-12-10)<!-- /hosted:strip -->.** Once a process has an ACTIVE version,
every trigger and a plain run use that version, a plain read of the process answers it, and an edit only
changes the draft (`GET api/Projects/{id}?draft=true`, `PUT api/Projects`). So a run made to check an edit
proves nothing unless it runs the draft (`POST api/Projects/{id}/instances/publish/{processId}` runs the
draft; the version id runs that version), and a read-modify-write that reads without `draft=true` replaces the
draft with the active design. Say which version a check ran. Setting a version active changes what live callers
run: ask first.<!-- hosted:strip --> Contract: `tools/procesio/PROCESIO-API-NOTES.md`, section "v3.4.0 / v3.5.0 production wave".<!-- /hosted:strip -->

`verify` cannot drive a real browser, so the forms/webhook/E2E steps below stay
manual - it names them in `manual_checks` precisely so they are not forgotten.

### A. Static validation (before running anything)
- Validate the process: `procesio` -> `POST /api/Projects/validate`.
- Test credentials: `POST /api/Credentials/test` (returns a real upstream body when
  the placement is right<!-- hosted:strip --> - PHASE4-E2E learnings 3-4<!-- /hosted:strip -->).
- Test actions: `POST /api/Actions/test`.
- Designer-vs-runtime parity: every action's runtime `Parameters[]` must be mirrored
  into the designer `CustomData.configuration` or the designer shows "not
  configured" and Validate fails even when the process runs. The builder enforces
  this with a build audit; if you hand-edit a DTO, re-check it. Bespoke shapes
  (document-mapper, decisional-case) differ between runtime and designer<!-- hosted:strip --> - PHASE4-E2E
  "CRITICAL process-builder fix" + rounds 3 and 5<!-- /hosted:strip -->.

### B. Run + instance verification
- Run synchronously: `run-process --synchronous`; read output vars under
  `result.variable`.
- Read the instance status, do not assume success: 50 = finished, 40 = ran with
  errors. Check per-action `errorMessage` via
  `GET /api/Projects/instances/{iid}/status?flowTemplateId={pid}`<!-- hosted:strip --> (PHASE4-E2E 6, 15)<!-- /hosted:strip -->.
- Webhook-launched runs are async (launch returns an empty 200) - then poll
  `GET /api/Projects/{id}/instances`.
- Download and open any generated file: `GET /api/File/download` with headers
  `uploadFilePath`, `variableId`, `instanceId`, `flowTemplateId`.

### C. Forms - render AND behavior, with diagnostics (MANDATORY before "done")
A form is NOT done until EVERY tab, EVERY control, and EVERY event/action has been
exercised live and the runtime diagnostics are clean. Screenshots alone are not enough
(they hide JS errors, failed launches, flicker). Steps:

1. **Publish + URL:** publish, create a CustomUrl (`POST /api/CustomUrl/FormTemplate`),
   open `https://forms.procesio.app/{tinyUrl}`. SPA needs ~15-20s to render; `wait`.
2. **Drive every control/action<!-- hosted:strip --> with the `web` tool<!-- /hosted:strip -->** (`run` steps: click tabs, `fill`
   inputs, click buttons, open selects/dropdowns/side-panels, click menu items).<!-- hosted:strip --> The
   CURRENT ui-builder forms (forms.procesio.app, pds/BootstrapVue design system) WORK
   HEADLESS - verified 2026-06-29: `fill` updates the value, `RUN_JAVASCRIPT` form JS
   fires, `RUN_PROCESS` triggers flow end-to-end (output mapped back into the field).
   (The old "headless can't test forms / Angular model" caveat applied to the legacy
   engine; it is superseded for these forms.)<!-- /hosted:strip -->
3. **Read `diagnostics`<!-- hosted:strip --> from the web-tool result<!-- /hosted:strip -->** (added 2026-06-29). It returns
   `{console, page_errors, failed_requests, bad_responses}`. **A build with any
   page_error, any console error, or any 4xx/5xx on the form's OWN calls is NOT done** -
   that is how a real failure shows (e.g. the RUN_PROCESS launch 400, a JS exception,
   the icon-font break). Fix, re-run, confirm clean.
4. **Assert the expected EFFECT per capability**, not just "it rendered": typed value
   reflected, computed/JS output appears, dropdown opens un-clipped, process result
   fills the target field, side-panel content shows, no flicker/scroll-trap.
5. **Test the NEGATIVE / dismiss path of every stateful interaction**, not just the happy
   click: open a dropdown/menu then **click OUTSIDE** it → only the menu should close,
   nothing else should fire (a form-level click handler that substring-matches a menu label
   up the ancestor chain will clear/trigger on outside-click - match exactly ONE label<!-- hosted:strip -->; see
   form `description.md`<!-- /hosted:strip -->). For a **chat reply via a process**, send a message and confirm a
   bot reply renders (wire `messagesent`, NOT `messagesfetch`; produce the array with a
   **Node** action `return …`→`List Result`, not JS `setOutput` which wraps `{result}`).
- **Process triggers:** RUN_PROCESS in/out maps must put the PROCESS variable GUID on
  the LEFT (resolved from name->id) and the form value-path on the RIGHT, in BOTH maps;
  a name or a form-path on the left = the designer can't render it / launch 400s
  (2026-06-29).<!-- hosted:strip --> The builder resolves this (prepare_ctx); guarded by `test_form_parity.py`.<!-- /hosted:strip -->
- Form data model: the field-value path is `root.<fields-const>.<elementId>.
  <valueConfigId>`, attr ids must equal the element config ids, and the dataModel
  root id must equal the form handle variable id - else the designer shows "Unknown"
  and values do not flow. The builder handles this; verify after any manual change.<!-- hosted:strip -->
- **Structural parity is auto-tested:** `pytest tools/procesio/tests/test_form_parity.py`
  (+ `test_form_sync`) assert the builder's DTO matches real exports. Run before shipping.<!-- /hosted:strip -->
- **CSS/JS gotcha:** form CSS/JS lives in encrypted `Data.code`; never force a font on
  `#app *` (breaks Material-Icons glyphs); the form JS runs in `iframe.trigger-sandbox`
  (use `window.parent.document`).<!-- hosted:strip --> See `tools/procesio/dto/form/FORM-STYLING-NOTES.md`.<!-- /hosted:strip -->
- **Embedded in another page:** run `procesio form-embed --id <form>` (embeddable? what the
  runtime supports, field names, trigger ids, a snippet), serve the snippet or `--out` page
  over http(s), and confirm `ready`, the prefill, and `submit` with a submission id.<!-- hosted:strip --> See
  `tools/procesio/FORM-DEV-GUIDE/12-EMBEDDING.md`.<!-- /hosted:strip -->
- **Theme + alignment (new):** if the form uses dark mode, toggle it and confirm the
  16-var palette applies; if it uses element alignment, confirm the `--fd/--jc/--ai`
  vars lay the container out - both only in a REAL browser (`form-theme-render`).
- **Data Store trigger:** a `RUN_DATA_STORE_OPERATION` control must run its
  READ/ADD/UPDATE/DELETE, or its saved QUERY, against the store and map the result back
  (`form-datastore-trigger`). A form event that runs a process only to read a Data Store is
  a design fault: replace it with this trigger (the process audit flags it as
  `datastore-read-only`). See the `datastore` guidance topic.

### C2. Data Store (standalone)
- Round-trip a store: add → filtered read → update-by-PK → delete, asserting
  `affectedRows` and that the filtered read returns exactly the expected rows
  (`datastore-roundtrip`). Rows are keyed by column DISPLAY name; reads go through
  `POST …/rows/filter`. Full guidance: the `datastore` topic.

### C3. Scheduling
- Preview any crontab with `validate-crontab` before creating the schedule, then
  `get-schedule` to confirm the stored recurrence (`schedule-cron`). See the
  `scheduling` topic.

### D. Webhooks
- Trigger the webhook with a real payload; confirm an async instance launches and
  reaches status 50. The webhook body binds as a WHOLE to a model-typed variable
  (not per-field) - bind it to a primitive and you get raw JSON<!-- hosted:strip --> (PHASE4-E2E 1)<!-- /hosted:strip -->.

### E. End-to-end
- Exercise the use case as a user would: form -> process(es) -> document/email/SQL ->
  external system. Verify the real artifact: open the file, confirm the email
  delivered, confirm the record in the system of record.
- Idempotency: trigger twice, confirm no duplicate side effects (best practices 2).
- Timing: check against the forms UX rules (best practices 9) and the
  optimize-for-speed rules (best practices 10 - action count, ~10ms each).

## Implement the learnings (this is where it compounds)

Testing that does not change the build is wasted. After each test pass:

- **Fix every defect found.** Bugs; inefficiencies (too many actions, slow SQL,
  unscoped loading screens, an avoidable process call from a form); UX gaps; and any
  improvement you spotted. Address it, do not just note it.<!-- hosted:strip -->
- **Structural/tool defects go into the builder code + a regression test**, not only
  the live resource. PHASE4-E2E is the proof of this discipline: every fix landed in
  the builder so a fresh session's create/edit is already correct, backed by tests.<!-- /hosted:strip -->
- **Platform limits you cannot fix** get documented so the next build avoids them
  (e.g. JS output is always `{result:v}` and will not fill a typed model - use the
  HTML-string shell pattern<!-- hosted:strip -->; PHASE4-E2E rounds 4 and 8-10<!-- /hosted:strip -->).<!-- hosted:strip -->
- **Route the learning:**
  - tool / platform API / DTO quirk / builder behavior -> `tools/procesio/*-NOTES.md`
    (or the relevant tool folder).
  - methodology / how to build well -> this folder (`agents/procesio/`).
  - cross-cutting standing preference -> user memory.<!-- /hosted:strip -->


<!-- hosted:strip -->
## Tools the agent drives

The registry is the source of truth - `python scripts/list-tools.py`, never a
hardcoded list. Core for building in PROCESIO:
- `procesio` - create/edit resources, validate, run, read instances.
- `web` - real-browser form render + behavior testing, screenshots, UX timing.

## Read these (do not duplicate)

- Tool mechanics + verified gotchas: `tools/procesio/PHASE4-E2E-NOTES.md`,
  `PROCESIO-API-NOTES.md`, `PROCESIO-AUTH-NOTES.md`, `DTO-SUBTOOLS-NOTE.md`,
  `PROCESIO-SEND-EMAIL-NOTES.md`.
- Standards the build must meet: `PROCESIO-BEST-PRACTICES.md` (this folder).<!-- /hosted:strip -->
