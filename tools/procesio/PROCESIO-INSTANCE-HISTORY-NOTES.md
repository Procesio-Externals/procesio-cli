# PROCESIO instance-history API - notes

How run history is read (endpoints + native actions), and the traps. Generalized
API facts; no client data. Measured live against Main-PROD, 28/08/2026.

## The endpoints (contract + measured shapes)

- **`GET /api/Projects/{id}/history`** (`get-projects-by-id-history`) - finished,
  non-archived instances of a process, in a **time window**. Query: `pageNumber`,
  `pageItemCount` (both required), `filter` (`ProcessTimeSpanFilterType`, default
  `Last30Days=5`), `monthFilter` (with `CertainMonth=14`).
- **`GET /api/Projects/{id}/instances`** (`get-projects-by-id-instances`) - **live**
  runtime instances only. Query: paging + `filterStatus` (repeatable `FlowStatus`).
  No date filter.
- **`GET /api/Projects/{id}/instances/count`** - returns `{"result": <int>}`.
- **`GET /api/Projects/{id}/archive`** - archived (Cassandra) instances, same query
  as `/history`. Hidden from Swagger; reachable.
- **`GET /api/Projects/instances/{id}/status`** (`get-instance-status`) - the
  **primary result reader**. `flowTemplateId` required; `isArchived`/`getActions`/
  `getVariables`/`getInternalVariables`/`addExtras` default true. Returns
  `{"instance": {...}}`.
  Status-poll cost (changed in v3.0.0, 2026-10): `addExtras=true` costs 2-6 extra backend
  look-ups per call (starter name, webhook, schedule, form names, resource usage). A poll
  loop that only reads `status` should send all four flags as `false` and fetch the values
  once at the end (the tool's `run-process` poll does this, then reads `/output`).

**List envelope:** `{result:{totalItemCount, pageNumber, pageItemCount, pageItems[]}}`.
Read `totalItemCount`, not the row count, to know the true size (page cap hides the rest).

**Paging past the end (changed in v3.0.0, 2026-10).** A `pageNumber` beyond the last page
no longer returns an empty page: it returns the LAST page again, and `pageNumber` in the
envelope echoes the page actually served. A paging loop over `/instances`, `/history` or
`/archive` must stop at `ceil(totalItemCount / <requested page size>)` (use the size you
sent, not the echoed `pageItemCount`, which shrinks to the total on page 1); waiting for an
empty page never terminates while rows exist. With `totalItemCount: 0` and `pageNumber > 1`
the envelope can report `pageNumber: 0`.

## ⚠ `/instances` alone misses finished runs: `list-instances` reads live first, then history, and merges them

`list-instances` used to read `/instances` alone. Finished runs leave that tier within minutes,
so it answered `totalItemCount: 0` for a process whose `/instances/count` was 10, and every
reader (agents, and PROCESIO AI through its `procesio_list_instances` MCP tool) concluded "it
never ran". It now reads both tiers by default:

- **Live first, then history.** A move writes the history row before it deletes the live one,
  so a run that moves during the read is seen in both tiers (merged into one row), never in
  neither. Reading history first could miss it.
- **Merged newest first, one row per instance id**, each tagged `source`: `live`, `history`,
  or `both` (caught mid-move; the history copy is kept). Sorted on `createdOn` parsed as UTC,
  not compared as text (the tiers write it differently, see below).
- **History window `auto` (default): `this-year` (8), then `last-year` (13).** The two buckets
  are disjoint and ordered, so reading them in turn is one newest-first list reaching 12 to 24
  months back. `--history-window <name|number>` reads one bucket; `--history-month YYYY-MM`
  reads one month (`CertainMonth=14`, `monthFilter` = the month's first day) for older runs.
- **Exact paging.** Page `p` of size `n` needs at most the first `p*n` rows of each tier; each
  tier is read from page 1 and stops at `ceil(total / n)` (the past-the-end rule above). A
  page past the merged end comes back EMPTY with `next` saying so, unlike the raw endpoints.
  A bucket whose rows are not needed for the page is still counted, with a 1-row read.
- **`totalItemCount`** = live total + history total of the buckets read - instances found in
  both tiers on the pages read. The output states this in `totalItemCountBasis`, with the
  per-tier figures under `sources`. A run mid-move outside the pages read can be counted twice
  for a few minutes; it is never dropped from the list.
- **`--status`** goes to the live tier as `filterStatus` (exact). History has no status
  filter, so its rows are filtered client-side while scanned (pages of 100); the history
  count is exact only once a bucket is scanned to its end, otherwise `totalItemCountExact`
  is `false` and the total is a lower bound.
- **`--live-only`** keeps the old single-tier read (same query, rows tagged `source: live`);
  an empty answer carries a `next` that says finished runs are elsewhere.

## History buckets are calendar periods, and the two tiers write time differently (measured 2026-11-25)

- ⚠ **Which `filter` buckets hold a run made ~20 hours earlier:** `Last24Hours` (2) through
  `ThisYear` (8) did, and so did an omitted `filter` (the endpoint default `Last30Days`).
  `LastHour` (1) did not (correct). `LastMonth` (9), `LastQuarter` (10), `Last3Months` (11),
  `Last6Months` (12) and `LastYear` (13) answered 0: they are PREVIOUS calendar periods, and
  `Last3Months` / `Last6Months` leave out the current month. Neither is a safe "recent" window.
- ⚠ **Timestamps differ per tier.** Live rows: `2026-01-02T03:04:05.1234567Z` (7-digit
  fraction, `Z`). History rows: `2026-01-02T03:04:05`, no zone, ROUNDED to the second, and
  also UTC (a run created at `:48.709Z` live reads `:49` in history). Text comparison orders
  them wrongly inside a second; parse both as UTC.
- **Tier move took about 5 minutes**: runs finished at `11:12:40` and `11:12:49` UTC were still
  live at `11:17`, in history at `11:18`.
- `/instances` answered a call with NO paging parameters (page 1, `pageItemCount: 0` echo);
  `/history` declares both as required. `filterStatus` accepts the numeric FlowStatus.
- **`GET /api/Projects/{id}/archive` answered HTTP 500 (`statusCode` 100)** for a process with
  history rows, so it is not a usable third tier on that installation; `list-instances` does
  not read it.

## ⚠ Process-named fields on a run (isValid, description) are not the process's

An instance (`/status` `instance`) and every run row carry fields named like the process's
own, which the platform does not fill for a run. Measured on runs of a process that validates
(`isValid: true` on `get-process`) and is documented (non-empty `description`): every run read
`isValid: false`, `description: null`, `active: false`, `createdBy` / `updatedBy` /
`createdById` / `updatedById: null`, and `parentFlow` held all-zero GUIDs (no parent).

- `get-instance-status` and `list-instances` therefore DROP `isValid` and `description` while
  they hold that unfilled value (`false`/`null`), and say why under `omitted_fields`. A value
  the platform does fill (`isValid: true`, a non-empty description) is kept, so a release
  that starts filling them shows them again.
- Read the process's validity with `process-validate` (or `isValid` on `get-process`), and its
  description with `get-process` or `process-docs`.
- `active` is left in: on a run it is not the process's activation state, but its meaning for a
  run still in progress is not measured.
- `run-process` without `--synchronous` now adds a `next` hint BESIDE `result` (never inside
  it, so `result.instanceId` reads as before): poll `get-instance-status` to a terminal status,
  or run with `--synchronous`. A synchronous run whose wait ran out (non-terminal `status`)
  gets the same hint.

## Traps (each cost a real diagnosis)

- ⚠ **`timeConsumed` / `totalTimeConsumed` are billed MILLISECONDS, not wall time.** To know how
  long an instance took, use `updatedOn - createdOn` on the row (a bridge that calls one
  subprocess measured ~1.1-1.2 s). On a parent that runs a `Call Subprocess`, the two fields can
  differ a lot (seen: 484 vs 37) while the wall time stays ~1.2 s; read that gap as time billed
  elsewhere (most likely the child's), never as seconds of queueing. Reading them as tenths of a
  second once produced a false "the platform queued the run for 45 s" diagnosis.
- ⚠ **`filter` values are calendar buckets, not rolling windows.** `LastYear=13` is the
  **previous calendar year**, not "last 12 months"; `ThisYear=8` is the current year.
  A `/history` read with the wrong `filter` returns a well-formed **all-zero envelope
  indistinguishable from "no history exists."** Runs in the current year need `filter=8`;
  the endpoint default is `Last30Days=5`. Probe more than one window before concluding empty.
- ⚠ **`/instances/count` and `/instances` report different tiers.** The count can equal
  the **history** total while the live `/instances` list is **empty** (finished runs have
  left the live tier). For finished runs read `/history` (right window), not `/instances`. `list-instances` reads both tiers by default (section above); `--live-only` is the
  single-tier read.
- ⚠ **A history/instance list ROW carries no variables.** camelCase, ~26 fields: identity
  = `id` (instance id) + `parentId` (the process id) + `title` + trigger (`formName` /
  `webhookName` / `scheduleName`); timing = `createdOn` / `updatedOn` / `timeConsumed` /
  `totalTimeConsumed` / `actionsConsumed`; `status` = `FlowStatus` (50 `STATUS_FINISH`,
  40 `STATUS_RUNNING_WITH_ERRORS`, 6 `STATUS_STOP_BY_USER`). The **outcome is not in the
  row** - read it per instance from `/status`.
- ⚠ **`/status` `instance.variables[]` is VariableDto SCHEMA, not runtime values on a
  historical read.** Each element has `id, name, type` (10 INPUT / 20 PROCESS / 30 OUTPUT /
  40 SYSTEM / 50 AUTO),
  `dataType, isList, isError, isRequired, defaultValue` - **no `value` field**.
  Type 50 AUTO (new in v3.0.0, 2026-10) is engine-written and read-only: the engine creates
  it on the INSTANCE from action settings meant for it, named `{ActionName}_{PropertyName}`
  (suffix `_2`, `_3` on a clash, 64-char cap), with the value in `defaultValue`. Today only
  Call Subprocess uses it (e.g. `Call_Subprocess_ChildInstanceId`, plus a child instance id
  list). AUTO and SYSTEM variables are always returned on instance / history / archive reads
  (no `getInternalVariables` needed) and survive data-retention cleanup; PROCESS (20) values
  are still deleted by it. Clients cannot create or retype either. So a past
  run's `/status` gives the run record + the variable *definitions*; the concrete output
  *values* are not on that path (use `isArchived=true` or the `Get Instance Outputs`
  action). `/output` (`GetInstanceOutput`) is deprecated ("Not used by FE+BE"); prefer
  `/status`. Casing: **live reads are camelCase; export bundles are PascalCase** - running
  one shape's keys against the other yields a census of zeros.
- ✅ **A recent finished run's `/status` with `getVariables=true` DOES carry its values, in
  `defaultValue`.** (Corrected 2026-11-30: `get-instance-status` sends no `isArchived` at all, and the
  values come back on that plain read. With `isArchived=true` the same same-day run answered 400 code
  450 "Database requested information not found." (target `flow`), so do not add it. Process-Monitor
  v3.2.0's source answers 403 "Archive storage not enabled." on archive reads where the archive is
  off.) Observed 2026-11-17 on runs one day old: INPUT (10) and OUTPUT
  (30) variables held the run's real values (lists as JSON), and PROCESS (20) ones mostly too, before
  any retention cleanup. That makes `/history` (filter `8`, this year) + one `/status --variables`
  per run a complete read-only way to learn a process's real data shapes, without running anything.
  Those values are production data and include whatever credential literals the process passes
  around: mask them before saving, and never hand raw `/status` dumps to a report.

## Reading history from INSIDE a flow - binding matters

- ✅ **Native actions read run history with NO credential and NO store binding**
  (`isProcesioAction=true`, `credential_params=0`):
  - **`Get Recent Instances`** (`cf514e01-bd19-3b48-8e58-db786c0d7fd2`) - recent instances,
    status filter ALL/1/6/30/50/40, optional process-id list.
  - **`Count Recent Instances`** (`d42b8056-4cba-d34d-819c-00295ef66d53`).
  - **`Get Instance Outputs`** (`98ab31ca-1dd2-fb47-bde7-40171612e4b1`) - a specific
    instance's OUTPUT variables by name (needs flow + instance id + output selection).
  - Their process-template-id list is **optional**: *"If this list is null or empty … the
    entire workspace"* (`docs_info/Procesio Platform Actions.json`). So a flow reads its own
    workspace's runs/counts/outputs with no foreign binding - the only ids are the pack's own.
- ⚠ **Call API to the platform's OWN REST API needs a bound REST credential.** `Call API`
  v1/v2/v3 carry a **required** `credentials` param; only the legacy `Call API`
  (`cd8bd0bc-9c9c-476c-b16e-975acde804de`) makes it optional - and the history endpoints
  require a Bearer JWT, so a credential-less legacy call reaches them unauthenticated and
  fails. A REST credential is a per-workspace, id-bound object that does not travel with an
  exported pack. **To read run history binding-free, use the native actions, not Call API.**

## Retention - how long a record lives

- **Customer process data: default UNLIMITED**, configurable per Master Workspace and per
  process (security refs `07-data-protection-gdpr.md`, `13-questionnaire-template.md`). The
  2-week / 7-day figures are platform **logs** and **backups**, not run data.
- Per-process **`DataRetentionPolicyDto`** = `{deleteOnSuccess, deleteOnError,
  deleteOnStopped}`, each `FlowDataRetentionType` (`Never=0`, `AtEndOfRuntime=1`,
  `AtMoveToHistory=2`). `PATCH /api/Projects/{id}/dataRetention` sets it;
  `DELETE /api/Projects/instances/{id}/dataRetention` deletes an instance's data.
  A flow/instance with `DataRetention: null` inherits the workspace default (unlimited).
- **HIPAA Mode** is opt-in: "Controlled data retention + secure output retrieval"
  (`08-application-security.md`) - can delete/secure outputs when enabled.
- Tiers: live `/instances` → `/history` (non-archived, windowed) → `/archive` (Cassandra,
  `isArchived=true`). Tier moves are storage progression, **not deletion by default**.
- **Consequence for a run-history feature:** history is durable by default, so it can back a
  log - but a customer's per-workspace/per-process retention policy or HIPAA Mode can delete
  it, and a silently-aged-out history turns "did we process this?" into a confident wrong "no".

### Process-History v3.0.0 fixes (2026-10, shipped without an announcement)

- A failed history insert no longer deletes the runtime row. Before, such an instance vanished
  from BOTH `/instances` and `/history`; an instance missing from both on an older run may be
  this defect, not retention.
- A retry of the move no longer overwrites the archived variables with an empty list.
- Instances move from `/instances` to `/history` faster, so the window in which a fresh run is
  visible only in `/instances` is shorter. Still read both tiers before calling a run unlisted.

## `Get Recent Instances` at RUNTIME - measured, and it corrects the action doc

Executed live (E-166); two documented behaviours did **not** reproduce, so verify before you
rely on them:

- **It is a RECENT-WINDOW read.** A process's older *finished* runs read as `griTotal 0`
  until a fresh run appears, then the fresh one shows. A run-history view MUST set the window
  deliberately (default `Last30Days`); trusting the default to reach back far enough returns
  a well-formed zero for runs that really happened (the census-of-zeros, on the native action
  now, not only the `/history` calendar bucket).
- **A single process id filters correctly** in EITHER `Select Process` or `Process Template
  Id`. The Result rows carry `{Id, Status, UpdatedOn}` **only - no `parentId`/title**, so you
  cannot tell processes apart per-row; the *filter value* is the only scoping.
- ⚠ **A LIST value in the process filter FAULTS at runtime.** A two-element id list
  (`[pidA, pidB]`) in either param validates and `put-projects` fine, but the run returns
  `griTotal = null` / 0 rows (a fault, not "0 matches") - tested with both processes freshly
  run, so not a window effect. The friendly builder DSL additionally rejects a list literal at
  the config-schema layer and a variable binding at back-end validation.
- ⚠ **An omitted / null filter returns 0 - NOT the whole workspace.** The action doc's "if
  this list is null or empty … the entire workspace" did not reproduce for an omitted filter.
- **Therefore: to show N processes' histories, do N single-id reads and union them** - not one
  list value, not the null=whole-workspace shortcut. (Bounded residual: the designer's own
  multi-select picker may store a Value shape the action accepts that a bare id-list does not;
  untested.) Reading a past run's OUTPUT *values* back works - via `/status` `defaultValue`
  and `/output` `result.variable[<name>]`, not gated by `isArchived` (E-164 F-1310).

## Capturing a run's output - capture it LIVE, don't count on reading it back

- ⚠ **`run-process` (POST /api/Projects/{id}/run) is fire-and-forget: it returns only
  `{instanceId}` and launches asynchronously.** To get the run's output in one call pass
  **`--synchronous`** (`run-process --id … --synchronous --timeout N`) - it polls to a terminal
  status and returns `{instanceId, status, variable{<name>: <value>}, error}`. Without it you get
  the id and nothing else (plus a `next` hint beside `result` that says so). `run-process-with-file` already publishes → uploads → launches →
  **polls** → returns that same output shape, so it needs no flag.
- ⚠ **A caller that shells out per call waits by accident; one that calls in-process does not.**
  The asynchrony above is survivable through a CLI because launching a fresh subprocess for the
  next call takes seconds, which happens to cover a short run. Move the same sequence into one
  process - import the client, launch, read the output - and the read lands before the flow
  finishes. The variables come back unset, which is indistinguishable from a flow that returned
  nothing, so EVERY assertion fails at once on a healthy workspace and the fault looks like the
  system rather than the caller. **The tell is breadth:** one broken guard fails one check,
  while an unwaited run fails everything that reads an answer. Wait for a terminal status (or
  run synchronously) before reading, and do not treat a working CLI script as proof that the
  sequence is safe in-process.
- ⚠ **A finished instance's output can be UNREADABLE afterwards, so capture at run time.**
  Measured 01/09/2026 on finished scratch instances (status 50, minutes old): `/status`
  (`get-instance-status`) returned **HTTP 400 / statusCode 450 "Database requested information not
  found"** *even with `flowTemplateId` supplied*, and `/output` (`get-instance-output`) returned
  **HTTP 500 wrapping 403** (it is the deprecated path). This does **not** contradict E-164's
  "past-run values readable via `/status` `defaultValue`" as a rule - that was measured on a
  deployed card, likely inside its retention/live window - but it shows the read-back is **not
  guaranteed** for an arbitrary finished instance (retention policy, elapsed window, or workspace
  tier can take it away). **The reliable pattern: capture the output synchronously as the run
  finishes** (`--synchronous` / `run-process-with-file`); treat a later `/status` read-back as a
  best-effort bonus, not the capture path. The list-instances row (identity + `status` + timing) is
  always there to prove a run landed; the run's *values* are not.

## Only FORM-launched instances are LISTED; API-launched ones are only COUNTED

> ⚠⚠ **CONTRADICTED 2026-09-16 - re-measure before relying on this section.** Runs launched
> through `POST /api/Projects/{id}/run` (synchronous and asynchronous) and through an anonymous
> webhook launch WERE listed: they appeared in `…/instances` first and then in `…/history`
> within minutes, in three workspaces, with and without recording enabled. The rows move
> between tiers on a timer, so a list read a few minutes after a run can show nothing in
> `/instances` while `/history` holds the run. The most likely explanation of the reading
> below is that tier move, not a route-dependent listing rule; that explanation is inferred,
> not measured. Always read `/instances` AND `/history` before concluding a run is unlisted.

Verified live on one flow, both ways, same day:

| launch route | `…/instances/count` | `…/instances` (list) | `Get Recent Instances` |
|---|---|---|---|
| process API (`/api/Projects/{id}/run`, publish→launch) | 41 | `totalItemCount: 0`, `pageItems: []` | `[]` |
| form API (`/api/FormProcess/…` - what a browser does) | +1 | the run, with `formName` populated | the run |

The listed row carries `formName`, `actionsConsumed`, `timeConsumed` and the submitter's
name - fields an API launch has no value for. That is the tell: the history list is a record
of **form submissions**, not of flow executions.

**Consequences.**

- A run-history view tested only through the process API reads as permanently empty, and the
  natural conclusion - "the history flow is broken" - is wrong. Nothing is broken; the query
  is correct and the store genuinely holds no listable rows yet.
- `Get Recent Instances` returning `[]` while `Count Recent Instances` returns a positive
  number is not a contradiction and not a bug. Count and list are answering different
  questions.
- **Acceptance for any card shipping a run-history view must include one submission through
  `run-form-with-files`.** Without it the view cannot be distinguished from a broken one, and
  a mockup render will fill the gap in review - which is exactly how a fabricated "-LIVE"
  view gets shipped.

Generalises: where a platform exposes both a machine route and a UI route to the same
action, the audit trail may only record the UI route. Test the route the user will take.

## The three response shapes, measured field-by-field (10/09/2026)

Measured against a scratch workspace on Main-PROD. Field NAMES only; no values recorded.
These are the shapes anything that pre-fills a diagnostic bundle from the product has to bind to.

**Envelope:** `GET /api/Projects/instances/{id}/status` returns `{"result": {"instance": {…}}}`.

**`instance` - 33 fields:** `actions, actionsConsumed, active, canvasData, createdBy, createdById,
createdOn, currentActionId, customResponse, dataRetention, debugMode, description, firstName, formName,
id, isNotification, isValid, lastName, parentFlow, parentId, scheduleName, status, timeConsumed,
timeout, title, updatedBy, updatedById, updatedOn, variables, webhookName, webhooks, workspaceId,
workspaceName`.

**`instance.actions[]` - 19 fields:** `actionName, actionTemplateName, breakPoint, category, customData,
errorMessage, events, flowId, id, isDisabled, isTestable, parameters, parentId, ports, status,
templateId, testValues, variableErrorId`.
→ **The error lives on the ACTION, not on the instance.** Select failed actions as those whose
`errorMessage` is non-empty; `variableErrorId` names the error-port variable. `currentActionId` on the
instance points at the action in flight.

**`instance.variables[]` - 9 fields:** `contextId, dataType, defaultValue, id, isError, isList,
isRequired, name, type`. **No `value` field**, confirming that a historical read yields the variable
SCHEMA and not runtime values. Values need the `Get Instance Outputs` native action or a synchronous run.
`type` takes 10 INPUT / 20 PROCESS / 30 OUTPUT / 40 SYSTEM / 50 AUTO (50 added in v3.0.0, 2026-10:
engine-written, value in `defaultValue`, always returned, survives retention cleanup; see the
Traps section above). **Measured live in prod:** on 2026-10-21 the engine already created these variables with the new readable names (`Call_Subprocess_InstanceId`, `Call_Subprocess_ChildInstanceId` holding the child's id, `Call_Subprocess_ChildInstanceIdList`) but typed them 20 (PROCESS), because the Call Subprocess template still served those settings as `ignore`. From 2026-10-22 the template serves `auto` and new runs type `Call_Subprocess_ChildInstanceId` and `Call_Subprocess_ChildInstanceIdList` as **50 (AUTO)**, holding the child's id; `Call_Subprocess_InstanceId` stays 20 because its setting is still `ignore`. Instances started before the fix keep type 20, so a reader that must cover older history should match by NAME, not by `type == 50`. Survival through data-retention cleanup is not verified yet.

**`/history` row - 26 fields:** as listed earlier in this note, plus confirmed presence of
**`currentActionId` and `workspaceId` on the row itself**, so a sweep can shortlist candidates without a
per-instance `/status` call. The outcome is still not on the row.

### ⚠ There is no version anywhere on either object

`instance` has no version-shaped key, and `GET /api/Projects/{id}` returns `{result:{flow:{…}}}` whose 27
keys contain none either. `updatedOn` / `updatedBy` / `updatedById` record **that** a flow was edited and
**by whom**, never **what** changed: no endpoint returns a diff, a revision or a change log.

Generalises: **a record that carries an "updated" timestamp and an author is not a version history, and
treating it as one turns "what changed?" into an unanswerable question at exactly the moment it is
asked.** Any workflow whose next step depends on the previous definition must capture that definition
itself at the time it runs, because the platform will not reconstruct it afterwards.

## Moves to history copy first (Process-History v3.1.0, 2026-10-27)

A move to history now writes everything to history before it deletes the live copy (the variable
list last). A step that cannot read its data stops the move for a retry instead of archiving the
instance with missing variables, values or actions, so such an instance stays under `/instances`
longer; it is still force-moved after 7 days. A failed lookup of the workspace's retention setting
now stops the move too, instead of being read as "no setting".

## The output call does NOT carry every variable a flow used - assert on the answer, not the internals

`get-instance-output` returns a subset of a flow's variables. Internal working variables - the
HTTP status a call came back with, an intermediate verdict string, a row count a guard computed -
can come back absent, indistinguishable from "the node never ran".

**Why it matters.** This is a trap for exactly the test you most want to write. Checking that a
guard actually executed by asserting its status variable is non-empty tests whether the OUTPUT
CALL carries that variable, not whether the guard ran; the assertion fails on working code and
suggests the guard is being skipped. That misreading is especially easy right after fixing a bug
whose signature WAS a skipped guard.

**How to apply:**

* assert on what the caller can see: the result object the flow is built to return, and the
  message a person would read. A guard that ran is proved by the specific refusal only that
  guard can produce, not by its internal counter
* an error variable a node is explicitly wired to IS returned, so it is safe to assert on - check
  `variableErrorId` on the action to know whether one exists. A node with no error variable has
  nowhere to report, so its throw is invisible to the caller (see the node-code notes)
* when a variable comes back absent, confirm which it is before concluding anything: a run whose
  observable answer is correct had the branch run, whatever the internals show
