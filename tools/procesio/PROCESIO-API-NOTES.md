# PROCESIO API - behaviors learned (not in Swagger)

Live-validated facts that the Swagger doesn't make obvious. Auth itself is in
[PROCESIO-AUTH-NOTES.md](PROCESIO-AUTH-NOTES.md); this file is everything else.
Append here as we learn more (CLAUDE.md Hard rule 6).

## DTO casing - live API is camelCase, exports are PascalCase (⚠ bites parsers)

The **live Web-API returns camelCase** (`flow.actions[].actionTemplateName`,
`parameters[].value`, `customData.configuration`, `title`, `isValid`), while the
offline **`.procesio` export bundles use PascalCase** (`Actions`, `Parameters`,
`Value`, `CustomData`, `Title`). Same DTOs, different case. Code that consumes
BOTH (e.g. the agent reads live processes; goldens/tests read exports) must access
keys **case-insensitively** - verified live 2026-06-25, after the agent's `audit`
first returned 0 actions on a live process because it only looked for `Actions`.
(`agents/procesio/audit.py:ci()` is the shared case-insensitive getter.)

## Workspace scoping (both auth modes)

- A request is scoped to a workspace by the **`workspaceid` request header** (the
  workspace GUID). API keys: required for workspace-scoped keys. Userpass cookie
  session: optional, sets the *active* workspace (defaults otherwise). Same header
  for both. *(The tool's userpass mode does not yet expose `--workspace-id`.)*
- **Prefer userpass for owner/admin and cross-workspace reads** - wider access.

## Workspaces

- `GET /api/Workspaces` (plural) - all workspaces the caller can see, **active
  only**. Items: `{type, licenseType, hasAccess, workspace (=name), id, parentId}`.
  Derive a master's children by filtering `parentId == <masterId>`.
- `GET /api/Workspace/{parentId}/subworkspaces` - **all** children of a master,
  **including soft-deleted ones**. Items: `{userCount, workspaceState, createdOn,
  canExceedPaidTime, workspace (=name), id, parentId}`. Requires owner/admin
  context - **API keys get 401, use userpass**. To match the UI, filter
  `workspaceState == "active"` (deleted ones carry `workspaceState: "removed"`,
  `userCount: 0`). Detail: `GET /api/Workspace/{parentId}/subworkspaces/{id}`.
- `GET /api/Workspace` (singular) has **no GET** - don't use it for listing.
- ⚠ **`hasAccess: false` on a `Master` row = you can see its sub-workspaces but cannot act AT
  master scope.** Measured (2026-10, userpass session): with the `workspaceid` header set to such a
  master, `GET /api/Workspace/{parentId}/subworkspaces`, `GET /api/UserPermissions/usertypes` and
  `POST /api/Workspace` all answer **401 `Unauthorized`**. The gateway refuses before any domain
  logic, so nothing lands (read-back of `GET /api/Workspaces` unchanged). Without the header the
  subworkspaces read answers **403**. So a sub-workspace CANNOT be created under that master from
  this account: check the flag before planning a create, and ask a master admin instead of
  retrying the API.

## Processes (a.k.a. Flows / Projects)

- List: `GET /api/Projects` → envelope `{totalItemCount, pageNumber,
  pageItemCount, pageItems}` (params `pageNumber`, `pageItemCount`, `searchName`).
- **The display name is in `title`, NOT `name`** - `name` is null in the list.
  Item keys: `id, parentId, status, title, description, isValid, active, timeout,
  currentActionId, debugMode, isNotification, workspaceId, created*/updated*`.
- **A process/form/pack carries NO structured classification field** - no category,
  tag, folder, or jurisdiction. A process has only free-text `title` + `description`;
  a form has `name` + `browserTitle`; a `.procesio` pack's top keys are
  `DataTypes/Credentials/Webhooks/DocumentTemplates/Flows/Forms/TimeStamp`. The
  `category` that exists is an action-node CANVAS attribute (`"category":"cat1"` inside
  `actions[]`), and a form element's `category`/`group` are DESIGNER-PALETTE groupings - 
  neither classifies the process. So any business/jurisdiction classification (e.g. a
  Process-Library card's country) must ride in the `title` or `description`, not a field;
  a naming convention is the only filter available.
- Run: `POST /api/Projects/{id}/run` body `{"payload":{}, "connectionid":null}`.
- **An action's canvas label lives in TWO fields and both must be written together:**
  the DTO's `ActionName` and `CustomData.name`. The designer renders
  `CustomData.name`; list/inspect surfaces read `ActionName` - write only one and the
  two views disagree about what a node is called. `rename-actions` sets both.
- **Action labels are cosmetic - every reference is by id**, so renaming can never
  break wiring: ports use `SourceId`/`DestinationId`, a Decisional case points at
  `actionid`, and a parameter binds `variableId`. Nothing resolves an action by name.
- A newly built flow arrives with every node carrying its template's default label
  (`Node`, `Call API`, `Decisional`). A canvas of a dozen identical `Node` boxes is
  unreadable - each one has to be opened to find out what it does. Rename in bulk
  (`rename-actions --map`) as the last step of building a process, not as polish.

## Data models, documents, forms

- **Data models** = `DataTypes`. `GET /api/DataTypes` with
  `includeProcesioEntries=false&includeExternalEntries=true` → the workspace's
  custom data models only (`{name, id, ...}`).
- **Private inner models cannot be read on their own** (measured 2026-10-29). "Create from
  JSON" turns each nested object or list of objects in the sample into a PRIVATE model inside
  the parent. `GET /api/DataTypes/{innerId}` answers 400 `"Requested data type not found!"`
  (statusCode 350); the parent's GET carries the inner attributes inline under the attribute,
  so read them from there (the process builder does, for `{var, path}` bindings).
- **Private vs public, as the UI behaves now** (2026-10-29): a private model shows a globe icon
  "Make public" on its row in the parent; an attribute typed with a public model shows a
  `public` badge. A private model is NOT offered as an attribute type in other models (only
  public ones are), but the process variable Type list DOES offer it, under its own "Private
  Data models" tab (the v2.0.0 release notes say it would not). Adding an attribute to a public
  model shows up at once inside every model that uses it.
- **Type mapping, as the designer checks it** (2026-10-29): an Integer variable in a Float
  field is flagged "Error: data type mismatch" (red field, listed by Validate), although the
  "Working with Data Types" docs page says Integer to Float is allowed. Any primitive into a
  String field runs (a Float attribute concatenated into text). The variable picker greys out
  the attributes inside a list when the field holds one value.
- **Deleting a model a process still uses is NOT refused** (measured 2026-10-29): `DELETE
  /api/DataTypes/{id}` returned success while a process input variable was typed with that
  model. Reset scripts must restore the process first, then delete the model. A second DELETE
  of a model already gone answers HTTP 500 "An unexpected error occurred." (statusCode 100).
- **Documents (document designer)** = `DocumentTemplate`. List
  `GET /api/DocumentTemplate` (scoped by `workspaceid`).
- **Document actions, as they behave at v3.0.0** (measured 2026-10-29, real runs):
  - `Generate Document`: `Save document as` offers PDF or HTML only (no Word); `File Name` gets the
    extension added (`Quote` -> `Quote.pdf`). `Map Document Data` opens with one row per template
    variable; a list variable maps from an attribute path (`{var: quote, path: [lines]}`) as one
    binding, and the table repeats per item. The UI shows a data-model template variable as ONE row
    (the docs page says it expands into attribute rows).
  - The Dynamic Table with Data Model orders its columns ALPHABETICALLY by attribute name, not in
    model order. Name attributes so that order reads well (description, quantity, unitPrice).
  - `Word Mail Merge`: `Word File` (file in, a .docx with MERGEFIELD fields; `w:fldSimple` fields
    work), `Word Mail Parameters` (map-parameters: merge field NAME -> value or variable; the
    process builder takes `{"map": {name: binding}}`), `Make Document PDF` (checkbox: on returns
    `<input name>.pdf`, off returns the filled `.docx` under the input's name), `Completed Word File`.
  - `DOCX To HTML` returns a full HTML page (PowerTools for Open XML, class-based `<style>`);
    `HTML To PDF` renders it and adds `.pdf` to its `File Name`. There is no DOCX To PDF action:
    use Make Document PDF or DOCX To HTML + HTML To PDF.
- **A data-model variable's default must be stored as a JSON STRING.** Written as a JSON object
  (what `process-create` does with a dict `default`), API runs accept it, but the designer's Run
  dialog shows `[object Object]` and refuses it with "Not a valid JSON". Store
  `json.dumps(sample)` as `defaultValue` when the process will be run from the UI.
- **Forms** = `FormTemplate`. `GET /api/FormTemplate` (scoped by `workspaceid`);
  `status`: `1` = active/published, `0` = draft. Also `GET /api/FormTemplate/all/basic`.

## Export / Import - the `.procesio` bundle (Transport)

- `POST /api/Transport/export-entities` - **requires `Workspace.Admin`** (use
  userpass). Scope to the source WS via `workspaceid`. Body:
  ```json
  { "dataModelIds": [], "flowIds": [], "credentialIds": [], "webhookIds": [],
    "documentIds": [], "formIds": [], "exportSensitiveData": false }
  ```
  `flowIds` = process IDs. `exportSensitiveData=false` excludes credential secrets.
- Response: `200`, `Content-Type: application/octet-stream`,
  `Content-Disposition: attachment; filename="ExportedEntities-<MM/DD/YYYY HH:MM:SS>.procesio"`.
  The body **is** the `.procesio` file - a JSON bundle with top keys:
  `DataTypes, Credentials, Webhooks, DocumentTemplates, Flows, Forms, TimeStamp`.
  Each entity carries a **stringified** `Data` field (escaped JSON).
- `GET /api/Transport/export` and `POST /api/Transport/import` also require
  `Workspace.Admin`.
- Verified 2026-06-23: exported lazarusDM + 2 flows + 1 document, no credentials,
  from WS "MD test 4 support" (`4159b568-…`) → 92,868-byte bundle, sections matched.
- ⚠⚠ **SUPERSEDED (withdrawn 2026-08-24, re-measured working 2026-08-29 and
  2026-09-16): the API import WORKS across workspaces** once the request carries the
  `importedData` part and the seven boolean headers - see "Data Stores in an export
  pack" and "Multi-tenancy on one master" below. The paragraph that follows is kept
  as history only; do not route imports through the UI on its strength.
- ~~⚠ **`POST /api/Transport/import` is REFUSED with `HTTP 403 "workspace
  migration"`** for a same-account cross-workspace relocation (measured
  2026-08-12, reproduced into scratch; and again in a later card audit
  2026-08-28).~~ It reportedly succeeds in the **designer UI**, not over the API.
  **So the only API route that relocates a component is `process-create`
  (`POST /api/Projects`), and it carries the PROCESS ALONE** - no form, store,
  webhook or credential. Consequence for shipping a Process-Library card/pack:
  the pack is **not API-installable**; a form-bearing card must be imported
  through the designer. **Ids are preserved on import** (a process/form id does
  not identify a single artefact across workspaces). Whether import honours a
  form's `IsPrivate` flag is **unestablished** (no successful API import exists to
  read back), and forms are **born public** - so a shipped form must be verified
  private before first use.

## Validation oracles (use before committing a create/edit)

`POST /api/Projects/validate`, `POST /api/Credentials/test`,
`POST /api/Actions/test` - PROCESIO's own validators; cheapest place to catch a
bad DTO. (Used by the DTO sub-tools and by the **procesio agent** `verify` gate - 
see DTO-SUBTOOLS-NOTE.md and `agents/procesio/`.)

- **`/api/Projects/validate` body = the BARE flow object** (exactly the object you
  get back under `result.flow` from `GET /api/Projects/{id}`). Verified live
  2026-06-25. Wrapping it (`{"flow": …}` or `{"project": …}`) returns **HTTP 500
  "Value cannot be null. (Parameter 'source')"** - don't wrap.
- **A valid process returns 2xx; an INVALID one returns HTTP 400** whose body is
  `{"body": [ {statusCode, value, target}, … ]}` - the validation messages, NOT a
  request error. Seen: `390 "Action has too few input ports."`, `391 "Action has
  too few output ports."`. So a 400 here is a *result*, not a transport failure - 
  parse `details.body.body` for the messages (the agent's verify does this).
- ⚠ **`statusCode 147 "A variable with the same id already exists."` - variable ids are
  CASE-INSENSITIVE.** Two variables whose names differ only by case (e.g. a File input
  `SourceFile` beside a json var `sourceFile`) derive the **same** id and the build is
  rejected at BE validation with 147 (twice, once per colliding name). The compact-config
  builder does not catch it (the names are distinct strings); the platform does, on validate.
  Give every variable a name that is distinct **ignoring case** - not just distinct as a
  string. (Seen CARDS B-027, building a File-intake front end.)

## Authoritative DTO source

`tools/procesio/docs_info/` is the **source-of-truth** for every DTO (extracted
from the BE microservice repos, API v1.19 - 297 endpoints with full field lists +
enums). Prefer it over `data/endpoints.json` (Swagger index, no bodies). The 12
`.procesio` bundles in `docs_info/Exports/` are **live production resources** - 
the golden saved-DTO shapes the builders merge onto (Flows/DataTypes/Credentials/
Forms each carry an internal stringified `Data`/`CanvasData`). Webhooks live
embedded in Flows (`Flows[].Webhooks[]`), not as a standalone export section.
`docs_info/Procesio Platform Actions.json` = `{"actions":[213]}`, each with
`actionId` + `configuration[tabs].settings[properties]` - the golden source for
action-node building.

## Action-node building - worked examples

- **Send Email (SMTP) with attachment + dynamic recipient** - 
  [PROCESIO-SEND-EMAIL-NOTES.md](PROCESIO-SEND-EMAIL-NOTES.md): the
  `Parameters[]` variable-binding pattern (`{TabPropertyId, Variable[], Value}`
  with `<%N%>` placeholders), the full Send Email TabPropertyId map, File-typed
  attachment binding, comma-joined String recipient, built-in dataTypeIds, and a
  verbatim real-flow example. The pattern (`Parameters[]` + `<%N%>`) generalizes
  to any action node.

## Auth & client gotchas (verified 2026-06-24)

- **`x-version: 1.19` header** - the client now sends it on every call
  (`config.api_version`, overridable via `PROCESIO_API_VERSION`). NOT strictly
  required in prod (the gateway assumes the default when omitted - verified live),
  but the docs recommend pinning it; harmless and future-proof.
- **Access cookie is a ~30 min JWT.** `auth.login` now records the real expiry
  from the JWT `exp` claim (the `x-session-expires-at` header is the *refresh*
  expiry ~24h, not the access one). `_is_fresh` distrusts an unknown/None expiry
  and re-logins. The userpass session works for ALL gateway routes (DataTypes/
  Projects/Actions/…), not just `/api/Workspaces` - earlier "401 only on gateway
  routes" was the path-mangling bug below, not an auth limitation.
- **requests cookie-jar contamination** - the client clears the Session jar
  before each send (`_clear_jar`) so only the explicit `Cookie` header is sent;
  otherwise a stale jar `__Host-procesio.access` collides with the fresh one.
- **⚠ Git Bash MSYS path mangling (TESTING artifact, not a tool bug).** Passing
  `--path /api/DataTypes` through the **Bash tool** rewrites the leading-slash arg
  to `/C:/Program Files/Git/api/DataTypes`, which 401s. Prefix Bash commands with
  `MSYS_NO_PATHCONV=1` (or call from PowerShell, or drive the client in-process
  via Python). From PowerShell the path is fine. This wasted hours once - don't
  re-debug it as "auth".

---

## Session findings 2026-06-25 (AAT_ end-to-end v2 - live-verified)

### Download a flow-instance file - `GET /api/File/download` (HAR-verified)
The file identifiers are **HEADERS, not query params** (a query-only call returns NRE
"Object reference not set"; changed in v3.0.0, 2026-10: an unhandled 500 no longer carries the
exception text, the body is now the generic
`[{"statusCode":100,"value":"An unexpected error occurred.","target":null}]`, so expect that
body as the symptom). Query: `?isArchived=false`. Headers (+ normal auth):
`uploadFilePath` (the file DTO `path`, e.g.
`flow/flow-<flowId>/flow-instance-<instanceId>/variable-<varId>/<fileId>`),
`variableId`, `instanceId`, `flowTemplateId`, `workspaceId`. Returns raw bytes
(`content-disposition: attachment; filename=...`). Confirmed against the browser HAR
"download file from instance". **Shipped** as the `file-download` action (`tools/procesio/handlers/files.py`; `--from-run` derives the ids from a run-process result).

**The three ids are required, not optional (verified 2026-12-06).** `uploadFilePath` alone answers
**400** with `[{"statusCode":502,"value":"Invalid request due to missing or incorrect resource
parameters.","target":"Unauthorized"}]`; the same path plus `flowTemplateId`, `instanceId` and
`variableId` returns the bytes. A File value stored in a data store (as a process wrote it) usually
carries only `id`, `hash`, `name`, `path`, `size`, `mimeType`, so a page or tool that downloads it must
parse the ids out of the path (`^flow/flow-<flowTemplateId>/flow-instance-<instanceId>/variable-<variableId>/`)
before calling. Seen as a "Download failed (400)" on a form page that passed the stored value straight
through. Instance files also follow the process's data retention, so keep the bytes elsewhere (for
example base64 in a store) when a document must stay downloadable for months.

### `Call API` -> a TYPED model output = the way to feed a typed list
A `Call API` whose **Response Body** targets a variable typed as a **data model**
DESERIALIZES the JSON into it by **`jsonProperty`**, INCLUDING `List<itemModel>`:
Google `items[]` -> `AAT_GoogleResponse.items : list<AAT_SearchHit>` = 6 populated rows, live.
This is the ONLY way to feed a typed repeating-table list from DYNAMIC data - the **Javascript**
scripting action canNOT output a typed list. Inlining the SAME item model into two parents
(`AAT_SearchReport.hits` and `AAT_GoogleResponse.items`) yields the SAME child attr ids
(shared, not copied) -> any `list<item>` binds to a document's repeating table built on it.

### Scripting actions - output WRAPPING DIFFERS by action
The catalog has distinct scripting actions: **Javascript**, **Node**, **Python**.
- **Javascript** (`setOutput(v)`): the output variable receives **`{ result: v }`** - a
  WRAPPER. Mapping a primitive to a string var stringifies the whole `{result:...}`. To get
  clean values either (a) feed a typed ENVELOPE model `{ result: { ...fields } }` and docMap
  each field `path:[resultAttrId, fieldAttrId]`, or (b) use **Node**.
- **Node** (NodeJS): returns the script's result **RAW - no wrapper** (confirmed with the PROCESIO team).
  A Node script returning `{ searchTerm, generatedOn, ... }` maps straight onto a flat typed
  model, no `result` envelope needed. **Prefer Node when you need clean / typed scalar output.**
- **NEVER feed a Javascript-action output var DOWNSTREAM as a scalar** (e.g. a Call API query
  param): the `{result:...}` wrapper leaks - a JS-computed `searchTerm` made
  `q = "{ 'result': 'Example Company' }"` -> empty search -> empty table + leaked cells.
  Drive downstream actions (the search query, the file name) from the ORIGINAL inputs.
- **A DECISIONAL CANNOT ROUTE ON A JAVASCRIPT OUTPUT, AND IT FAILS SILENTLY.** A Decisional
  condition `jsOut == 'REFUSE'` compares the whole wrapper `{result:'REFUSE'}` to the string and
  is always false, so the Decisional **falls through to its DEFAULT branch** - no error, the
  wrong branch just runs (measured: a scanned-PDF guard whose Javascript verdict was `REFUSE`
  was silently routed to PROCEED). A Decisional cannot read the `.result` field either (it
  resolves attributes to a Data Model GUID). **Fix = lift-then-decide:** put a **Node** action
  between the Javascript node and the Decisional that returns the bare scalar
  (`return v && v.result !== undefined ? v.result : v;`), and route the Decisional on the Node's
  bare `Single Result`. (Same family as the downstream-scalar leak above, but SILENT because a
  Decisional emits no type error.)

### `Generate Document` has an "HTML string" OUTPUT
Its configuration includes `"HTML string"` (`id 79c77296-37a6-43d7-b002-ba346860b6f1`,
`type=datatype`, **direction=3 / OUTPUT**) alongside `"Document Output"` (file). So a
document template can render to an HTML STRING variable - e.g. to feed a `Send Email` Body
from a document template (requirement-2.3 path), not only to a PDF/DOCX file.

### Process builder global `<%N%>` indexing is correct across an action's params
For a multi-param action (Send Email To/Subject/Body/Map attachment) the builder assigns a
GLOBAL `<%N%>` counter and remaps each templated Value to it (To `<%0%>`, Subject `<%1%> <%2%>`,
Body `<%3%> <%4%>`, attachment `<%5%>`) with matching `Variable[].id`. Verified aligned - 
adding a `To` variable does NOT misalign later params (the rendered Subject was correct live).

## Scheduler (/api/Schedules)

Curated actions live in `handlers/schedules.py` (list/get/create/update/delete a
schedule, enable/disable, get/set notifications, list a project's schedules). All
verified live 2026-06-29 against the `account` (userpass) profile. The
create/update **body shape is NOT in our Swagger index** - captured here so the
next session doesn't re-derive it.

### Endpoints + methods (tag Schedules; permission in parens)
- `GET  /api/Schedules` - list. Supports `pageNumber` / `pageItemCount` /
  `searchName` query params. (Schedule.Read)
- `GET  /api/Schedules/{scheduleId}` - get one (rich read DTO). (Schedule.Read)
  ⚠ Only this read links a schedule to its process (`targetProcess`). The list row carries
  `processName` (the title, not unique) and no process id, so "which schedules start process X"
  is: page the list, keep the rows whose `processName` is X's title, read each, compare
  `targetProcess` (`process-callers` does this; checked live 2026-11-30).
- `POST /api/Schedules` - create (body). (Schedule.Write)
- `PUT  /api/Schedules` - update (body, includes `id`). (Schedule.Update)
- `DELETE /api/Schedules/{scheduleId}` - delete; returns a plain string
  `"Deleted schedule with id <guid>"`. (Schedule.Delete)
- `PATCH /api/Schedules/{scheduleId}/status?enable=true|false` - enable/disable.
  ⚠ The query flag is **`enable`** (NOT `active`); our `set-schedule-status`
  exposes `--active true|false` and maps it to `enable`. Returns an empty 2xx body
  (the client surfaces `{"raw_text": ""}`). (Schedule.Update)
- `GET  /api/Schedules/notifications/{scheduleId}` - notification config + a copy
  of `recurrence`/`scheduleName`/`scheduleStatus`. (Schedule.Read)
- `POST /api/Schedules/notifications` - set notifications (body). (Schedule.Update)
- `GET  /api/Projects/{id}/restricted/schedules` - returns the **flow detail**
  (variables[], title, active), i.e. the target process whose `variables` feed a
  schedule's `processInputs`. (Schedule.Read)

### Create / update body shape (live-captured, camelCase)
```json
{
  "name": "string",
  "description": "string",
  "status": false,                      // see gotcha: ignored on create
  "targetProcess": "<process/flow guid>",
  "processInputs": [],                  // input-variable values for the run; [] = none
  "notification": {
    "emailList": "a@example.com",             // comma/semicolon-separated string, NOT a list
    "isEnabled": false,
    "onSuccess": true,
    "onFail": true
  },
  "recurrence": {
    "info": "every 5th of every month", // human label
    "every": 0,
    "onDay": 5,
    "onThe": [2, 1],                    // [ordinal, weekday] enums; [] when isOnThe=false
    "endDate": "2022-04-19T15:30:00Z",
    "isOnThe": false,
    "isEndDate": false,
    "startDate": "2026-07-01T06:00:00Z",
    "recurrence": 6,                    // recurrence-TYPE enum (see below)
    "isWeekendExcluded": false
  }
}
```
**`recurrence.timeZone` on calendar recurrences (changed in v3.0.0, 2026-10).** The block
above may also carry `timeZone` (an IANA id such as `"Europe/Bucharest"`). It now applies to
DAILY (4), WEEKLY (5), MONTHLY (6) and YEARLY (7), not only CRON (8): weekday, weekend
exclusion, day-of-month and time-of-day rules run on that zone's local clock, while
`startDate`, `endDate` and the computed next run stay UTC. A missing zone means UTC, so older
schedules behave as before. A zone id the server cannot resolve fails the recurrence (it is
validated on every recurrence type). A time inside a DST gap moves forward; an ambiguous time
resolves to standard time. The FE now always sends its browser zone on classic recurrences
(it used to delete the key), so a UI-created schedule carries one. The tool's
`create-schedule` / `update-schedule --timezone` sets the zone on daily..yearly too, and
refuses it (usage error) on ONCE / MINUTES / HOURS, where it has no effect.

The GET-by-id read DTO returns this same nested shape **plus** read-only fields
(`id`, `status`, `firstName`/`lastName`, `workspaceId`, `createdBy`/`createdOn`,
`updatedBy`/`updatedOn`). For **update** (`PUT`), include the schedule `id` in the
body.

### Gotchas (live-verified 2026-06-29)
- **The write body must mirror the read DTO closely.** A hand-simplified daily
  payload (`recurrence.every:1, recurrence:1, onThe:[]`) returned HTTP 400
  `{"statusCode":502,"value":"Invalid request due to missing or incorrect resource
  parameters.","target":"schedules"}`. Cloning the existing schedule's exact
  `recurrence` block (monthly, `recurrence:6, onDay:5, onThe:[2,1]`) was accepted.
  When in doubt, GET an existing schedule and adapt its shape rather than build
  from scratch. The numeric `recurrence` enum values are not documented in our
  index - `6` is the monthly/"every Nth of every month" type seen live; other
  values (daily/weekly/etc.) need to be discovered from a real example or the live
  scheduler UI before relying on them.
- **`status:false` is ignored on create.** POST with `status:false` returned a
  schedule with `status:true` (created active). To create-then-disable, follow the
  create with `set-schedule-status --active false` (verified: status flipped
  true→false). So a "disabled test schedule" is a two-step: create, then patch.
- **`notification.emailList` is a single string**, not an array (e.g.
  `"a@example.com,c@example.org"`).
- **DELETE returns a bare string**, not JSON - the curated action wraps it as
  `{"result": "Deleted schedule with id <guid>"}`.
- Round-trip proven live: create (id `9cbe…`) → get → set-status false → get
  (status=false) → delete → list confirms cleanup. No residue left.

### Notification EMAIL - what it carries, and what fires OnFail (measured live)

`NotificationDto` at `POST /api/Projects/notifications` (process) and
`POST /api/Schedules/notifications` (schedule) is `{Id, EmailList, IsEnabled,
OnSuccess, OnFail}`. ⚠ **`IsEnabled` defaults FALSE** - set it true or nothing sends.
`EmailList` is a single comma/semicolon-separated string (not an array). `Id` = the
process-template (flow) id / schedule id. Binding is case-insensitive (camelCase and
PascalCase both bind). Remove a process notification by **deleting the process** - the
GET-back (`/api/Projects/notifications/{flowId}`) then returns HTTP 400; there is no
`DELETE …/notifications` endpoint.

**What the email contains - IDS ONLY (measured):** the platform sends an HTML mail
**From a PROCESIO-owned sender address (via SendGrid, DKIM/SPF/DMARC pass)** carrying
**ids + names + a deep-link and nothing else** - process name, submitter display name,
start/end/duration, **instance id**, **workspace id**, **workspace name**, the
process-template id (inside the link), and a `procesio.app/admin/process/.../details/...`
deep-link. ⚠ **It carries NO process variable VALUES and NO error/failure-message
text.** Proven by baking three distinct fabricated markers into (a) an input variable
no node reads, (b) a variable interpolated into the fault message, (c) the `Throw`
Custom Message: all three sat in the failed instance and **all three were absent from
the email**. The DTO has **no content-suppression field**, and none is needed - so the
notification is safe as a failure monitor without leaking payload content.

**What FIRES OnFail - a genuine fault, status 40 (`RUNNING_WITH_ERRORS`):** ⚠⚠ **A
Javascript/Node action `throw` is CAPTURED into that action's output variable and the
instance FINISHES at status 50** (measured: runtime throw → status 50, instance
`error[]` empty, the error object in `out.error`). So a script error - and any
fail-closed script/Decisional path that records its verdict in a variable - does **NOT**
fire OnFail. To end an instance at status 40, use the native **`Throw`** action (its
`Custom Message` param is the error text) or a Data-Store duplicate-key insert
(§`row_key` uniqueness). The mail fires within **~1 s** of the status-40 transition, for
**direct API runs too** (not only scheduled; `scheduleName/webhookName/formName` were
all null). ⚠ Which mailbox actually receives it is governed by the **recipient address**,
not the trigger - verify a test recipient lands in the mailbox you read (a bare external
address may route elsewhere than a same-domain one).

### Node scripting action - list output + MANDATORY Timeout
- `return <value>` at top level returns the value **RAW** (no `{result}` wrapper, unlike the
  Javascript action's `setOutput`). An **array** return binds to the **List Result** output
  (id `60237e88-e95c-c74c-a130-036964e6fc28`); a non-list to **Single Result** (id
  `51b9fcdc-b18b-2a40-a73b-fc04657657bc`). Variables inject as `<%0%>` (same as Javascript).
  Example - build a `list<File>` from a single `File`: Code `return [<%0%>];`, vars `[briefFile]`,
  bind **List Result** → a `list<File>` var. (Code field id `1e6a5523-2091-6c4c-94ac-c7984074673d`.)
- **`Timeout` is REQUIRED and must be > 0** (id `d3e52aab-b9d0-2d42-911e-b0e6de177a57`, number =
  seconds). If unset it defaults to `00:00:00` and the run ERRORS at the Node action:
  `value ('00:00:00') must be greater than '00:00:00'`. Real flows use `60` or `300`.

### Registry resilience (framework)
`registry.get_tool(name)` loads each `tools/*/tool.yaml` until a name match, so ONE broken /
transiently-unreadable sibling manifest used to throw and block EVERY tool (hit live when
`mysql`/`sqlserver` half-built manifests intermittently failed `load_tool` on the FUSE mount
even though `yaml.safe_load` passed). `get_tool` now skips an unloadable SIBLING manifest
(stderr warning) and only re-raises if the broken manifest IS the requested tool.

### Generate Document "HTML string" output - proven + froala wrapper (2026-06-25)
Renders the doc body to HTML with placeholders filled; feeds `Send Email` Body from a document
(AAT_EmailBody → emailHtml → Body ← {var:emailHtml}, status 50 live - requirement 2.3 done).
Gotchas: (a) the output is WRAPPED in a Froala editor shell
(`<html><head><link froala_style.min.css><body><div class='fr-box fr-document'><div class='fr-view'>…</div>`)
 - INLINE styles survive (brand colors/fonts render in email), but the external Froala CSS may
not load in email clients, so style with INLINE css, not `fr-*` classes (changed in v3.0.0,
2026-10: the shell now links the pinned the `froala-editor` package at version 5.5.0 stylesheet instead of `@latest`,
the document CSS is kept as written and `url(data:image/png;base64,...)` is no longer
truncated; the PDF output embeds the Froala 5.5.0 CSS; the inline-CSS advice for email still
holds). (b) Bind doc vars by
NAME in docMap (builder resolves name→id). (c) A Generate Document used ONLY for the HTML string
needs no `Document Output` / `Save document as` / `File Name`.

### Custom actions (connectors) - lifecycle (HAR-verified 2026-06-25)
Shipped as `customaction-upload` / `customaction-delete` / `customaction-list`
(`tools/procesio/handlers/customaction_ops.py`).
- **Upload / install:** `POST /api/actions`, `multipart/form-data`, single field **`package`** =
  the `.nupkg` (Content-Type `application/x-compressed`) + `workspaceid` header →
  `{"id":"<actionId>"}`. Perm `CustomActions.Write`. `client.request_multipart()` leaves
  Content-Type UNSET so `requests` writes the multipart boundary. Live: a 312 KB
  `Procesio.CustomActions.ProcesioWebApi` nupkg installed and returned an id.
- **Delete / uninstall:** `DELETE /api/actions/{id}` (+ `workspaceid`) → 200. Perm `CustomActions.Delete`.
- **List custom:** `GET /api/actions/node?getFullAction=true&isCustom=true` → `{"actions":[...]}`
  (custom only; each has `isProcesioAction:false`). `GET /api/actions` = the FULL catalog
  (built-in + custom). A freshly-uploaded action's `name` is empty until configured in the designer.
- `POST /api/actions/event` calls are in-DESIGNER config (output mappings while editing the
  action), NOT package management - intentionally out of scope for the lifecycle tool.

### AI Decisional action + AI OpenAI Compatible credential (2026-07-01 - 3 exports + live-verified)
- **Action `AI Decisional`** (`actionId 772aac51-…-30001`). Params: Select AI Configuration
  (credential, template `27272727-…-aaaa`), Model (text), Endpoint (select `1`=Chat Completions
  / `2`=Responses), User Prompt (code-editor, `<%var%>`), Timeout, LLM Response (datatype OUTPUT,
  `dataTypeId 0317bfee-…-1221`) + an **Extra AI Configuration side-panel FLATTENED at runtime**
  into Temperature / Top P / Max Output Tokens / Presence Penalty / Frequency Penalty / Seed /
  Store (ids `…30116–30122`). No new Swagger surface - it runs through the normal process endpoints.
- **Bespoke type `ai-decisional-case`** (Cases, `…30124`): RUNTIME Parameter Value =
  `[{id, actionid, condition:<NL string>}]`; DESIGNER config value =
  `[{id, name, target(=actionid), condition, internalId}]` (runtime drops name/internalId, renames
  target→actionid). Default (`…30125`, `decisional-default`) = the target action id; each case + the
  default gets a branch Port (default `Data:{isDefault:"default"}`). In the builder: `_build_decisional`
  handles the AI variant (string condition), `_ai_decisional_cases_config` mirrors the designer shape,
  `_BESPOKE_REQUIRED` guards it; `action_catalog.json` refreshed to include AI Decisional. Config uses
  `branches:[{name?, to, condition}]` + `{to, default:true}`. Tests: `test_process_ai_decisional_branches`,
  `test_ai_decisional_cases_config_designer_shape`.
- **Credential `AI OpenAI Compatible`** is fully handled by the EXISTING credential builder (dynamic
  `/api/Credentials/types`, no code change). Fields: URL, Key, Value(password), Auth Header Prefix,
  Structured Output Mode(select), Supports Tool Choice/Strict Schema(checkbox), Max Tokens Param Name,
  Context Window Tokens, Max Recommended Input Tokens, Method(GET/POST test), Test endpoint. For OpenAI:
  URL `https://api.openai.com/v1`, Key `Authorization`, Prefix `Bearer `, Max Tokens Param Name
  `max_completion_tokens`, test **Method GET + `/v1/models`** (or an empty Test endpoint). The form's own defaults
  (POST, `/models`) fail; see "Test connection" in `PROCESIO-AAT-NOTES.md`.
- **Creating it over the API needs `Structured Output Mode` set explicitly** (e.g. `tools_strict_forced`): the
  template shows that option as the default in the designer, but a `credential-create` config that leaves it out
  is refused with `113 "Required credentials fields should not be empty." target "Structured Output Mode"`.
  **Test connection with the form's defaults is not a reliable signal for this type (2026-10-29, cause found
  2026-12-16):** with a working OpenAI key it answered
  `400 CONNECT_TO_API_ERROR` in the designer (Method GET, endpoint `/models`), and `POST /api/Credentials/test` gave
  `isSuccess false, statusCode 400` for GET and POST alike, while an AI Decisional run with the same credential
  routed correctly. So "not validated" in the list does not mean the credential is broken; prove it with a run.

### Call API: free text in a JSON body, file uploads, and what lands in Response Body (verified 2026-10-29)
- **A string variable inserted into a RAW JSON body is not escaped.** `{"a": <%0%>}` with a text value fails before
  the call with `Error while building input model: The Call Api request body has invalid Json format for RAW type
  value.`; `{"b": "<%0%>"}` is sent, but with the value's raw line breaks and quotes inside the string, so the
  receiver gets invalid JSON. Any user text (a transcript, a form field, an email body) breaks the request this way.
- **An object or data-model variable inserted whole IS serialized as JSON**, with quotes, line breaks and
  backslashes escaped. So to put free text into a JSON request (an LLM chat message), give the text a home in a
  small data model (e.g. `{role, content}`, default `role: "user"`), fill the attribute, and insert the whole
  variable: `"messages": [{"role": "system", "content": "..."}, <%message%>]`.
- **An action output can be bound straight to a data-model attribute** (`{"var": "message", "path": ["content"]}` in
  the builder; the designer shows it as `message.content`), so a Call API's Response Body can fill the attribute with
  no mapping step. A `text/plain` response lands in a string target as the plain string.
- **File upload = `FORM_DATA` body with a `FILE` row**: `{"key": "file", "value": "<%0%>", "type": "FILE"}` bound
  to a File variable, beside `TEXT` rows for the other fields. The request goes out as `multipart/form-data` with
  the file part (checked against an echo service). This is how a process sends audio to a speech-to-text API.
- **An HTTP error answer is still a finished Call API** (also in the error-path notes): with a revoked key, a
  transcription call answered 401 and the action turned green, its error JSON landed in the output, and the run only
  failed at the next AI step. Check `Response Status` when the answer matters.
- **A non-JSON request body: RAW with `format: "xml"`** (verified 2026-11-04 against an echo service). No JSON check
  runs, a string variable used as the whole RAW value goes out unescaped, and the bytes are UTF-8 (umlauts and the euro
  sign intact, `Content-Length` equals the UTF-8 byte count). With no `Content-Type` row it sends `application/xml`.
  `BINARY` bound to a File variable sends the same bytes.
- **Text replies land as they are in a string target**: an `application/xml` reply, a 406 with its body (the action
  stays green), and a chunked text reply with no `Content-Length`. The empty-body case further down is about chunked
  BINARY replies. `Time Out` accepts 60 to 3600; a lower value fails FE and BE validation.

### The DB credential is multi-engine - SQL Server AND MySQL, chosen by a Server Type option (2026-08, PRC-3696)

Long-standing notes and every research grounding said *SQL Server is the only native database*. **That is now
wrong.** MySQL landed natively as a **credential property, not a new action**: the DB credential type - renamed
**`SQL`** in the live catalog (formerly "SQL Server") - now offers a **Server Type** select whose value maps to
`DbClientType`, and the enum gained `MYSQL = 2` beside `MSSQL = 1` (`CustomMySQLClient` over the `MySqlConnector`
driver, in the Web-Api credential-test and Process-Execution runtime stacks). Consequences worth keeping:

- **Same actions, same credential shape.** `Execute Query` / `Execute Command` (the unversioned names are the
  current ones; the live catalog has no `Execute Query V3`, and a config naming it is refused as an unknown action) run against a MySQL-typed credential **unchanged** - pick `Server Type = MySQL`
  (option guid `40404040-0001-0001-0002-cccccccccccc`, `be_value=MYSQL`; MSSQL is `…-0001-…`). No new action, no
  new tool code - the builder resolves the option name to its guid like any other select. Property labels on the
  `SQL` type: Server Type, Protocol Type, Server Name, Port Number, Database Name, Encrypt, Pooling, Trust Server
  Certificate, Authentication Type, Username, Password.
- **Existing processes are unchanged.** A process built before the change still selects an MSSQL-typed credential
  and runs exactly as before; nothing needs re-saving. The server type is read off the *credential*, so switching
  a step to MySQL is a credentials change, not a flow change.
- **The server-type list is CLOSED, and it is exactly two.** The field is a GUID-valued select bounded by
  `DbClientType {MSSQL=1, MYSQL=2}` - the builder **raises** on an unmatched value. **MariaDB** rides the MySQL
  option (same wire protocol; `MySqlConnector` handles it; Test Connection verified against MySQL 8 / MariaDB).
  **PostgreSQL is NOT supported** - no `Npgsql`, no enum member, not on the near-term roadmap; do not infer it
  from "the driver is a .NET MySQL provider." Oracle remains roadmap only.
- **Docs lag (2026-09).** `docs.procesio.com/sql-credential` still documents only *"Server type - MSSQL"* and
  `how-to/execute-query` still says *"Microsoft SQL"* only - the renamed type and the Server Type field are
  documented, the MySQL option is not. Treat the docs as behind on this; the credential template is authoritative.
- The credential *type* is DB-seeded (no create-type API); instances are fully API-creatable via the `procesio`
  tool. Full field/option contract lives beside the tool in `dto/credential/description.md`.

### Running a process with a File INPUT variable - verified live (2026-07-03)
The one-call `run` endpoint can't carry file bytes; use the three-step sequence
(shipped as the **transcribe** tool's pipeline, `tools/transcribe/pipeline.py`):
1. `POST /api/Projects/{templateId}/instances/publish` - body = payload where the
   file var carries METADATA only: `{"audioFile": {"path":"","size":N,"mimeType":
   "audio/ogg","name":"f.ogg","id":"<client-generated GUID>","hash":""}}`.
   Response is a flat object - read **`id`** at the top level (NOT nested under
   `flows`); it also echoes all `variables` incl. process-var defaults.
2. `POST /api/File/upload/flow` - multipart part **`package`** = the bytes; ids go
   in HEADERS: `flowInstanceId`, `flowTemplateId`, `variableName` (var NAME, not id),
   `fileId` (= the GUID you put in the publish payload). Returns the bare fileId
   string as the whole JSON body.
3. `POST /api/Projects/instances/{instanceId}/launch` - body
   `{"flowTemplateId": <templateId>, "connectionId": null}` → `{"instanceId": ...}`.
Then poll `GET /api/Projects/instances/{id}/status?flowTemplateId=...` - 
`instance.status`: 30 running, 50 finished, 40 finished-with-errors, 6 stopped.
`GET /api/Projects/instances/{id}/output?flowTemplateId=...` returns
`{"instance": {"instanceId", "status", "variable": {<outputVarName>: <value>, ...},
"error": []}}` - output vars are keyed BY NAME under `instance.variable`.
Verified against a Speech2Text process with a workspace-scoped api-key profile - an API key CAN publish/upload/launch/read.
Note: `GET /api/Projects/{id}` wraps the template as `{"flow": {...}}`.

---

## `Data Store` - what builds today, and the two properties that do not (2026-08-31)

The `Data Store` action performs row-level operations on a Data Store table. Its
REST surface is **not in the tool's endpoint index** but the endpoints exist:

| Call | Behaviour |
|---|---|
| `GET /api/DataStore` | lists the workspace's tables (paged) |
| `POST /api/DataStore` `{"name": ...}` | creates one; system columns (`CreatedOn`, `UpdatedOn`, `CreatedById`, `UpdatedById`) are added automatically |
| `PUT /api/DataStore` `{id, name, columns:[...]}` | sets the columns. **At least one column must be `isPrimaryKey: true`** or it 400s |
| `DELETE /api/DataStore/{id}` | deletes it. **A Data Store IS deletable**, unlike a used Custom Action |

A column: `{"columnId": null, "name": ..., "dataTypeId": ..., "isList": false,
"isPrimaryKey": bool, "isRequired": bool, "isSystemColumn": false}`.

**What builds from the process builder:** a **SELECT with no `Where`**.
`Total Count` must bind an **integer** variable - a `number` variable fails BE
validation with a data-type mismatch, the same rule as `Response Status` on Call
API. `Result Rows` binds a json variable with `isList: true`.

**⚠ What does NOT build: `Set Values` (INSERT/UPDATE) and `Where` (filtered
SELECT/UPDATE/DELETE).** Both properties carry a serialisation the API does not
describe - `"options": null` and no sub-structure, in the bundled catalog AND in
the live `GET /api/Actions?getFullAction=true`. Every shape tried returns one
generic back-end error:

```
{"valid": false, "errors": "Nullable object must have a value."}
```

Shapes tried and rejected: the Decisional case shape `[{id, condition:[{id,
operator, logicOperator, leftOperator, rightOperator, auxOperator}]}]`, the same
without `auxOperator`, the same with `columnId`/`attribute`/`dataTypeId` added, a
flat condition list, `[{columnId, value}]` for Set Values, and the document-mapper
runtime row `[{id, source, destination}]`.

**The front-end validator is SATISFIED by the document-mapper row shape** (FE
error count drops to zero) **while the back end still refuses**, so FE and BE
disagree about the format and the FE gate cannot be used to search for it.
`flowmodel/fevalidation.py` maps `data-store-mapper` onto the document-mapper
validator and `data-store-decisional` onto a list whose first element carries a
`condition` list - that is the FE's view and evidently not the BE's.

**To recover the format:** build one INSERT and one filtered SELECT in the
designer UI, save, then `GET /api/Projects/{id}` and read the two `Parameters`
entries verbatim. Spec on file:
`todo/procesio-datastore-mapper-and-where-format.md`.

### ⚠⚠ A Node's `<%i%>` INLINES THE VALUE AS RAW TEXT (2026-08-24)

> **NEVER INTERPOLATE A STRING INTO A NODE. PASS ONE JSON OBJECT AND READ FIELDS FROM IT.**

An OBJECT inlines as valid JS. A STRING inlines **unquoted** and breaks the script, and
the origin makes no difference: payload value, json variable, string variable, or a
previous action's output all behave the same.

| binding | result |
|---|---|
| `json` var <- object | works, `typeof` = `object` |
| `string` var <- `"hello"` | `hello is not defined` |
| `json` var <- plain string | `Unexpected identifier` |
| `json` var <- JSON-encoded string | `Unexpected identifier` |

⚠ **Quoting the placeholder in the code (`var t = "<%0%>";`) is NOT a safe workaround.**
It passes on plain text and fails on real documents:

| input contains | result |
|---|---|
| a double quote | syntax error |
| a newline | syntax error |
| **a backslash** | ⚠ **SILENTLY WRONG**: `C:	emp` came back with `	` read as a TAB |

The working shape is one JSON object per Node, unwrapped in the body:

```js
var __i = <%0%>;
var text = __i.__t, sid = __i.__s;
```

⚠ **The mapper is NOT affected.** `Set Values` and `Where` bind variables as operands,
not as JavaScript, so string variables are fine there. Only JS interpolation breaks. A
loop body therefore needs small "pick" nodes that turn object fields into plain string
variables the mapper can bind.

### ⚠ A `For Each` needs its FULL parameter set, and TWO outgoing edges (2026-08-24)

⚠⚠ **AND THE BODY'S LAST ACTION MUST RETURN TO THE FOR EACH NODE.** The back end
demands the last body action have an output port, and it is tempting to send it onward to
the next node (which is also what auto-chaining does). That wiring makes the loop run
**exactly ONE iteration**, silently: status 50, no errors, and only the first item
processed.

```
Value -> Write token map -> Join        1 of 5 rows written, status 50, no error
Value -> Write token map -> For Each    5 of 5 rows written
```

⚠ **It fails as a wrong ANSWER, not as an error.** A document with one entity round-trips
perfectly and a document with five silently loses four. Test any loop with N > 1 before
believing it.

⚠ A first diagnosis of this blamed loop-carried variable scope ("a For Each body cannot
accumulate across iterations"). That was WRONG: the loop had never run twice, so
accumulation was never exercised. **It works (live, 2026-10):** a process variable updated inside the
body (an Add whose Result is the same variable it reads) keeps its value from one pass to the next;
a loop over three amounts counted one big and two small orders. The loop-scope theory is dead.

**On using a `Decisional` as a hand-rolled loop instead:** it costs about **+2 actions per
item** (the Decisional plus an increment node) where a For Each costs none, and
`actionsConsumed` is the meter that moves. It also runs into the recorded constraint that
two Decisional branches cannot target the same node. And it would not have helped here:
the defect was topological, so a hand-rolled loop wired the same way fails the same way.
**Where the work can be done without a loop at all, that is cheaper than either** - one
filtered read plus one Node has a CONSTANT action count regardless of document size.

⚠ **Omitting `Action start time` (declared default `2010-01-01T00:00:00.0000000Z`) makes
the loop fail IMMEDIATELY with `Foreach timeout exceeded!`** The message names a timeout;
raising the timeout to 600 changed nothing and the error still fired at once. `Zero based
list index` defaults to `-1`. This is the runtime counterpart of the designer defect
below: a partial parameter set breaks BOTH surfaces.

Topology, learned by elimination against the back-end validator:

| wiring | back end says |
|---|---|
| body entry only | `too few output ports` on the For Each |
| continuation only | `too few input ports` on the first body node |
| **both** | accepted |
| both arriving at `Stop` | `too many input ports` - **merge them with a `Join`** |

Also confirmed: **`Total Count` must bind an INTEGER variable**; a `number` fails BE
validation with `Data type mismatch ... TotalCount`.

### ⚠ JS OFFSETS ARE UTF-16 CODE UNITS, SO A PYTHON ORACLE MUST NOT SLICE BY THEM

A detector running in a Node action reports `start`/`end` as **UTF-16 code units**. Python
strings are code points. One astral character (an emoji) makes them differ by one per
character:

```
text with one emoji   python len 33, JS utf-16 length 34
engine reports        start 7, end 30
python slicing at 7   lands one position late and leaves a stray character
```

⚠ **The PLATFORM round trip is correct; the PYTHON-side comparison is what breaks.** A
differential oracle that slices by these offsets reports a false mismatch on any document
containing an emoji. Slice by UTF-16 units (`s.encode('utf-16-le')`, offset*2) or compare
on the JS side.

### ✅ RESOLVED (2026-08-24). The `Where` format (`data-store-decisional`)

Recovered the same way as the mapper: by reading a filtered SELECT a person built in
the DESIGNER, then proved through the API.

```json
[{"id": "<GUID>",
  "condition": [{"id": 0,
                 "operator": "EQUALS",
                 "logicOperator": 0,
                 "leftOperator":  {"value": "<COLUMN NAME>", "variable": []},
                 "rightOperator": {"value": "<%0%>",
                                   "variable": [{"id": 0,
                                                 "variableId": "<guid>",
                                                 "attribute": null}]},
                 "auxOperator": null}]}]
```

- the OUTER element carries a **GUID string** `id` and a `condition` LIST; each condition's
  `id` is an **int**
- `operator` is a **STRING NAME** (`EQUALS`), not a numeric code
- **`leftOperator` is the COLUMN NAME** in `value` with an empty `variable` array
- **`rightOperator` is a process variable** via the `<%i%>` placeholder plus its own inline
  `variable` array, or a literal in `value` with `variable: []`
- the PARAMETER itself carries `"variable": []`; the variable list lives inside the operand
- `Where` sits on tabPropertyId `...a106` and applies to `SelectRows`, `UpdateRows`,
  `DeleteRows`

**Measured through the API**, not just saved: a reader that returned all 18 rows returned
exactly 1 for an existing key and 0 for a key that cannot match. Proving only the hit would
be satisfied by a SELECT that happened to return one row.

### ⚠ THE RULE BOTH RECOVERIES TAUGHT, and it is now twice

> **AN OPERAND IS AN OBJECT `{"value": ..., "variable": [...]}`, NEVER A BARE STRING.**

E-45 recorded this exact outer `Where` shape as **tried and rejected**. It had the outer
shape right and the OPERANDS wrong. The same block spent fourteen attempts on the mapper by
varying field NAMES while holding the value SHAPE constant. **When a wire format is refused,
vary the SHAPE of the operands before varying any more names, and recover it by reading a
live example from the designer rather than guessing.**

### ⚠ A Data Store action's sub-fields are GATED ON THE OPERATION VALUE

`Set Values` renders only for `InsertRows`/`UpdateRows`; `Where` only for
`SelectRows`/`UpdateRows`/`DeleteRows`; `Page Number`, `Page Item Count`, `Sort By`, `Desc`,
`Result Rows`, `Total Count` only for `SelectRows`. Options are
`SELECT->SelectRows`, `INSERT->InsertRows`, `UPDATE->UpdateRows`, `DELETE->DeleteRows`.

⚠ **Storing the dropdown LABEL instead of the VALUE suppresses every dependent field.**

### ⚠ A CONSTANT column in `Set Values` needs NO variable binding (F-1381)

A `Set Values` source can be a LITERAL: `{"source":{"value":"HELD","variable":[]},"column":"status"}`
writes the constant `HELD` with no `<%N%>` placeholder and no variable list. The `InsertRows`
template only ever shows variable-bound columns (`{"value":"<%0%>","variable":[{variableId}]}`),
but a constant column does not need a process variable. Measured on both `InsertRows` and
`UpdateRows`. Useful when a column must be a fixed value the caller must NOT be able to set
(e.g. a `status` an anonymous submitter should not control).

### ⚠ `UpdateRows` updates IN PLACE, matched by a keyed `Where` - only the matched row moves (F-1382)

A `Data Store` `UpdateRows` node with a a106 `Where` of `<column> EQUALS <input>` and a a103
`Set Values` of the columns to change updates exactly the matching row and leaves every other
row untouched (measured: a second row with a different key did not move). `Set Values` (a103)
and `Where` (a106) carry **INDEPENDENT `<%i%>` namespaces** - each `<%0%>` indexes its own
parameter's inline `variable` array, so both may start at `<%0%>`. This is the primitive for a
two-process HOLD-AND-RESUME (no native event-wait exists): process 1 `InsertRows` a HELD row and
terminates ("end the instance at the hold"; `Form Trigger` does not block and there is no
instance timeout); process 2, started by the anonymous form-launch, `UpdateRows` that row to
RESOLVED keyed by the correlation id.

### ⚠⚠ AN ANONYMOUS RESUME MAKES THE CORRELATION ID THE ACCESS CONTROL (F-1384)

When a hands-off resume is triggered by the anonymous form-launch, process 2 receives its
correlation key from the **client-supplied publish body** and acts on `WHERE <key> EQUALS
<supplied>`. So the correlation id IS the authorization: anyone holding the key can drive the
resume. Same shape as F-663/F-953 (the `[AllowAnonymous]` launch/variables endpoints where the
id is the access token), now realized in the WRITE/resume path. A no-login review form cannot
separate "the identifier of the held item" from "the permission to act on it"; a deployment must
add an authenticated reviewer or a forge-proof capability, not rely on the correlation id.

### ⚠⚠ INSTRUMENT RULE: A PERMISSIONS FACT COMES FROM THE ASSIGNABLE ROLE MODEL

> **Establish a permissions fact from `GET /api/UserPermissions/entities` (the
> assignable role model), NEVER from a Swagger `Permission required:`
> annotation - and NAME THE SOURCE LAYER in the finding.**

The two layers disagree in wording and both are accurate about themselves:

| layer | reports |
|---|---|
| **assignable role model** | 15 entities, including `DataStoreSchema` (#14) and `DataStoreRows` (#15) |
| endpoint annotation | `DataStore.Read` / `DataStore.Write` |

⚠ **This has now flipped the record twice.** A note asserting the split was
withdrawn on the strength of endpoint annotations, then re-instated on the
strength of the role model. Neither reading was wrong about the layer it looked
at; the error each time was **inferring across layers** - reading a name or an
annotation as evidence about a thing it does not describe.

⚠ **Why this is not housekeeping.** The assignable model is what a customer's
admin actually grants against, so it is the only layer that answers "what can
this principal be limited to". **Any isolation or least-privilege claim rests on
it**, and anything going to counsel must be **read from the live role model and
DATED**, never carried forward from a block report.

### ⚠ AN API KEY INHERITS ITS OWNER'S AUTHORISATION. IT CARRIES NO SCOPE OF ITS OWN.

Establishing this BEFORE minting a key changed what provisioning means.

| can it be limited to one WORKSPACE? | ✅ **YES.** Keys are bound to the workspace they were created in |
|---|---|
| can it be limited to one PERMISSION? | ✅ **YES, but only via the OWNER.** `DataStoreRows: Write` with everything else `None` is expressible |
| does the KEY itself carry a scope? | ⚠ **NO.** On use the gateway "loads the owning user's profile and authorization" |

⚠ **So a key minted by an Owner is an OWNER key** - Admin on all 15 entities,
including `Credentials`, `ApiKey`, `ProcessDesigner` and `Workspace`. A narrow
key requires a **dedicated service user** holding only the roles it needs.

⚠ **And creating that user needs an EMAIL INVITATION** (`POST
/api/Workspace/invite` takes a `SimpleEmailDto` and answers "The invitation was
sent"), so it is an out-of-band step with a real mailbox, not an API call that
completes on its own.

**The provisioning shape for a credential that lets a workspace act on itself:**

1. invite a dedicated service user to that workspace
2. grant it `DataStoreRows: Write` and `None` on the other fourteen entities
3. mint the API key AS THAT USER, in that workspace
4. store the key in the credential, never in a file

Limit 25 keys per user per workspace, and the plaintext value is returned
**once** on creation and never again.

### ✅ `POST /api/DataStore/{id}/rows` IS WHOLE-BATCH ATOMIC (2026-08-24)

The batch endpoint takes `DataStoreRowsDto` with `Rows` as an ARRAY, and its
failure semantics are the property that decides whether it is usable:

| a CLEAN batch of 100 | **100 rows land** |
|---|---|
| a DUPLICATE key at position 47 of 100 | **HTTP 409, ZERO rows written, the store unchanged** |

⚠ **Nothing partial.** That is the safe answer: the caller fails loudly and
retries the whole batch. A partial prefix would have been the dangerous one for
a token map, because a row that never landed leaves a token with no map entry,
and restore then returns a document with placeholders still in it and **reports
no error**.

⚠ **The clean control is what makes the failing case readable.** Without
"100 lands 100" first, "0 landed" is indistinguishable from a batch-size limit.

⚠ **Inside a process, the same duplicate-key 409 surfaces as instance status 40 (not 50).** A native
`Data Store` `InsertRows` step whose row has a primary key that ALREADY exists faults the run: the
instance ends **finished-with-errors (status 40)**, the row is not written, and any output the flow set
*before* the write is still readable. A row with a **fresh** key ends **50**. So a store with a natural
key (a business id, or `id::date`) is **idempotent by construction**: re-recording an identical row
loudly fails rather than silently duplicating, which is the wanted behaviour for an append-only
evidence/audit ledger (record one entry per key; re-run on a new key to append). Design the readout
accordingly - a run that "failed" at 40 on a duplicate is a correct refusal, not a defect, and should be
judged on whether the intended NEW rows landed, not on the terminal status alone.

**Measured ceiling:** no break to **5,000 rows / 1.06 MB** in one call (8.1 s).
E-26 had measured no size break to 100 KB EMBEDDED, but an array is a different
shape - many small objects rather than one long string - and it scales further.

| rows | 100 | 500 | 1000 | 2500 | 5000 |
|---|---|---|---|---|---|
| bytes | 21 K | 105 K | 212 K | 530 K | 1.06 M |
| landed | all | all | all | all | all |

**Measured cost, at a hundred and not extrapolated:**

| route | actions | wall clock |
|---|---|---|
| per-row loop (`InsertRows` in a `For Each`) | **406** | 13.4 s |
| one batch call | **1** | 3.2 s |

⚠ **A batch write from a PROCESS needs a credential the loop does not**, and
`export` EXCLUDES credentials by default, so every receiving workspace has to be
provisioned with one. That is a deployment step the loop route does not carry,
and it belongs in the cost of the decision rather than discovered at handover.

### ⚠ `InsertRows` TAKES ELEMENT 0 OF A LIST. THERE IS NO NATIVE BATCH WRITE.

A `Data Store` action with `InsertRows` whose `Set Values` mapper binds **LIST**
variables, given five distinct keys, wrote **one row**:

```
status 50, affected = 1, one row in the store, actionsConsumed = 1
```

⚠ **It does not error.** It silently takes the first element, so a caller
reading `status` or even `affected` against its own expectation sees a plausible
number rather than a refusal. Judge on the STORE COUNT.

The consequence is a cost shape, not a style point: one write per entity means
**4 `actionsConsumed` per entity**, so a 100-entity document costs ~406 actions
to tokenise against 2 to restore. The API DOES batch
(`POST /api/DataStore/{id}/rows` takes `Rows` as an ARRAY), so a `Call API`
action is the only route to a constant cost, at the price of a credential, a
hop and a Decisional.

### ⚠ A native `Set Values` mapper writes a COMPUTED value only from a TYPED variable, and CANNOT write a null DateTime

The recovered `InsertRows`/`UpdateRows` mapper (`{source:{value:"<%N%>", variable:[{variableId,
attribute}]}, column}`) was first proven binding a **String input** whole (`attribute: null`).
To bind a value a **Node computed** (a deadline, a state) you cannot bind the Node's plain `json`
output by field: `attribute.attributeId` must be a **GUID**, and a field NAME fails at build with
`Error converting value "<field>" to type 'System.Nullable`1[System.Guid]'`. Two facts make it work:

- **Type the Node's output variable to the target store's backing data model** - builder
  `{"name":"rec","model":"<store dataTypeId>","direction":"output"}` (the `model` escape hatch;
  the store's `dataTypeId` comes from `datastore-get`). Return a plain object from the Node whose
  KEYS match each attribute's **`jsonProperty`** (from `datastore-get-data-model`), which is the
  camelCased name, e.g. `invoiceNumber`, and `pONumber` for a column `PONumber`. ⚠ Returning the
  PascalCase attribute NAMES (`InvoiceNumber`) is silent: the run finishes with status 50 and every
  attribute of the typed variable is null, so downstream Where/Decisional/Set Values see nulls
  (measured 2026-10-27). The same variable injected into a later Node arrives with the
  `jsonProperty` keys too. Builder paths (`{"var": x, "path": ["PONumber"]}`) still use the
  attribute NAME; the builder resolves it to the attribute GUID.
  A plain `json` variable cannot be bound by field anywhere the attribute is parsed as a GUID
  (a rule Decisional rejects it at validate with `Error converting value "<field>" to type
  'System.Guid'`), so route a field of a json input through a Node into a model-typed variable.
  Then each mapper row binds `attribute:{attributeId:<data-model attr GUID>, nextAttribute:null}`,
  `column:"<store column name>"`.
- ⚠ **The store's COLUMN ids (`datastore-get` `columns[].id`) are NOT the data-model ATTRIBUTE ids
  (`datastore-get-data-model` `attributes[].id`).** The mapper needs the **data-model attribute
  ids** (they are the variable's model), so read them from `datastore-get-data-model`, not
  `datastore-get`.

⚠⚠ **A native `Set Values` mapper cannot write a null DateTime.** A null value substitutes into the
operand as **empty string**, and the column rejects it at build: `Error while building input model:
String '' was not recognized as a valid DateTime`. Both a JS `null` field AND an OMITTED object key
fail identically (the typed model coerces the unset attribute to `''`). The **only** way to leave a
nullable DateTime null through a native write is to **omit that column from the mapper entirely** - 
the inserted row then defaults it to null (measured: a 3-column store, `d2` bound=fail, `d2` absent
from the mapper=row lands with `d2: null`). So a static native writer maps **only the columns
guaranteed non-null in its contract**; a column that is null at that point is omitted on
`InsertRows` (defaults null) and left out of `Set Values` on `UpdateRows` (unchanged). External
`datastore-add-rows` tolerates a null DateTime; the native in-flow step does NOT - this is the
mechanical reason a store-binding card's create/update paths are split by which columns are set,
not one write of the whole row. (Non-DateTime nulls are milder: a null String stores as `''`
without erroring.)

### ⚠ REPORT THE AMBIGUITY RATHER THAN PICKING A WINNER

Two registers can claim the same value on BOTH pattern and checksum
(RO_CNP/SI_EMSO at 13 digits; Baltic/HU_SZEMELYI at 11). Building a
discriminator is the expensive answer, and it may be to the wrong question.

**Check first whether the class drives a POLICY difference.** Measured here:
both pairs are identical on `class` and on `reversible`, so nothing downstream
forks on which one wins. Where that holds, `"personal code, one of RO_CNP or
SI_EMSO"` is **more accurate than asserting either**, costs nothing, and needs
no discriminator. Build discriminators only where a policy actually forks.

### ⚠ A GATE THAT CHECKS A CONTAINER HAS NOT CHECKED ITS CONTENTS

The load gate asserted the OUTER validation kind and never the nested
`selector`, so an unimplemented selector loaded and answered wrongly instead of
refusing. This is the same shape as a check that a key is GONE standing in for a
check that two copies MATCH: in both, the container was inspected and the
contents were not.

**Walk every nested kind a spec can carry, and prove the refusal with a
falsifier PER LEVEL, not per gate.**

### ⚠ VERIFY A FIXTURE CONTAINS WHAT IT CLAIMS BEFORE MEASURING ON IT

A cost harness generated five identifier values of the wrong length, the
document contained ZERO valid entities, and the run was reported as "five
entities". The number was a floor wearing a measurement's clothes.

**A fixture claiming N must be minted through the validator or COUNTED first. A
generator is not evidence about its own output.** `UC7/build/fixture_guard.py`
is the shared, tested helper; it also raises on the fail-closed sentinel rather
than counting `-1` as a number.

### ⚠⚠ BUILD THROUGH THE BUILDER. A RAW PUT IS A DEBUGGING INSTRUMENT.

The consequences of hand-building a process through `put-projects` are now all
measured, and they compound:

| an empty `customData.configuration` | the designer CANNOT OPEN the process |
|---|---|
| a partial `parameters` set | a `For Each` fails instantly with a misleading `Foreach timeout exceeded!` |
| both together | the EXPORT re-spells the Data Store mapper, so the pack ships a process that cannot run |

⚠ **What exactly stops the designer (traced live, 2026-10-28).** The canvas engine builds every
node inside a promise that only settles when all of them are built. One node that throws leaves
it pending forever: empty canvas, endless loading, clean console, and every instance view of the
process just as blank. The runtime never notices, so the process keeps running and the damage
hides until someone opens it. Two node defects do it, both typical of a hand-written save:
- a node with **no `customData.configuration` key** (a Join's template has nothing to show, but
  the designer writes `configuration: []`; without the key the constructor throws);
- a **`customData.type` the engine does not draw**: it knows `square`, `circle`, `diamond`, `area`
  (a Decisional saved as `rhombus` was the case met).

**Guard:** `ProcesioClient.request` refuses any `POST`/`PUT /api/Projects` whose flow has such a
node (`designer_unrenderable`, naming the nodes), so no save path can land one. **Repair** of a
process that already has them: `procesio node-repair-designer --id <proc>`, which rebuilds missing
configurations from the template + runtime parameters, sets shape and port counts back to the
template's, and leaves `parameters[]` untouched. Runs made before the repair keep the broken
snapshot: their instance view stays blank, and "Restore process" from one of them brings it back.

A process built through `dto/process/builder.py` carries a full
`customData.configuration` and exported with the mapper INTACT in the accepted
`column`/`source` spelling; a hand-built one exported re-spelled. So the export
defect E-47 found looks like a CONSEQUENCE of hand-building rather than
unconditional platform behaviour.

### ⚠ A large flow body cannot go through the CLI `--body` arg (Windows argv ceiling)

`put-projects` (and any generated action that takes `--body`) receives the JSON body as a
**command-line argument**, and Windows `CreateProcess` caps the whole command line near **32 KB**.
A real multi-action flow read back from `GET /api/Projects/{id}` and PUT back for a splice is easily
**60-80 KB**, so `run-tool.py procesio put-projects --body '<flow>'` dies with
`FileNotFoundError: [WinError 206] The filename or extension is too long` *before the tool even runs*
(a probe flow of a couple of variables, like the first store-write proof, stays under the ceiling and
hides this). It is not a tool bug and not compressible away. Call the client **in process** instead - 
`ProcesioClient(profile).put("/api/Projects", flow)` (set `.workspace_id` first) - the same endpoint
the curated `put-projects` action uses, with no argv layer. Judge the result behaviourally (the PUT
echoes an empty 200 body, which can lie - O4); run the process and read the effect.

> **Build through the builder. Use a raw PUT to inspect or to control an id that
> the builder cannot express, and treat anything it produces as unshippable
> until re-read.**

E-45 used a raw PUT legitimately, to pin ids. That is the exception, not the
pattern. `procesio repair-datastore-mapper` stays in the shipping path
regardless: it is idempotent and costs nothing on a correct pack.

### ⚠ A FAIL-CLOSED COMPONENT REPORTS FAILURE IN ITS OUTPUT, NOT AS AN ERROR

The UC-7 detection engine returns `entity_count: -1` with the message in
`config_version` on any internal error, by design, so a consumer can never
mistake a broken detector for a clean zero. ⚠ **A harness that reads
exceptions therefore sees SUCCESS.** Reading `ok`/`err` instead of the sentinel
reported eighteen false zeros in one run and briefly convicted a working
evaluator.

**Read the sentinel the component documents, not the transport's idea of an
error.**

### ⚠ A FAIL-CLOSED GATE MUST REACH NESTED SPEC KINDS

The engine asserts every DECLARED validation is IMPLEMENTED and throws at load
otherwise. It checked the OUTER kind only. A spec whose nested `selector.kind`
was unimplemented therefore LOADED and produced a **wrong answer instead of a
refusal**, which is the exact failure the gate exists to prevent, one level
down.

**A gate that validates only the top level of a spec is not fail-closed.** Walk
every nested kind the spec can carry, and prove the refusal with a falsifier per
level, not per gate.

### ⚠ AN API-BUILT ACTION WITH A PARTIAL PARAMETER SET IS UNOPENABLE IN THE DESIGNER

A Data Store action built through the API carrying only the parameters it needs (2) could not
be opened in the designer at all. The panel reported:

```
Unable to find current action configuration. Please check Toolbar > Custom Actions tab.
```

⚠ That message names Custom Actions and is **misleading**: the template id was correct, the
action is `isProcesioAction: true`, and the same action dragged fresh from the palette
rendered perfectly with **11** parameters. The designer appears to require an entry for every
setting it would render, not just the ones that carry values.

⚠ **This ships.** A customer receiving a pack built this way gets processes they cannot
open or edit, and the error tells them to go and reinstall a custom action that does not
exist. When building a process through the API, write the FULL parameter set.

### ⚠ RESOLVED (2026-08-24). The mapper row format

The mapper row deserialises into `Domain.Models.CallSubProcess.MapFromVariables`,
so **the back end reuses the Call SubProcess variable-mapping model**. Reading a
live Call SubProcess action's rows and applying that shape is what recovered the
format; varying field NAMES while holding the value SHAPE constant does not find
it, because the answer is a different shape rather than a different name.

```json
{"id": 0,
 "source": {"value": "<%0%>",
            "variable": [{"id": 0, "variableId": "<guid>", "attribute": null}]},
 "column": "<COLUMN NAME>"}
```

- **`column` is resolved BY NAME, not by id.** `document` as the field name gives
  `column reference cannot be null or empty`; `column` holding a GUID gives
  `does not match any Data Store column`; `column` holding the name resolves.
- **`source` is an OPERAND OBJECT carrying its own inline `variable` array**, and
  the `<%i%>` placeholder index matches the `id` INSIDE that array - not an index
  into a variable list on the parameter.
- **The operation is the option's VALUE, not its label.** `INSERT` saves happily
  and dies at runtime with `Unsupported operation`; the runtime wants `InsertRows`.
- **`Result Rows` must bind a NON-LIST variable.**
- **A `Where` is REFUSED AT CREATE** even though the FE validator accepts it.

### ⚠ `row_key` uniqueness, and why a presence check is not a landing check

A Data Store enforces uniqueness on the primary-key column and answers
**status 40** with `Duplicate key violation: "A row with the specified key already
exists."` The insert does not become an update: **`InsertRows` has no upsert
semantics**, so any writer that may re-write a key needs an explicit read-then-
update rather than a second insert.

⚠ This has a measurement consequence that bit a probe here. Re-running a writer
with a FIXED key leaves the row from the first run in place, so a check of the
form "is the row present afterwards" passes while nothing was written this time.
**Existence alone proves nothing about a particular write; only the row COUNT
moving does.** Give probe rows a per-invocation unique key and assert
`rows_before + n == rows_after`.

### Fidelity and durability, measured

Values round-trip byte-identical **by code point** through a process write and a
separate process read: ASCII, Arabic with combining diacritics, Latin-1 umlauts
and sharp s, and Romanian **comma-below** (U+0218/U+021A/U+0219/U+021B), which is
the pair most likely to be silently normalised into cedilla (U+015E/U+015F/
U+0162/U+0163). Compare by code point, never by eye: the two render almost
identically in most terminals and fonts. Rows also survive across a day, not only
between two runs minutes apart.

### Cross-workspace triggering: PROCESS ids are workspace-scoped too (2026-08-24)

A process id resolves only inside its own workspace; another workspace answers **HTTP 400**.
So **`Call SubProcess` is workspace-local** and cannot invoke a process in another workspace.

**A process CAN make outbound HTTP calls** (`Call API` action), so the cross-workspace
trigger is an HTTP call, not a sub-process call. The natural target is the platform's own
`api/Webhooks/launch/{id}`, which is `[AllowAnonymous]`: no JWT and no API key, with the
**unguessable webhook id as the only access control**. Treat that id as a bearer secret.

⚠ **Diagnosing "can a process call out".** A dead target yields a DNS/connect error NAMING
THE HOST AND PORT while the action still returns its `api_status` / `api_body` / `elapsed_ms`
outputs. That is evidence the HTTP client RAN, not evidence the capability is missing. A
scoring rule of "finished with no errors" answers the wrong question, because the remote
being dead is not a fact about the caller. Distinguish a network-layer failure from a
platform refusal before concluding anything.

**The pattern this enables** where a store must serve several workspaces (it cannot be shared
- see below): the owning workspace hosts the only writer, fronted by a webhook; other
workspaces call that webhook to REQUEST a change. They then need no permission on the store
and no credential, and the owner validates before writing. A mediated write is both the only
option and the safer one. Two caveats: a launch acknowledges the flow STARTED and is not the
outcome (and a non-2xx completes as SUCCESS here), so confirm by reading back; and because the
primary key is unique with no upsert, a retried trigger needs an idempotency key and a
read-then-update on the writer side.

### ⚠ A Data Store id is WORKSPACE-SCOPED, not a global handle (2026-08-24)

A store cannot be shared between workspaces, so one store cannot serve a master workspace
and its sub-workspaces as a single source of truth. Measured by asking ONE store id of
every accessible workspace: **HTTP 404 in five of them**, and the two that hold it return
**different row counts**.

⚠ Different contents under one id means different OBJECTS. This is the only test that
distinguishes them, because an import PRESERVES ids: "a store with that id exists here" is
true in both workspaces and proves nothing. A cross-workspace shared store therefore has to
be built (master holds it and the others read it over HTTP, or it is replicated per
workspace), and neither is a platform feature.

⚠ **A process does not carry its Data Store in an export pack.** The store travels
only when the export request NAMES it; rows never travel. Export a flow without
naming the store and the pack hands the target workspace processes pointing at a
store id it has never had.

### ⚠ An imported process carrying a Data Store mapper CANNOT RUN (2026-08-24)

**THE FIX IS A TOOL ACTION (2026-08-24):**

```
python scripts/run-tool.py procesio repair-datastore-mapper --in pack.procesio --out fixed.procesio
```

Run it on every pack before shipping (`--dry-run` reports what would change).
Idempotent, so it is safe to run unconditionally and becomes a no-op if the export is
ever fixed. Proved end to end: re-broken target, import the tool's output, run, target
store row count moved.

**THE FIX, measured 2026-08-24.** The re-spelling is done by the **EXPORT**: the `.procesio`
pack on disk already contains `document`/`process` and zero `column`/`source`. The damage
precedes the target, so no import-side handling can help.

Two repairs both work, judged on the target store's row count moving:

| | what | verdict |
|---|---|---|
| **A** | rewrite the mapper rows IN THE PACK before import | **works - the design** |
| **B** | re-apply the mapper via `put-projects` AFTER import | works - a workaround |

Prefer **A**: it fixes the artefact before dispatch, needs nothing from the recipient, and
is verifiable before shipping. Keep **B** for packs already shipped.

The transform, per mapper row, is mechanical and **idempotent** (pass through any row that
already has `column`, so it becomes a no-op if the export is ever fixed):

```
{"id": i, "process": "<flowId>.<variableId>", "document": "<COLUMN NAME>"}
  ->
{"id": i,
 "source": {"value": "<%i%>",
            "variable": [{"id": i, "variableId": "<variableId>", "attribute": null}]},
 "column": "<COLUMN NAME>"}
```

In the pack it lives at `Flows[].Actions[].Parameters[].Value` (a LIST, not a JSON string),
and the parameter's own `Variable` stays `[]` - the variable array belongs INSIDE the source
operand.

⚠ When testing a repair, RE-BREAK between the two candidates. Re-importing the original pack
restores the broken mapper; without that control the second repair is measured on a process
the first already fixed and passes for the wrong reason.

The export/import round trip **re-spells every mapper row into the Call SubProcess
wire shape and never translates it back**:

| | in the source | after import |
|---|---|---|
| row keys | `column`, `id`, `source` | `document`, `id`, `process` |
| the column | `"column": "<NAME>"` | `"document": "<NAME>"` |
| the variable | inline `source.variable[]` array | `"process": "<flowId>.<variableId>"` |

Running the imported process in the target then fails with, verbatim:

```
Error while building input model: A Data Store Decisional column reference cannot be null or empty.
```

⚠ **Nothing is lost in the translation.** The column names survive inside `document`
and the variable GUIDs survive inside the `process` composite, and the row count is
unchanged. That is what makes this dangerous: **every structural check passes.** The
import reports success, resource ids are PRESERVED, the store reference resolves to
the target's own store, and the mapper still has all its rows. The defect appears
only on execution, so an inventory-style verification after import will pass on a
process that cannot run.

⚠ **Verify an imported process by RUNNING it, not by inspecting it.** For a store,
the check that works is the row count moving in the target, which is only meaningful
because rows do not travel and the target's store therefore starts empty.

Consistent with the mapper deserialising into
`Domain.Models.CallSubProcess.MapFromVariables`: the transport evidently serialises
it back out in that model's own spelling. Until the transport round-trips the
accepted spelling, shipping a pack requires a post-import step that re-applies the
Data Store mapper in the target. That is a workaround, not the design.

**Do not work around it with a SELECT-all plus in-flow filtering** when the table
is partitioned for isolation: that pulls other partitions' rows into process
variables, which is the leak the partition exists to prevent.

## Call API + publish semantics (learned live 2026-07-30, CRM integration PoC)

### `publish` WITHOUT `launch` leaves a zombie instance in "starting"
`POST /api/Projects/{id}/instances/publish` (`post-projects-by-id-instances-publish`)
**creates a process instance in state `1` = "starting" with 0 action runs** and does
NOT execute it. The pair is publish -> **launch**
(`post-projects-instances-by-id-launch`); `run-process` does both internally.

**For a webhook-triggered flow you do NOT need to publish at all** - the webhook
launch publishes + launches on its own (verified: webhook-launched instances land in
status 50 with 7 action runs, `Submitted by: Webhook: <name>`). Calling publish
"to activate it" is a mistake: it just accumulates instances stuck at "starting"
attributed to the API user. Clear them with `stop-instance --id <instance>
--flow-template-id <process>`.

Also: publish requires a body (`--body '{}'`) or it 415s; `...instances-by-id-stop`
takes NO `--body`.

### Call API - the full `Request Parameters` wire format
`Request Parameters` (property `...0003`, type `tabs-payload-v2`) is a nested dict:
```jsonc
{"body": {"type": "RAW|X_WWW_FORM_URLENCODED|FORM_DATA|BINARY",
          "value": {"BINARY": "", "FORM_DATA": [],
                    "RAW": {"format": "json", "value": "<raw string, may hold <%N%>>"},
                    "X_WWW_FORM_URLENCODED": [{"key": "k", "value": "v",
                                               "id": "<uuid>", "type": "TEXT"}]}},
 "headers":     [{"key": "Content-Type", "value": "...", "id": "<uuid>", "type": "TEXT"}],
 "queryParams": [{"key": "", "value": "", "id": "<uuid>", "type": "TEXT"}]}
```
Bind it with the builder's **`{"template": <that dict>, "vars": [...]}`** - `_remap`
walks dict/list leaves, so `<%N%>` placeholders inside the nested strings resolve.

Property labels: `Select REST API credentials` (`{"credential": <gid>}`), `Verb`,
`Endpoint`, `Request Parameters`, `Time Out`; outputs `Response Status`,
`Response Body`, `Response Headers`, `Response File`.
- **`Verb` is an OPTION GUID, not a word.** All five recovered live 2026-08-30 from
  **`GET /api/Credentials/verbs/{templateId}`** (pass the REST-API credential template id, e.g.
  `10101010-0001-0000-0000-aaaaaaaaaaaa`) - the catalog serves the `verb` property with
  `options: null`, so this endpoint is the only place the mapping exists:

  | verb | option guid |
  |---|---|
  | GET | `3ab385bd-f8ae-b641-9176-e7db886aec01` |
  | POST | `eb0b6e47-858e-fd43-a616-d8ffc1baec02` |
  | PUT | `f0e5b463-9207-c44d-8ed5-937e5f4aec03` |
  | PATCH | `2e1515c5-06e8-e24d-bc0d-b2c8ae1aec04` |
  | DELETE | `cdf1a1fe-d4eb-e342-87d4-211c800aec05` |

  The ACTION catalog cannot tell you this: the property comes back typed `"verb"` with
  `"options": null` in the bundled catalog *and* in the live
  `GET /api/Actions?getFullAction=true`, which is why this looked undiscoverable until the
  CREDENTIALS route was tried. Name-to-guid resolution has nothing to resolve against there. Sending the word `"GET"`
  passes FE validation, passes BE validation, saves, and then dies at RUNTIME with
  `Http verb is invalid.` on the action (since Process-Execution v3.2.0, PRC-5966: `Property 'Verb':
  expected a verb id (GUID), received a 3-character string.`) - a save-time-clean / run-time-fatal class, so it
  survives every pre-flight check. Since 2026-09-21 the process builder maps the five words above to
  their guids itself (`_ensure_call_api_properties`), so a config may say `"Verb": "GET"`.
- **`Response Status` must bind an `integer` variable** (`...121212121211`). A
  `number` var fails BE validation with "Data type mismatch ... StatusOutput".
  `Response Body` binds a `json` var (`...121212121220`).

### THE KILLER: credential option properties must be GUIDs
A REST API credential's **`Method`** and **`Authentication method`** are option
properties whose values are **GUIDs**. `credential-create` happily stores a raw
string like `"Method": "POST"`, the credential still saves, but **every Call API
run using it dies at runtime with:**
```
Error while building input model: Unrecognized Guid format.
```
The error names the Call API action, NOT the credential - so it sends you hunting in
the wrong place (cost hours). Correct values:
- `Authentication method`: NoAuth `10101010-0001-0004-0001-cccccccccccc`,
  Basic `...-0002-...`, ApiKey `...-0003-...`
- `Method`: GET `10101010-0001-0002-0001-cccccccccccc` (the credential's Method is
  only used by the *test connection*; Call API carries its own `Verb`)

**Smell test:** after create, `credential-get` -> `status: False` means the test
connection failed. Do not paper over it with `--force`; fix the config until
`status: True`. A `status:False` credential is the tell that a value is wrong.

### Instance introspection via the API is unreliable
`get-instance-status` -> 400/450 when `flowTemplateId` is omitted (see the corrected section below)
"Database requested information not found" for webhook-launched instances. To see a
run's variables, use `run-process --synchronous` (returns `{instanceId,status,
variable,error}`; `status 50` = finished) or read the instance in the UI. Bind an
`Error` output variable on every scripting node so failures surface in `variable`.

### Node scripting can do outbound HTTPS + crypto
> **Network history.** Measured 2026-11-22 the Node engine had no DNS (`EAI_AGAIN` for every host).
> Fixed in node-engine v1.12.0 (PRC-6084, 2026-12-02): measured on production 2026-12-15,
> `require('https')` and `axios` get HTTP 200 from a public host and a returned Promise is awaited;
> plain `http` on port 80 times out. The network policy in the repo allows TCP 443 only, to public
> addresses. Python V2 still refuses `socket` (measured 2026-11-22). The module list, the globals and
> the limits are in [PROCESIO-NODE-MODULE-WHITELIST.md](PROCESIO-NODE-MODULE-WHITELIST.md).
(Module availability table: [PROCESIO-NODE-MODULE-WHITELIST.md](PROCESIO-NODE-MODULE-WHITELIST.md). The two files disagreed until 31/08/2026;
that file carried the narrower rule and has been corrected.)
Proven live: `require('crypto')` (sha1) and `require('https')` both work, and an
async `return new Promise(...)` resolves correctly. `fetch` is NOT defined (re-measured
2026-12-15: `typeof fetch` and `typeof URL` are `'undefined'`; use `axios` or `https`). So a
single Node node can do a full signed API dance - but prefer Call API + a credential
when the point is a maintainable, credential-managed integration.

### Guards added for the three footguns above (2026-07-30)

The notes above describe failures that cost hours; each now has a mechanism so it
cannot recur silently (`tools/procesio/tests/test_guards.py` locks all three):

1. **`dto/credential/builder.py::_resolve_option`** now RAISES `UsageError` when a
   credential property whose options are guid-valued is given a value that is
   neither an option `name`, its `be_value`, nor the guid - instead of storing the
   raw string. The message names the valid options AND the runtime symptom
   ("Unrecognized Guid format"), because the runtime error blames the Call API
   action, not the credential. Checkbox-style (non-guid) option sets still pass
   through unchanged.
2. **`main.py::ADVISORIES` / `_advise`** attach a `warning` to the emitted JSON for
   actions that succeed but leave an unintended state. First entry:
   `post-projects-by-id-instances-publish` explains publish-vs-launch and that a
   webhook-triggered flow needs no publish. Add one line per new footgun.
3. **`flowmodel/fevalidation.py::_default_datatype_check`** adds a `hint` to every
   `TYPE_MISMATCH` warning naming the expected vs actual type ("binds number; this
   property expects integer"). The `text` is unchanged for FE parity.

## Instance history is retention-bound - count and list disagree (verified 2026-08-06)

Three endpoints report on a process's runs and they are NOT consistent:

- `GET /api/Projects/{id}/instances/count` - can return a non-zero count
- `GET /api/Projects/{id}/instances` - returned an empty page for the SAME process
- `GET /api/Projects/{id}/history` - also empty for that process

So a non-zero count is not proof that any instance rows are retrievable: the
count survives the data-retention purge that removes the rows. Treat the count
as an upper bound only, and take `/instances` + `/history` as the authority for
"what can I actually inspect". If both come back empty, the run history is gone
(or the process never ran) - do not keep probing paging.

Paging/filter probing on `/instances` is a dead end when the rows are purged:
`pageNumber` 0 and 1 behave identically (the response always echoes
`pageNumber: 1`), and `filterStatus` accepts only some values - 2, 3 and 4
return **HTTP 400**, while 1 and 5 return an (empty) page. Paging past the end (changed in
v3.0.0, 2026-10): a `pageNumber` beyond the last page now returns the LAST page again, with
`pageNumber` echoing the page served, instead of an empty page. So "page N+1 is empty" no
longer proves the end; stop at `ceil(totalItemCount / <requested page size>)`.

**Per-process schedules:** `GET /api/Projects/{id}/restricted/schedules` does
NOT return a `schedules` key - it answers with the flow object (id, title,
variables) and nothing else, so it cannot be used to decide whether a process is
scheduled. Use `GET /api/Schedules` (workspace-wide) instead and match on the
`processName` field of each row.

**`GET /api/Actions?getFullAction=true` is about 2x slower than `getFullAction=false`,
and that is all. RETRACTED: the earlier claim that it "hangs for minutes" did not
survive re-measurement.** Measured on a deliberately quiet instance, three repeats
each: `=false` 1.76-1.81s for a 280 KB payload, `=true` 3.55-3.64s for a 794 KB
payload. Twice the time for 2.8x the bytes, with no outliers. Every other endpoint
measured in the same window was also healthy (`check-auth` 1.1s, `list-processes`
0.8s, `GET /api/DataTypes` 0.9s, `GET /api/Projects/{id}` 1.5s, `/restricted` 0.9s,
`POST /api/Projects/validate` 3.0s, `flow-lint` 3.8s, `export` 4.2s).

The stalls that produced the original claim were **contention, not the endpoint**:
concurrent tool invocations competing for one session, which this file already warns
about two paragraphs down ("a killed shell does not kill the tool's Python child").
Diagnose a slow catalog fetch as an orphaned-worker problem first. The DTO builder's
`prepare_ctx` does call this endpoint on every `process-create` / `process-edit`
including `--dry-run`, so it is on the hot path and worth ~3.6s of budget, but it is
not pathological.

**The trap below is unaffected by the retraction and still stands. Do NOT "fix" a
slow catalog fetch by switching to `getFullAction=false`:** `catalog_index(extra=live)` lets LIVE entries WIN
over bundled ones, and the lightweight variant omits `configuration`, so stub
entries would silently replace complete templates and every property binding in the
built DTO would break. The live fetch exists only to pick up custom/connector
actions; a flow built purely from stock actions is served correctly by the bundled
catalog alone.

**The client's HTTP knobs are `read_timeout=` and `deadline=`, NEVER `timeout=`.**
`ProcesioClient.request()` (and `.get/.post/...`) take `read_timeout` (per-socket
read) and `deadline` (TOTAL wall-clock; class-aware default ~90s GET / ~180s write;
raises `DeadlineExceeded`). There is no `timeout` parameter, so passing `timeout=`
raises `TypeError: request() got an unexpected keyword argument 'timeout'` on the
FIRST call, before any HTTP. This bit the DTO builder's catalog fetch SILENTLY:
`prepare_ctx` wraps the live-catalog call in `except Exception` and falls back to the
bundled (built-in-only) catalog, so a `timeout=` typo there meant the live fetch
ALWAYS raised and custom/connector actions NEVER loaded. The only symptom was
`process-create` / `process-edit` failing with `unknown action '<name>' - not in the
action catalog` for every connector (by name AND by actionId). When a build cannot
see a custom action, suspect the fetch raised (wrong kwarg, auth, or scope) before
suspecting the endpoint.

**Custom/connector actions are merged into the build catalog from a SEPARATE, narrow
fetch - not just the full catalog.** `prepare_ctx` fetches two live sources
independently: the full `GET /api/Actions?getFullAction=true` (built-ins + custom,
slow) AND the scoped `GET /api/Actions/node?getFullAction=true&isCustom=true` (only
the workspace's connectors, small and fast). The scoped result is merged in
UNCONDITIONALLY, so ANY custom action installed in the workspace resolves by name or
actionId with no per-action code, even when the full fetch is slow or omits it. Both
calls are scoped by the `workspaceid` header, so a `process-create` that references a
connector MUST pass `--workspace-id <the workspace that holds the connector>` or the
action will not be found. A workspace's custom actions are, by their nature,
undocumented, so when a request might map to one, DISCOVER what the workspace has with
`customaction-list --workspace-id <ws>` (name + ports + id) and use it in the process;
`process-create`/`-edit` and `customaction-test` all resolve those actions
automatically through this same merged catalog.

**A killed shell does not kill the tool's Python child.** Wrapping a long PROCESIO
call in a shell timeout leaves the worker running against the API; several
abandoned workers then compete for the same session. Check for and reap orphans
before retrying a call that appeared to hang. Run the call as `( exec timeout -s
KILL <n> <python> ... )` so the shell is REPLACED by the worker and the kill lands
on the process that actually holds the connection. Because abandoned workers keep
issuing requests for as long as they survive, they are a **plausible (unproven)
contributor to later 403s and to slow/stalling heavy endpoints** on the same
instance - treat a rate-limit or stall that follows a burst of killed calls as
possibly self-inflicted before reporting it as a platform fault.

**Concurrency: a PROCESIO instance is shared across every session and tool run.**
Heavy writes from ONE working session (form create/delete, process-edit) coincide
with heavy READ endpoints stalling for another - the full-object reads
(`GET /api/Projects/{id}`, `GET /api/Projects/{id}/restricted`,
`POST /api/Projects/validate`, Transport `export`) degrade first and hardest,
while light endpoints (auth, project LIST, flow-lint) stay sub-second throughout.
Before diagnosing a stall as a platform fault, enumerate the OTHER live processes
hitting the same instance (`ps` for concurrent tool invocations, including other
agent sessions and other workspaces/profiles) - contention from a parallel session
reproduces the exact same signature and is the cheaper explanation.

## Instance variables: `/status` needs `flowTemplateId`; a 450 means the QUERY was incomplete

**CORRECTED 12/08/2026. The earlier version of this section was WRONG** and is
kept only as a warning about how the error text misleads. It claimed that
retrospective instance-variable reads fail platform-wide. They do not.

`GET /api/Projects/instances/{id}/status` **requires a `flowTemplateId` query
parameter.**

| Call | Response |
|---|---|
| `/api/Projects/instances/{id}/status` | HTTP 400, `[{"statusCode":450,"value":"Database requested information not found.","target":"flow"}]` |
| `/api/Projects/instances/{id}/status?flowTemplateId={processId}` | HTTP 200 with the full record, variables populated |

So the 450 reports an **incomplete request**, not a missing record and not a
retention purge. Variables, including the base64 content of submitted input
files, are readable from a completed instance for as long as the record is
retained. The tool's own poll loop passes `{"flowTemplateId": args.id}` on this
route, which is why polling during a run always worked while ad-hoc reads did
not.

Two related claims in the earlier version also did not reproduce and are
withdrawn: `/instances/{id}/output` returns HTTP 200, not a 500 wrapping a 403;
and `/api/Resources/analytics/instances/{id}/details` can return an empty array
even for an instance that ran (it is per-workspace, see the
ResourceTrackingConfig note).

**The lesson worth keeping:** an error string naming a database and a missing
record sent several sessions after a retention or existence problem, when the
request was simply missing a parameter. Before believing a 450 here, add
`flowTemplateId` and read it again.

Capturing variables from the synchronous run response is still the simplest
route when you already have the response in hand, but it is a convenience, not a
necessity.

## Fingerprinting a flow: hash it CANONICALLY, never the raw bundle

A `.procesio` export carries a **top-level `TimeStamp` recording when the export
ran**, so two exports of a byte-identical, untouched flow produce **different**
sha256 digests. A hash of the whole bundle is therefore not a fingerprint: it
cannot reproduce, and any change-detection gate built on it fires on every run.
Verified 12/08/2026 - two exports taken 11 minutes apart, no edit between them,
differed only in `TimeStamp` (`…05:02:12` vs `…05:13:26`) yet hashed
`097d4975…` vs `a5309e50…`.

**Fingerprint like this instead:** parse the bundle, drop the top-level
`TimeStamp`, re-serialise with sorted keys, hash that. Corroborate with two
independent signals that do NOT move on their own - the flow's `updatedOn`
(compare to the second) and the action count. In the same test the canonical
digests matched exactly (`4a03a97c…`) while `updatedOn` and action count were
identical, which is what proves the process was untouched.

**Operationally:** treat a raw-bundle hash mismatch as a defect in the
measurement until the canonical hash disagrees too. A gate that fires on every
run trains people to wave it through, which costs more than having no gate.

## Verifying a run actually executed: both signals LAG, and null is not zero

Terminal status carries almost no information here (a run can report finished
having executed nothing), so execution must be verified separately. Two signals
exist and **both are eventually consistent**, so neither is usable as an
immediate check straight after a run:

- `GET /api/Resources/analytics/instances/{id}/details` - returns an EMPTY array
  for a few seconds after a run that demonstrably executed, then fills in with
  real per-action rows. Verified 12/08/2026: two runs read as empty immediately
  and, re-read moments later, both returned `Node totalRuns 3` and
  `File To Base64 totalRuns 1`.
- `/history` - the instance simply is not there yet for a short window after the
  run, so `actionsConsumed` reads back as **`null`**.

**`actionsConsumed: null` means the instance is not yet in `/history`. That is
ABSENCE OF EVIDENCE, not evidence of zero execution. Only an explicit `0`
counts as a void signal.** Treating null as zero condemns healthy runs.

**The void test:** a result is void only when analytics is empty **on re-read**
AND `actionsConsumed` is an explicit `0`. One signal alone never settles it,
and neither signal settles it immediately.

**The reliable immediate source is the synchronous RUN RESPONSE**, which returns
the full `variable` map at execution time. Reading variables back later also
works, provided `/instances/{id}/status` is called WITH `flowTemplateId`; a 450
there means the query was incomplete, not that the data is gone.

## Action catalog schemas: the list hides them, the detail exposes them

`GET /api/Actions` (the toolbar catalog) returns each action's identity
(actionId, name, description, ports, permissions, documentation URL) but its
`prototypes` array can come back EMPTY, so the list is NOT a source for an
action's parameter schema. `GET /api/Actions/{actionId}` returns the full
side-panel configuration DTO (grouped `configuration[].settings[]` with
`dataTypeId`, `label`, `type`, `direction`, `isRequired`, `expects`, `isList`,
`rowId`), i.e. the real I/O contract. Verified 12/08/2026 against the "Data
Store" action. Rule: enumerate with the list call, read schemas with the detail
call, never assume the list carries them.

## DataStore (live from 12/08/2026)

- One toolbar action, verbatim name **"Data Store"** (grouping
  `DataStoreConnector`): row-level insert / select / update / delete on a Data
  Store table, with Where / Sort By / paging settings and outputs Result Rows,
  Total Count, Affected Rows. Docs: docs.procesio.com/how-to/data-store.
- Table management and API-side queries are a separate REST surface (in live
  swagger v1.19, not necessarily in older bundled copies): `/api/DataStore`
  CRUD, `/{id}/column`, `/from-json`, `/from-data-model`, `/{id}/rows`,
  `/{id}/rows/filter` (POST, the queryable-ledger read), import/export jobs,
  plus read-only `/api/Form/dataStore/{id}/rows[...]` variants.
- The bundled endpoint index predates such releases; for anything released
  after the bundle, grep the LIVE swagger.json rather than `list-endpoints`.

### ⚠ Live-confirmed on a clock build (2026-09-01) - six facts a store-binding card meets

Measured end to end while binding a store from scratch. Kept generalized; the specifics that
ARE the knowledge are kept.

1. **`datastore-create` persists the full typed schema on the POST - no follow-up PUT.** A
   `DataStoreMetadataDto` with typed `columns` (each `{name, dataTypeId, isPrimaryKey?,
   isRequired?}`) and even a **composite** PK (two `isPrimaryKey:true` columns) sticks on
   `POST /api/DataStore`; read it back with `datastore-get` and the columns + PK are present, with
   the four system columns (`CreatedOn/UpdatedOn/CreatedById/UpdatedById`) appended. The two-step
   "POST name, then PUT columns" the older note implied is not required on this version.
2. **DS-07 confirmed, and the accepted grammar bounded.** A DateTime writes as
   `YYYY-MM-DDTHH:mm:ss`; a trailing **`Z` is rejected `HTTP 400` "One or more values are
   incompatible with the column type."** A **space** separator and **sub-seconds** are tolerated on
   input but **normalised to `T` + whole seconds** on read. So establish the format before schema
   design and fix ONE timezone convention (values are stored as written, no conversion).
3. **DS-06 confirmed by contrast.** The literal `99999.99` → an **Integer** column stores `100000`
   (silent round); the same value → a **Double** column stores `99999.99`. Money is Double.
   (Changed in v3.0.0, 2026-10: the silent round is gone, a non-whole number into an Integer
   column is now refused HTTP 400; see "Data Store row values are typed before any SQL runs"
   below. Money is still Double.)
4. **⚠ DS-01 does NOT reproduce on the unified `rows/filter` path.** Against a mixed true/false set,
   a Boolean `equals` filter returns the TRUE rows (and `equals false` the FALSE rows); `istrue`/
   `isfalse` also correct. The historic "Equals-true returns FALSE rows" defect was the OLD
   query-string `GetRows` path; the filter-tree read the tool uses evaluates booleans correctly.
   Prefer `istrue`/`isfalse` for clarity, but `equals` is not broken here. A boolean filter value
   must be a JSON boolean or `"true"`/`"false"` string - an **int `1`/`0` is rejected 400**.
   (Changed in v3.0.0, 2026-10: `1`/`0` is now accepted on filters and on writes.)
5. **A batch `datastore-add-rows` requires a UNIFORM column set across every row** - heterogeneous
   keys → `400` "All rows in a batch must have the same set of column aliases." Send every row
   full-column with explicit `null` for absent values (a **null DateTime is accepted**). Judge the
   write by the **count read back** (`datastore-get-rows` → `rows.totalItemCount`), not `affectedRows`.
   The tool's `datastore-get-rows` result shape is `{columns:[…], rows:{totalItemCount, pageNumber,
   pageItemCount, pageItems:[…]}}` - the rows nest under `rows`, not at the top.
6. **In a process (compact builder): a Data Store SELECT-all builds; a write does NOT.** A `Data
   Store` action with `Operation:"SelectRows"` binding `Result Rows` (a json list var) + `Total
   Count` (an **integer** var - a Double is rejected) builds and runs through `process-create`. But
   the builder has **no handler for `Set Values` (`data-store-mapper`) or `Where`
   (`data-store-decisional`)**, so an INSERT/UPDATE/filtered-SELECT is not builder-expressible - the
   write path needs a `Call API` step + a bound REST credential (excluded from a pack export) or raw
   mapper splicing. This is the mechanical reason a pure-compute process ships as a pack and a
   store-writing one does not. `get-datatypes-count` does **not** count store-backing data models, so
   the datatype floor is insensitive to store create/drop; the **datastore count** is the floor that
   moves. `get-projects` lists flows by **`title`** (the `name` field is null) and returns promptly
   (it does not hang like `get-process`).

### Data Store row values are typed before any SQL runs (changed in v3.0.0, 2026-10)

Insert, update and filter operands are converted to the column type first, so a bad value is a
400 instead of a silent coercion or a MySQL error:

- **Integer:** whole numbers within int64 only. `2.5` or `99999.99` is refused (it used to round).
- **Boolean:** `true`/`false` in any case, `1`/`0`, or a JSON bool, on writes AND filters (an
  int filter used to be 400; a string `"true"` on write used to fail with MySQL 1366).
- **Guid:** must parse; junk is refused. **Float/Double:** any number.
- **Blank** on a typed column becomes NULL, so a blank in a required column counts as missing.
- **DateTime** is still passed as text (the grammar in item 2 above still applies).
  **JSON** columns must parse as JSON.
- LIKE operands are always text. On JSON-backed columns Equals/NotEquals compare as JSON and
  In/NotIn become an OR chain.

Two error formats, depending on which service refuses the value:

- Web-Api write path: `400` ApiError `INVALID_REQUEST`, target `rows` or `values`, text
  `Data Store row value for column '<display>' (<Type>): value '<value, cut at 64 chars>' is not a valid <Type>.`
- Data-Store service: `Value for column '<display>' must be a whole number.` (or `a valid GUID`,
  `a number`, `true or false`, `a date`).

Match on the column display name in either text; the value is truncated at 64 characters.

## API-key scoping is strict: cross-workspace reads answer 403

A workspace-scoped API key returns **HTTP 403 "Unauthorized"** for a request
carrying any other `workspaceid`, even for read-only listings the key's user
could see in the UI. (`GET /api/Workspaces` still lists sibling workspaces the
account can see; visibility in that listing does not grant request scope.)
Consequence: cross-workspace probes/reads need a userpass profile with
`--workspace-id`, and any cross-workspace CALLER of a process integrates via
Call API with an API key for the TARGET workspace, never by assuming shared
scope. Verified 12/08/2026.

## Recording state is per-workspace and off by default on fresh workspaces

`GET /api/ResourceTrackingConfig` (with the workspace scope) returns
`isRecordingEnabled` for the ACTIVE workspace; a freshly created workspace
reads `false` until someone enables recording in workspace settings. Any plan
that relies on instance recording must probe this flag per workspace, never
assume it. Verified 12/08/2026.

## Node action injection RAW-INSERTS the value - never inject free-form text (2026-08-08)

`<%N%>` in a Node's `Code` template is a **literal text splice**, not a JSON-encode. This has a sharp consequence for which variables are safe to inject:

- A variable whose value is **valid JSON** (a sheet read `{"values":[...]}`, an API response) is safe bare-injected: `var x = <%0%>;` becomes `var x = {"values":[...]};` - a valid JS literal. This is why `PICK`/`PARSE` work.
- A **plain-text / free-form** value is NOT safe. `var g = <%0%>;` with the value `hello "x"\nworld` splices in raw → `var g = hello "x"[newline]world;` → **syntax error**, and the Node silently returns null. Even an **empty** value breaks it: `var g = ;`. (Confirmed: a Google-Doc export injected bare produced an empty `textBody`, so the downstream Gemini call got no `contents` and returned 400.)

**Rule:** never inject Doc/HTML exports, user prose, or any free-form string into a Node. Source arbitrary text from **inside a JSON structure** - e.g. put the text in a **sheet cell**, read the row via the Sheets API, and reference it as a field of the safely-injected object (`bp.brand_guide`). The object carries the escaping for you. (This is why the social brand *guide text* lives in a `brand_packs` sheet column, while the Drive folder holds only binary assets like reference images.)

If a possibly-empty value must be bare-injected anyway, wrap it so empty stays valid syntax: `var v = (function(){return <%0%>;})();` (empty → `return ;` → `undefined`).

**Addendum (2026-08-08):** even a JSON-ENCODED string is not enough when the value transits process
variables: **the platform converts the two-character `\n` escape into a REAL newline** before the Node
splice (same family as the `join('\n')` collapse), un-terminating the injected literal - while `\"`
survives intact (verified by bisection: `"hello"` OK, `"has \"inner\" quotes"` OK, `"two\nlines"` dies).
Transport recipe for free-form text into a process input: strip/replace backslashes, JSON.stringify,
then replace the `\n` sequences with a token (e.g. `%%NL%%`); the receiving Node bare-injects inside an
empty-safe IIFE `(function(){return <%N%>;})()` and decodes with `split('%%NL%%').join(String.fromCharCode(10))`.

**Addendum (2026-08-28, Process-Library card audit): the injection CONTEXT sets the failure
class, and a backtick is worse than a quote.**
- **bare** `var g = <%0%>;` → a quote / newline / empty value is a SYNTAX ERROR → the Node returns null (a silent DoS).
- **double-quoted** `var g = "<%0%>";` → a `"` in the value breaks the literal (DoS); `${}` stays inert.
- ⚠ **backtick** `` var g = `<%0%>`; `` → a value containing `${…}` **EXECUTES** as a template expression (measured under Node v24: `${(7*7)}` → `49`), and a backtick in the value breaks out into code. **This is code execution, and Node actions have open outbound network (A-34), so it is exfiltration-capable.** Bounded only by who can set the variable (a private form → authenticated).
- **The two SAFE patterns, both proven:** base64-encode a file's bytes before injecting (the base64 alphabet carries no break / `${` / backtick char), and inject a **structure** bare (the platform JSON-encodes it into a valid, inert literal). A `.replace(/[^A-Za-z0-9+/=]/g,"")` *inside* the code does NOT help - the backtick has already evaluated any `${}` before that line runs.

**Audit signature in an exported pack:** a variable whose `DataType` is `String`/`DateTime` (a free scalar)
and whose `Type` is `10` (an INPUT) appearing inside a `code-editor` setting's **resolved** `value`
(its GUID spliced where the `<%N%>` was - `CustomData…settings[].value` keeps the resolved copy, the
`Parameters[].Value` keeps the `<%N%>` template). A String input in a code-editor value is the sink;
read the delimiter around the GUID (backtick / dquote / bare) for the class. Worth a reusable
detector that resolves every site → variable → datatype → context and tallies error-port
consumption and provisioning bindings. Recurring real sink across the processes audited so far:
**date/period inputs** spliced raw into a Node; file content and structured results were correctly defused.
Live example: `social_media/Set Decision`'s `editedCopy` (multi-line captions with quotes land intact).

## Call API - absolute URLs, response outputs, LinkedIn recipe (2026-08-10)

- **How a Call API on a REST credential builds its URL (Process-Execution v3.2.0, prod since
  2026-11-16, measured 2026-11-30 on a credential whose base URL has a path):**
  - a relative `Endpoint` is appended to the base URL, path included
    (base `https://host/a/base` + `/rel?x=1` -> `https://host/a/base/rel?x=1`);
  - an absolute `Endpoint` on the base URL's origin (same scheme, host and port) is sent as written,
    with its own path; the base path is dropped (`https://host/get?x=1` -> `https://host/get?x=1`);
  - an absolute `Endpoint` on any other origin is refused before anything is sent. The action fails
    on its error port with "The endpoint is an absolute URL whose scheme, host or port differs from
    the base URL. Use a relative endpoint or an absolute URL on the base URL's origin." (a synchronous
    run still ends with status 50 when the error port is wired, the message in `error[].errorMessage`).
  Before that release (source of v3.1.0) an absolute endpoint never left the credential's host: one
  whose text contained the base scheme and host was ignored and the call went to the bare base URL
  (its path lost), and any other was appended to the base path (seen as a 405 from the base host).
  ⚠ **A REST credential with NO base URL** (allowed since Web-Api v3.3.0) is the other way round:
  the endpoint must then be an absolute http(s) URL and is sent as the whole URL, so the credential's
  key or token goes to whatever host the endpoint names. A relative one fails with `Invalid URL:
  <endpoint>`, an empty one with `Missing request URL.`; a connector or custom action gets "The
  credential has no base URL, so the endpoint must be an absolute http or https URL." Keep a base URL
  on any credential that carries a secret, so an endpoint built from data cannot send it elsewhere.
  The rule stands with a base URL: one credential reaches one origin. To call a DIFFERENT host than
  the credential's base (e.g. a pre-signed upload URL), create a SECOND credential whose base IS that
  host and pass only the PATH+QUERY as the endpoint (or an absolute URL on that origin).
  Endpoint-with-query is safe when the credential injects its key as a HEADER (the double-`?` clash
  only exists with query-param key injection). The same release resets the request headers for each
  call (PRC-5968), so a header no longer carries over from one Call API request to the next.
- **`Response Status` binds an INTEGER variable** (config var type `integer`) - binding a text var
  fails BE validation with "data type mismatch" (statusCode 142). `Response Headers` binds a text/json
  var and is the ONLY place some APIs return the created id (LinkedIn `/rest/posts` → `x-restli-id`
  header, empty body). `Response File` turns the body into a File var (works with Drive
  `files/{id}?alt=media` for real binaries - do NOT use the public thumbnail endpoint from code;
  it 302s into HTML error pages for non-browser clients).
- **`Response File` cannot capture a CHUNKED binary response.** An API that streams its audio/binary
  with `Transfer-Encoding: chunked` and no `Content-Length` (OpenAI `POST /v1/audio/speech` does, for
  every `response_format`) fails the node with `File upload failed for file.<ext>`, and the same call
  with `Response Body` instead returns HTTP 200 and an EMPTY body. It is not the format or the file
  name: wav and mp3 both fail, while Drive `alt=media` (sized response) works. Workaround: call such an
  endpoint outside the process (a local script or a custom action that buffers the stream), or use a
  provider endpoint that returns base64 in JSON. (Seen 2026-10-18 voicing a property video.)
- **Path parameters containing URNs must be pre-encoded** (`encodeURIComponent` in a Node) before
  endpoint injection - raw `urn:li:...` colons in the path 400.
- **LinkedIn REST versioning:** `LinkedIn-Version` header is REQUIRED (YYYYMM); an inactive version
  fails with 426 NONEXISTENT_VERSION - probe for a live one (202601 verified live 2026-08-10) and
  expect to bump it over time. `X-Restli-Protocol-Version: 2.0.0` alongside.
- **Delay action shape** (proven in production): `{"Delay Type": "1", "Delay value": {"value":
  {"value": "<n>", "interval": 2}}}` = n MINUTES.

## Empirical reliability profile (2026-08-11)

Learned driving a form + its processes hard against the live Web API. The operating
doctrine distilled from this lives in `agents/procesio/PROCESIO-API-RELIABILITY-DOCTRINE.md`
(`run-agent.py procesio guidance --topic reliability`); this section records the raw
findings and the design decisions they drove.

**What stalled, what didn't.** With multiple calls in flight (synchronous `run-process`
executions mixed with definition GET/PUTs), `GET /api/Projects/{id}` (~120 KB) and
`GET /api/FormTemplate/{id}` (~420 KB) stalled for minutes and had to be killed;
strictly sequential calls to the same endpoints then succeeded. Consistently fast
throughout: `POST /api/Projects/{id}/run`, `GET /api/Schedules`, `GET /api/Projects`
(list), `form-set-code`. Stalls were intermittent, not size-deterministic. **Rule:
one PROCESIO call in flight at a time** (doctrine §1).

**Hypothesis verdicts.**
- **No total client deadline - CONFIRMED (root cause).** `requests`' scalar `timeout`
  is a per-read *inactivity* guard, not a wall-clock ceiling: a connection that is
  accepted then dribbles/held never trips it, so a stalled call ran until SIGKILL - no
  structured timeout ever surfaced. Fixed: `reliability.run_with_deadline` imposes a
  class-aware TOTAL deadline (reads ~90 s, writes ~180 s) on a daemon thread →
  `deadline_exceeded`. `run-process` is exempt (a synchronous run legitimately takes
  minutes; aborting client-side does NOT stop the server run).
- **Queueing vs flakiness - UNTESTED hypothesis.** That definition reads/writes queue
  behind saturated execution capacity (finite EEs; a many-action process consuming
  them) is the leading explanation but was NOT proven with a controlled experiment.
  Treat it as a hypothesis. The platform DOES expose the shape that would confirm it - 
  `GET /api/analytics/executionEnvironment/concurrency` returns per-workspace
  `instancesInRun` / `instancesInWaiting` / `maxThreads` - but with an apikey and no
  date range it returns a zeroed epoch skeleton (needs a range and/or
  `MasterWorkspace.Read`). Because it is unproven, the fix is NOT a concurrency
  governor; it is the sequential-calls rule plus the deadline that makes any stall
  surface.
- **Empty-body PUT can lie - CONFIRMED.** A `put-projects` returned success with an
  empty body while the change did not persist. Behavioural verification (run the
  process, observe) is the only trustworthy check; a re-read/diff is second best. Never
  trust a write's own echo. `put-projects` now warns on an empty body.

**Workspace is never idle.** Server-side schedules (a dispatcher tick every few
minutes, token refreshers, reconcilers) execute processes around the clock; the client
cannot see them. When latency looks wrong, check `GET /api/Schedules` next-run times
before blaming your own call.

**Guardrails shipped** (all offline-tested; opt-outs `AAT_PROCESIO_NO_DEADLINE=1` /
`AAT_PROCESIO_NO_RETRY=1`): total class-aware deadline; GET-only retry on
`429/502/503/504` + network errors with jittered backoff (POST/PUT NEVER retried - a
retried execution double-runs, a timed-out write may already have applied);
`put-projects` empty-body warning; `form-update` DTO lints (phantom `parentId`,
duplicate id/name, `{"Data":{…}}` wrapping mistake, multiple-select missing `isList`);
`form-set-element-event --replace-action` (replace one action's events, keep the rest
in order - bare `--replace` warns before discarding more than one).

## Custom actions - upload, naming, and Min/Max fields (live-verified 2026-08-10)

**A value-type input with no `DefaultValue` fails at RUN time, and the seed is where it
bites.** The designer instantiates every property when an action is dropped, so a `bool`,
`JObject` or `JArray` with no `DefaultValue` reaches the engine as an empty string. The
platform's `TypeConverter` guarded the empty string only for numeric types, so every other
type threw `Value could not be converted to property TYPE` - a message that names no
property, on an action the designer reports as valid. Seeding a built-in connector has the
same trap from the other side: write `properties.Value` as `NULL` and you drop the
decorator's `DefaultValue`, reproducing the failure in SQL.

Seed `'False'` for a bool, `'{}'` for a JObject and `'0'` for an int. An empty `JObject`
parses and is then skipped when the request is built, so the default changes nothing that
reaches the vendor. Outputs deliberately keep `Value = NULL`: they are not bound on the way
in.

The platform guard has since been generalised, so an OPTIONAL empty input normalises to
null, while a REQUIRED non-nullable value type is rejected with `Input '<name>' is required
but was empty`. Numerics keep their long-standing behaviour of becoming null, because
changing that would alter processes already running.

Learned while installing and exercising an uploaded `.nupkg` connector end to end.

1. **The designer display name comes from the `name` REQUEST HEADER, not the package.**
   `POST /api/actions` takes `name` and `path` as `[FromHeader]` values, and the
   backend assigns `actionTemplate.Name = headers.ActionName`. The assembly's
   `ClassDecorator.Name` is validated as non-empty and then **discarded**. Upload
   without the header and the action installs with an EMPTY name: it appears in
   `/api/Actions/node` but a designer cannot find it in the toolbar. `Description`,
   `Tooltip`, `Shape`, `Classification` and `IsTestable` DO come from the decorator - 
   only the name is header-driven, which is why the omission looks like a package bug.
   `customaction-upload` now always sends a name (`--action-name`, defaulting to the
   package stem) and `--icon-path`. The icon likewise comes from the `path` header, not
   the package: `--icon-path` takes a Material icon name (e.g. `assignment`,
   `description`, `insert_drive_file`, `text_snippet`) or a PROCESIO `icon-*` name
   (e.g. `icon-html`, `icon-pdf`). Omit it and the action shows no icon, so
   `customaction-upload` DEFAULTS the `path` header to `icon-custom-action` and
   returns a `warnings` entry; pass a relevant icon. Discover valid names from the
   `icon` field of existing actions in `GET /api/Actions`.

   **A custom action registered via `POST /api/actions` is stored with
   `createdOn`/`updatedOn` = `0001-01-01T00:00:00` (.NET `DateTime.MinValue`) and
   shows "created on year 1" in the designer.** This is a BACKEND bug, confirmed with
   a designer HAR: the UI's upload is BYTE-IDENTICAL to the CLI's (multipart `package`
   + `name`/`path`/`workspaceid` headers, no date field), and the UI-uploaded action
   comes back with the SAME `updatedOn=0001-01-01`, `createdOn=null` - so it is NOT
   client-controllable (UI and CLI send the same request). Tellingly the registration
   DOES set `createdById`/`updatedById` (a real user id) but leaves the matching `*On`
   dates unset; built-in actions carry a real `updatedOn`. Nothing on our side fixes
   it (date as headers and as multipart form fields are both ignored; the `.nupkg`
   entry timestamps are ignored; there is no action-template PUT/PATCH). The fix is
   BE: stamp `createdOn`/`updatedOn = UtcNow` on custom-action registration, next to
   where it already sets `createdById`/`updatedById`. The icon likewise comes from the `path` header, not
   the package: `--icon-path` takes a Material icon name (e.g. `assignment`,
   `description`, `insert_drive_file`, `text_snippet`) or a PROCESIO `icon-*` name
   (e.g. `icon-html`, `icon-pdf`). Omit it and the action shows no icon. Discover valid
   names from the `icon` field of existing actions in `GET /api/Actions` - that is the
   exact vocabulary the designer's icon picker accepts.

2. **A failed upload still burns the version.** Package validation runs AFTER the
   package is pushed to the internal NuGet repository, so a rejected upload leaves that
   PackageId+Version registered. Retrying the same version fails with statusCode **207**
   ("Failed to upload Action Template package to repository") - which reads like an
   infrastructure fault but means "duplicate version". **Increment the version after
   every failed attempt, not only after a successful one.** Use 3-segment SemVer.
   The same 207 ("Internal Error!") comes back for a successful upload too, once its custom
   action is deleted: the repository keeps every PackageId+Version it was given, so a NEW
   package (different content) under an id and version it already holds is refused, while
   the byte-identical file uploads again without complaint (seen 2026-10-29). AI Connector
   Builder packages all start at `1.0.0.1` and the model picks the package id, so two builds
   of a similar connector can collide: set a higher version at the Plan stage
   (`connector-builder set-version`) before uploading a rebuild.

3. **Decorator constraints enforced at upload** (`statusCode` → meaning):
   - `265` / `266` - `Min`/`Max` are accepted only on a **non-nullable `int`**. An
     `int?` is rejected. `261` accompanies it when `Validator.Expects` no longer
     matches the property type.
   - `151` - a literal bound to a `Min`/`Max` property is outside the allowed range;
     rejected by the BACK END, so `--force` cannot bypass it.

4. **A `Min`/`Max` number property is effectively LITERAL-ONLY.** Binding a process
   variable to one produces designer errors `LIMIT_NAN` + `LIMIT_RANGE` (the validator
   evaluates the `<%N%>` binding token as a number). Force-saving past the designer
   does not rescue it: at run time the value **does not arrive** - the platform
   substitutes the property's `Min`, silently. Net effect: any run-time range guard
   inside the action is unreachable, and the field cannot vary per run. When authoring
   a connector, choose designer-enforced `Min`/`Max` with a fixed literal, OR omit
   `Min`/`Max` and guard at run time to keep the field bindable - not both.

5. **An unselected credential is NOT null in the action.** The platform injects an
   `APICredentialsManager` with a non-null `Client`; only `CredentialConfig.Host` is
   empty. Actions that null-check the manager or client will pass the guard and then
   fail deep in the HTTP layer with `Invalid URL: <relative path>`. Check `Host`.

6. **`POST /api/Actions/test` (the side-panel test) delivers its result ASYNCHRONOUSLY**
 - over SignalR to the designer, OR via a polling GET for a headless caller. The
   POST only STARTS the test and returns `{testActionInstance: {gid}}` with a
   SERVER-assigned gid (NOT the `Gid` you send). Poll `GET /api/Actions/test/{that
   gid}` until a terminal status: **40 = finished (outputs in `testResult`), 90 =
   failed (`errorMessage` = the exception, `errorCode` the code, outputs null)**; the
   result row 500s until it is written, so treat a 500 as "not ready, keep polling".
   `testResult` is a JSON string mapping each OUTPUT variable id to its value. The
   request mirrors a process node: declare a VariableDto per input/output (Type 10
   INPUT / 30 OUTPUT), bind each `Action.parameters[].TabPropertyId` to its variable
   (`Value="<%N%>"`, `Variable=[{id:N, variableId}]`), and put the input values in
   `TestValues` (`{VariableId, Value}`). `customaction-test --action <name|id>
   --values '{label: value}'` builds all of that from the catalog (built-in OR a
   workspace custom action) and polls; `--body` passes a raw DetailedTestAction.
   Building a process and running it `run-process --synchronous` (status 50/40)
   remains a fine end-to-end oracle too.

7. **Forms work in the personal workspace; only a workspace CUSTOM URL does not.** A form,
   with its process and credential, can be built, run and submitted in the personal
   workspace like in any other. Do not read what follows as "the personal workspace cannot
   do forms" - that is false. The single thing it cannot do is publish a form under a
   workspace **custom URL**: `POST /api/CustomUrl/FormTemplate` fails with statusCode
   **1008** ("Not working on workspace") unless the call is scoped with a `workspaceid`
   header, and the custom URL only resolves when the form itself lives in that same
   workspace. A personal-workspace form has `workspaceId` all-zeros, so there is no
   workspace to scope the URL to. When a flow has to be reachable by a human through a
   workspace custom URL, build the whole chain (credential, process, form) inside one
   workspace.

## Forms: `form-create` takes an AUTHORING CONFIG, never a stored DTO

A form that already exists cannot be handed back to the create route. The two
shapes are different languages, and the gap is structural rather than a missing
field:

| Stored DTO | Authoring config (`dto/form/config.schema.json`) |
|---|---|
| elements carry a GUID `id`, a `configs` array, `parentId` | nested `children`, **no `id` property exists** |
| `theme` = sections of properties | `theme` = flat `{cssVariable: value}` |
| RUN_PROCESS maps are GUID to GUID | wired **by name** |
| `dataModel` stored explicitly | **not expressible**, generated |

The schema sets `additionalProperties: false`, and `dataModel` is not among the
permitted top-level keys, so there is no passthrough. **Rebuilding an existing
form therefore requires a reverse transform (DTO -> config), not a copy.**

**Ids cannot be preserved across a rebuild.** `builder.py` mints a fresh GUID for
every element, config and event unconditionally; no code path accepts a supplied
id. This is not a fidelity loss in practice: the builder rebuilds the dataModel
paths against the ids it mints, so internal consistency holds. **The references
that survive a rebuild are the BINDING NAMES** (each element's `id`/`name`
config), which the wiring resolves against. Carry those verbatim and the form
wires itself correctly; a rebuilt form is nonetheless a NEW form with a new id,
so it can never be a drop-in replacement for the original.

**Reading a form back: there is no `get-form`; the `form-create` RESPONSE is the
readback.** Calling `get-form` returns `unknown action: get-form` - it is not a
registered action on this build. The `form-create` response already carries the full
stored form under `result` (`id`, `name`, `isPrivate`, `data.code` cleaned by the
server, elements), so **that response is the authoritative readback** - confirm
`isPrivate:true` from it, not from a follow-up call. An agent that creates a form and
then tries to verify its privacy with `get-form` hits the unknown-action wall and
reads a bare error where the answer was in hand. `form-delete --id <id>` removes a
form by id and returns `{deleted:true, id}`. ⚠ Observed once: a form created via
`form-create` was **not** surfaced by a subsequent `form-list` scoped to the workspace,
though the form existed and `form-delete --id` removed it - so do not treat an empty
`form-list` as proof the create failed; trust the create response and delete by id.

**`_set_config` fails silently.** It overwrites a config key only if that key
already exists on the golden control template in `dto/form/elements/<type>.json`.
A key the golden lacks is dropped with no error and no warning. Before trusting a
generated config, **measure coverage**: for every element, assert every source
config key exists in its golden. A silent drop is indistinguishable from success
in the response.

**Process variables resolve by name at build time, and an unresolved name passes
through as a literal string.** The result is a form that looks correct and runs
nothing. Gate on it: after building, assert every `inputMap`/`outputMap` `left`
matches a GUID pattern, and every `right` is a 4-part dataModel path.

**Map direction** (documented in `builder.py`, both maps put the process variable
on the LEFT; only which spec key names it differs):

    kind 'in':  {to: procVar,   from: formField}  -> left=pvar(to),   right=field(from)
    kind 'out': {to: formField, from: procVar}    -> left=pvar(from), right=field(to)

**`--dry-run` is the correct pre-write gate.** It builds the real DTO locally and
posts nothing, so assertions can run against the actual payload rather than the
config that produced it. Use it whenever a create is expensive to undo.

**Form-level CSS/JS (`Data.code`) is AES-encrypted, and a blob the public
renderer cannot decrypt prevents the form mounting at all** - a permanent
spinner plus `Malformed UTF-8 data`, every control lost, not merely unstyled.
A working form built through this route stores `code` as an empty string.
Express styling through `theme` and per-element `style` configs, which are
ordinary DTO fields, and leave `code` out of the config entirely.

## Editing a credential without destroying its secret

`credential-edit` is a **desired-state rebuild**: the DTO's `properties` list is
built only from the `properties` map in the config you pass, so **any property
you do not restate is DROPPED**. On a REST API credential that holds an API key,
a config carrying just `{"URL": ...}` wipes the key, and restoring it would mean
putting the secret back in plain text on a command line, which Hard rule 1
forbids.

**Use the raw `put-credentials` action instead when you only need to change one
field.** GET the credential, map its `properties` to `{id, value}` pairs,
substitute the one field, PUT it back. The DTO shape the tool's own builder
produces is:

```
gid, gtid, gtpid, name, tname, type, status, description,
properties: [{id, value}]
```

Restoration is then provably the original object, and the secret is copied field
to field inside the process without ever being rendered.

**Two related mechanics.** `config.template` on `credential-edit` is the
credential type NAME (e.g. `"REST API"`), not its guid. And option-valued
properties (`Authentication method`, `Method`) are GUID-valued: sending a raw
string saves fine and then makes every Call API run using that credential die at
runtime with `Unrecognized Guid format`.

**A Call API node references a credential by id and the URL lives in the
credential**, not in the process definition. So repointing an endpoint is a
credential edit and does not touch a frozen process.

## The Node action's library allowlist

`docs.procesio.com/how-to/node` publishes the libraries usable inside a Node
action, and it reads as an allowlist rather than as examples:

`uuid, axios, cheerio, underscore, ramda, validator, lodash, xml, hash.js,
html-to-json-parser, xml-js, moment, date-fns, marked, big.js, @faker-js/faker,
joi, mathjs, csv-parse, papaparse, simple-statistics, luxon, string-similarity,
qrcode`

**A Node BUILT-IN such as `crypto` is not on that published list** - but it
resolves anyway. `require('crypto')` and `require('https')` were both proven live
(see "Node scripting can do outbound HTTPS + crypto" above, and the table in
[PROCESIO-NODE-MODULE-WHITELIST.md](PROCESIO-NODE-MODULE-WHITELIST.md)). So read
the published list as what the docs promise, not as what the runtime allows: it
says nothing about built-ins either way, and its silence is not a negative
result. `hash.js` remains the documented route for hashing and HMAC, and is the
safer choice when you want to depend only on what is promised.

Imports are CommonJS `require()` only, and the page states plainly that the Node
action **does not support working with files**. Syntax errors set only the
`Error` output, leaving the value outputs null.

## Fetching the documentation

`docs.procesio.com` is **403 from the sandbox proxy** and reachable only from a
browser session. `/llms.txt` returns the index (345 pages); **`/llms-full.txt`
returns the entire corpus in one document** (~1.2 MB). The route
`/llms.mdx/{path}/content.md` that older notes cite **returns 404**.

## `process-edit` is a desired-state rebuild, not a patch

`process-edit` PUTs the WHOLE process. Every field you do not restate is
replaced by whatever is in the config you pass, so **a second edit to the same
process silently reverts the first** unless the first change is carried forward
into the second desired state.

The response is `{"edited": true, ...}` either way. **A revert is invisible in
the response**, and it is equally invisible in any check that only exercises the
part you meant to change.

Two consequences worth designing around:

- When making N edits to one process, either build ONE desired state carrying all
  N, or read the live definition back between edits and carry each landed change
  into the next payload. Reading it back from a local build file is not enough:
  that file is the last state you *authored*, not the state that is *deployed*.
- Verify each edit with a check that would fail if an earlier edit had been
  reverted, not only with a check aimed at the newest change.

The same shape applies to any PROCESIO desired-state action (`credential-edit`,
`datatype-edit`, `form-edit`): the DTO is the complete object. `form-update`
exists precisely because it deep-merges a patch instead of rebuilding, and it is
the safer choice when only one field should move.

**Say it in the action's own description, not only here.** A caller that reaches the
tool through the manifest never opens this file, and the word "desired-state" in a
one-line description does not carry its consequence: an agent holding the arg schema
still assumes some add / insert / append call exists for putting ONE item in, searches
for it, finds nothing, and eventually learns the rule by tripping the removal guard.
Measured over one 19-item build, that rediscovery was **69% of all tool calls**, repeated
from scratch in every planner step, against 18% for the same goal done in one turn. The
description now spells out the operational form - *there is no add/insert/append; GET,
append to the list, send the whole config back; omission removes* - and the same
sentence is what makes a keyword search for "add node" land on `process-edit`.
Generalizes: **an action description must state what the semantics OBLIGE the caller to
do, not name the semantics.** Naming them is only searchable by someone who already
knows the answer.

## Capacity is measured in TIME, not in execution environments (2026-08-30)

Nothing a workspace-scoped account can reach states a **reserved execution-environment
(EE) count**. What the read-only surface exposes is a *time* budget:

- `GET /api/Resources/used` → `subscriptionType`, `time.limit.soft` / `time.limit.hard`
  (milliseconds), `time.consumed`, `time.masterConsumed`, `notifyThreshold`,
  `expirationDate`, `autoRenewable`, plus platform/custom averages. **No EE count.**
- `GET /api/Subscriptions` → often `[]` on a sub-workspace.
- `GET /api/ResourceTrackingConfig` → recording flags and a storage limit only.

Consequence for any planning that needs a concurrency ceiling: **it is a licensing fact
held outside the API surface**, so get it from whoever owns the subscription rather than
expecting an endpoint to yield it. Do not infer it from the time budget - they measure
different things.

### The `Resources` / `analytics` endpoints are MasterWorkspace-scoped

`GET /api/analytics/executionEnvironment/concurrency`,
`GET /api/Resources/used` and `GET /api/Resources/used/subworkspaces` are documented
`MasterWorkspace.Read`. Called with a **sub-workspace** id, the ones that answer at all
return workspace-level data with no capacity figure; called with the **master**
workspace id, an account without that permission gets **HTTP 403 "Unauthorized"** - the
same shape as the cross-workspace rule above. So a "the platform cannot tell me X"
conclusion must try BOTH scopes before it is written down, or it is really "my scope
cannot tell me X".

### `statsType` is an INTEGER enum, and the error tells you which failure you hit

On `…/executionEnvironment/concurrency`, a string such as `Daily` fails ASP.NET model
binding with a 400 whose body names the field:
`{"errors":{"statsType":["The value 'Daily' is not valid."]}}`. An integer passes
binding and the request proceeds to the authorisation/resource check, which fails
differently (`statusCode 502`, `"Provided resource is not able to be created or
modified"`, `target: "workspaceId"`, or a 403). **Two different 400s mean two different
things**: distinguish a malformed request from a forbidden one by whether the error body
names the query field or the workspace, otherwise a permission limit gets recorded as a
broken call.

### `PATCH /api/Projects/{id}/toggle-activation` needs a `state` header - CORRECTED

This was recorded on 31/08/2026 as a one-way endpoint that deactivates and will not
activate, measured over three calls that each answered success and each left `active`
false. **That reading was wrong, and the correction is worth more than the original
observation.**

The endpoint is a **setter**: it takes the target state from a `state` REQUEST HEADER.
`state: true` activates, `state: false` deactivates. Sent without the header it
deactivates every time and still answers success, which is exactly the shape the original
measurement saw. Every call in that test was missing the header, so every call meant
"deactivate", and three consistent results looked like proof.

It was settled by capturing the designer's own traffic: the same endpoint, the same `{}`
body, `state: false` and `state: true` on alternating clicks, activating and deactivating
correctly. The CORS preflight names the header too
(`access-control-request-headers: content-type,state,workspaceid`).

`PUT /api/Projects` with `active: true` on the whole body also works and remains a valid
route, but it is no longer the only one.

**The lesson that generalises, and it is not the one recorded the first time.** Three
consistent measurements of a black box are not evidence about the endpoint; they are
evidence about the request being sent, which was identical each time. Before concluding a
platform behaves badly, compare the request against one that is known to work - the
product's own UI is the reference implementation and its traffic is available for the
cost of opening DevTools. The original entry drew a rule about unreachable states from
what was really an unsent header.

### An ACTIVE process cannot be deleted, and the delete reports failure rather than raising

`DELETE /api/Projects/{id}` against an active process does not remove it and returns a
failure body; a harness that ignores the return value leaves the object behind and its
cleanup listing will show it. Deletion is therefore **two steps**: PUT the definition
with `active: false`, then delete. (This is also why leftover `… (Copy)` processes
accumulate: the duplicate is created inactive, but anything that activated it in between
makes the tidy-up silently fail.)

### A duplicate lands INACTIVE and INVALID-launchable; a hand-built minimal flow needs a Stop action

`POST /api/Projects/{id}/duplicate` returns the new id under `result.copy_id` and the
copy lands `active: false`. A launch of an inactive flow is refused with
`HTTP 400 "Flow … is inactive."`, and a launch of an invalid one with
`HTTP 400 "Process needs to be valid in order to be launched."`

Do not infer *why* a flow is invalid from the launch refusal - ask the platform's own
validator, `POST /api/Projects/validate`, which names the broken rule. For a flow built
from a Start action alone it answers `statusCode 382`,
`"Couldn't find at least one stop action."`, `target: "flow. Stop action."`. Note that
the validate call itself **succeeds** while reporting `isValid: false`: the call result
and the validity verdict are different things.

### Classify an action by its OPERATION, never by its name

The tool exposes 442 actions over 295 endpoints (2026-10 snapshot), so most endpoints have **two** names:
a generated one (`post-projects-by-id-run`) and an ergonomic curated one
(`run-process`). They are the same HTTP call. Any guard, audit or policy that matches
**action names** is therefore defeated by a synonym - measured once as **34 operations**
that create, delete or execute being classified as harmless reads, including every
`*-delete`, both actions that `PUT /api/Projects` over a live process, launching a
process and launching a webhook.

The method and path are available without guessing: generated actions carry
`METHOD /path` at the front of their description, many curated ones carry `(METHOD /path)`
inside it, and `data/endpoints.json` is the spec index. Two cases need care:

* **`request`** takes `--method`/`--path` and can reach every endpoint, so its kind is a
  property of its **arguments**, not of its name;
* **composite** actions (`*-create`, `*-edit`, `form-update`, `relayout-process`,
  `rename-actions`, `run-*-with-file`) perform several calls and must be classified by
  what the sequence does, not by the first call in it.

Anything unclassified should default to **write**: over-refusing stops a script, and
under-refusing sends a request.

### `POST /api/Projects/validate` REPORTS validity; it does not CONFER it

Measured 31/08/2026. A flow that the validator answers with **zero errors** can
still be stored `isValid: false`, and a launch of it is refused with
`statusCode 373 "Process needs to be valid in order to be launched."` Note also
that the validate CALL succeeds while reporting `isValid: false` in its body: the
call result and the validity verdict are different things, and a harness that
checks only the former learns nothing.

`isValid` is written the same way `active` is: **put it in the definition**. A PUT
carrying `{"active": true, "isValid": true}` takes effect immediately and the flow
then launches.

**The pattern, which is the part worth keeping:** on this platform a state is
written through the definition, and an endpoint named after a state is usually an
opinion about it rather than a setter. Two instances so far, activation and
validity. Before recording "the platform will not let me reach state X", try
writing X into the definition and re-reading.

### A minimal launchable flow needs Start AND Stop, wired

`POST /api/Projects/validate` on a flow containing only a Start action answers
`statusCode 382, "Couldn't find at least one stop action."`, `target: "flow. Stop
action."` Build the minimal flow from a real captured flow's Start and Stop
actions (so the template ids are genuine), give both a fresh id and flowId, and
**re-point the Start's outbound port at the Stop's id** - a Stop that no port
reaches is an orphan. With `active` and `isValid` written into the definition,
such a flow launches and reaches terminal status 50.

### A `node`-backed engine driver must use a UNIQUE temp file per call

If a driver generates a script, writes it to a **fixed** path and runs `node` on
it, two concurrent callers race: A writes its script, B overwrites it, and A's
`node` executes B's. **The symptom is not an error, it is a plausible result** -
A receives the entities B's documents contained, or a shorter list than it asked
about, and nothing in the return value indicates either.

Measured with two workers on disjoint inputs: **12 of 24 concurrent calls returned
the other worker's identifier and 12 lost their own; 0 and 0 with a per-call temp
file.** Two mitigations, both required:

* a unique temp file per call (`tempfile.NamedTemporaryFile(dir=..., delete=False)`,
  removed in a `finally`);
* **assert the result count equals the input count.** The race also produced short
  lists, and a caller zipping results against its own input list pairs document
  *i* with document *j*'s spans silently.

Generalised: any helper that stages work through a **fixed** filesystem path is
single-caller-only by construction, and the failure mode of breaking that is a
wrong answer rather than a crash. Treat a constant path in a subprocess driver as
a defect on sight.

## DataStore (/api/DataStore) - new module (2026-08)

Tenant-defined dynamic tables (Data-Store service, MySQL-backed), proxied by Web-Api.
Curated actions: `datastore-*` (handlers/datastore_ops.py).

⚠⚠ **RE-CORRECTED 2026-08-24 (E-56). BOTH LAYERS ARE REAL, AND E-48's
CORRECTION WAS ITSELF PARTLY WRONG.** The live role model
(`GET /api/UserPermissions/entities`) returns **15 assignable entities**, and two
of them are **`DataStoreSchema` (#14)** and **`DataStoreRows` (#15)**. So the
split DOES exist, and the note E-48 withdrew was describing this layer.

| layer | what it says |
|---|---|
| **role assignment** (`/UserPermissions/entities`) | `DataStoreSchema` and `DataStoreRows` are SEPARATE assignable entities |
| **endpoint annotation** (Swagger `Permission required:`) | `DataStore.Read` / `DataStore.Write` |

⚠ Both are true and they describe DIFFERENT LAYERS. E-48 read the endpoint
annotations and concluded about the assignable model - the same shape as
checking one surface and reporting about another. **The assignable model is what
a customer's admin actually grants against**, so for any question about limiting
a principal, that is the layer to read.

**The consequence is practical: `DataStoreRows: Write` with `DataStoreSchema:
None` IS expressible**, which is a genuinely narrow grant for a service
principal that only needs to write rows.

⚠ **CORRECTED 2026-08-24. There is ONE permission entity, `DataStore`**, with the verbs
`Read` / `Write` / `Update` / `Delete` (controller-level entity; see
`docs_info/API-DOCUMENTATION/endpoints/09-datastore-datatypes.md`). An earlier version of
this note claimed two entities, `DataStoreSchema` (metadata) and `DataStoreRows`
(rows + CSV). **Neither exists.** Both names are a CONTROLLER and a DTO
(`DataStoreRowsController`, `DataStoreRowsDto`) read as if they were permission entities.

⚠ The consequence is not cosmetic: the claimed split is exactly the metadata-versus-contents
separation an access design would reach for, so the wrong note answers "yes, natively" to a
question whose real answer is narrower. **Read-only IS expressible** (grant `DataStore.Read`,
withhold the rest), but the grant is **per entity type, per workspace - never per individual
store.** There is no per-store ACL, so a principal with `DataStore.Write` can write EVERY
store in that workspace. By contrast `ProcessDesigner` and `ProcessInstance` ARE separate
entities, so for processes the design and the runs are independently grantable.

- Metadata: POST/PUT /api/DataStore, PATCH /api/DataStore/{id}/column, DELETE/GET
  /api/DataStore/{id}, GET /api/DataStore, POST /api/DataStore/from-data-model,
  POST /api/DataStore/from-json, GET /api/DataStore/{id}/data-model,
  GET /api/DataStore/restricted.
- Rows (verified vs Web-Api main 2026-08): **read = `POST .../rows/filter`** with
  **pagination on the query string** (`?pageNumber=&pageItemCount=`) and body
  `InternalDataStoreGetRowsDto {filter:<group tree>, sort:[{column,direction}]}` (empty body
  = read all). The old `GET .../rows` query-string form is GONE. **update = `PUT .../rows`**
  body `{values:{col:val}, filter:<group>}`; **delete = `DELETE .../rows`** body
  `{filter:<group>}` - a non-empty filter is MANDATORY on both (no key-array form). add =
  `POST .../rows` `{rows:[{displayName:value}]}`. The filter <group> is a recursive tree:
  `group{id,logic(0 NONE|1 AND|2 OR),items:[node]}`, `node{id,type(1 Condition|2 Group),
  logic,condition|group}`, `condition{id,column,operator(QueryOperators 0..20),value,
  auxValue?}` (auxValue = 2nd bound for Between; In/NotIn take a list value; IsNull/IsTrue
  take none).
- CSV jobs: POST .../export-start, GET .../export-download/{jobId}, POST .../import-start
  (multipart), GET .../import-failures/{jobId}.
- Rows are JSON dicts keyed by **column DISPLAY name** (never the alias). PK columns
  identify a row for update/delete; 4 system columns are read-only.
- Filter operator enum is the FULL `QueryOperators` (0..20): Equals=1, NotEquals=2,
  GreaterThan=3 … Between=7, Like=9, In=11, IsNull=13, Contains=17, StartsWith=19,
  EndsWith=20 (NOT the 1-8 subset in the stale doc). `datastore-get-rows` maps operator
  NAMES to these numbers; recently-changed row/CSV actions also take a raw `--body`.
- Process node: native **"Data Store"** action (SELECT/INSERT/UPDATE/DELETE), FE mapper
  `Data_Store_Mapper`, dispatched by IsProcesio (no code GUID - DB-seeded; resolve by
  name from /api/Actions).
- Form trigger: `RUN_DATA_STORE_OPERATION` event; runtime hits anonymous
  `api/Form/dataStore/{id}/rows(/filter)` with form context in headers.

### Schema mutation after creation - add a column with `PUT`, NEVER via the backing model (measured 2026-08-27)

A data store's schema is **mutable in place**. To add a column to an
**already-populated** store, `PUT /api/DataStore` (`datastore-update`) with the
full `DataStoreMetadataDto` - the `id`, plus the existing columns AND the new one.
**Measured**: on a store seeded with rows, a PUT carrying the original columns + a
new **non-required** column added the column **in place, every existing row
preserved with its values byte-identical**, the new column reading `null` on those
rows and **immediately writable**. No re-create, no re-seed, the store id and every
`Data Store` node binding unchanged. Make an added column **non-required** - 
existing rows have no value for it, so a required add would reject them. (`PATCH
.../column` MODIFIES an existing column - rename / retype / constrain - it does not
add.)

⚠️⚠️ **DO NOT add a column by mutating the store's BACKING data model** - i.e. do
not call `POST /api/DataTypes/attribute/{modelId}` (`datatype-add-attribute`) on
the model id a data store is built on. **Measured: it DESTROYS the store while
reporting success.** Both attribute POSTs returned `ok`; the store's
`GET /api/DataStore/{id}` columns then read **`[]`** and its rows became
**unreadable**. ⚠️ **The trap is the handler's own docstring** - *"the only path
that COMPILES the attribute into the runtime model"* - which is true of a
**standalone** data model used as a process-variable / DTO type and **wrong for a
model that backs a data store**: the store keeps its own column projection and
mutating the type from under it breaks the store↔model correspondence. **Add store
columns only through `PUT /api/DataStore`.** This is a platform defect (a
documented path silently destroys a store) and is routed to Andrei.

**Read vs write pick up a new column differently.** A row read
(`POST .../rows/filter`) returns whole rows keyed by **every current display
name**, so a consumer that binds the whole rows object (a `Data Store` SELECT node
pins no column list - its params are just the store id + `SelectRows`) gains a
newly-added column **with no query or node change**. A **write mapper that
enumerates columns** (`{source, column:<name>}` per column, as an INSERT/UPDATE
node does) does **not** - it must name the new column explicitly.

## Scheduler - crontab recurrence (PRC-3282, 2026-08)

Addendum to the Scheduler section above. New recurrence type **`CRON = 8`**
(RecurrenceTypes: NONE=0, ONCE=1, MINUTES=2, HOURS=3, DAILY=4, WEEKLY=5, MONTHLY=6,
YEARLY=7, CRON=8). The recurrence block gains a `RecurrenceCron` shape: `cronExpression`
(5-field standard crontab, Cronos library), `timeZone` (IANA), optional start/end window.
Preview endpoint: **POST /api/Schedules/validate-crontab** - body
`{cronExpression, timeZone?, count?(default 5, 1..20), startDate?, endDate?}` → a
description + next occurrences (UTC). Tool: `procesio validate-crontab`; create/update
-schedule take `--cron`/`--timezone` (built over the JSON `--payload`). The exact camelCase
field names of the cron block are best-effort pending a live GET of a created cron schedule.

**Time zone (clarified in v3.0.0, 2026-10).** CRON always evaluated its expression on
`timeZone`'s local clock (UTC when omitted); "the schedule's times are UTC" is true only of
`startDate`, `endDate` and the computed next run (and the preview's occurrences). Since v3.0.0
the same `timeZone` also drives DAILY..YEARLY, an unresolvable zone id fails the recurrence on
every type, and DST gaps move forward while ambiguous times resolve to standard time (full rules
in the Scheduler section above). `--timezone` on create/update-schedule is no longer cron-only.

## Scheduler - what a create/update body must actually look like (live, 2026-08-30)

**A cron recurrence must carry the cron keys and NOTHING else.** This is the whole
trap. The block is:

```json
"recurrence": {
  "recurrence": 8,
  "cronExpression": "*/2 * * * *",
  "timeZone": "Europe/Bucharest",
  "info": "Every 2 minutes",
  "isEndDate": false,
  "startDate": "2026-08-30T06:00:00"
}
```

Leave any calendar-recurrence field in beside them - `every`, `onDay`, `onThe`,
`isOnThe`, `isWeekendExcluded`, or an `endDate` while `isEndDate` is false - and the
whole request is refused with the generic HTTP 400
`[{"statusCode":502,"value":"Invalid request due to missing or incorrect resource
parameters.","target":"schedules"}]`, which names no field. That reply is easy to
misread as "this deployment does not support cron", especially since the advice
everywhere else here is to CLONE a live schedule and edit it - and cloning is exactly
what drags the forbidden keys in. `--cron` therefore REPLACES the recurrence block
rather than overlaying onto the payload (`_apply_cron`), and
`tests/test_schedule_cron_shape.py` pins the key set.

**`POST /api/Schedules/validate-crontab` proves nothing about create.** It returned
`isValid: true` with a description and next occurrences for the very expression whose
create was being refused. The preview endpoint validates the EXPRESSION; the create
endpoint validates the BODY. A green preview beside a red create means the recurrence
block is wrong, not the cron.

**For the calendar recurrence types the opposite rule holds: mirror the read DTO even
where you do not care.** A MINUTES body (`recurrence: 2`, `every: N`) with
`endDate: null` and `onThe: []` was rejected; the same body with a far-future `endDate`
and `onThe: [2, 1]` copied from a live schedule was accepted, both with
`isEndDate: false` / `isOnThe: false`. So those fields are shape-validated before the
flags that switch them off are read. Cron is the exception because its block is a
different shape, not a superset.

**A schedule belongs to a workspace, and the create response does not show it.** The
POST reply came back with `workspaceId: null` and `createdOn: null` - it echoes the
request, not the stored row. The schedule really was filed under the `workspaceid`
header's workspace, which `GET /api/Schedules` then filters on: new schedules were
absent from an unscoped list and present in a scoped one. Always confirm with a
workspace-scoped list, where `nextDate` is the first hard evidence the recurrence was
accepted.

**`status` is still ignored on create** (Gotchas above): a schedule posted with
`status: false` came back `status: true`, live from the first tick. Create it only when
you want it running, or disable it immediately with the status PATCH.

**Proof of a working schedule is an instance, not a next-run date.**
`GET /api/Projects/{id}/instances` stamps each run with the `scheduleName` that launched
it, so a scheduled run is distinguishable from a manual one in the same list - that
field is the only thing separating "the scheduler fires" from "I ran it myself two
minutes ago".

## Scheduler: notification emails, Once, disable, duplicate (live, 2026-10-29)

**A schedule's notification emails need a notification record on the PROCESS.** With a
process created over the API, schedules with `notification.isEnabled: true` (made in the UI
and over the API alike, on success and on failure) sent nothing for eight scheduled runs.
The moment a process-level record existed (`POST /api/Projects/notifications` with
`{"id": <process id>, "emailList": "", "isEnabled": false, ...}`, i.e. switched OFF and
with no address), every next scheduled run sent its schedule's email about 1 s after it
finished ("<process> process has completed / has failed (instance id: ...)", from the
platform sender). So the process record gates delivery even when it sends nothing itself.
`GET /api/Projects/notifications/{flowId}` lists the process's schedules with their own
`isEnabled` under `notification.schedules[]`. Whether a process created in the designer
gets that record by itself was not tested; when a schedule notification stays silent,
check this first. Reported to Engineering as a gap.

**Run timing and state, as seen in the list (`GET /api/Schedules`):**
- Scheduled runs started about 9 s after the minute; each instance carries `scheduleName`
  and the schedule's `processInputs` as its input values.
- A **Once** schedule switches itself off after its run: `status: false`, `nextDate: null`,
  `previousDate` set.
- A switched-off schedule (status PATCH or the row's switch in the UI) runs no more and shows
  `nextDate: null` ("-" in the Next run column). Its settings stay.
- A **cron** schedule still honours `startDate`: the first run is the first match at or after
  it, not the next match from now.

**Duplicate schedule (UI row menu)** opens the Create Schedule panel filled from the
original, same name included (no "Copy of"), with its inputs and notification. Switching
the copy from Basic Recurrence to Crontab asks "Change recurrence type? ... Saving will
replace this schedule's Basic Recurrence configuration." on save; confirming creates a new
schedule and leaves the original untouched (checked over the API).

**Crontab fields in the UI** (`[id$=-minute]`, `-hour`, `-day`, `-month`, `-weekday`)
validate as you type: an out-of-range value shows "The given cron expression has an invalid
format. Hours: Value must be a number between 0 and 23 (all inclusive)." in place of the
plain-English line, and the preview lists the next 5 occurrences in the browser's zone.

## Forms: FORM_LOAD runs only its FIRST process (live, 2026-08-30)

A form's `Data.events` may list several `FORM_LOAD` handlers, and the designer accepts them, but
**only the first `RUN_PROCESS` in that list actually executes.** Verified live on a published form:
with two RUN_PROCESS handlers the network shows `POST /api/formProcess/{form}/{proc}/publish` and a
`launch` for the FIRST one and *no request at all* for the second, while every `RUN_JAVASCRIPT`
after them still runs - and therefore reads an empty variable. The same two processes wired to an
element's `onInput` both run, so this is a property of FORM_LOAD, not of the handler list.

**Consequence for authoring:** everything a page needs before anyone touches it must come back from
ONE process. Build a bootstrap process that returns each piece as its own output variable and map
them all in that single call's `outputMap` (a form variable per output; an output can also be mapped
straight onto a control's config, which is how a select's `sourceValue` is filled). Two pages here
were rebuilt this way and both got faster as a side effect: three sequential calls became one.

## Forms: a handler with no `id` never registers - and that is what "FORM_LOAD runs only its first process" was

Every entry in an event list (`Data.events`, or an element's `onClickEvents` / `onInputEvents` /
`onOpenEvents` / `onTabChangeEvents`) needs a **unique `id`**. Without one it is stored, shown in
the designer, and never runs. Two entries sharing an id behave the same way: one of the pair is
dropped. `copy.deepcopy` of an existing handler is the usual source of a duplicate.

Nothing reports this. The page loads, the code is right there in the form, and it simply never
executes - which reads as a platform limitation rather than a missing field.

**This corrects the note above it.** "FORM_LOAD executes only its FIRST RUN_PROCESS" was measured on
a form where 38 of 68 handlers had no id. Once every handler was given one, a second FORM_LOAD
RUN_PROCESS ran and its output map landed. A trigger runs *every* handler on it, in order; a handler
that appears not to run is missing its id, or shares one.

The bootstrap-in-one-call advice in that note still stands, for a different reason: each call is a
`publish` + `launch` round trip of one to five seconds, so fewer calls is faster whatever the trigger
allows.

## Forms: the runtime property names are not the designer's config keys

A control's stored config key and the property the runtime exposes on
`ProcesioForm.data.fields.<name>` are different names for several controls, and assigning the wrong
one fails silently - it invents a property nothing reads, and the value is there when you read it
back. Seen on a date control:

| designer config     | runtime property        |
|---------------------|-------------------------|
| `minDate` / `maxDate` | `minValue` / `maxValue` |
| `availableDates`    | `availableIntervals`    |
| `disabledDates`     | `disabledIntervals`     |
| `inline`            | `inlineView`            |
| `hasNow`            | `hasTodayNowOption`     |
| `setNowByDefault`   | (not exposed)           |

Ask a live control rather than guessing: from a handler, write `Object.keys(fld('Name')).join(',')`
into a paragraph's `label` (a paragraph renders its label, never its value). One probe per control
type settles it.

## Forms: what a control reads from a handler, and what it only reads from the output map

Three different behaviours, all silent when you pick the wrong one:

* **A select's options** come from the RUN_PROCESS **output map** written onto the control's
  `sourceValue` config path. Assigning `sourceValue` from a handler leaves the control showing its
  placeholder. The list the map delivers must be objects with `name` and `value`; a query can return
  those two columns alongside the display columns, so one call can feed a table and a picker at once.
* **A dynamic table's rows** live in the runtime's `value`, not `sourceValue`, and the control reads
  them when it draws. A table filled at page load can be painted from a handler; one that has
  already drawn will not repaint that way, so refresh it through the output map instead.
* **A date control's value** is accepted at any time but only read when it draws. Setting it after
  the fact leaves the calendar on the previous month while the page shows another day. Hiding and
  re-showing the control (`visible = false`, then `true` on a `setTimeout(..., 0)`) makes it draw
  again - do it only when the MONTH changes, and re-assert the value inside that timeout, because
  the redraw re-reads the control's own configuration.

## Forms: a control inside a table row is addressed through the row, or not at all

A control placed in a table row's action column exists once per row.
`ProcesioForm.data.fields.<name>.value` is `undefined` for it, and a process map pointing at its own
four-segment field path sends nothing - so Save is refused for want of values that are plainly on
screen, and Delete sends a null id. The row path is five segments and ends at the CHILD ELEMENT:

```
<formId>.<fieldsNs>.<rowElementId>.<the row's "$.fields" attribute id>.<childElementId>
```

`$.fields` lives in the row's data-model sub-model, next to `$.item` (the row a handler was
triggered from) and `$.cellValue`. **A table added to a live form by splicing does not get them**:
`form-add-element` builds a sub-model from the element's own configs, so the row has `value` and
nothing else. Adding the three attributes to the stored model does not help - the runtime builds its
own and ignores them.

So, for a spliced table: keep the row read-only and put the actions on the tab, or copy what the
action needs out of the row into a control outside it. `$.item` still works on a table the designer
built, so a panel opened from such a row can read it and write the id to a field at tab level, which
a map can then read. Where `$.item` is absent too, a picker listing the rows is the honest fallback.

## Forms: a failed process ends the chain, so the handler that would explain it never runs

When a RUN_PROCESS errors - an invalid value that its SQL cannot bind, for instance - the handlers
after it do not run, so a page whose only feedback is a JS `say()` after the call stays silent and
the person sees nothing at all. Validate the SHAPE of a value where it is typed (an `onInput`
handler on the field) and let the database stay the boundary for whether it is allowed.

Related: an `Execute Command` node returns the number of rows it affected. "A result variable
exists" is not "it saved" - a refusal and a save both produce one, and reporting on existence alone
tells a person their change was written when it was not.

## Forms: an empty control bound to a typed process variable kills the call before it starts

A form maps its controls onto the process's own variables, and those are TYPED. An empty string
assigned to an `INT` variable fails at launch: the process never runs, and because a failed call ends
the handler chain (above), the handler that would have reported it never runs either. On screen the
button does nothing at all - no message, no error, no network call worth noticing.

This is what "I cannot add any new ones" turned out to be: a create panel whose hidden id field was
blank, mapped onto an `INT`. Give such a field the value the procedure reads as "this is a new one",
usually `0`, in the control's default AND on the panel's open handler, so a previous edit cannot
leave something else in it.

The same shape applies to SQL: a node that pastes `@p0` straight into `EXEC proc @Id = @p0` fails to
bind when the form sends `''`. Convert first - `DECLARE @id INT = TRY_CAST(NULLIF(@p0, '') AS INT);`
- and guard the EXEC, so a bad value becomes a no-op with zero rows affected rather than a dead
click. `Execute Command` returns the affected-row count, which is then the difference between "saved"
and "refused" in the message.

## Forms: a panel opened from a table row is filled by the ROW, not by assigning its controls

Writing a row's values into the panel's controls when the panel opens does not reach the copy of
those controls that belongs to the row - that is the `Actions` object on the row object, and a
process map addressing the control through the row reads exactly that. Assigning the controls left
`Actions` empty, so the panel showed blanks and Save sent nothing.

Fill `Actions` while PAINTING the table instead, one entry per control in the row's action column:

```js
el.value = list.map(function (r) {
  return { /* the display columns */, Actions: { StartTime2: r.StartTime, ... } };
});
```

Then the panel opens on the right values and the buttons send them, with no dependence on `$.item`
and no handler ordering to get right. Controls SPLICED into a row later are not in its `$.fields`
and can never be read by a map; keep the original hidden field as the one the map reads and have the
visible control mirror into it, or read the row's own copy as above.

## Forms: how a spliced control inside a table row can still be READ

A control added to a table row after the table was built is in neither the row's `$.fields` nor
anything a process map can address, and `fld('Name').value` for it is `undefined` however correct it
looks on screen. What a person types nevertheless lands on the ROW, in its `Actions` object:

```js
var row = (fld('DynamicRow1') || {})['$.item'];
var typed = row && row.Actions ? row.Actions.MyNewField : null;   // what was typed
```

So the working shape for a field that has to be added to an existing row editor is: show it in the
row (put its value in `Actions` while painting), read what was typed from `$.item.Actions` in an
`onInput` handler, and copy that to a hidden field at TAB level, which the save maps. Three hops,
but every one of them uses a mechanism that works; the direct routes silently send nothing.

## Processes: adding a variable or a node to a LIVE process without regenerating its ids

`process-edit` rebuilds a process from a config: variables keep their ids by name, but every node gets a
new one (see "Which ids `process-edit` keeps"). For a surgical change, GET the flow, mutate, PUT `/api/Projects`
- the process twin of the form patcher. Two things learned doing it:

* **A node stores only the port LEAVING it.** Start additionally carries an entry stub with
  `sourceId` all-zeroes; Stop carries none. Giving a spliced node an incoming port as well declares
  the same connection twice and the PUT is refused with "Duplicate connection port". To splice N
  between A and B: re-point A's outgoing port at N, and give N one outgoing port to B.
* **CLONE a node rather than authoring one.** An action carries a template id, a parameter list
  keyed by `tabPropertyId`, and a `customData` block; a hand-built one that is subtly wrong fails at
  run time with nothing to read. Copy the node that already does that kind of work, change the
  endpoint/credential/code, and repoint its variable bindings.
* **A `<%N%>` with no binding is not an error.** The clone's code used one variable; the new code
  used two, and the second placeholder simply read `undefined` - the node ran and returned null.
  Every placeholder needs its own entry in that parameter's `variable` list.
* A variable only reaches the outside world if its `type` marks it as an OUTPUT (30 here, against 20
  for a working variable). A process-scoped variable is invisible to `run-process` AND to a form's
  output map.

**PUT the flow in-process, not through the CLI.** A real flow does not fit in one command-line
argument on Windows: the whole JSON trips the 32 KB limit and the call fails before the tool starts
(WinError 206).

## Forms: validation lives on three configs, and they are all off by default

An `input` carries `type` (which maps to the HTML input type - `email`, `url`, `tel`, `number`),
`regex` (the pattern the platform checks) and `required` (which also draws the asterisk). All three
default to permissive, so a page built by clicking accepts anything anywhere - a time field takes
"abc", a notification address takes a sentence, a date filter takes free text, and each one is only
discovered later as a query that returns nothing or a message that never arrives.

Write patterns without lookarounds and with the fewest escapes that will do: a pattern has to
survive JSON, the form DTO and the browser, and one that loses a backslash on the way fails when
someone types, with nothing to point at. A number control has no min/max, so state the range in its
info text and enforce it where the value is read.

## Performance: the unit of cost is the CALL, not the work inside it

Every process a form calls costs a `publish` and a `launch` - one to five seconds of round trip
before any of its work begins. Reading one extra list in a process of its own added ~1.7s to every
page load; the same two nodes folded into the existing bootstrap cost a fraction of that. Making the
separate call ASYNCHRONOUS was worse than leaving it synchronous: the call still happens, and the
page then draws twice.

Measure with `performance.getEntriesByType('resource')` filtered to the API host, grouped by
endpoint - it shows the publish/launch pairs directly, so the cost of each process is visible
rather than inferred.

## Forms: a time control renders only the times that land on ITS grid, not the list you give it

`availableIntervals` on a time control is a FILTER, not the list. The control generates candidates by
stepping `minuteInterval` + `minutesBetweenIntervals` from the start of the day and shows the ones
that also appear in `availableIntervals`. Setting those two from the meeting's own duration and gap
therefore produces a regular grid, and any offered time that does not fall on it is dropped in
silence - the page said "5 times free" and drew one of them, because only the first was on both
lists.

Set `minuteInterval` to 1 and `minutesBetweenIntervals` to 0, and let whatever produced the list
enforce the spacing. The times a calendar-aware engine produces start wherever the diary frees up,
which is not a round number.

The visible symptom is worth remembering on its own: **a count that disagrees with the number of
items rendered means something downstream is filtering the list**, not that the count is wrong.

## Forms: do not match handlers by a substring of their code

Appending a painter to "every handler that mentions `typeViewVar`" caught the SUBMIT handler, which
had recently started reading the day from that same variable. The appended code referenced a
variable the submit handler does not define, so it threw on the way out - and because the throw was
at the END of the handler, the submit itself had already run. The result was a booking that reached
the database while the page sat on "Booking your time..." for ever, since the handler that reports
the outcome never got that far.

Match handlers by what they ARE - their element and trigger - not by a word that happens to appear
in them. And when appending to a shared handler, check the appended code only uses names the handler
itself defines.

## Forms: the global JavaScript runs in a SANDBOXED FRAME

A form's global JS is not executed in the page. `document` there is the frame's own - it holds none
of the form's controls, so a listener bound to it is registered and never fires, silently. The page
is `window.parent.document` (equal to `window.top.document`), and writing to `document.title` from
the frame does reach the page, which makes it a usable probe.

Even reaching the right document is not enough for input handling: a capture listener on the page's
document is bound and still never fires, because the framework stops input events before they get
there. Binding to each control works, but the controls inside side panels do not exist until the
panel opens, so it needs a MutationObserver as well.

**The conclusion that actually holds:** do not try to police a free-text field. Use a control that
cannot hold the wrong value - a `datetime-input` in `time` or `date` mode, marked `readonly` so it
can only be picked from. A read-only picker is the only arrangement here that a person cannot type
into, and it removes the whole class of problem rather than reporting it afterwards.

## Forms: a table filled only by a handler races its own render

A table whose rows are assigned by the page-load painter shows them SOMETIMES: on a slower load the
control draws before the handler runs and the table says it is empty until something else redraws
it. Fill it through the RUN_PROCESS output map, which applies as the answer arrives, and leave the
handler to add only what a query cannot express - the per-row `Actions` object.

Related, and the reason a column can go blank after a save: a list is usually fetched by more than
one process - once at page load, and again after each write so the table refreshes. Anything derived
in the page-load painter alone is missing from every other path. Derive it in SQL instead, so every
reader gets the same columns.

## Booking engines: validate the RULES, not membership of a regenerated list

A booking guard that regenerates the offered slots and demands the requested start appear in that
list is correct only while the list is a fixed grid. Once the list is built from an external diary
the server cannot see, the two sides answer different questions: the page places a meeting at the
moment the diary frees up, the database regenerates from the top of the working day, and every
correct booking is refused with "that slot is no longer available" while the visitor is looking at
it. Check the constraints the database owns - inside a working window, not overlapping an existing
booking padded by the gap, not inside a blocked period, later than the minimum notice - and leave
the external diary to the call that can actually read it. Alignment inside a free stretch was never
a rule, only a side effect of how the list was generated.

## Forms: async RUN_PROCESS + a JS handler that reads its result is a race, not a pipeline

The common designer pattern - `RUN_PROCESS` with `syncRun: false`, then `RUN_JAVASCRIPT` reading the
variable that process fills - is a race the JS usually LOSES. It is not a hang or an error: the
handler runs, sees the variable's previous value (often empty), and quietly does nothing.

Seen live as two different-looking bugs with one cause: a time picker that showed all 48 half-hours
of the day instead of the 13 real slots (the handler that narrows it ran before the slots arrived),
and a settings page whose fields "populated one by one" (three async loads each painting when it
happened to return). `syncRun: true` fixes both. Use async only when nothing reads the result.

(2026-11-30: on form-runtime 1.34 the same chain did NOT race. An async RUN_PROCESS followed by a MAP and
a script in the same chain ran them only after the result arrived, and both saw it (FORM-DEV-GUIDE/06
§1). The race above was seen on an earlier runtime, or with the reader in another trigger's chain; a
handler in a DIFFERENT event still runs whenever its own trigger fires, so it can still read too early.)

## Forms: `ProcesioForm.data.fields` keys are re-derived in LOWER CASE by a designer save

(2026-10-05: this happens only to a form without `dataModelAttributeFormatVersion: "1"`, which the
designer reads as its legacy "0" format; the builder writes "1" since that date, so forms built since
then keep their names. Older forms and their scripts still need the lookup below.)

Documented in the form sub-tool notes and worth repeating here because it silently disarms handlers
that were working: after a save from the designer, `ProcesioForm.data.fields.DefaultTimeZone` is
`undefined` while `...defaulttimezone` is the control. Every handler should open with

```js
var _F = ProcesioForm.data.fields, _fl = {};
for (var _k in _F) { _fl[_k.toLowerCase()] = _F[_k]; }
function fld(n) { return _fl[String(n).toLowerCase()]; }
```

and address controls as `fld('Name')`.

## Forms: three more control traps found while rebuilding a live page

- **A control defined `visible: false` is never mounted, so JS cannot reveal it.** Setting
  `.visible = true` on it from a handler does nothing at all - there is no DOM node to show. Define
  it visible with empty content instead; a paragraph with an empty `label` paints nothing.
- **Hiding a container beats hiding its children.** Hiding controls one by one left one paragraph
  standing whatever was tried on it (`visible`, clearing `label`); hiding the `columns` container
  they sit in removed the whole block in one operation.
- **`.defaultValue` is not `.value`.** A row-detail panel that copies a table row into its fields via
  `.defaultValue` looks correct on screen, but a `RUN_PROCESS` input map reads `.value` - so the
  process receives an empty field. This is what made a working Delete button look dead. Write both.
- **A handler appended to an existing one shares its scope.** A block appended after a handler that
  declares `function say(text)` had its own three-argument `say(field, text, show)` shadowed, so it
  wrote a field NAME into the wrong control. Appended blocks must not reuse an identifier.

## Forms: `form-add-element` models a spliced control FLAT, whatever it is parented into

A control the designer placed inside a `dynamic-table-row` is modelled twice - under
`fields > <row> > $.fields` (addressed `ns.rowId.rowSubModelId.elementId`, with no value segment) and
flat. A control added by `form-add-element` exists ONLY in the flat namespace, so its field path is
`ns.elementId.valueAttrId` even when it renders inside that row. Borrowing the row prefix from a
sibling points the map at a node that does not exist, and the map fails silently.

## Data models drop columns they do not declare

A SQL row mapped into a typed data model keeps only the attributes that model declares; extra
columns are discarded without a warning. Adding a column to a stored procedure that feeds a
`For Each` over a typed list therefore changes nothing until the DATA MODEL gains the matching
attribute (`datatype-add-attribute`). Seen live: a template body added to a notification query
arrived as `undefined` in the loop, and the flow correctly fell back to its built-in text - a
failure that looks exactly like "the feature does not work".

## Forms: a spliced child is invisible until its CONTAINER lists it

A `tabs` container draws the tab NAMES in its own `tabs` config; a `table` draws the row names in
`rows`. Setting a child's `parentId` is not enough. A tab added with the right parent and nothing
else **exists, saves, validates, lints clean, renders nowhere** - and every process behind it keeps
working when called directly, so the feature tests green while being unreachable on screen. Two
whole tabs were built, wired and reported done in this state before anyone tried to click them.

`form-add-element` now registers a spliced child in its container's list (`_LIST_CONFIG`:
tabs->`tabs`, table->`rows`, stepper->`steps`), covered by `test_form_add_element.py`. When adding a
container child by any other route, set that list by hand and then LOAD THE PAGE: neither the
validator nor the linter can see this one.

## Booking availability must consult the connected calendar, on BOTH sides

A slot engine that only knows its own bookings tells a visitor a time is free while the owner's
calendar has a meeting in it. The rules table is not the diary.

The shape that works, with the two halves that are easy to get half-right:

- **On the screen** - after the rules produce candidate slots, `POST calendar/v3/freeBusy` with
  `{timeMin, timeMax, items:[{id: <calendarId>}]}` over a window a day either side of the local
  date, then drop any slot that overlaps a busy interval. Compare INSTANTS, not dates, and use a
  half-open test (`slotStart < busyEnd && slotEnd > busyStart`) so a meeting ending exactly when a
  slot starts does not block it.
- **At the boundary** - the booking procedure is SQL and cannot call the calendar, so the same
  free/busy question has to be asked in the FLOW, for exactly the requested window, before the
  procedure runs. Without it the screen is stricter than the write path and a direct POST books
  over a real meeting.

**A calendar that cannot be read must never widen availability.** Both checks treat a non-200 as
"unknown" and fall back to the rules rather than to "free" - the database stays the authority for
everything it can see, and an outage cannot silently open the diary.

## PROCESIO can read its own workspace through its own API

A form cannot enumerate credentials, but a flow can: `POST /api/ApiKey` mints a workspace key
(`GET /api/ApiKey` never returns the value again - it is shown once, in the create response), and a
`REST API` credential with API-key auth holds it. PROCESIO's api-key auth is three headers - 
`key` (the key's NAME), `value` (the secret), `workspaceid`. Put the SECRET in the credential
(`Key` = `value`), and the other two as plain node headers: neither is sensitive, and an export
encrypts a credential's designated secret field while leaving node headers in clear.

That turns "type a credential GUID into a settings box" into a dropdown fed by
`GET /api/Credentials`, filtered on the TEMPLATE name (`tname`) rather than the credential's own
name, which a user is free to change.

## Testing a PROCESIO form: wait for the DATA, never for the DOM

The single most expensive mistake made against these pages. A form renders its controls
immediately and fills them from a process a moment later, so a check that waits for a selector which
already exists - `input`, a table, the time-picker's own default grid - photographs the page BEFORE
its data arrives. Every field reads empty, every handler looks dead, and the conclusion "the trigger
does not fire" follows naturally and is wrong.

It cost two false diagnoses in one session: "handlers built through the API never register" and
"the admin page's processes need authentication". Both were the same artifact; the pages were
working the whole time. Real damage followed - working improvements were reverted to undo a
breakage that had never happened.

**Wait on a string only the loaded state can produce.** Playwright `text=` selectors are ideal:

```json
{"do": "wait_for", "selector": "text=/times available|No times left/", "timeout": 40000}
{"do": "wait_for", "selector": "text=Google Calendar - <account name>", "timeout": 45000}
```

Corollary for reading values: `extract_attr` with `attr: "value"` returns the ATTRIBUTE, which for
an input is its initial value, not what the control now holds. A populated field reads `None`
through it. Take a screenshot, or read the property in page script.

## Slot generation: reduce the day to free intervals, then place meetings in them

Stepping `duration + gap` from the start of the availability window and discarding whatever
collides makes the offer depend on when the WINDOW opens rather than on when the person is free. A
two-hour hole opening at 14:00 yielded a 14:40 slot, because that is where the grid from 09:00
happened to land - forty minutes lost for a reason no one can see on screen, and a different
window start would move it again.

Build the busy set first (bookings of EVERY meeting type, blackouts, and the connected calendar),
pad it by the gap, then walk each availability window jumping to the end of whatever is in the way.
Meetings then start where the diary actually frees up.

**The external calendar must feed the GENERATOR, not a filter after it.** Filtering afterwards
throws the alignment away again: the grid is laid without knowing the calendar, and the filter can
only delete. Pass the busy intervals into the query (JSON + `OPENJSON`) so they are exactly as
authoritative as a row in the bookings table.

## One gap, not two

"Free minutes before" and "free minutes after" describe the same interval from opposite sides - the
time after one meeting IS the time before the next - so two numbers can disagree and nothing says
which wins between a pair. One `MinutesBetweenMeetings`, seeded from the MAX of the two so an
upgrade cannot loosen anything, and the arithmetic becomes explainable: a 2-hour hole fits two
60-minute meetings at gap 0, and exactly one at any gap above zero.

## Exports and secrets - what is encrypted and what is NOT (audited 2026-08-17)

**The rule: a `.procesio` export is a secret-bearing artifact. Treat every export
as sensitive until scanned, and never commit one unscanned.**

An export does NOT encrypt uniformly. Two different storages sit in the same
file, and only one of them is protected:

- **Encrypted (safe to commit).** The designated secret fields of a *Credential*
  entity - `Credentials[].properties[].value` - are AES-encrypted at rest in the
  export. Evidence: the base64 blobs decode to byte lengths that are exact
  multiples of 16 (32/48/64/80/96/128/192/256 …), the decoded bytes are ~37%
  printable (the ratio for uniform random bytes, i.e. ciphertext, vs ~100% for
  text), and a credential whose *name* says SendGrid contains no `SG.`-prefixed
  value anywhere. Non-secret fields of the same credential (base URL, username,
  account identifier) stay plaintext, which is why an account SID can appear in
  the clear beside an encrypted token.
- **PLAINTEXT (leaks).** Every other author-typed string. Confirmed live in:
  - `Flows[].Actions[].Parameters[].Value.headers[].value` - a token typed
    straight into a Call API `Authorization` header
  - `Flows[].Actions[].Parameters[].Value.queryParams[].value` - an API key
    passed as a query parameter
  - `Flows[].Actions[].CustomData.configuration[].settings[].value[].value.headers[].value`
 - headers inside a *custom action's* saved configuration
  - `Flows[].Variables[].DefaultValue` - a token baked into a process variable's
    default value
  - `Credentials[].properties[].value[].Value` - the nested default-header array
    inside a credential. Note this is INSIDE a Credential yet still plaintext:
    encryption covers the designated secret *fields*, not arbitrary nested
    structures hanging off them.

**Consequence for authoring:** binding a Credential protects the secret; typing
the same token into a header, query parameter, custom-action setting, or variable
default does not. The platform gives no visual cue that one is encrypted and the
other is not. So the discipline is *always bind a Credential* - and when
reviewing someone's flow before export, look at the header/param fields, because
that is where a hardcoded token hides.

**Classify by shape before believing a hit.** In the exports audited, 40 of 57
`Bearer <x>` occurrences were GUIDs - PROCESIO *variable references*, not
secrets. Others were placeholders. Only non-GUID, non-placeholder, high-entropy
values were real. A scanner without a shape classifier reports ~7x noise and gets
ignored.

**Scanning them requires a windowed reader.** An export is ONE JSON line, tens of
MB wide. Any line-oriented scanner - or one that skips long lines - reports
"clean" on exactly the files most likely to carry a credential. This is not
hypothetical: the first audit pass here skipped lines over 4000 chars and missed
every finding. Use `scripts/secret_scan.py`, which reads fixed-size chunks with
an overlap wider than the longest token, and is enforced by
`tests/test_no_secrets.py` plus the `.githooks/pre-commit` hook.

```bash
python scripts/secret_scan.py --path tools/procesio/docs_info/Exports
```

**Remediation without breaking the fixtures.** These exports are load-bearing - 
`tools/procesio/tests/test_form_parity.py` reads them as the platform's own
ground truth for form structure. So scrub in place rather than deleting: replace
only the confirmed-plaintext values (`scripts/scrub_secrets.py --fingerprint …`,
which targets by sha256 prefix) and leave the encrypted credential blobs intact.
Never bulk-replace "anything high-entropy" - that would destroy the AES
ciphertext the fixtures legitimately contain. Verify after scrubbing: re-scan
clean, every export still parses as JSON, and the parity tests still pass.

**Never print a credential value** - not in a report, a log, a commit message, or
a test failure. A sha256 prefix, length and entropy identify one well enough to
match it against a vault entry or confirm a rotation.

## Credential templates - deriving one so an action sees only its own credentials
(live-verified 2026-08-18)

By default a connector's credential dropdown lists **every** credential of that kind in
the workspace. A REST connector shows every REST credential, whoever created it and
whatever service it points at. To narrow it to one service, give the service its own
credential template **derived from an existing one**, and pin the action to it.

### The mechanism

`credentials_template` carries `Gid`, **`Pid`**, `Name`, `Type`, `Icon`, `Properties`,
`IsProcesio`. `Pid` is the parent. A root template has `Gid == Pid`; a derived one keeps
its own `Gid` and points `Pid` at the parent. `DapperCredentialsTemplateRepository`
exposes `GetByPid`, and the designer resolves an action's credential `TemplateId` **as a
Gid first, then falls back to Pid**.

Live shape of the REST family: `REST API` is the root
(`10101010-0001-0000-0000-aaaaaaaaaaaa`, `Type = REST_API`) with 29 children, all
`Type = REST_API_OAUTH_PREDEFINED`, every one carrying `Pid` = that root.

**`Type` decides behaviour, `Pid` decides grouping.** `CredentialsServicesFactory`
switches on `Type` alone:

```csharp
case CredentialsType.REST_API:
case CredentialsType.REST_API_OAUTH_PREDEFINED:
    return new CredentialsAPI(...);
```

So a derived template that keeps `Type = REST_API` reuses the existing client and needs
**no backend change**. Only a new enum value would, and that is a platform change across
three repos - `CredentialsType`, the factory, and whatever builder the new type needs.

**Upload regression, fixed in v3.0.0 (2026-10).** Before v3.0.0 a derived template that kept
its parent's `Type` broke custom-action UPLOADS: every upload of a package whose action has a
`Credentials_Rest` property failed with `TEMPLATE_ERROR`. That was a platform bug (the
credential type was resolved from the derived template, not its root). The credential type now
resolves to the ROOT template, so adding a derived `REST_API` template no longer blocks
uploads, and an old `TEMPLATE_ERROR` of that shape is not a defect in the package.

### Pinning the action to it

Set `CustomCredentialsTypeGuid` on the `FEDecorator`, and **leave the type as
`Credentials_Rest`**. The attribute name misleads: it does not declare a special
credential type, it fixes which template `Gid` the selector accepts. Every shipped
connector that narrows its dropdown does this - `GitHubConnector`,
`GoogleSheetsConnector` (twice), `RedisConnector`.

```csharp
[FEDecorator(Label = "Prelude Credentials", Type = FeComponentType.Credentials_Rest,
    Tab = "Configuration", RowId = 0,
    CustomCredentialsTypeGuid = "9be10de9-0002-0000-0000-aaaaaaaaaaaa")]
```

For a built-in connector the seed registers the property, so `properties.TemplateId` must
carry the same Gid. **Set both.** The seed is generated from the decorator surface, so a
decorator without the Gid regenerates a seed pointing back at the stock template and
silently undoes the filter - the same decorator-versus-SQL drift that produced the
Min/Max defect.

### Writing the template's Properties

`Properties` is a JSON array. Each entry's **`be_id` must come from the
`CredentialApiKeys` enum** - the runtime looks properties up by that name and ignores
anything else: `URL`, `Method`, `AuthenticationMethod`, `UserName`, `Password`, `Key`,
`Value`, `Header`, `Query`, `Path`, `Scopes`, `ClientId`, `ClientSecret`,
`AuthorizationUrl`, `AccessTokenUrl`, `RefreshTokenUrl`, `CertificateFile`,
`CertificatePassword`, and the OAuth field tables.

**THE NAME MUST CONTAIN A SLASH, or the template is unusable from the UI.** This one
mechanic cost more than everything else in this section put together, and nothing about
it is discoverable from the API.

The credential type selector builds its tile list by grouping on `name.split("/")`. A
template whose name has **no** slash is treated as a root, and the tile it creates takes
its gid from the template's `Pid`:

```ts
options.push({ ...type, name: nameParts[0], gid: type.pid, pid: null, ... })
```

Selecting a tile sets the credential's `gtid` to that gid. So a DERIVED template named
`Prelude` produces a tile that selects its PARENT - the form loads the parent's fields,
nothing from the derived template appears, and the new tile behaves as a duplicate of the
parent's. For a root template `Gid == Pid`, so the same code is harmless, which is why the
trap only springs on derived ones.

Name a derived template `Parent/ Child`. With **no space before the slash**, the first
part matches the parent option's name exactly and the child nests inside it carrying its
own `Gid`. A space before the slash creates a second, near-identical group instead. Every
shipped derived template follows the shape (`OAuth2 (REST API) / Azure Storage`), which is
why none of them hits this.

Do not confuse that derived OAuth template (`REST_API_OAUTH_PREDEFINED`) with **`Azure Storage
Account`** (type `AZURE_STORAGE` = 10, new in v3.0.0, 2026-10): a separate ROOT template with
its own fields (`be_id`): `AuthenticationType` (radio; option values are GUIDs, `be_value`
`SharedKey` / `ServicePrincipal`), `AccountName`, `AccountKey`, `TenantId`, `ClientId`,
`ClientSecret`, `BlobEndpoint`. It backs the new Azure Storage connector. Being a root, it has
no slash and the grouping rule above does not apply to it.

**Verify a naming change by simulating the grouping over the live template list** rather
than by reading the form. The list is one `GET /api/Credentials/types` call, and the
grouping is a dozen lines, so a wrong name is provable in seconds instead of guessed at
through the UI.

**Reuse the PARENT's property ids.** They are slots, not identifiers you mint: in the REST
family `...0001...` is URL, `...0002...` the test method, `...0003...` the test endpoint,
`...0004...` the authentication method, `...0007/0008/0009/0010...` key, value, header and
query. Every shipped derived template - Azure Storage (the derived OAuth one, not the root `Azure Storage Account`), GitHub, the whole Google family - 
keeps the parent's ids and its option ids, and overrides only `label`, `placeholder`,
`value` and `message`. Minting fresh ids has no precedent anywhere in the data.

**Nothing is inherited.** `Properties` is the complete list the form renders, so a field
you do not want is simply left out. That is why the 30 shipped OAuth templates carry six
properties and ZERO conditions: they never hide anything. Only a derived `REST_API`
template with API-key auth has to keep plumbing present-but-hidden, because the runtime
reads `Key`, `Header`, `Query` and `AuthenticationMethod` out of `Properties`.

**Hide with a REAL dependency, one the form can resolve.** The form short-circuits to
VISIBLE before it even looks the dependency up:

```ts
if (!operator || !dependencyId || dependencyId === nullableGuid) { return true; }
```

So a null operator and the all-zero dependency BOTH force the property on screen - the
opposite of what they look like they do. All 15 conditional properties
in the REST template name another property's id and the option value that reveals them.
The reliable way to say "never" is to name a property that exists and a value it can never
hold - for an API-key template, reveal only when `AuthenticationMethod` equals the OAuth 2
option, which such a template does not offer:

```json
{"condition": {"dependencyId": "<the AuthenticationMethod property id>",
               "operator": "equals",
               "value": "<an option guid this template does not offer>"}}
```

**The all-zero `dependencyId` is NOT a hiding idiom, despite appearances.** The stock REST
template does carry it on "Test parameters configuration" - and that block RENDERS in the
REST credential form. The form has to find the property named by `dependencyId` before it
can evaluate the condition, so a dependency that matches nothing leaves the control on
screen. The operator is a red herring either way.

That is how you present one field to the user while still supplying everything the
runtime needs. For API-key auth: show `URL` and `Value`, hide `AuthenticationMethod`
(pinned to the option whose `be_value` is `ApiKey`), `Key`, `Header`, and `Query`.

**`message` is help text that shows under the field**, unlike `tooltip`, which needs a
hover. It accepts HTML, so the Azure template uses it for a link to the vendor's endpoint
documentation. Prefer it for anything the user must read in order to fill the field in.

**Open question, still unconfirmed on a live form:** whether the form applies a property's
`value` as a prefill when CREATING a credential, or only when editing one. A template can
carry a value and still show an empty field. Confirm against the running front end before
promising a prefilled field to a user; the copy in `Git FE Repos` is from 2022 and no
longer matches what is deployed.

**Type the secret as `password`.** The stock REST template types its `Value` as `text`,
so the token is readable by anyone with credential-read access on the workspace. A
derived template can fix that for its own service.

**There is no header prefix on `REST_API`.** The runtime copies the value straight into
the header:

```csharp
httpClientConfig.AuthorizationHeader = new HttpClientApiKeyAuthConfig()
{ Key = key, Value = value, KeyLocation = ApiKeyLocation.Header };
```

So for `Authorization: Bearer <token>` the stored value must literally start with
`Bearer `. Say so in the field's placeholder and tooltip. Only `AI_OPENAI_COMPATIBLE`
has an "Auth Header Prefix" field, and it comes with its own branch in the factory.

**Give the template a `Method`, or Test Connection cannot run.** Validating a credential
whose template has no `Method` property fails with
`Invalid verb: Verb not found. Only GET and POST are allowed! (400)`. The probe has no
verb to use. A `select` with a single `GET` option is enough.

**`isTest: true` keeps a property out of the RUNTIME config - it is not a cosmetic
flag.** The credential TEST probe on the server (Web-Api's private
`CredentialsApiBuilder.SetBaseUrl`, not the Action-Core 2.2 `SetBaseUrl` a connector calls
to change its host) reads `CredentialApiKeys.Path` (labelled "Test endpoint" in the UI) and
**appends it to the base URL**:

```csharp
credentialKeys.TryGetValue(CredentialApiKeys.Path, out var path);
var testEndpoint = path?.Trim() ?? string.Empty;
...
var fullUrl = baseUrl + testEndpoint;
```

Without `isTest`, a user who fills in a test endpoint silently repoints the base URL, and
every relative path the action calls hangs off the test path instead of the API root. The
stock REST template sets `isTest` on `Method`, `Path` and its test-parameters block for
exactly this reason. Copy the flag whenever you copy those fields.

State the consequence in the tooltip too: a test endpoint that hits a metered endpoint
spends real quota on every press of the button.

**An EMPTY test endpoint is not "skip the test".** The probe still fires, against the bare
base URL. APIs that serve nothing at their root answer with whatever their gateway says,
which is rarely about the credential: one returned `403 Invalid key=value pair (missing
equal-sign) in Authorization header` - an AWS SigV4 parse error that reads like a rejected
key even though the key was valid. Tell the user in the tooltip to supply a real path, and
pick one that is cheap and read-only.

### Seeding it

There is no API. Seed `credentials_template` from `BE/DataBase-Update`, the same way the
MySQL and OpenAI templates were seeded. Guard the insert on the parent existing, so a
missing parent fails loudly instead of creating an orphan. **Run the template seed before
the connector seed**, because the connector references the template's Gid - number the
files if both live in the same folder.

## Writing a flow definition: three ways the write layer misreports itself

Verified live against `PUT /api/Projects` while editing a real flow.

> ### ⚠ A PUT that answers HTTP 400 still persists, and that is by design
>
> A definition that fails server-side validation is **written anyway**, and the
> flow is left live in exactly the invalid shape the error names. Observed with
> `{"statusCode": 383, "value": "Action has too many input ports.", "target":
> "Stop: Stop"}` - the call reported a failure, and the two new actions were in
> the definition on the next read.
>
> **Storing it is intended, and is not a defect to report.** A process you are
> still building has to be saveable while it is incomplete, which means an
> invalid definition must be allowed to persist. The platform treats the save and
> the verdict as two separate things, and it is right to.
>
> What the 400 tells you is the VERDICT, not the fate of the write. So the rule
> that matters is narrower than "the API lied": **neither the success nor the
> failure of a `PUT /api/Projects` reports whether it landed.** This is the
> companion to the empty-body hazard (O4), where a SUCCESS says nothing about
> landing either. Only re-reading the definition settles what is stored.
>
> Practical consequence: an edit routine must **reconcile from whatever state it
> finds** rather than assume a clean starting point - remove what a previous
> attempt left behind, restore the original wiring, then build. A precondition
> that refuses to edit a definition whose current form is not what was read is
> what surfaces this at all.

> ### ⚠ `flow.isValid` is a STORED flag, and the launcher gates on it
>
> `POST /api/Projects/{id}/run` refuses with `{"statusCode": 373, "value":
> "Process needs to be valid in order to be launched."}` based on the **stored**
> `isValid` field, not on live validation. A failed PUT stamps it `false`, and
> because the normal edit pattern is read-modify-write, **every later PUT carries
> that stale `false` forward** - so a flow stays unlaunchable long after the
> problem is fixed.
>
> `POST /api/Projects/validate` (`process-validate`) **recomputes and does not
> persist**: it can return `isValid: true, errors: []` while the stored flag is
> still `false`. A flow can therefore be provably valid and still refuse to run.
>
> The fix is to write the flag **from the validator's verdict** and then re-prove
> by actually running the process. Hand-asserting `isValid: true` claims a
> property instead of propagating one.

> ### ⚠ A scripting node stores its code TWICE, and editing one copy is invisible
>
> | where | what it is |
> |---|---|
> | `action.parameters[<n>].value` | the **executed** copy; placeholders spelled `<%N%>` |
> | `action.customData` → `configuration[]` → `settings[]` (`label: "Code"`) | the **designer's** copy: the same source with the **variable IDs substituted** for the placeholders |
>
> Changing only `parameters` changes behaviour - the run proves it - while the
> designer still renders the old source, including any comment that is now
> false. A save from the UI writes the designer's copy back, so a one-copy fix
> can be undone by someone opening the node and pressing save. (That overwrite
> direction is reasoned, not measured here; the disagreement between the copies
> is measured and is reason enough to keep them in step.)
>
> **Edit both copies in the same write**, and remember the substitution differs:
> `<%3%>` in `parameters` is the literal variable GUID in `customData`.

### Two validators, and they answer different questions

- `process-validate` (`POST /api/Projects/validate`) - the back-end oracle.
  Blocks the save.
- `process-fe-validate` - the designer-layer check. Reports codes such as
  `MISSING_STOP` and `TYPE_MISMATCH` that the back end does not, including
  warnings that do not block anything.

Ask both when a flow misbehaves: a run refusal says only "invalid", while the BE
validator names the action and the FE validator explains what the designer would
show. When attributing an FE warning to your own change, compare the relevant
sub-structure across the before/after exports - a warning about binding types is
not yours if the bindings are byte-identical and you changed only script text.

### Flow-control wiring constraints worth knowing before you design a branch

`Stop` has `inputPorts: 1`. A branch that must terminate cannot simply add a
second edge into it (`statusCode 383`), and a terminal action with no outgoing
port is refused too (`statusCode 391` plus the FE validator's `MISSING_STOP`).
Converge branches through a `Join` (`fb6a9d14-…`, `inputPorts: -1`) and let the
Join own the single edge into `Stop`. Template port limits come from
`get-actions` (`inputPorts` / `outputPorts`, `-1` meaning unlimited), so read
them rather than discovering the limit through a failed write.

## Enumerating a workspace: which surface answers, and what an empty list means

An empty list and a refused call are indistinguishable once both are rendered as
"0 items", so an inventory must record whether each surface actually **answered**.
Two live traps:

- **`list-credentials` rejects `--workspace-id`** (it is profile-level) and returns
  a usage error. `get-credentials` is the workspace-scoped surface and keys the id
  as **`gid`**, not `id`. Treating the first one's refusal as an empty result
  reports zero credentials for a workspace that holds several.
- **The rows of a Data Store are not where the other lists are.** Processes and
  credentials page under `result.pageItems`; `datastore-get-rows` returns
  `result.columns` plus a nested envelope at **`result.rows.pageItems`** with its
  own `totalItemCount`. Reaching for `result.pageItems` yields `None`, which reads
  as "not established" when the number was there to be had.

## `Data Store` is an ACTION, and what it can do

Template `02577ada-0000-0100-0000-00000000a001`, one input port and one output.
Settings: `Select Data Store`, `Operation` (**SELECT / INSERT / UPDATE / DELETE**)
and a side-panel `Configure Operation`. So a process can read and write rows.

⚠ **The action existing is not the mechanism working.** That a process CAN insert
and select says nothing about whether a row written by one run is readable by a
later, separate run, which is the property a token-map or audit design actually
rests on. That needs two runs to settle and cannot be read off the catalogue.

⚠ **A Data Store row is mutable by design** - the same action offers UPDATE and
DELETE - so nothing in the mechanism makes a row tamper-evident. An audit trail
built on one inherits that.

## Exports: what can be named, and what a pack section proves

The export request names components by type: `--data-models`, `--processes`,
`--documents`, `--webhooks`, `--forms`, `--credentials`, `--data-stores`, building a
body of `dataModelIds / flowIds / documentIds / webhookIds / formIds / credentialIds /
dataStoreIds`.

⚠ **SUPERSEDED 2026-09-03: "there is no way to name a Data Store in an export request"
was true of an earlier surface and is now WRONG.** `--data-stores` populates
`dataStoreIds`, the pack's `DataStores[]` section fills, and the store's backing data
model is dragged into `DataTypes` alongside it. See the dated Data Store section at the
end of this file for the exact keys - **schema only, never rows**.

The resulting `.procesio` file is JSON (not a zip) whose top level is
`DataTypes, Credentials, Webhooks, DocumentTemplates, Flows, Forms, DataStores,
TimeStamp`. ⚠ **A section existing in the format is not evidence that anything
populates it.** Measured live: a selection of `--data-models all --processes all`
resolved one data-model id - the backing model of the workspace's only Data Store
 - and the resulting pack reported `DataTypes: 0` and `DataStores: 0`, with the
store's id absent. The lesson survives its example: a store travels **only when the
request NAMES it**, and a flow that references one does not drag it along.

⚠ **Scan every export before it goes anywhere** (CLAUDE.md hard rule 1).
`--export-sensitive-data` is off by default and `Credentials: 0` in the sections
is not the same as "no secret anywhere in the file".

## Flow control: what blocks, what does not, and what is absent

Read from the 233-template catalogue:

| action | semantics |
|---|---|
| `Call Subprocess` | the child runs **sequentially** and control returns to the parent when it completes - **it blocks** |
| `Trigger Subprocess` | the child runs **asynchronously**; the parent does not wait |
| `Delay` | suspends execution for a **specified time**, not until an event |
| `Form Trigger` | creates a form instance and returns; it does not block |

⚠ **No action in the catalogue waits on an external event.** A poll is therefore
expressible (raise a form, then loop a Delay plus a Data Store SELECT until the
row appears) but a durable hold-for-a-human is not a primitive. Whether such a
poll survives depends on the process timeout, on whether a loop construct exists,
and on whether a suspended instance survives a platform restart - none of which
the catalogue answers.

⚠ **There is no logging or audit action at all.** Nothing in the catalogue matches
log, audit, trace or history, so an audit trail has no home other than a Data
Store.

## The `Data Store` action: what it takes, and four ways it refuses

Template `02577ada-0000-0100-0000-00000000a001`. Settings: `Select Data Store`
(a101), `Operation` (a102) and a side panel (a109) holding `Set Values` (a103,
type `data-store-mapper`), paging, `Where` (a106, `data-store-decisional`),
sort, and the outputs `Result Rows` (a10a), `Total Count` (a10b) and
`Affected Rows` (a10c).

> ### ⚠ `Operation` takes the option's `value`, not its display name
>
> The select's options read `name: "INSERT"` / `value: "InsertRows"`. Sending
> `INSERT` **saves and validates cleanly**, then fails only at run time with
> `Unsupported operation 'INSERT'`. The runtime wants `InsertRows`,
> `SelectRows`, `UpdateRows`, `DeleteRows`. Same trap as the REST credential's
> authentication method: a plausible raw string is accepted by every check and
> dies on the first real call. **For any `select` setting, resolve the option
> and send its `value`.**

> ### ⚠ `Result Rows` must bind a NON-LIST variable
>
> Bound to a variable declared `isList: true`, the whole process is refused at
> CREATE with `HTTP 500 "Nullable object must have a value."` - a .NET unwrap
> that names no field. Bound to a non-list variable of the same data type it is
> accepted, and it returns the rows as a list anyway. Isolated by posting the
> same flow twice with one field changed.
>
> **Update (measured 2026-10-29): a LIST variable is now accepted and is the better
> binding.** `process-create` with `Result Rows` bound to a `json` + `isList: true`
> variable created the process (FE clean, BE valid), and a synchronous run read and
> wrote the store correctly. The non-list binding still works, but the designer then
> shows a red "Error: data type mismatch" under `Result Rows` in the Configure
> Operation panel (it expects `list<Json>`), which is visible on camera. Binding the
> list variable into a Node's `Code` raises only an advisory type warning.

> ### ⚠ A mapper row's target is `column`, and it resolves by NAME
>
> `Set Values` reuses the document-mapper control, so the front-end validator
> checks a `document` field and never notices that the data-store backend wants
> something else. Three distinct errors mark the path:
>
> | row carries | runtime says |
> |---|---|
> | `document: <columnId>` | `A Data Store Decisional column reference cannot be null or empty.` |
> | `column: <columnId>` | `Data Store Decisional column '<guid>' does not match any Data Store column.` |
> | `column: <columnName>` | resolves |
>
> ### The SOURCE side: a `source` operand with its own inline variable array
>
> **Resolved 23/08/2026.** A mapper row is the same DTO the Call Subprocess
> input mapping uses (`Domain.Models.CallSubProcess.MapFromVariables`), and the
> working row for a Data Store is:
>
> ```json
> {"id": 0,
>  "source": {"value": "<%0%>",
>             "variable": [{"id": 0, "variableId": "<processVarId>",
>                           "attribute": null}]},
>  "column": "row_key"}
> ```
>
> ⚠ **The variable array lives INSIDE the source operand, not on the
> parameter**, and the placeholder index matches the `id` within that inline
> array. The parameter's own `variable` list stays empty.
>
> The Call Subprocess form of the same row names its target `destination`
> (a variable); a Data Store names it `column` (by NAME, per the table above).
>
> ⚠ **Why this took two attempts to find.** A first pass tried fourteen shapes
> by varying the field NAME while holding the value SHAPE constant - `process`,
> `value`, `variable`, `input`, `data`, `source` as a bare string, `process` as
> an operand object. The answer was a different SHAPE under a name already
> tried. When an error names a type, read that type from a live example rather
> than guessing another field name: one export of a real Call Subprocess action
> settled it on the first try.

> ### ⚠ A `Where` in the Decisional shape is refused at CREATE
>
> `[{"id":0,"condition":[{operator, leftOperator, rightOperator}]}]` satisfies
> the platform's own front-end validator (which requires only an operator and a
> non-empty `leftOperator.value`) and the backend still answers HTTP 500. A
> SELECT without a `Where` is accepted and returns every row.

**Finding which parameter refuses.** A failed POST creates nothing, while a
successful one leaves an object that may not be deletable under the block's
rules. So climb **down** from the fullest configuration, removing one parameter
per attempt: every refusal costs nothing and the first acceptance leaves exactly
one object, the best configuration that works.

**Writing rows from outside a process:** `datastore-add-rows --id <store>
--rows @file`, where the file is a JSON **array** of dicts keyed by column
**display name**. It is `--rows`, not `--payload`.

**Reading them:** `datastore-get-rows` returns `result.columns` plus a paged
envelope at **`result.rows.pageItems`** with its own `totalItemCount` - not the
top-level `pageItems` that processes and credentials use. It returns 50 rows unless
you pass `--page-size`, and new rows don't come first, so a check that reads one page
passes until the store outgrows it, then stops seeing the rows it just wrote. The
Data Store action's `SelectRows` inside a process had no such cut-off at 92 rows.

## Data Stores in an export pack: measured, after the tool was fixed

> **History, because two earlier readings were wrong and both are easy to repeat.**
> First: "a Data Store does not travel even when a referencing process is
> exported - a platform defect." Second: an import's `HTTP 403` read as a licence
> gate. Both came from a tool that could not make the request - `export` sent no
> `dataStoreIds` and `import` posted the wrong part name with none of the required
> headers. ⚠ **When a request cannot name a thing, its absence from the response
> says nothing about the server.**

Both actions now send the documented request. What the platform actually does:

| | |
|---|---|
| **the store travels** | `export --data-stores <name>` yields `DataStores: 1`, carrying `Id`, `Name`, `Description`, `DataTypeId` and every column |
| **its backing data model travels with it** | `DataTypes: 1` appeared without being asked for |
| ⚠ **rows do NOT travel** | schema only. Fixtures sitting in a build workspace are not shipped |
| **the id is PRESERVED on import** | the imported store keeps the source's GUID, the way a flow keeps its client-supplied Id |
| **a referencing process resolves correctly** | the imported process's store parameter points at a store that exists in the target |

⚠ **Do not confirm that last row by checking that the id resolves.** Because the
id is preserved, "a store with that id exists here" is true whether the target
has its own store or the reference dangles back into the source workspace. The
two are told apart by CONTENT: rows do not travel, so the target's store must be
**empty** while the source keeps its rows. Measured: source 5 rows, target 0.
Same id, different contents, therefore different objects.

⚠ **A process does NOT carry its store.** Exporting a flow that reads or writes a
store, without naming the store, produces a pack whose process definitions carry
a store id the receiving workspace does not have. The export summary counts the
`DataStores` section precisely so that case is visible.

**Import:** `POST api/Transport/import` wants the multipart part named
**`importedData`** and **seven required boolean headers** (`overrideData`,
`importDataTypes`, `importFlows`, `importCredentials`, `importDocuments`,
`importForms`, `importDataStores`), plus `Workspace:Admin`. ⚠ **It answers `403
Forbidden` with the body `MIGRATE` on ANY error**, so a malformed request and a
permission failure are indistinguishable from the response alone. The tool now
echoes the headers it sent, so a 403 can be read against the request that caused
it.

## DataStore error surface - read the code and target BEFORE bisecting

⚠ **A first version of this note claimed the create endpoint returns a generic
500 that names no field, so "any create failure has at least two candidate
causes and bisection is the only route". That was generalised from ONE cause and
it is WRONG.** Measured with 15 single-fault payloads against
`POST /api/DataStore`, each mutating exactly one thing away from a payload
verified to create:

| fault kind | example | HTTP | statusCode | target |
|---|---|---|---|---|
| length | `description` over cap | **500** | **1001** | `data_store` |
| length | `name` far over cap | **500** | **1001** | `data_store` |
| emptiness | `name` is `""` | 400 | 1005 | `Name` |
| structural | no `name` member | 400 | 1005 | `Name` |
| emptiness | a column name is `""` | 400 | 1005 | **`Columns[1].Name`** |
| duplication | two columns share a name | 400 | 463 | **`Columns[1].Name. Duplicate name: row_key`** |
| cardinality | no primary key | 400 | 502 | `Columns` |
| collision | column named like a system column | 400 | 502 | `Columns` |
| referential | `dataTypeId` is a guid naming no type | 400 | 1004 | `Columns` |
| syntactic | `dataTypeId` is not a guid | 400 | model-validation | **`columns[1].dataTypeId`** |

**8 of 10 refusals NAME the offending field, several down to the array index and
one down to the offending value.** Six distinct status codes, two distinct HTTP
statuses. The endpoint is not generic at all.

> **The generic `500 / 1001 / data_store` is the LENGTH-LIMIT signature
> specifically.** It is not what a create failure looks like in general.

**Apply:** read `statusCode` and `target` first - usually they name the field and
no bisection is needed. Bisect **only** on `500 / 1001`, and then start with the
free-text fields, because that code has so far only ever meant a length cap.
A create that returns 500 leaves nothing behind (verified by re-listing), so
bisecting upward from a minimal payload is safe.

### The known length cap

`description` accepts at most **256 characters**; 256 is accepted, 257 refused
(bisected). `name` also has a cap, not narrowed.

⚠ **The cap is on METADATA, not on data.** A **5,000-character value** written
into a string COLUMN via `POST /api/DataStore/{id}/rows` was accepted and stored
in full, at the same time the store's own description was capped at 256.

### Target granularity VARIES BY ENDPOINT - do not carry the create behaviour over

| endpoint | fault | HTTP | statusCode | target |
|---|---|---|---|---|
| `GET /api/DataStore/{id}` | guid names no store | 404 | 1004 | `data_store` |
| `POST /api/DataStore/{id}/rows` | unknown column | 400 | 502 | `rows` |
| `POST /api/DataStore/{id}/rows` | required column absent | 400 | 502 | `rows` |

The rows endpoint names only the **collection** (`rows`), never the offending
row or column, while create names `Columns[1].Name`. **So "the API names the
field" is true of create and NOT true of the rows endpoint** - which is exactly
the over-generalisation this note was corrected for. Measure the endpoint you
are on.

### ⚠ `503 / statusCode 100 / target data_store` is a PLATFORM row-store outage, not your request

On `POST /api/DataStore/{id}/rows/filter` (and the other row paths):

```
HTTP 503
[{"statusCode": 100, "value": "Database connection error. Please contact support.", "target": "data_store"}]
```

**The rows live behind a different connection from the metadata**, so during such
an outage the store looks perfectly healthy: `GET /api/DataStore` (list),
`GET /api/DataStore/{id}` (name + columns + PK) and
`GET /api/DataStore/{id}/data-model` all answer **200**, process/schedule/the rest
of the Web-API are unaffected, and the **web UI renders the store and says "No
records yet" - an EMPTY store, not an error**. A store that reads as empty in the
UI is therefore NOT evidence that its rows were deleted. Read that split before
blaming a payload, a filter tree, a key or a permission.

**Three read-only checks separate it from a request-side fault:**

1. **Same call, a store id the caller's workspace does not hold → still
   `404 / 1004 "Data store not found."`** The resolve step is metadata and stays
   alive, so a **503 means the id RESOLVED** and the failure is downstream of it.
   (Measured during an outage: resolvable store → 503, unresolvable → 404.)
2. **Another credential / another workspace.** Scoping faults answer
   `403 Unauthorized`, a wrong id answers 404 - never 503. A 503 that follows the
   caller across accounts is platform-wide, not tenant-bound.
3. **Repeat the call a few seconds apart.** An outage of this kind is flat, not
   flapping, so no retry wins. The client retries **GET only** on `429/502/503/504`
   and this is a POST, which is correct - retrying cannot help here.

**There is no client-side fix**: no header, filter shape, paging, credential or
environment switch changes it, and bisecting the payload is wasted work. ⚠ **The
Forms read path is not a workaround** - `POST /api/Form/dataStore/{id}/rows/filter`
refuses first with `400 / 1005 "Form template id is required."`, so it needs a
published form template bound to that store and cannot be reached generically.
Escalate to platform support with the first-observed UTC timestamp and a store id;
the `value` string says so literally. (Seen once platform-wide on Main-PROD,
independently reported by an unrelated tenant in the same window - the duration ran
to hours, so treat it as an outage to report, not a wait-and-retry.)

### Two paging shapes on the same tool, and they differ

- `datastore-list` → items at **`result.pageItems`**
- `datastore-get-rows` → items at **`result.rows.pageItems`**, count at
  `result.rows.totalItemCount`

A reader written for one returns an empty list against the other **and looks
like an empty store**. Both mistakes were made here: a populated workspace read
as "0 stores", and a row-count control silently returned `None` on both sides of
a write so it could not report that a probe had landed.

### `datastore-delete-rows` operator vocabulary

`eq` is not an operator. The accepted set is `between, contains, endswith,
equals, greaterthan, greaterthanorequal, in, isfalse, isnotnull, isnull, istrue,
lessthan, lessthanorequal, like, none, not…` - use **`equals`**. The tool lists
the full set in its refusal, so read the error rather than guessing again.

### Faults `POST /api/DataStore` does NOT reject

Measured accepted, so do not assume the platform is validating these:

- an **empty `columns` list**, and a payload with **no `columns` member at all**
- **two columns both marked `isPrimaryKey`**
- a **column name containing a space**
- a **duplicate store name** - two stores may share a name, so any
  "find the store called X" helper is ambiguous by construction

## `PATCH /api/Projects/{id}/toggle-activation` without its `state` header - CORRECTED

Originally recorded as an endpoint that reports success and does not activate, measured on
a process duplicated with `POST /api/Projects/{id}/duplicate` (which is created
**inactive**):

```
before  : active=false
PATCH .../toggle-activation  ->  rc 0, {"result":{"value":null,"errors":[]}}
after   : active=false
```

**The endpoint was not at fault: the request was incomplete.** The target state travels in
a `state` request header, and without it the call means "deactivate" - so it did land, and
did exactly what it was told. Send `state: true` to activate. See the corrected entry
above for the full mechanics.

What survives from this entry is the read-back discipline, which is still right: the
response is `{"value": null, "errors": []}` whichever direction you ask for and whether or
not anything changed, so it can never confirm the outcome on its own.

⚠ **`status` on the flow is NOT the activation flag.** `GET /api/Projects/{id}`
returns `status: 0` for an active process and an inactive one alike. The field
that distinguishes them is **`active`**, and it appears only in the
**`list-processes`** projection. Reading `status` to check activation returns the
same value in both states, so it cannot report the difference.

**Apply:** never infer activation from the toggle's response or from `status`.
Read `active` from the process list before and after, and treat an unchanged
value as failure regardless of what the call returned.

**Consequence for launching:** `POST .../run` on an inactive process refuses with
`statusCode 373 "Process needs to be valid in order to be launched."`, whose
`target` carries the real reason - `Flow with id ... is inactive` - while
`process-validate` independently reports `isValid: true`. **Valid and active are
two different things and the message leads with the wrong one.**

**Route that works:** `process-create --config-file` produces a process that is
active on creation, which is how the existing slice processes were built. A
duplicate has to be activated some other way, and this endpoint is not it.

⚠ **`PUT /api/Projects` does NOT reset activation** - measured directly on an
active process: `active` is `true` before the save and `true` after it. An
earlier draft of this note claimed the opposite. That claim was INFERRED from a
sequence (toggle, then save, then observe inactive) and never isolated; the real
explanation is simply that **the toggle never took effect at any point**. The
save was innocent.

The lesson is the one this file keeps re-learning: with two suspects and one
observation, isolate before writing it down.

## Node action: `<%N%>` interpolates a variable RAW into the JavaScript source

This is the single most expensive thing to not know about the Node action.

`<%0%>` is **not** a bound parameter. The variable's value is pasted into the
script text before it is parsed. So a `string`-typed variable holding
`probe-input` produces the source `var IN = probe-input;`, which JavaScript reads
as the expression `probe - input`, and the action fails with:

```
l0_err: "probe is not defined"
```

⚠ **A BARE SCALAR is injected as CODE.** Anything that is not a valid JS
expression is a syntax or reference error, and anything that IS a valid JS
expression executes.

⚠ **A STRUCTURED value is NOT - it is JSON-encoded, and that is a security
property, not an ergonomic one.** Measured 25-08-2026: a json-typed variable
carrying an ARRAY of row objects, one of whose string fields contained a double
quote, interpolated with the quote **escaped**; the body parsed and ran and the
value round-tripped. So the `{"__t": …}` wrapper is not merely the workaround
that makes interpolation valid - **it is what makes customer-supplied data safe
to pass**, because a structure forces JSON encoding where a bare string gets
pasted raw.

An earlier version of this note said "the value is injected as code, not as
data" without qualification. That was generalised from a single bare-string
sample and is **wrong for structures**. The distinction matters in production:
a gazetteer populated from a customer's HR system reaches the Node action inside
an array, and is therefore escaped.

**The convention that works**, and the reason the existing processes look the way
they do: declare the variable as **`json`** and pass an **object**, so the
interpolation lands as a valid JS object literal, then unwrap inside the script.

```
variable:  {"name": "text", "type": "json", "direction": "input"}
payload :  {"text": {"__t": "the real string"}}
script  :  var __w = <%0%>;
           var text = (__w && __w.__t !== undefined) ? __w.__t : __w;
```

A `json`-typed variable is **not on its own sufficient** - measured: a json
variable holding the bare string `probe-input` still interpolates unquoted and
still throws. The value has to be a JSON *object* (or otherwise a self-contained
literal).

### An error variable declared `process` is invisible

`run-process` returns only **output**-direction variables. A Node action that
throws writes its message to the variable bound to `Error`, and if that variable
is `process`-direction the response carries `null` for the result and **nothing
else**. A thrown script and a script that returns nothing are then
indistinguishable, and `status` is **50 = finished** in both cases.

**Always declare the Error variable as `output` while developing.** One line
(`"probe is not defined"`) replaced several rounds of guessing here.

### Node `Timeout` is constrained to 10..180

Since Process-Execution v0.25.0 the Node action declares `Min 10`, `Max 180`, default 60 (read in
source, `NodeAction.cs`; tooltip "Minimum 10, maximum 180"), and node-engine clamps a request to
1..180 s. A value outside the range is refused at save with a designer `LIMIT_RANGE` error that names
the action and the range (`"Please make sure that the value is between 10 and 180."`; the wording is
the designer's pattern, not re-measured). The earlier 60..300 range is gone.

### Instance status codes

`30` running, `40` finished-with-errors, `50` finished, `6` stopped. ⚠ **50 does
not mean the script succeeded** - an action whose error was captured into a
variable still finishes 50 with an empty top-level `error: []`.

### The script engine's capabilities, MEASURED on Main-PROD 25-08-2026

| | |
|---|---|
| `String.prototype.normalize` | present; NFC composes (`e`+U+0301 → 1 char), NFKC works |
| `Array.from`, `codePointAt`, `String.fromCodePoint` | present |
| astral code points | `"\u{1D400}"` → UTF-16 length 2, `Array.from` length 1 |
| regex Unicode property escapes `/\p{L}/u` | supported |
| `toLowerCase()` | ⚠ does **not** fold: eszett stays eszett, Greek final sigma stays final sigma |
| `process` global | **absent** - not Node; a sandboxed engine |

⚠ **A regex property escape the engine did not support would be a PARSE-time
SyntaxError**, which no `try`/`catch` inside the script can contain - it kills
the whole body. Capability probes must therefore put each risky construct in its
own deployment, not in one wrapped block.

## What a `Data Store` SelectRows hands a Node action

Measured 25-08-2026: bound to `Result Rows` and passed into a Node action via
`<%N%>`, a SelectRows result arrives as a **bare JSON array of row objects**,
each keyed by **column name** - not wrapped under `rows`, `pageItems`, `items`
or `data`, and not paged.

```js
var rows = <%1%>;        // [{row_key:"…", tenant_id:"…", declared_value:"…"}, …]
rows.length              // 27, the whole store
```

Note the asymmetry with the REST surface, which is where the guessing comes
from: `POST /api/DataStore/{id}/rows/filter` returns the rows nested at
**`result.rows.pageItems`** with the count at `result.rows.totalItemCount`, while
the in-flow action hands over the array directly. **Two shapes for the same
data, depending on which surface you read it from.**

⚠ The `Data Store` action has **no `Error` property**. Its settings are
`Select Data Store`, `Operation`, and the `Configure Operation` side panel
(`Set Values`, paging, `Where`, sort, `Result Rows`, `Total Count`,
`Affected Rows`). A Node action has an `Error` binding; this one does not, so a
failing store read has nowhere to put its message.

## A pack is a SKELETON: structure travels, bindings do not

Measured twice, by two different mechanisms, and together they define what an
export actually is.

| what | measured |
|---|---|
| Data Store **schema** | travels |
| Data Store **rows** | **do NOT travel** - 0 rows in the target |
| Process **flows** | travel (`Flows: 1`) |
| **Credentials** | **do NOT travel** - `Credentials: 0`, and `credentials in target: []` |

A `Call API` action carries the credential **id**, so an imported process
references a credential that does not exist at the far end. The import succeeds,
the process is valid, Layer 1 runs, and the outbound call never happens.

⚠ **Both gaps are silent in their own way.** An empty store returns zero results
with status 50; a missing credential leaves the Call API without even a status.
Neither raises anything a structural check can see.

> **This is a permanent property, not a defect to close.** Every deployment has a
> provisioning step the pack cannot carry: seed the data, create the credential,
> point it at the address. Budget it as a deployment step, and verify each part
> by **counting** at the far end rather than by the import succeeding.

### ⚠ THE ONE BINDING THAT DOES TRAVEL - AND IT CARRIES A BEARER ID

A **webhook binding** is the exception, and it is the dangerous one. Asked with
nothing bound, the process schema answers:

```
webhooks/0: Additional properties are not allowed ('id' was unexpected)
webhooks/0: 'webhookId' is a required property
```

So the binding lives **in the process definition**, and definitions are what a
pack is made of. Meanwhile every verb on `/api/Webhooks/launch/{id}` documents
**`Permission required: None`** - so **the id IS the access control**, not a name
for something a permission protects.

⚠ **The other gaps fail CLOSED - something is missing and the thing does not
work. This one fails OPEN:** the exported pack is *less* functional at the
destination (the id names a webhook that does not exist there) **while carrying a
live capability for the SOURCE installation.** Anyone holding the pack can fire
the origin's webhook.

⚠ **Two arrays, two different exposures:**

| `Flows[*].Webhooks` | the **binding**. Travels with the flow whether asked for or not |
|---|---|
| `Webhooks` (top level) | the webhook **entity**. Only present if the export named it - but then it carries the id directly |

**Strip both before shipping a pack**, the same way credentials are already
excluded by default:

```
procesio strip-webhook-bindings --in pack.procesio --out clean.procesio
```

## ⚠ Binding a webhook to a process: `put-projects`, never `process-edit`

⚠ **`process-edit` merges a config onto the GOLDEN TEMPLATE, not onto the live
process.** A dry run with `{"title": ..., "webhooks": [...]}` built a DTO with
**2 actions and 0 variables** - the target's real actions and variables were
gone. There is **no reverse path** (nothing turns a live DTO back into a config),
so a partial edit silently replaces a process rather than amending it.

**Bind by reading the definition back and PUTting it with one array added**, so
fidelity comes from the platform's own DTO rather than from a reconstruction:

```jsonc
// flow.webhooks[] — the shape PUT /api/Projects accepts
{ "id": "<a FRESH GUID you mint>",       // the BINDING INSTANCE's own identity
  "webhookId": "<the webhook>",          // the bearer capability
  "webhookVariables": [ ... ],
  "isObsoleted": false,
  "filterRules": { "value": [], "parameters": [] } }
```

| ⚠ `id` must be a **real GUID**, never `null` | the validator answers `Error converting value {null} to type 'System.Guid'`. It looks like an optional field and is required |
|---|---|
| ⚠ omitting `filterRules`/`webhookVariables` | `HTTP 500 - Error mapping types … Destination Member: WebhookInstances`. The flow DTO's `webhooks` maps to `WebhookInstances` internally |
| ⚠ the **config** form `{webhookId, variables:[{name, source}]}` | that is the `process-edit` CONFIG schema, **not** the PUT DTO. Sent to `put-projects` it produces the same 500 |

⚠ **AND THE VARIABLE MAP IS NOT `{name, source}` AT THE DTO LAYER.** Sending
`webhookVariables: [{"name": ..., "source": "body"}]` is **accepted**, and reads
back as the right NUMBER of entries with **every `variableId` set to
`00000000-0000-0000-0000-000000000000`**. The binding exists; it maps nothing.
**A process fired through it receives null inputs, writes nothing, and looks
exactly like a platform that cannot fire.** The DTO wants
`{"variableId": "<the flow variable's GUID>", "variableType": <n>}` - resolve the
names against `flow.variables` before sending.

> ⚠ **The PUT returns an empty-body 200 for all of this.** The tool's own warning
> is right: verify by **re-reading the definition**, never by the save.

## ⚠ The `req/opt` column in this API reference does NOT carry information

**Three from three, and the third is in a DTO that documents EVERY field
optional:**

| `DataStoreFromJsonDto.PrimaryKeyAttributeNames` | documented optional · **required** - *"At least one column must be marked as a primary key"* |
|---|---|
| `formInstanceId` (anonymous store path) | documented optional · **supplied, and the path still refused** |
| `SetFormDto.Pid` | documented optional · **required** - omitting it answers `400 "Invalid request due to missing or incorrect resource parameters"`, **target `form template`** |

⚠ **Treat the column as ABSENT, not as a hint.** Establish requiredness from a
refusal message - **all three named their own target** - and read a related
endpoint to find the field rather than trying candidates: `Pid` was identified
because `GET /api/Form/{pid}/all` lists form INSTANCES by pid, so pid is the
template they hang from.

## ⚠ The gateway's middleware chain answers before the controller does

`01-authentication.md` documents a fixed chain on every request:

```
LoggingMiddleware → SecureInternalRequests → DeserializeToken → Authentication
  → GetUserFromToken → Authorization → Controller
```

> *"If an endpoint requires auth and none is supplied, the gateway returns
> `401 Unauthorized`"* - cookie clients may instead get a `307` auto-refresh.

⚠ **A bare `Unauthorized` string with NO content type, `Set-Cookie`, and ~1 ms
upstream is THAT middleware**, not the controller and not a third-party WAF. The
controller's own refusals are ASP.NET ProblemDetails at hundreds of milliseconds.
⚠ **Kong is undocumented transport in front of it** - its `X-Kong-*` headers are
what make the latency readable, and it appears nowhere in 15 files of reference.

⚠ **`DeserializeToken` picks Anonymous mode only when there are no auth headers
AND the endpoint is `[AllowAnonymous]`.** A documented-anonymous route that still
gets the middleware `401` means the deployed attribute and the reference disagree.

## ⚠ A working webhook binding, measured from 29 production exports

**56 flows across 29 bundles carry a populated `Webhooks` array. 104
`WebhookVariables` entries in total:**

| field names | `{VariableId, VariableType}` - **104 of 104** |
|---|---|
| `VariableType` values in use | **3 (×56), 2 (×24), 1 (×24)** - Body, Query, Header |
| ⚠ **`VariableId` == null GUID** | ⚠ **0 of 104** |

⚠ **So a real binding always carries a resolved variable GUID.** A null GUID is
a construction error, not a platform shape. **And every one of those bundles
ships someone's live webhook id - strip bindings before distributing a pack.**

## ⚠ Read UPSTREAM LATENCY on a refusal - it separates two classes no status code does

`X-Kong-Upstream-Latency` is on every response through this gateway, and it
distinguishes refusals that share nothing but a colour:

| refusal | status | content-type | body | upstream |
|---|---|---|---|---|
| `api/Form/dataStore/{id}/rows` | `401` | ⚠ **absent** | the bare word `Unauthorized` | ⚠ **1 ms** |
| a real controller `401` | `401` | `application/json` | ProblemDetails | **365 ms** |
| `api/FormProcess/.../launch` | `500` | `application/json` | *"Response status code does not indicate success: 403 (Forbidden)."* | ⚠ **545 ms** |

⚠ **A few milliseconds means the application never ran.** Hundreds of
milliseconds means it ran and either decided, or called something downstream that
refused. **The `500`-wrapping-`403` text is .NET's `EnsureSuccessStatusCode()`,
i.e. the Web-Api gateway's own internal call being rejected** - and the same
pattern appears when a REQUIRED QUERY PARAMETER is omitted, so it is not by
itself evidence of an authorization gap.

## ⚠ A form maps fields to process variables BY NAME; a webhook cannot

| the FORM path | `{on, do:"process", processId, inputs:[{to:<procVar>, from:<formField>}]}` → `RUN_PROCESS{inputMap:[{left: procVarGUID, right: formFieldPath}]}` - **field-level, resolved by name to the variable's GUID** |
|---|---|
| the WEBHOOK path | `WebhookVariableDto = {VariableId, VariableType}` with `VariableType` = Header/Query/Body - ⚠ **nowhere to name a field**, so every bound variable receives the WHOLE serialised payload |

⚠ **And `LaunchFlowPayload` is `{connectionId?, flowTemplateId}` - no payload
field at all**, so the form launch never carries values in its body; they come
from the form's own field map. **Build form-triggered flows on the element event,
not on a payload.**

## ⚠ The anonymous store path's `401` is NOT produced by the application

Measured against a control rather than an expectation. `GetAnonymousForm` on a
**private** form is a documented controller-generated `401`; compare it with the
store path's:

| | content-type | body | `X-Kong-Upstream-Latency` |
|---|---|---|---|
| controller `401` | `application/json; charset=utf-8` | ProblemDetails `{status,title,traceId,type}` (RFC 9110) | **365 ms** |
| ⚠ **store path `401`** | ⚠ **absent** | ⚠ **the bare string `Unauthorized`** | ⚠ **1 ms** |

The store path's response also carries **`Set-Cookie`** and
**`Transfer-Encoding`** where the controller sends `Content-Length` and
`Content-Type`.

⚠ **A `401` answered in 1 ms with `Set-Cookie` and no content type is an
AUTHENTICATION-LAYER signature, not an application error.** Something in front of
the controller refuses the request; the app's error pipeline is never reached.

⚠ **CONSEQUENCE FOR ANYONE PROBING THIS PATH: no application-level
configuration opens it.** Binding the store to a form, publishing the form, and
creating a form instance were all tried and all refused identically - **they
configure code the request never reaches.**

⚠ **AND READ THE BODY SHAPE, NOT ONLY THE STATUS.** Three blocks compared
status codes and missed that the refusal did not look like the API's other
refusals.

## ⚠ A form INSTANCE does not unlock the anonymous store path

Measured: `POST api/Form` (`SaveForm`) creates a form instance **anonymously**
(`200`, no `Authorization`, empty cookie jar) when `Pid` names the template.
Supplying that instance as the `formInstanceId` header on
`GET api/Form/dataStore/{id}/rows` **still returns `401`** - identical to the
baseline taken in the same block without it.

⚠ **AND THE `401` IS A BARE `"Unauthorized"` STRING, not the standardized error
shape**, on verbs that document only `200` and *"standardized error response"*.
**A refusal that does not look like the API's other refusals may not be coming
from the application at all** - compare it against `GetAnonymousForm` on a
private form, which is a documented controller-generated anonymous `401`.

## ⚠ A form's DATA-STORE binding is an element EVENT, not an element type

`dropdown`, `select`, `table`, `dynamic-table-row` and `static-table-row` are
element **types** and **none of them binds a store**. The binding lives on an
element's `events`:

```jsonc
{"type": "button", "events": [
  {"on": "click", "do": "datastore",
   "dataStoreId": "<store id>", "operation": "ADD",   // READ|ADD|UPDATE|DELETE
   "inputs": [], "outputs": [], "filters": []}]}      // filters: every op but ADD
```

which the builder emits as `RUN_DATA_STORE_OPERATION`.

⚠ **Prove it landed by READING THE FORM BACK** and finding both the store id and
`RUN_DATA_STORE_OPERATION` in the returned definition. The create response does
not show the binding.

## ⚠ The anonymous `api/Form/dataStore/{id}/rows` path refuses a bound form's own store

Measured: a form with `isPrivate: false`, anonymously fetchable
(`GET api/FormTemplate/{workspaceId}/{id}` → **200**, no `Authorization`, empty
cookie jar), genuinely bound to a store by a `do: datastore` event, still got

```
GET api/Form/dataStore/{that store}/rows  ->  401  "Unauthorized"
```

⚠ **That `401` is UNDOCUMENTED on this path** - the four verbs document only
`200` and "standardized error response" - and the reply is a bare string, not the
standardized error shape. It is **not** a form-privacy refusal (the template
fetch succeeded) and **not** store-vs-form validation (the store was bound).

⚠ **HYPOTHESIS, UNTESTED:** the controller auth entity is `FormInstance`, and a
form *instance* is "a filled-in copy of a template that lives inside a
process/flow run". A live instance - created by `POST api/Form` (`SaveForm`) - 
may be required, making the documented-optional `formInstanceId` header
effectively mandatory. **The same domain already documents
`PrimaryKeyAttributeNames` as optional when it is required.**

## ⚠ Creating a Data Store from JSON - two required things the DTO does not shout

`POST /api/DataStore/from-json` takes `DataStoreFromJsonDto`
`{Name, Description?, Content, PrimaryKeyAttributeNames?}`. Two refusals are easy
to hit and both are named by the validator:

| ⚠ **`Content` must be a JSON OBJECT, not an array** | *"The JSON content must be an object, not an array."* (target `Content`). One object defines the schema; a one-element array does not |
|---|---|
| ⚠ **`PrimaryKeyAttributeNames` is effectively REQUIRED** | documented "optional", but omitting it answers *"At least one column must be marked as a primary key."* (target `Columns`). The names are **case-insensitive top-level property names** of the `Content` object |

⚠ **Form element `type` values are a closed set**, and an unknown one is refused
with the full list: `approval, assignee, button, chart, chat, checkbox, column,
columns, datetime-input, divider, dropdown, dynamic-table-row, file-upload,
file-viewer, heading, icon, image, input, list, number-input, paragraph,
radiobox, section, select, side-panel, signature-pad, static-table-row, step,
stepper, tab, table, tabs, textarea`. **`text` is not one of them** - the plain
text field is **`input`**.

## ⚠⚠ The FormProcess anonymous route resolves the process WITHIN the form's workspace

`POST api/FormProcess/{formTemplateId}/{processTemplateId}/publish` (and the
launch that follows) is `[AllowAnonymous]` and scoped by the
`formTemplateWorkspaceId` **header** - the form's workspace. The process template
GUID sits in the URL with no workspace of its own on the wire, so the request
*looks* like it could name a process in any workspace. **It cannot.** Measured
with one form and two publishes differing only in the process's workspace:

- process in the **form's** workspace → publish `200`, launch runs, the flow's
  Data Store write lands. **True whether or not the form's element is bound to
  that process** - resolution is by `(formTemplateWorkspaceId, processTemplateId)`,
  NOT by the form's button binding.
- process in **another** workspace → `400`, `statusCode 373`, target
  **`"Cannot find flow with id <id>"`** - a workspace-scoped flow lookup that
  failed, with the process proven valid+active+runnable by a direct `run-process`
  in its own workspace. Not "invalid flow"; "not in this scope".

⚠ **So a public form cannot anonymously drive a process in a different workspace.**
The workspace is a boundary for this surface - the security-relevant twin of the
anonymous Data Store *read* path being workspace-scoped-not-form-scoped. `373` is
the generic "cannot launch"; read its **target** (`"…is inactive"` vs `"Cannot
find flow with id"`) for the reason. **Never assert on the launch response**
(a non-2xx completes as success here) - assert on the row landing in the store.

## ⚠ A process built by `process-create` + `put-projects` is created INACTIVE

`run-process` then refuses with `statusCode 373`, target `"…Flow with id <id> is
inactive"`. ⚠ **`process-toggle-activation` returns `{toggled:true, errors:[]}`
and is a NO-OP here** (the "accepted ≠ applied" family). What activates it is
**`active: true` in the flow DTO passed to `put-projects`** (desired-state). Set
it before the PUT and read the flow back to confirm `active:true`.

## ⚠⚠ Sub-workspace create/delete on a capped Business plan is lossy - reconcile from the ledger

> **A second ceiling since Authentication-Proxy v3.2.0 / Web-Api v3.3.0 (prod 2026-11-16).**
> `GET /api/Workspace/{parentId}/subworkspaces/limit` (MasterWorkspace.Read) answers
> `{maximumSubWorkspaces, subWorkspaceCount}`; the master is full when the count reaches the
> maximum (there is no verdict field). The maximum is ONE installation setting
> (`Keycloak:MaximumSubWorkspaces`), not the plan; the count is the master's Keycloak child groups.
> Measured 2026-11-30 on prod: maximum 22, and a master whose subworkspaces list showed 24 rows (21
> active, 3 removed) reported a count of 26, so the count is neither the list's rows nor its active
> ones, and it can already exceed the maximum. By the source, a create at or over the maximum is now
> refused with 400 "There are too many subworkspaces in the selected master workspace." (not
> measured: it would need a create on a full master). The read is scoped: `parentId` must be the
> active workspace or its master (the `workspaceid` header of a sub-workspace reads its own master;
> another master answers 403 `"Unauthorized"`, measured), and an Authentication-Proxy failure comes
> back as 500 code 100. The plan-cap behaviour below was measured before this release and still
> applies to the billing limits.

`POST /api/Workspace` (`CreateWorkspaceDto`) documents only `canExceedPaidTime`
required, but in practice needs a **real `defaultWorkspaceConfiguration`**
(`{UserTypeId, Roles}` taken from `get-userpermissions-usertypes`). Omit it and
you get **HTTP 500 `"Unable to create sub-workspace!"`** - a *domain* 500, not a
`400` validation, so it reads as a capacity cap and is not one. ⚠⚠ **AND THAT 500
STILL CREATES THE WORKSPACE** (it appears `active` in
`get-resources-used-subworkspaces`): a create that reports failure still landed,
so reconcile from the ledger, never from the create's own report.

`DELETE /api/Workspace/{id}` (`DeleteSubWorkspace`) and `PUT /api/Workspace`
(`UpdateSubWorkspace` - the rename/limits update) BOTH return **`500`** on a capped
master and change nothing: DELETE as **`500`-wrapping-`400`**, PUT as a wrapped
**`500 Internal Server Error`** even with a byte-correct `UpdateWorkspaceDto` (the
name field is **`workspace`**, NOT the create DTO's `workspaceName`; required
`canExceedPaidTime` + `maxThreads` + `licenseType`; verified against the API-doc
DTO. Changed in v3.0.0, 2026-10: `canExceedPaidTime` and `maxThreads` are now nullable,
and leaving them out keeps the stored values; the same PUT can also rename the master
for an Owner / Co-Owner). ⚠⚠ **So on such a master only CREATE and READ work; UPDATE and DELETE are
both dead** - you can neither delete a sub-workspace to reclaim a slot NOR rename a
stuck throwaway into a real workspace. **Repurpose-by-rename is therefore NOT a
cap workaround here** (measured: three PUT attempts, correct DTO, all `500`,
read-back name unchanged; one DELETE, `500`-wrapping-`400`, read-back still active).

⚠⚠ **The cap counts TOTAL non-purged sub-workspaces (active + soft-deleted), not
just active.** `Business` plan, `softLimit=hardLimit`, `canBeReused:false` → a
removed slot is NEVER reclaimed: a "successful" delete only sets
`workspaceState:"removed"`, and that row still counts. Measured: a master at
**13 active + 4 removed = 17 total** refused `POST` with `"Unable to create
sub-workspace!"` - the SAME message the omit-`defaultWorkspaceConfiguration` case
gives, but here nothing lands (read-back `DID-NOT-LAND`), the opposite of that
case. So that one 500 message covers **two opposite outcomes** (landed vs refused);
only a read-back tells them apart. A soft-delete (UI or API) does NOT free room, so
neither the DELETE deadlock nor the create cap can be escaped from the account
side. **Getting under the ceiling needs a hard PURGE of the removed rows - a
platform/support action (`ProcesioAdmin:Delete` via `DELETE api/Workspace/any/{id}`)
or the billing renewal - not anything the owner can do via API or the web UI** (the
owner's UI delete is the same soft-delete). The gateway hides the real downstream
error behind `EnsureSuccessStatusCode`. ⚠ Prefer a QA/DEV environment or
pre-provisioned disposable workspaces over creating throwaways in a capped master.

⚠⚠ **The web-UI create and the API `POST /api/Workspace` enforce the cap
DIFFERENTLY.** Measured on the same over-cap master, same day: a **web-UI**
sub-workspace create **landed** while non-purged was already above the paid
`hardLimit`, but an **API `POST /api/Workspace`** with a byte-correct body (proven
`defaultWorkspaceConfiguration`, Basic usertype - `--dry-run`-validated) at the same
count was **refused** with `HTTP 500 "Unable to create sub-workspace!"`, and
read-back showed the count **unchanged** (nothing landed). So the API path enforces
the count ceiling and the owner-driven UI path does not. ⚠ When the master is over
its ceiling, create the workspace **in the web UI**, not via the API. This over-cap
API 500 is a genuine refusal - tell it apart from the omit-`defaultWorkspaceConfiguration`
500-that-still-lands **by read-back**: count unchanged = did-not-land; count +1 =
landed. Never retry the API create (that is how the removed-row residue accrued).

**Same split on a master that is NOT over any limit (measured 2026-10, v3).** A
userpass owner with `hasAccess: true` on a master with one active sub-workspace sent one
byte-correct `POST /api/Workspace` (`workspaceName`, `canExceedPaidTime: false`, a real
`defaultWorkspaceConfiguration` from that master's Basic user type). The API answered
**`500` `[{"statusCode": 100, "value": "An unexpected error occurred."}]`**, a different
body from the "Unable to create sub-workspace!" cases, and read-back showed nothing
landed. The web UI create on the same master a minute later landed at once. So treat
the web UI as the working path for creating sub-workspaces, whatever the 500 body
says. The UI path, for automation: master admin dashboard (switch to the master; the
dashboard then shows **Create workspace**) → side panel **Create Workspace** → input
`placeholder="Insert workspace name"` → the submit button's visible label is
`span.pds-c-button--text` "Create" (the button also carries a hidden duplicate label,
so `text-is("Create")` and `normalize-space(.)="Create"` match nothing). The default
execution setting ("suspend at soft limit") adds no cost.

⚠⚠ **CORRECTION - the count-block is a platform BUG (confirmed by the PROCESIO
team), and the subscription `softLimit`/`hardLimit` are NOT a sub-workspace count
cap.** Two facts dissolve the earlier "cap of 10 / 14" framing: **(1)** the
subscription's `softLimit`/`hardLimit` are a **`LicenseType` (Time/Thread) budget** - 
for a `type:Time` plan they are paid-TIME units (the `/api/Resources/used` budget is
in **milliseconds**, e.g. `soft/hard = 36000000`), **not** a workspace count. **There
is no documented sub-workspace COUNT limit** anywhere in the API reference (the only
`MAX_NR_*` is `MAX_NR_API_KEYS = 25`). **(2)** The docs define `DELETE
api/Workspace/{id}` as a **plain delete (`200 OK`, empty)** - no soft-delete, no
"still counts" semantics. So the observed behavior (delete only soft-deletes to
`workspaceState:"removed"`, and removed rows still block `POST` / `PUT`) is **not
intended design - it is a confirmed platform bug that is being addressed.** Intended
behavior: a deleted sub-workspace is an inactive record that does **not** hold an
active slot. ⚠ **Therefore the create/rename block is TEMPORARY** - once the fix
ships, deleting frees capacity and normal create/rename resume. Until then the
workaround (create in the UI, or repurpose existing workspaces) stands, but frame it
as a **bug workaround, not a plan limit**, and do not quote "10" as a workspace cap.

## ⚠ A form template is fetchable ANONYMOUSLY - measured

`GET api/FormTemplate/{workspaceId}/{id}` returned **`200` with no
`Authorization` header and an empty cookie jar** for a form created with
`isPrivate: false`. ⚠ **So `formTemplateWorkspaceId` and `formTemplateId` - the
two headers that scope every anonymous form-runtime endpoint, including the four
`api/Form/dataStore/{id}/rows` verbs - are obtainable without authentication.**
They are the form's public address, not a secret, and cannot be the access
control.

## ⚠⚠ A native Data Store node is WORKSPACE-SCOPED - cross-workspace store access needs a Call API, not a node

Measured live: a valid, active process in workspace **A**, with a
Data Store `InsertRows` node whose store-id parameter points at a store in workspace
**B**, **builds and validates fine** (the store id is only a literal parameter) but
**fails at runtime with `status 40`** and `Error while building input model: Error
while getting data store metadata <storeId> for workspace <A>`. The engine resolves
the bound store id **within the process's own workspace** and errors when it is not
there. ⚠ Nothing lands, but it is a **mechanistic error, not a silent no-op** - read
the error, not just an empty count.

⚠ **To reach a store in another workspace, use an authenticated Call API to the
DataStore REST endpoint** (`api/DataStore/{id}/rows`) with a credential scoped to
that workspace - treat the other workspace's store as an external authenticated
resource. A cross-workspace **mediated write** (the shape a per-workspace custody
split needs) is therefore a Call API, never a Data Store node.

## ⚠ THIS REPO SHIPS A FULL API REFERENCE - READ IT BEFORE PROBING

`tools/procesio/docs_info/API-DOCUMENTATION/` is a checked-in, endpoint-by-endpoint
reference for this platform, including a **Shared enums** section. It defines
`FlowStatus`, `WebhookVariableType`, `WebhookVariableDto`, `WebhookInstanceDto`,
`ActionStatus` and the exact contract of every controller.

⚠ **Three separate investigations chased answers that were already in it**, and
three "platform refusals" turned out to be malformed requests whose correct shape
was documented. **Grep `docs_info/API-DOCUMENTATION/` before designing a probe.**

### `FlowStatus`, verbatim

`STATUS_NONE`=1 · `INACTIVE`=5 · `STATUS_STOP_BY_USER`=6 · `STATUS_INITIALIZING`=15 ·
`STATUS_DISPATCHED_ACTIONS`=20 · `STATUS_RUNNING`=30 · `STATUS_RUNNING_WITH_ERRORS`=40 ·
`BREAK_POINT`=45 · `STATUS_FINISH`=50 · `STATUS_TEMPORARY_WAITING`=60

⚠ **`status: 1` means the instance exists and has not started** - not "running",
not "queued". A run that never began sits here.

⚠ **`GET /api/Projects/{id}/instances` lists CURRENT RUNTIME instances, not
history.** A finished instance disappears from it, so it cannot answer "has an
instance ever been in state X".

## ⚠ A webhook binding cannot map FIELDS - one variable gets the WHOLE body

`WebhookVariableDto` is exactly `{VariableId, VariableType}`, and
`WebhookVariableType` is `Header`=1, `Query`=2, `Body`=3. ⚠ **There is nowhere to
name a body field.**

| `variableType` out of range (e.g. 0) | ⚠ **ACCEPTED without complaint** - the DTO validates that the GUID is a GUID and does **not** range-check the enum. The variables receive nothing, and a Data Store insert fails with *"primary key column '<col>' cannot be null for insert operation."* |
|---|---|
| N variables all bound to `Body` = 3 | ⚠ **each receives the ENTIRE serialised payload.** A row was written whose primary key, and two other columns, were each the whole JSON object |
| ✅ **the correct design** | **ONE variable of an object/JSON type bound to `Body`**, parsed inside the flow |

⚠ **Both failure modes are silent at bind time and only visible in the written
data.** Check what a triggered run actually wrote, not that the binding saved.

## ⚠ A webhook launch CREATES an instance that does not necessarily RUN

`POST /api/Webhooks/launch/{id}` returns quickly and an instance appears in the
process's history **attributed to the webhook by name** (`webhookName` on the
instance listing). That attribution is the proof the trigger arrived.

⚠ **It is not proof the process ran.** Measured on a bound, active, valid process
whose variable map was fully resolved:

| | direct `run-process` | webhook launch |
|---|---|---|
| `webhookName` | `null` | **the webhook's name** |
| `status` | **50** | ⚠ **1** |
| `actionsConsumed` | **1** | ⚠ **0** |
| `timeConsumed` | **283 ms** | ⚠ **0** |
| side effect | the Data Store row appeared | **none** |

The webhook-attributed instance was still `status: 1` with zero actions and zero
milliseconds **25 minutes later**. ⚠ **So a launch returning success, and even an
instance existing, says nothing about execution - read `actionsConsumed` and
`timeConsumed`, not the launch response and not the presence of an instance.**

⚠ **AND `POST /api/Projects/instances/{id}/launch` NEEDS A BODY** - called
without one it answers `415 Unsupported Media Type`, which is a fact about the
request and not about whether a pending instance can be launched.

⚠ **An instance record OUTLIVES the webhook that caused it**, and its
`webhookName` becomes `"Currently Unavailable"` once the webhook is deleted - so
run history can show a run with no visible cause.

## ⚠ Revoking a webhook: UNBIND FIRST

`DELETE /api/Webhooks/{id}` is **refused while a process still binds it**. Delete
the binding (or the process) first, then delete the webhook. `GET
/api/Webhooks/{webhookId}/used` answers what still holds it, and returns `[]`
once nothing does.

⚠ **A second delete of an already-deleted webhook answers `400` wrapping
`502 "Invalid request. Provided resource is not able to be created or
modified."`** - so a failed delete does **not** mean the webhook survived.
**Confirm by listing twice**, not by the delete's status.

## PROCESIO's outbound calls identify themselves

Captured from a tunnel's request inspector while a `Call API` action ran:

```
User-Agent: ProcesioRuntime/2.1.0
```

⚠ **Prefer the user-agent over the source IP as the discriminator.** A single
observed egress address is one sample: the platform may call from a pool, and an
allowlist built from one call is a firewall rule that works until it doesn't.

⚠ **AND CHECK WHOSE REQUEST YOU ARE LOOKING AT.** A warm-up request sent from the
build machine to prove the tunnel works appears in the same log, and on a quiet
tunnel it may be the ONLY entry. Reporting it as the platform's egress produces a
rule that admits the developer and blocks the platform. Force a real call from a
workspace that can make one, then separate them by user-agent.


## ⚠ A REST credential's connection test proves only what its Test endpoint requires

`credential-test` (and the designer's "test connection") issues a **GET to the
credential's configured `Test endpoint`**. That is the whole of the test.

Two consequences that are easy to get wrong:

| | |
|---|---|
| ⚠ **an unauthenticated test endpoint makes the test meaningless as an auth check** | it will **PASS with any credential value, including one that cannot work**. It validated the ADDRESS. Measured: a credential holding a deliberately invalid bearer passed its test, because the endpoint was a public health route |
| **`Method` is test-only** | a REST credential's `Method` is used **only** by the connection test, and its only option is `GET`. The Call API action carries its own `Verb`. Setting it does not change how the credential behaves in a flow |

**So a green connection test is evidence of reachability, not of authorisation.**
If the credential is meant to prove a token works, point `Test endpoint` at a
route that actually requires the token - otherwise verify auth by exercising a
protected route through the flow that uses it.

⚠ **`Method` is an option list valued by GUID.** Sending a raw string saves
fine and then fails at runtime with `Unrecognized Guid format`. Pass an option
name or its GUID.

## ⚠ Create a process with `process-create`. NEVER provision one by duplicating.

Measured 2026-08-25, on the same workspace, minutes apart:

| route | `active` on arrival | runnable |
|---|---|---|
| `duplicate-process` | **False** | ⚠ **refused** |
| `process-create` | **True** | ✅ runs to status 50 |

⚠ **A duplicate arrives inactive and must be activated explicitly** - 
`process-toggle-activation --state true`, which sets the `state` header the endpoint
reads. (This entry previously said a duplicate could not be activated through the API at
all. That was wrong: the calls behind it were sent without the `state` header, so each one
meant "deactivate". See the corrected toggle-activation entries above.)

**Duplication still is not a drop-in provisioning mechanism** - a copy arrives inactive
while `process-create` arrives active, so any programmatic path that builds a flow by
copying one has to activate it as a separate, verified step.

### ⚠ And the launch refusal names the wrong cause

Launching an inactive-but-valid process returns:

```
statusCode 373  "Process needs to be valid in order to be launched."
target          "Flow with id <guid> is inactive"
```

⚠ **The message says VALID; the cause is ACTIVE.** Measured on the same process:
`process-validate` → `{"isValid": true, "errors": []}`. A reader who trusts the
message goes and audits a flow graph that was never the problem - the real cause
is only in the `target` string.

## Building a process through `process-create` - the parameter names

The high-level config is
`{"title", "variables":[…], "actions":[{"id", "action", "params":{…}}]}`.
Property names are validated, and the error **lists the valid ones**, so probe
with a deliberate bad key rather than guessing:

| action | properties |
|---|---|
| `Data Store` | `Select Data Store`, `Operation`, `Configure Operation` |
| `Node` | `Code`, `Error`, `List Result`, `Single Result`, `Timeout` |
| `Javascript` | `Code`, `Output` |

**`Operation`** takes `SelectRows` · `InsertRows` · `UpdateRows` · `DeleteRows`.

⚠ **`Operation` is NOT validated against those at build time** - a nonsense verb
passed `--dry-run` cleanly. Same hazard as a credential's GUID-valued option
list: it saves fine and fails later.

**`Configure Operation`** carries mapper rows in the accepted shape:

```
{"id": i,
 "source": {"value": "<%i%>",
            "variable": [{"id": i, "variableId": "<guid>", "attribute": null}]},
 "column": "<COLUMN NAME>"}
```

⚠ **The placeholder index must match the row's own `id`, and the `id` inside its
inline `variable` array.** A filtered operation adds the `Where` shape, whose
operands are objects and never bare strings.

---

# ⚠ ONE PROPERTY OF THE ERROR SURFACE, NOT SIX DEFECTS

Six separate findings in this file share a single shape, and reading them as six
entries hides the thing they have in common:

> ## ⚠ THE PLATFORM RETURNS A CONFIDENT ANSWER ABOUT SOMETHING OTHER THAN WHAT IT NAMES.

None of them looks broken. Each returns a well-formed, plausible result - the
kind a caller acts on - and each is measuring, naming, or reporting a different
subject than the one the caller asked about.

| # | what it names | what it actually reports |
|---|---|---|
| 1 | a create failure | ⚠ **a 500 naming no field.** Any create failure then has at least two candidate causes and bisection is the only route |
| 2 | `toggle-activation` succeeded | `{"value": null, "errors": []}` - identical whether it activated, deactivated, or changed nothing. It cannot report the outcome, and without a `state` header it always deactivates |
| 3 | the credential works | ⚠ **only that its `Test endpoint` answered.** Aimed at an open route it passes with a bearer that cannot work |
| 4 | the process is not valid | ⚠ **the process is INACTIVE.** `process-validate` returns `isValid: true` on the same process; the real cause is only in the `target` string |
| 5 | the flow config is valid | ⚠ **`Operation` is not checked against its verb list.** A nonsense write verb passes `--dry-run` and fails at runtime |
| 6 | one dataset | **two paging shapes**, so a reader written against one silently mis-reads the other |

## What to do about it, as a rule

⚠ **Never accept a platform success as evidence about the subject you care
about. Establish what the call actually measured, then assert on the subject
directly - by counting at the far end, or by exercising the protected path.**

Concretely, and each of these is the direct consequence of a row above:

| a green from | proves | so verify by |
|---|---|---|
| a connection test | the test endpoint answered | exercising a route that requires the credential |
| `toggle-activation` | the request was accepted | **re-reading `active`** |
| a build-time validation | the shape parsed | **running it, and counting what moved** |
| a create call | something was created | **re-reading the created thing** |

> ⚠ **A guard, a test or a validator that cannot fail on the subject it names is
> decoration.** Prove each one able to fail against a deliberately broken case
> before trusting it against a healthy one.


## The `Python` action returns what the script PRINTS - assignment is silently useless

Measured 2026-08-25, five conventions against one action.

| construct | returns |
|---|---|
| `print('x')` | `{"result": "x"}` ✅ |
| `output = 'x'`, `result = 'x'`, a bare expression, a `def` returning a value | ⚠ `{"result": ""}` |
| a module that is not available | `{"error": "The X module is not available at the moment."}` |

⚠ **The failure mode is silent.** An assignment-style script completes with
status 50 and an empty `result`, which is **indistinguishable from a script that
ran and produced nothing** - and therefore from an engine that is not answering.
Any probe built on the wrong convention reports a false negative about whatever
it was testing.

⚠ **A REFUSED IMPORT ARRIVES ON `error`; A RESULT ARRIVES ON `result`.** They are
different findings and must not be read as one: a module-allowlist entry read as
a network outcome turns a sandbox rule into a false security claim.

**Parameters:** `Python` exposes only `Code` and `Output` - **no `Error`
binding**, unlike `Node` (`Code`, `Error`, `List Result`, `Single Result`,
`Timeout`). So a Python action's failure detail is only ever visible through the
`error` key of its `Output`.

**Module allowlist, still enforced (2026-08-25):** `os` and `sys` return the
orderly refusal above and the flow continues normally.


## ⚠ There is NO crypto module in the `Node` action. Hashing must be implemented in full.

`require` inside a `Node` action resolves **image contents only** - so `crypto`,
and any other module not baked into the image, is unavailable. There is no
`crypto.createHash`, and no `SubtleCrypto`: the action is not a browser context.

**Consequence for design, not just for one script:** any scheme that needs a
digest inside a flow - an idempotency key, a row key, a content fingerprint, a
signature check - **carries its own implementation**, in the action body, at the
cost of the source it adds to every request.

⚠ **And if the digest must agree with one computed outside the platform, the
ENCODING is the whole risk.** JavaScript strings are UTF-16; most references
hash UTF-8 **bytes**. A digest fed raw `charCodeAt` values **agrees on ASCII and
diverges on everything else** - which is the worst shape, because it passes any
test built from English sample data.

**Prove such a digest with three things, never one:**

| | |
|---|---|
| **published vectors** | that it is really the algorithm, not merely self-consistent |
| **the REAL corpus** | agreement on invented ASCII proves nothing about the data |
| ⚠ **a wrong-encoder negative control** | it must **disagree** on the non-ASCII rows. If it agrees, the corpus is not exercising the encoding and the test is decorative |

**Measured 2026-08-25:** on a live gazetteer, 22 of 27 values were non-ASCII, and
a `charCodeAt` encoder disagreed with the UTF-8 reference on 22 of 22 of them.

## ⚠ `process-create`'s config CANNOT express a Data Store mapper. Create, then patch.

The high-level authoring config binds each action property to a **binding** - 
a literal, `{value}`, `{var}`, `{credential}` or `{template, vars}`. A
`Data Store` action's `Set Values` is none of those: it is a **mapper row list**,
and each row's `source` carries its own **inline** variable array:

```
{"id": i,
 "source": {"value": "<%i%>",
            "variable": [{"id": i, "variableId": "<GUID>", "attribute": null}]},
 "column": "<COLUMN NAME>"}
```

⚠ **`variableId` is a GUID the platform mints when the process is created.** It
does not exist while the create config is being written, so no binding form can
supply it. `{template, vars}` fills the `<%i%>` leaf and sets the PARAM-level
`Variable`, leaving the row's inline array empty - which fails as:

| FE | `REQUIRED` · `Data Store - Set Values (row 1)` |
|---|---|
| BE | `"Nullable object must have a value."` |

**The route that works is two-step, and it is the same one the pack-repair tool
uses:**

1. `process-create` the flow **without** the mapper - everything else configured
2. read the created flow back and take the **minted variable GUIDs**
3. `PUT /api/Projects` (`put-projects`) with the mapper rows carrying those GUIDs

⚠ **`Where` does NOT have this problem** and validates from the create config via
`{template, vars}`, because its operands can carry `<%i%>` with an empty inline
array. **Only the mapper needs the second step.**

### The `Data Store` side panel, in full (its properties are addressed at TOP level)

`Configure Operation` is a `side-pannel`, and its children are flattened into the
same label index - so they are passed as ordinary `params` keys, **not** nested
under `Configure Operation`.

| property | shown for |
|---|---|
| `Set Values` (data-store-mapper) | `InsertRows`, `UpdateRows` |
| `Where` (data-store-decisional) | `SelectRows`, `UpdateRows`, `DeleteRows` |
| `Page Number`, `Page Item Count`, `Sort By`, `Desc`, `Result Rows`, `Total Count` | `SelectRows` |
| ⚠ **`Affected Rows`** | `InsertRows`, `UpdateRows`, `DeleteRows` |

⚠ **`Affected Rows` is a built-in count of what the operation touched** - the
cheapest way to tell a filter that matched nothing from one that matched. **But
it is what the write REPORTS, not proof of what landed:** on this platform a
write that reports success without landing is measured, so a state change still
needs a read-back.

## Surgical flow edits - one literal, not a whole rebuild

`process-edit` (and the DTO builders) are DESIRED-STATE: they rebuild the entire flow from a
config and replace it. That is right when you own the config and wrong for a flow a human
built in the designer years ago, where reconstructing the config risks losing everything the
config cannot express. For "one literal moved" - an endpoint whose host changed, a timeout, a
SQL statement, a script body - use the surgical trio instead (all three GET the flow, patch it,
regenerate the designer layer where the normalizer can, then BE-validate + designer flow-lint
and only then PUT; `--dry-run` stops before the PUT and an invalid flow is never written):

- **`node-params --id <proc> [--node <label|id>]`** - read-only. Lists each node's runtime
  parameters with the DESIGNER label (`Endpoint`, `Time Out`, `Query`, `Second number`), the
  current value, whether it is editable text, and which variables it binds. This is the map you
  need before patching, and it costs a fraction of dumping the DTO.
- **`node-set-param --node X --property "Endpoint" --value "..."`** - set one parameter's
  literal text. It refuses a non-string (structured) value, and it refuses a new text whose
  `<%N%>` set differs from the old one: the placeholder set IS the contract with `variable[]`,
  so dropping or inventing one silently unbinds a variable with no validation error.
- **`node-replace-text --node X --find "-12-01" --replace "-01-01" --expect 4`** - exact-literal
  replace across every string leaf of the node's runtime parameters AND designer settings. This
  is how you reach a value nested inside a structured parameter (a Map Data row's source
  expression, a decisional case's literal) that the two above refuse and that the normalizer
  deliberately never regenerates. It is safe there precisely because the same literal appears
  verbatim in both layers - the runtime row holds `<%1%>-12-01` and the designer mirror
  `<var-guid>-12-01`, so one literal swap keeps them consistent without either shape having to
  be understood. `--expect N` asserts the hit count and writes nothing on a mismatch.
- **`variable-set-type --variable X --data-type <id> [--is-list true]`** - retype one flow
  variable. It REFUSES an input (type 10) or output (type 30) variable unless
  `--allow-contract-change`, because those two are the process's public contract: the run
  payload and the response a caller parses. Internal (type 20) variables are free to retype.

Built-in primitive dataType ids share the prefix `0317bfee-b2f5-4bde-bfe8-1212…`; the two that
get confused are **`…121220` = `Json`** and **`…121221` = `Object`**. An `Execute Query` Output
must be a **list<Object>** - a `list<Json>` runs correctly but the designer paints a "data type
mismatch" on the node (flow-lint `EXECQUERY_OUTPUT_TYPE`). Retyping that internal list variable
to Object fixes the designer without touching the response shape.

### Pushing a whole Node script body, and proving it landed

`node-set-param --property "Code"` accepts a full multi-line **Node script body**, not just a
short literal - the same validate + flow-lint + PUT path, `--dry-run` to preview. Two facts that
bite on a body push specifically:

- **Push the body as LF, not CRLF.** The platform stores and returns a Node's Code as **LF**; a
  disk copy of the same body is often CRLF. If anything binds a deploy-source copy to production
  by a fingerprint hashed with universal-newline translation (LF), a CRLF push mismatches that
  guard even though the two are "the same" text. Normalise to LF before sending, and hash the LF
  form when comparing to what the platform returns.
- **`put` returning success is NOT evidence the body changed; the whole-document hash MOVING is
  NOT a failed write.** Read the node back (`node-params --node X`) and hash its Code against the
  bytes you sent - that is the only proof it landed (the platform's failure signature is a clean
  status that persisted nothing). Separately, any PUT makes the **whole-document** hash move
  because the platform materialises `ports` fields on write that a read never triggers - so gate
  on the single node-body hash, never on a before/after hash of the entire flow definition.
- **Deliver the body with no shell/CRT mangling** by driving the tool in-process (`from
  tools.procesio import main; main.dispatch("node-set-param", argv)` with the value as an exact
  string) or via a subprocess whose argv is a LIST - `--value` is a plain arg with no `@file` or
  stdin form, and a newline-bearing value quoted onto a Windows command line is where bytes get
  lost.

### Several surgical edits: one save, and one writer at a time

Every surgical writer reads the whole flow, changes one thing, and saves the whole flow.
Two consequences follow, and both matter most for a caller that sends several edits in one
step, as an assistant does.

- **Cost.** Each edit pays for a validation and a save of the whole process, and edits that
  run together slow each other down. `node-edit-batch --id <proc> --changes '[...]'` applies a
  list of changes to ONE copy of the flow and runs the tail once. A change is
  `{op, node, ...}` with `op` one of `set`, `bind`, `add-binding`, `replace-text`, and each
  means what the single writer of that name does. The list is applied whole or not at all: a
  change that cannot be applied refuses the list and names its position, before anything is
  validated or saved. Use the batch whenever there is more than one change. A refusal inside
  the list names the KEY of a change (`'allow_binding_change'`, `'bind'`), not the flag of the
  single writer the message came from: the batch has no such flag to pass.
- **Documentation in a batch.** The batch follows the contract of every surgical writer
  (`docwrite.py`): each node that a change alters needs its purpose and its area's text
  restated or confirmed, and the process needs its own. A change carries its node's part under
  `doc` (`{"action": ..., "area": ...}`); `--doc` carries `{"process": ...}` and may carry an
  `action` and an `area` that stand for every node whose change gives none. Every node is
  checked before anything is refused, so one answer lists all that is missing.
- **Lost changes.** Two writers that run together both read the same version, and the second
  save discards the first change. Both report success. Every writer in `handlers/nodeparams.py`
  therefore holds a lock on the process id from its read to its save
  (`handlers/editlock.py`). A writer that waits longer than the lock allows fails with
  `process_busy`, having read and written nothing, so it is safe to repeat.
- **A lock orders only the writers that look in the same folder.** The lock is a file, and a
  server that isolates tool calls gives each call a temp folder of its own, so a lock kept in
  the temp folder is seen by nobody else and orders no one. The folder is therefore a setting,
  `AAT_LOCK_DIR`: one path that every tool call on the machine is given and can write. The
  runner passes it to an isolated call, and the aat-runtime entry point makes the folder for
  the tool group. Without the setting the temp folder is used, which is right where every call
  shares one. An edit that had to run without the lock says `unserialized` in its result.
- **What the lock does not cover.** Only the writers of `handlers/nodeparams.py` take it.
  `process-edit`, the layout actions (`relayout-process`) and `process-docs` also save a whole
  process, without the lock: one of those running beside a surgical edit can still overwrite
  it, or be overwritten. Neither does the lock see a save made in the Process Designer or a
  writer on another machine; for all of these the platform keeps the last write.

## An arithmetic `Add` node can be a silent no-op

Seen live on a flow that computed `year = year + (-1)`: an **`Add`** action (template
`fea7cedc-…`, "Add operation for two objects") whose `First number` and `Result` both bind the
SAME variable and whose `Second number` is a literal **did not write the result** - the variable
kept its pre-Add value and the flow ran on happily. Nothing surfaces it: the run finishes
`status 50`, `POST /api/Projects/validate` is clean, and the designer shows no error. Only the
downstream effect reveals it.

**Because it fails silently, never trust an arithmetic node from reading the canvas - prove it.**
The cheap proof is to give the operand a value whose result would make a DOWNSTREAM step fail
loudly (here: an operand large enough that the computed year produced a URL the server 502s),
run it, and see whether the run still succeeds. A successful run is then proof the arithmetic
never applied. Restore the operand to a value that keeps the OBSERVED behaviour afterwards - a
node that is currently a no-op will start doing something the day the platform fixes it, so
leaving `-1` in place is a latent behaviour change; `0` is not.

Watch for this whole class: an action whose input and output bind the same variable. Prefer a
separate result variable, and rename any node whose label describes arithmetic it does not do - 
a canvas that lies costs the next reader more than the bug did.

## Data Store `InsertRows` does NOT fan out a list-bound mapper

Binding a **list** variable into an `InsertRows` mapper column does **not** insert
one row per element. The action writes **ONE row whose cell holds the
JSON-serialised whole array**, and reports success while doing it:

```
status = 50        # normal completion
affected = 1
error = []         # and the node's Error binding stays null
```

A four-column mapper bound to four parallel 3-element lists produced a single row:

```
declared_value = '["alpha","bêta","العرب"]'
row_key        = '["gz-446a…","gz-dea5…","gz-3380…"]'
```

⚠ **The lists DO arrive at the node as real arrays** - a read-only Node action
placed immediately before the insert, binding the same variables, returned
`isArray=true typeof=object len=3` on every one, non-ASCII intact. So the
collapse is in the Data Store action, not in variable transport.

⚠ **Why this is easy to get wrong:** production flows *do* bind lists into Data
Store mappers, so the shape reads as an established batch-insert idiom. Observing
the shape says nothing about the row count it produces. **Reading a shape
correctly and inferring its semantics are two different acts.**

**Consequence for design:** inserting N rows where N is data-dependent cannot be
expressed as one node. A static graph can only express a fixed node count (e.g.
one per COLUMN, derivable from the store schema at build time). A data-dependent
N needs a loop construct or N executions - neither is proved here.

**Diagnosing a collapsed batch:** the landed row alone cannot distinguish "the
lists never arrived as lists" from "the action did not fan out". Put a read-only
probe node between the stages binding exactly what the failing node binds. It
writes nothing, so it cannot perturb the outcome it measures.

## `For Each` - containment is `ParentId`, and identity is never the name

**Body membership is stored, not implied by wiring.** A node inside a `For Each`
carries `ParentId` = the For Each node's id. Across the 29-bundle export corpus
(612 flows, 7,567 actions) **all 979 parented actions resolve to a `For Each`** - 
no other template parents anything.

⚠ **`ActionTemplateName` IS NOT IDENTITY.** Of the **138** nodes whose
`TemplateId` is `dbef0804-66a9-4f8f-872c-ece1b89b8fdb` (`For Each`), **72 carry
`ActionTemplateName: null`** and only 66 carry `"For Each"`. `ActionName` is free
text (observed in production: `"concatEmails"`, `"Check Top Pagex"`).
**A name-keyed census of the corpus misses 52% of them.** Key every census on
`TemplateId`. `tools/procesio/flowmodel/templates.py` does it once for every reader
(`template_name`, `family`, `is_template`, through the bundled action catalog): the
`audit` / census and `process-callers` use it. Keyed on names, the same corpus showed
two thirds of its Call Subprocess calls as mere mentions, missed half the Decisionals,
counted nameless Start/Stop nodes as work, and found no SFTP action at all (their
templates are named "Upload File", "Move File v1"...; only the id and the `icon-sftp`
icon say SFTP).

⚠ **`For Each` is not the only loop.** **60 corpus flows contain a directed cycle
in their port graph with no `For Each` node in it** - a hand-rolled loop that
exists only as an *edge*, invisible to any name-based search. It is priced at
about **+2 actions per item** (a Decisional plus an increment node) where a
`For Each` costs none.

⚠ **The loop-item variable** is `IsList: false` and its `ContextId` is the
For Each node's own id. A body child addresses fields of the current item by
binding **that one variable** on several different `attributeId`s - one
production node binds it on 7 attributes in a single statement.

### The insert-per-element shape that works

Put the Data Store node **inside** the loop (`ParentId` = the For Each) with
`Operation: InsertRows`, and bind the mapper to **SCALARS** - per-iteration values
picked out of the loop item by small Node actions in the body. **Binding lists
into the mapper instead is what collapses to one serialised row.** Wire the last
body node **back** to the `For Each`.

⚠ Measured 1-of-1, 5-of-5 and 100-of-100 rows landed; ~4 `actionsConsumed` per
element for a 4-node body. **The `For Each` itself consumes none.**

⚠ **Port ORDER is not load-bearing** (a corpus census finds 100 outside-first vs
37 child-first, and a working built process is child-first). What matters is that
both edges exist and the last body node returns to the For Each.

⚠ **NOT ESTABLISHED:** N=0 and N much greater than 100. Loop-carried accumulation across
iterations is established (see the For Each section above).

## The anonymous form/dataStore path is scoped to the WORKSPACE, not the form

`POST /api/Form/dataStore/{dataStoreId}/rows/filter` with headers
`formTemplateWorkspaceId` + `formTemplateId` (both full GUIDs; `formInstanceId`
optional) returns rows for **any store in that workspace** - including a store the
form does not reference at all.

Measured with a form bound to store A and store B asserted absent from the form
definition: A → 200 with A's marker; **B → 200 with B's marker**; an unknown store
id → **404**, so the path does refuse when there is nothing to return.

⚠⚠ **A form is not a key to one store. It is a read capability over every store in
its workspace.** A workspace holding a store that must not be read anonymously
must therefore contain **zero** forms - not merely no form bound to that store.

### ⚠ The 401 on `/rows` is a ROUTING failure, not an auth failure

Four separate investigations concluded this surface refused them. On one store
with one set of headers:

```
POST /api/Form/dataStore/{id}/rows          -> 401, no Content-Type, upstream   1 ms
POST /api/Form/dataStore/{id}/rows/filter   -> 200, application/json, upstream 328 ms
```

The bare `Unauthorized` string with no content type and ~1 ms upstream latency is
**the gateway declining to route the verb**, not the application declining the
caller - a real controller 401 returns ASP.NET ProblemDetails in hundreds of ms.
**Before concluding a surface refuses you, try a second verb on the same path.**

### Reading workspace ids

`list-workspaces` returns `id: null` for the **Personal** workspace - the key
exists, so `.get("id")` yields `None` and `str()` turns it into the plausible
4-character non-address `"None"`. Filter on `isinstance(id, str) and len(id) == 36`
before using one as an address. `datastore-list` **is** workspace-scoped.

## A data-model-typed input variable is not delivered by `run-process --payload`

A flow whose input variable's `dataType` is a **data model** (measured with the
built-in `FileDataModel`) **validates, PUTs, activates - and then the run returns
a response with no `status` field at all**, `error: null`, and nothing written.

Discriminated with a three-arm ladder, one property changed per step:

```
Json          + attribute:None   -> status: 50, affected: 1, ROW LANDED
FileDataModel + attribute:None   -> no `status` field, error null, NO ROW
FileDataModel + attribute:{id}   -> identical to the arm above
```

⚠ The arm carrying **no attribute binding at all** fails exactly as the bound one
does, so **leaf addressing is not implicated** - the input's *type* is.

⚠⚠ **The `status` field is ABSENT, not null.** Record `status_present` separately
from `status_value`: a missing field and a null value both render as `None`, and
this platform has a *different* failure - `FlowStatus.STATUS_NONE`, a returned
value of **1** on an instance created but never executed. Fusing the two would
manufacture one explanation for two unrelated faults.

⚠ **Scope, because the over-claim is tempting:** this is measured through
`run-process --payload`. Production flows plainly *do* bind data-model values - 
one live node binds a single variable to **17 distinct `attributeId`s**, and 145
such params exist across the export corpus. So the finding is that a synchronous
run payload does not deliver one, **not** that the platform cannot. Untested
candidates: the value arriving via a form or webhook instead; a generated model
rather than a built-in; or a typed envelope the run path does not construct.

**Judge any of this on rows landed in the store, never on the run's response** - 
this platform reports `status: 50, affected: 1, error: []` for writes that did
not do what was asked.

---

## `Extract Text` returns ONE page object per page - a no-text page is NOT an empty list (measured)

`Extract Text` (native PDF action, `actionId f15741e2-…`): input `Pdf File`
(`FileDataModel`, `10c6ac59-…-121212121219`), output **`Extracted Text` typed
`Object` with `isList: true`** (`0317bfee-…-121212121221`). Executed against
fabricated scanned vs text-layer PDFs, the output shape is:

```
[ { "PageNumber": 1, "Text": "<page text, lines concatenated with NO separators>",
    "Words": [ { "Id", "Text", "TextOrientation", "FontName", "Position": {…} }, … ] }, … ]
```

⚠⚠ **The list holds ONE element per PAGE, always - its length is the page count,
not a presence signal.** A page with **no extractable text layer** (a scanned /
image-only page) yields **`{ "PageNumber": n, "Text": "", "Words": [] }`** - the
action **succeeds** (instance `status: 50`), it does **not** error and does **not**
refuse, and **the list is NOT empty.** So:

- ⚠ **A Decisional `IS_EMPTY` on the `Extracted Text` variable does NOT detect a
  scanned document** - the list is non-empty (one page object), so it routes to
  the non-empty branch. `IS_EMPTY` is reliable and evaluates the Object list fine;
  it is answering the wrong question. The emptiness is one level down, in
  `element.Text` / `element.Words`.
- ⚠ **Detecting "no text" needs a SCRIPT node**, not a Decisional: a Decisional
  cannot read a field of an `Object` variable (it resolves to a Data Model
  attribute GUID), so lift per-page `Text` to a scalar in a `Javascript`/`Python`
  node first, then decide. A single script node reading per-page `Text` refuses a
  wholly-scanned PDF and passes a text-layer one (measured both ways).
- ⚠ **A PARTIALLY-scanned document cannot be caught natively.** Its list is
  non-empty on the text pages, so any whole-document check passes it; the
  image-only page is lost silently. **No native action reports a PDF's page
  count** - across the 233-action catalog the only page-aware actions are
  `Remove Pages` and `Select Pages`, neither of which counts - so the extraction
  cannot be cross-checked against document extent without a Custom Action or an
  out-of-band page count. `Read Files Content` does not help: its failure mode on
  a bad-encoding PDF is a mis-decode that PRODUCES content (silence), not an
  `Errors` entry.

The lesson under this: `isList: true` on an output does **not** mean an empty
extraction is an empty list - verify a platform action's empty/edge behaviour by
**executing** it, not by reading the action definition.

## `list-processes` is paginated - an "absence by listing" is not proof (measured)

`GET /api/Projects` / `list-processes` does **not** reliably enumerate every
process: the default page - and even `--page-size 500` - can omit
recently-created processes, so a scan that finds no match is **not** evidence the
process is gone or never existed (a false absence; the same shape as the
`datastore-list` page cap). **Verify a specific process's existence/lifecycle
per-id with `get-process --id <id>`**, never by scanning the list: a **deleted**
(or non-existent) process returns `HTTP 400` wrapping `statusCode 501, "User is
not authorized for the requested resource."` - so `get-process` erroring that way
is the confirmation a delete landed. (Seen at a teardown where the default
`list-processes` reported zero of three just-created processes.)

## CSV/XLSX read-actions return THREE different empty-shapes - and per-action status `90` = FAILED (measured)

The native spreadsheet read-actions do **not** share one empty behaviour; each
needs its own guard branch (measured against fabricated empty / malformed /
content-control files - one control per action, so an empty result and a broken
reader are distinguishable):

- **`Read Range from CSV`** (`9c9cc774-…`; input `CSV file`[file] + `Range`[text],
  output `Values`[json]): an **empty (0-byte) file FAULTS** - instance `status 40`,
  `error:[{errorMessage:"Object reference not set to an instance of an object."}]`.
  A malformed-but-parseable CSV does **not** fault (CSV parsing is permissive - NUL
  bytes / an unterminated quote come back as a row). ⚠ **Output type shifts with row
  count:** one row → a single **object** `{A,B,C}`, many rows → a **list** of them.
- **`Read Range`** (Excel, `c183ff97-…`; input `Excel workbook`+`Sheet name`+
  `Range`, output `Values`+`Formulas`[json]): an **empty sheet returns a NON-empty
  list of ALL-empty rows** (length = the requested range height, every cell `""`) - 
  the `Extract Text`-on-a-scan shape: `IS_EMPTY` is FALSE, emptiness one level down.
  A corrupt/non-zip workbook FAULTS (`status 40`, `"File contains corrupted
  data."`). ⚠ **Fidelity gap: STRING cells read back `""` while NUMERIC cells read**
  (on openpyxl-generated `.xlsx`; the CSV read did not drop strings) - a string-only
  workbook can look empty.
- **`Split Workbook To CSV`** (`155c2a82-…`; input `Excel workbook`+`Sheet name`+
  `Rows number`[num], output `CSV files`[file,**isList**]): an **empty workbook
  returns `null`** (a clean `status 50` carrying nothing - NOT an empty list); a
  corrupt workbook FAULTS (`status 40`, `"End of Central Directory record could not
  be found."`); a real workbook returns a **list of file descriptors**.

⚠⚠ **A platform action's FAILURE surfaces as per-action `status 90`** (distinct
from per-action `40` = executed, and from instance-level `40` = finished-with-
errors), alongside instance `status 40` + the `error[]` entry naming the action.
So the per-action register is at least `{1: never entered, 40: executed, 90:
failed}`. A read-action that can fault needs its **error port wired**
(`"onError": "<handler>"`) so a fault routes to a fail-closed handler - a raw
`status 40` fault is a crash, not a legible refusal.

⚠ **`Get Sheet Names`** (`d5a0194d-…`; workbook → list of names) exists, so - 
unlike the PDF partial (no page count) - a partial workbook (one populated sheet +
empty sheets, which a sheet-scoped `Read Range`/`Split` proceeds on) IS catchable
natively: `Get Sheet Names → For Each → Read Range → aggregate`.

## ⚠⚠ A NULL variable injected at `<%N%>` is a captured SyntaxError that SILENTLY ADMITS - use `[<%N%>][0]` (measured)

Script injection (`Javascript`/`Node` `Code`) is **textual**: `<%N%>` is replaced
by the bound variable's JSON serialisation. A **null** value serialises to
**empty**, so `var v=<%0%>;` becomes `var v=;` - a **`SyntaxError: Unexpected token
';'`**. ⚠⚠ **The throw is CAPTURED, not fatal**: the instance still finishes
`status 50`, and the script's Output is set to `{"error":{"errorMessage":
"SyntaxError…"}}`. A lift doing `String(v.result)` on that yields `"[object
Object]"`, and a Decisional comparing it to an expected token **defaults** - i.e. a
guard reading a null-returning action **silently PROCEEDS**. Invisible to a
two-signal check; a three-signal readout (verdict / which terminal fired by
per-action status / output shape) exposes it.

**Fix:** wrap every value-injecting placeholder as **`[<%0%>][0]`** - `undefined`
on a null injection (valid JS), the whole value on a list/object - and make the
lift **fail-closed on an `{error:…}` verdict**. Any node whose bound input can
legitimately be null (e.g. `Split Workbook To CSV` on an empty workbook) needs
this; an action that never returns null (e.g. `Extract Text`) does not - which is
why a guard cloned from a never-null action breaks when re-pointed at a can-be-null
one.

## Reading a finished run's output values: `result.variable` is keyed BY the variable name (measured)

`run-process-with-file` / synchronous `run-process` / `get-instance-output` return
the finished instance's output values under **`result.variable`, a dict keyed by
the variable NAME with the value inline** - e.g. `{"values_out":[{…row…},…],
"gateway_out":{"result":"…"}}`. It is **not** a list of `{name,value}` records, so a
walker searching for a `name`/`value` pair finds nothing and reports `null` for
every output. ⚠ Read `result.variable[<varName>]` directly (a `Javascript` `Output`
wraps as `{"result":…}`; a `Node` `Single Result` is bare - unwrap the former).
Always send a **content control** through a probe: if the control's output also
reads empty, the reader is broken, not the action.

## Deleting a node over the API: heal the edges yourself (`node-delete`)

The designer removes a node and reconnects its neighbours in one gesture. Over the API those are
two separate things, and doing only the first strands the tail of the flow: every port whose
`destinationId` was the deleted node has to be re-pointed at that node's own successor, or dropped
when it has none. `procesio node-delete --id <process> --node <label|id>` does both, then
validates + flow-lints before the PUT.

It refuses rather than guesses: `Start` / `Stop` (a flow needs both) and any node with more than
one outgoing port (which successor inherits the incoming edges is a design decision). Healing never
creates a self-loop or a duplicate edge - the designer renders both and the engine follows them, so
a missing edge is the safer failure. Variables are left alone: another node may still read them,
and there is no API to delete a flow variable, so an orphaned one simply stays (an output variable
left behind still advertises itself in the process's public contract, always null - worth removing
by hand in the designer).

`canvasData` is only the viewport (`{x, y, zoom}`), so it needs no cleanup when a node goes.

**Why a dead node is worth deleting rather than disabling:** it still executes, still bills an
execution, and still throws into whatever error variable it was given. A node whose upstream
contract moved on (a stored procedure that renamed its output columns, say) fails on every single
run while the flow reports success, because its output is no longer read by anything.

## Publishing a form to an anonymous visitor: TWO switches, not one

A form is reachable by a stranger only when both of these are true, and each is set through a
different endpoint. Getting one and not the other produces a URL that exists and refuses.

**1. A CustomUrl entity** (`POST /api/CustomUrl/FormTemplate`, scoped by the `workspaceid`
header - without it, statusCode 1008 "Not working on workspace"). Body:

```json
{"workspaceId":"<ws>","entityId":"<formTemplateId>","entityType":1,"type":3,"url":"<slug>"}
```

The server mints a `tinyUrl` in the response and the form renders at
`https://forms.procesio.app/{tinyUrl}`. The human-readable `url` slug is stored but the tinyUrl is
what resolves; a bare `/forms/{id}` 404s. Read an existing one back with
`GET /api/CustomUrl/FormTemplate/{formTemplateId}` - that is the fastest way to learn the shape
from a form that is already published.

**2. `IsPrivate: false` on the form itself**, together with `Status: 1` (published). This is the
reachability switch, and it is separate from the custom URL: a form with a tinyUrl but
`IsPrivate: true` still demands a PROCESIO login. `form-update --is-private false --status 1`
sets it; `build_put_body` leaves `IsPrivate` echoed untouched otherwise, because opening a form to
the public is a publishing decision that no unrelated save should make by accident.

**An anonymous form really does run its processes.** A `FORM_LOAD` / `CLICK` `RUN_PROCESS` on a
public form launches under the form's own anonymous `FormProcess` route, not the caller's session:
verified by loading a public form with no account and finding finished instances attributed to it
(`list-instances` shows `formName`). A 401 in the page console does not by itself mean the form is
broken - check for the instance rather than trusting the console.

**To prove "public" end to end, call it with no credentials at all**: publish -> launch ->
variables against `webapi.procesio.app` with only `Content-Type` and `formTemplateWorkspaceId`
headers. A test that runs under your own token proves nothing about a stranger.

## Processes have no folders - group by name prefix

`/api/Actions/folders` is the ACTION catalog's folders. There is no equivalent for processes
(`/api/Projects`), so a workspace's process list is flat. To keep maintenance/scratch processes out
of the way of the real ones, rename them with a shared prefix so they sort together, and put the
warning in the name itself where a process is dangerous to run (a seed script that duplicates rows
on a second run). A name is the only signal the list gives a reader.

**Verify a rename by re-reading.** `PUT /api/Projects` answers 200 with an EMPTY body, and an
empty-body success has been observed not to persist. `list-processes` after the PUT is the
assertion; the 200 is not.

## Adding a control to a form that already exists (`form-add-element`)

`form-create` speaks an authoring config and `form-edit` rebuilds a whole form from one, so neither
can add a control to a form built in the designer - the two shapes are different languages (an
authoring config has no element ids at all). `form-add-element --id <form> --elements '<json>'
[--parent <name|id>]` fills that gap, and the reason a splice is safe is a structural invariant:

**A control's data-model sub-model id IS its element id, and its attribute ids ARE that element's
own config ids.** So new controls only ever contribute new sub-models. The live `Data.dataModel` is
appended to, never regenerated - which matters because a RUN_PROCESS/MAP trigger references a field
by the path `root.fields.elementId.valueAttrId`. Rebuilding the model would mint new ids and break
every mapping already on the form, silently.

A duplicate control NAME is refused: the designer resolves a field path back to a name, so two
controls sharing one make every reference to it ambiguous.

### A new control's events resolve against the live form (2026-11-30)
The builder turns a field NAME in an event map into its value path only for the controls it builds
in the same call. On a splice that left every map row naming an EXISTING control as the bare name:
the API accepts the row, the designer shows it, and the event sends the name as text or fills
nothing. A RUN_PROCESS row also kept the process variable's name on the left, where the backend
needs its id. `form-add-element` now runs the resolvers `form-set-element-event` uses over the new
controls' events, against the form as it will be saved (existing and new controls): Data Store maps
(inputs resolved or reported as typed values, `rows` into a table's dynamic row or a dropdown's
source, outputs to fields) and both sides of a RUN_PROCESS map (which reads the process's
variables). A name that matches nothing fails before the PUT. A QUERY event finds the form's saved
queries in the live template, at the TOP level of the GET (`form["queries"]`), not inside `Data`.

### Designer forms carry EMPTY map rows, and they are not harmless
A hand-built form's RUN_PROCESS config routinely contains a row like
`{"id":1,"left":{"value":""},"right":{"value":""}}` - designer litter from an added-then-abandoned
mapping. It sits there doing nothing until a tool tries to resolve it, so strip empty rows from
`inputMap`/`outputMap` before writing an event back. Seen on more than one form in the same
workspace.

### Extending a process's input contract without breaking its form
`process-edit` reuses variable ids BY NAME, so adding inputs to a live process keeps every existing
form mapping valid: declare the existing variables with their existing names plus the new ones, and
only the new ones get fresh ids. Confirm it with `--dry-run` first - and note that the dry-run only
became trustworthy for this once it was routed through the edit path (see DTO-SUBTOOLS-NOTE.md).

## An OAuth2 predefined credential needs a human click before it can be used

The `REST_API_OAUTH_PREDEFINED` family (Google Calendar/Drive/Mail/…, Microsoft Graph, Outlook, …)
can be CREATED over the API but not AUTHORIZED over it: the type carries a property of type
`google-auth-button`, and the token only exists after a person completes Google's consent screen.

Creating one: `credential-create` with `template` = the exact type name (e.g.
`"OAuth2 (REST API) / Google Calendar"`). Two fields are required even though the UI pre-fills them,
and omitting either fails with `statusCode 113 "Required credentials fields should not be empty"`
naming only the first one:

- **`Method`** - a select whose only option is `GET` (it is the TEST call's verb, not the verb your
  Call API nodes use).
- **`URL`** - the service base, pre-filled on the template (`https://www.googleapis.com`).

`Scopes` is a pills list and defaults to the full recommended set; narrow it at creation time rather
than after, since changing scopes later means re-consenting anyway.

Then `GET /api/Credentials/authorize/{id}` returns `{url, headers}` - the Google consent URL,
carrying a one-shot `state`. Hand that to the person who owns the calendar, or have them press the
Google button on the credential in the designer, which mints a fresh one. Nothing else about the
credential works until that returns.

**Plan the work around it:** everything else (the stored procedures, the data model, the flow) can
be built while the credential sits unauthorized. Only the first live run is blocked.

## `Call API`: use the unversioned action, and copy a live node for the payload

`Request Parameters` is a `tabs-payload-v2` structured property (body / headers / query tabs), and
the process builder seeds it EMPTY when a config binds none (`_ensure_call_api_properties`, 2026-09-21) and
resolves a `Verb` written as a word to its platform guid; a request WITH a body still takes the shape
from a live node that already works (`node-params` on a real flow, or a `.procesio` export) rather than
inventing it.

And use the unversioned `Call API`, never `Call API v3`: the v-pinned ones are older generations
with differently named outputs (`Status Output`/`Body Output` instead of
`Response Status`/`Response Body`).

## `Call API` needs `Request Parameters` even for a bodyless verb

A DELETE (or GET) node authored without the `Request Parameters` property fails at RUN time with
`Error while building input model: CallApi has NULL value on request parameters.` - it is not
optional just because the verb carries no body. Give it the empty payload:

```json
{"body": {"type": "RAW", "value": {"BINARY": "", "FORM_DATA": [],
                                   "RAW": {"format": "json", "value": ""},
                                   "X_WWW_FORM_URLENCODED": []}},
 "headers": [], "queryParams": []}
```

That whole object is the shape the property stores; the RAW `value` string is where `<%N%>`
placeholders go for a request that does have a body. Same save-clean / run-fatal class as the verb
guid: FE and BE validation both pass.

## An untyped `object` variable cannot carry an attribute path

`{"var": "responseBody", "path": ["id"]}` against a variable declared `type: "object"` fails the
save with `Error converting value "id" to type 'System.Guid'`: there is no model to resolve the
name against, so the name is written where an id belongs. Bind a Call API's `Response Body` (or any
output you intend to read a field out of) to a variable typed by a MODEL - even a three-field one
covering just the fields you need. The response's other fields are simply ignored.

## A loop-scoped variable reads back NULL after the loop

The final instance output of a flow shows a `For Each` body's variables as null even when every
iteration set them - they are the loop's scope, not the flow's. Do not read that as "the body never
ran": check the side effect instead (the row it wrote, the resource it created). A run that reports
`status: 50` with a null loop variable and a correctly updated database is working exactly as it
should.

## Regenerate a stored procedure from its LIVE definition when adding one condition

Changing one line in a long, carefully-written procedure by retyping it invites silent drift in the
other fifty. Read the live body (`SELECT m.definition FROM sys.sql_modules m JOIN sys.objects o …`),
do a string replace of the exact block being changed, assert the block was found, swap
`CREATE   PROCEDURE` for `CREATE OR ALTER PROCEDURE`, and write THAT as the migration:

```python
assert old in src, "the block moved; re-read the live procedure before regenerating"
src = src.replace(old, new, 1).replace("CREATE   PROCEDURE", "CREATE OR ALTER PROCEDURE", 1)
```

The assert is the point: if the procedure changed underneath you, the migration refuses to generate
rather than quietly reverting somebody else's edit.

## A validation that only hides an option in the UI is not a validation

Slot availability is filtered in `sp_GetAvailableSlots`, and it would have been easy to leave a new
exclusion there alone. But `sp_BookMeeting` re-derives the offered list from that same procedure
INSIDE its transaction and refuses anything absent from it - so a rule added to the slot engine is
automatically enforced at the booking boundary too, against a hand-crafted POST that never saw the
form. Prove it that way round: call the booking procedure directly with a time the rule should
forbid, and check it is refused. A filtered dropdown proves nothing.

`DATETIME2` also does not accept `'2026-09-07T12:00'` from a string literal - seconds are required
(`'2026-09-07T12:00:00'`), and the failure is a bare `Error converting data type varchar to
datetime2` with no hint that precision is what it wants.

## A table added through the API has no row context - reach its rows through the page

A `dynamic-table-row` created by `form-add-element` renders and behaves like a designer-built one
until something inside it needs to know **which row it is in**. It never does. Measured on a spliced
table, in every handler that fires from inside a row:

- `fld('<RowName>')['$.item']` is **undefined** - on a side-panel's `onOpen`, on a button's
  `onClick`, and on a control's `onInput` alike. On a designer-built table the same expression is
  the row and is the basis of that table's whole edit mechanism.
- A row-scoped control read by name gives a field object whose `.value` is `undefined`, whatever is
  displayed in that row.
- A five-segment row path (`<form>.<ns>.<row>.<the row's "$.fields" attr>.<child>`) in a process map
  resolves to nothing, so a save silently sends empty parameters. Adding `$.fields` to the stored
  data model does not help; the runtime builds its own sub-model from the element's configs.
- `document.activeElement` is already back on `<body>` by the time a click handler runs, so the
  pressed button cannot be recovered that way either.

The row's values are not lost, though - the table binds the row's `Actions` object into that row's
controls, so **the values are on the page**, in the DOM, exactly as the person sees them. That gives
a working pattern for per-row edit and delete on a spliced table:

1. **Paint each row with an `Actions` object** keyed by the names of the controls in its action
   column. The table fills those controls from it when the row's panel opens.
2. **Record which row was pressed, in the page, before the framework's handler runs.** The form's
   global JavaScript attaches a `mousedown` listener to every `tbody tr button` and writes the row's
   cell texts onto `<body>` as a data attribute. This is the only reliable moment: a listener on the
   control fires, one on `document` does not, and after the click the row is unidentifiable.
3. **In the handler, read that attribute through `window.parent.document`** (the form's own
   `document` is a sandboxed frame holding none of the form) and match the cells against the list
   the page already has in a variable, to recover the row's primary key.
4. **Read the rest off the open panel** - its inputs, by their labels - and write everything into
   plain hidden fields at TAB level, which four-segment paths address normally. The process map
   reads those.

Two failure modes this avoids are worth naming, because neither reports anything: without the key,
an upsert quietly **creates a second record** instead of changing the one on screen; and an empty
value bound to a typed process variable fails at LAUNCH, so the process never starts and the handler
chain ends with no message anywhere.

### Smaller facts from the same build

- **A select's options come only from a process output map.** Assigning `sourceValue` from a handler
  leaves "No data available" on screen. To feed a second select from data already fetched, clone the
  existing output-map row and repoint its right-hand side at the new element's `sourceValue` config
 - do not write a handler.
- **`readonly: true` on a `datetime-input` closes its calendar as well as its keyboard**, which
  makes the value unchangeable rather than merely untypeable. A date control already refuses
  anything that is not a date, so leave it writable.
- **An option's label is not its name.** A list rendered as `<name> (<detail>)` cannot be matched
  back to an id by comparing the shown text to the stored name; strip the trailing parenthetical
  first.
- **A form's global CSS/JavaScript is stored encrypted** in `Data.code`; read and write it with
  `form-get-code` / `form-set-code`, and pass `--workspace-id` (the call returns HTTP 400 without
  it). It can be empty on a form whose behaviour appears to depend on it - a local draft that was
  never deployed looks exactly like a deployed one until you fetch it.

### A column header's capitals may exist only in CSS

Table headers on a form render upper-cased, but that is `text-transform`, not the text. `textContent`
returns what was authored ("Status"), while `innerText` returns what is painted ("STATUS"), so a
guard written against the screen - `head.textContent.indexOf('STATUS')` - never matches and the code
after it silently does nothing. Compare case-insensitively, or read `innerText` deliberately.

The same distinction bites when checking whether an action is still on screen: `textContent` includes
the text of hidden elements, so a button that has been hidden still shows up in a row's text. Assert
on the element's own `style.display`, not on what the row reads.

### Editing a spliced table's rows: what the page will and will not tell you

Building per-row edit and delete on an API-added table turned up a set of traps that are each cheap
to avoid and expensive to diagnose, because none of them raise anything.

- **Carry the record's key in the row, not its description.** Matching a row by the fields it shows
  works until one of those fields is edited: the save then finds no record and does nothing, and the
  delete has no id to send. Give the table a column holding the primary key and read that.
- **Do not hide that column with `display: none`.** These cells are flex items; removing one from the
  line leaves the row a column short and the remaining columns mis-sized - in practice the action
  column collapsed to zero width and its buttons became unclickable. Collapse it instead
  (`flex: 0 0 0`, zero width and padding, `overflow: hidden`, transparent text): it keeps its place
  in the layout and its text is still in `textContent`, which is all the reading code needs.
- **`textContent` includes hidden text; `innerText` does not.** A "hidden" column still shows up in
  `textContent`, which makes a hidden column look broken when it is fine - and makes a hidden button
  look present. Assert visibility on `style.display` or `innerText`, never on the row's text.
- **A control's mode token is `datetime`, not `date-time`.** The wrong token is accepted silently and
  behaves as a date. Even in `datetime` mode the FIELD still renders the date alone - the time
  picker is added to the popup but never shown in the value - so a time chosen there cannot be read
  back off the page. Where the time must be recoverable, give it its own `time`-mode control.
- **A `time`-mode control wants a whole moment**, not `"09:30"`: feed it `2000-01-01T09:30:00` or it
  displays `NaN:NaN`.
- **A framework re-render keeps classes you add and discards attributes you add.** A message element
  appended to a field's wrapper disappears on the next render; a class survives. If a message has to
  persist, drive it from CSS on a class rather than from injected nodes.
- **`classList.toggle(name, undefined)` is a plain toggle, not toggle-to-false.** A flag read from an
  uninitialised property is `undefined`, not `false`, so a state check written as
  `toggle(cls, a || b)` flips the class on every pass and marks everything. Coerce with `!!`.
- **The framework focuses and blurs its own controls while rendering.** Treating that as interaction
  marks every required field as "you left this empty" before the visitor has done anything;
  `event.isTrusted` is what separates a person from a render.
- **Browser automation cannot always press a row's buttons even where a person can.** The row's own
  container is the top element at the button's centre, so the actionability check refuses the click,
  and forcing it lands on the container. Driving `mousedown`/`mouseup`/`click` on the element is the
  faithful substitute - and dispatch `mousedown` too, since click alone skips any handler that
  records what was pressed.

#### Addendum: scope a table-cell rule to the cell row, not to `td`

Collapsing a table's key column has one more trap. Each rendered row is itself wrapped in a `td`, so
a rule written as `<table-scope> td:first-child { width: 0 }` matches that WRAPPER as well as the
first data cell, and every row collapses to zero width. The symptom is a table drawing its header
over an empty body while every row sits in the DOM with the right content - and it looks exactly
like a data or binding fault, which is where the time goes. Scope the rule to the row that holds the
cells (`tr.<cell-row-class> > *:first-child`, plus the header row) so the structural wrapper is left
alone.

The general form of this: when a framework renders rows through wrapper elements of the same tag,
a structural selector aimed at "the first cell" will hit the wrapper too. Confirm what a rule
matched by measuring the row's own box, not the cells' - cells that measure correctly inside a row
of zero width is the signature.

#### Delegate the listener that identifies a row - do not attach one per button

Reading the pressed row from the page needs a listener, and where that listener is attached decides
whether the feature works sometimes or always. Attaching to each button as it appears - from a
periodic sweep, or from a mutation callback - leaves a window in which the button is drawn, looks
ready, and has nothing listening to it. A click there is lost: the handler runs with no row, the
process is sent an empty key, and it affects nothing. Nothing on screen changes and nothing is
reported, so it reads as "sometimes the button does nothing", which is the hardest kind of fault to
pin down and the easiest to fix.

One delegated listener on the document, in the CAPTURE phase, has no such window: it is in place
before the table is drawn and covers every row that will ever be drawn, including rows added by a
later refetch. (A delegated `mousedown` does fire on these controls, unlike a delegated `input`,
which the framework consumes before it reaches the document.) Use `event.target.closest(...)` to
find the button and its row.

Pair it with a loud failure. When the handler cannot name its row it should say so rather than send
an empty key and let the process no-op - an action that silently does nothing invites the person to
repeat it, which keeps not working for a reason the page never mentions.

#### One result variable per outcome, and clear it once it is read

Two actions on the same table wrote their results into the same form variable, and the step that
repaints the table read that variable as if it always belonged to a save. Removing a row therefore
reported "It was not saved", followed by the raw result object - about a delete that had just
worked. Give each action its own variable, or let each action speak for itself and clear the
variable once it has, so the next refresh does not re-report an outcome from an action taken
minutes ago.

The related judgement call: a delete that matches NO row is not an error to raise. It means the
record is already gone, which is what was asked for - and it is exactly what a repeated press
produces, which is what people do when the first press appeared to do nothing. Report it as "already
removed" rather than as a failure. `SELECT CASE WHEN @@ROWCOUNT = 1 THEN 1 ELSE 0 END` is a fine
thing for a procedure to return; treating that 0 as an alarm is the mistake.

#### Scope that delegated listener to the ROW, not to the button

`event.target.closest('button')` is the obvious way to tell which control was pressed, and it drops
real presses. A mouse can land on the row's own container rather than on the control drawn inside
it - these tables paint a container over their cells, which is the same thing that makes an
automated click get refused - and then `closest('button')` is null and the press is ignored. Record
the row whenever a press lands anywhere inside it. Recording a row that no action follows costs
nothing, because only a row action ever reads it, whereas losing the press costs the whole feature
intermittently.

Note the shape of this class of bug: every one of these failures is silent and intermittent, and
each has a different cause (listener not attached yet, target not the button, result variable
belonging to another action). The common lesson is that the handler must be able to say "I could not
tell which row this was" - without that, all three look identical from the outside, and identical to
"the button does nothing sometimes".

#### Correction: the row is not reachable with `closest('tr')` from where a mouse actually lands

The previous two notes on this got the mechanism half right and the lookup wrong, which is worth
recording because the wrong version passed every automated test.

Each rendered row is wrapped in a container element that is a direct child of the `tbody` - it sits
OUTSIDE any `tr`. A real mouse lands on that container often enough to matter, and from there
`closest('tr')` walks past the row and returns null, so the press is not recorded and the action
reports that it cannot identify its row. Automation never sees this: dispatching an event on the
button gives a target inside the row, which `closest('tr')` resolves perfectly. That asymmetry is
the whole reason it read as "works sometimes" to the person using it and "always works" to the tests.

The lookup that holds for every press position:

```js
var tr = target.closest('tr.<cell-row-class>');
if (!tr) {
  var holder = target.closest('.<row-container-class>') || target.closest('tr');
  if (holder) { tr = holder.querySelector('tr.<cell-row-class>') || holder; }
}
var cells = tr.querySelectorAll(':scope > td');   // direct children: a wrapper row's descendants
if (!cells.length) { cells = tr.querySelectorAll('td'); }   // would read as its cells
```

Verified against every target a press can reach: the button, a node inside the button, the action
cell, the cell row, the wrapper row, the row container, and another cell - all seven resolve to the
same record. When automating a UI whose framework paints containers over its own controls, dispatch
the button-DOWN on the container and the click on the control: dispatching both on the control tests
a path no person takes.

### The frame a form's global JavaScript runs in is DESTROYED and rebuilt while the form is used

This is the most consequential fact about that code, and it invalidates the obvious way to write it.

The global JavaScript runs in a sandboxed frame. That frame does not live as long as the page: it is
torn down and recreated when the theme is switched, and when a choice re-renders the form. Every
timer, listener and observer the script installed dies with it. The page's own DOM survives
untouched, so whatever the script last wrote stays frozen on screen and nothing reports a problem.

What that looks like from outside is a feature that works, then quietly stops: a submit guard that
never re-enables its button, a row-tagging listener that stops recording presses so every row action
starts saying it cannot tell which row it belongs to. It gets blamed on whatever the person did
last, and it cannot be diagnosed from inside the frame - by the time the frame is gone there is
nothing left to notice. A heartbeat counter written to the page on each pass is what settles it: the
number stops advancing at the exact moment the frame is replaced.

**Use the frame only to INSTALL.** Put the logic in a named function, and from the frame inject it
into the page as a script element of its own, where it runs in the page's realm and outlives every
frame the form rebuilds:

```js
function guard() { window.__guardRunning = true; /* ... uses `document`, which is the page ... */ }

(function install() {
  var page;
  try { page = (window.parent && window.parent.document) ? window.parent : window; }
  catch (e) { page = window; }
  if (page.__guardRunning) { return; }                 // a previous frame already installed it
  try {
    var el = page.document.createElement('script');
    el.textContent = '(' + guard.toString() + ')();';
    (page.document.head || page.document.body).appendChild(el);
  } catch (e) { /* checked below */ }
  if (!page.__guardRunning) { guard(); }               // page refused the script: run here instead
})();
```

Three details matter. `Function.prototype.toString` carries the source across, so the code is written
normally rather than as a string. Inside the injected copy `document` IS the page, so the
`window.parent` juggling disappears. And a page that refuses an inline script does so SILENTLY - no
exception - so verify by checking the flag the guard sets, not by trusting `appendChild`.

Form event handlers (`RUN_JAVASCRIPT`) still run in the frame and still reach the page through
`window.parent.document`; only the long-lived part needs to move.

## Adding a leg to a live flow: four things that each cost an hour

Cloning an existing branch is still the right way to extend a process - the templates, port pairs and
parameter plumbing come with it. These are the parts cloning does NOT get right on its own.

**A For Each is an AREA, and the nodes it repeats are its CHILDREN.** They carry `parentId` = the
loop's id. Cloned from another loop's body, they arrive still naming THAT loop as their parent, so
one loop ends up owning four body nodes and the new one owns none. What the platform reports is
`Action has too many input ports` and `too many output ports` - on the EMPTY loop, which is the one
place the problem is not. Repoint `parentId` on every cloned body node.

**A cloned VARIABLE must keep the source's exact key set.** Hand-building one with plausible fields
(`isReadonly` instead of `isError`/`isRequired`, no `contextId`) is rejected as a bare HTTP 400 with
no field named. Deep-copy the variable it stands in for and change only id, name, type and isList.

**`isValid` is a STORED flag, not a computed one.** A flow can pass both `POST /api/Projects/validate`
and the designer-layer lint and still refuse to launch with "Process needs to be valid in order to be
launched", because the stored flag is what the launcher reads and it is only refreshed by a save that
says so. Set `flow["isValid"] = True` on the PUT once validation passes.

**A body parameter's `<%N%>` slots are numbered across the whole ACTION**, not per parameter, so
adding one means renumbering the ones after it. When the value can be computed upstream, send it as
an existing slot instead: building the whole text in SQL and placing it with one `<%N%>` avoids the
renumbering entirely, and puts the escaping somewhere it can be done once.

### Google Calendar: a deleted event answers 200, not 404

Reconciling an app's bookings against a calendar turns on one fact that is easy to assume wrongly.
Deleting an event through the API does not make it disappear: a later `GET .../events/{id}` returns
**HTTP 200 with the event, and `status: "cancelled"`**. A reconciliation that looks only for a 404
therefore never fires for the case it exists to catch - the organiser deleting the meeting in their
own calendar. Treat `200 + status == 'cancelled'` as gone, and keep 404/410 for an event aged out
entirely. Everything else - a timeout, a 401, a 500 - is the calendar failing to answer, which is not
evidence of anything and must not release a booking.

Two related cautions for a reconciliation that CANCELS things:

- **An empty list is not evidence.** If the check is "which of my events does the calendar still
  hold", an empty answer reads identically whether the window is genuinely empty or the call came
  back filtered, truncated or unauthorised - and acting on it cancels everything at once. Refuse to
  act on an empty list. A missed pass is recoverable on the next run; a wrongly cancelled booking is
  not recoverable at all.
- **A create leg that writes the id back can double-create.** If the sweeper runs again in the window
  between creating the event and storing its id, it creates a second event, and only one id is ever
  stored - so the other is an orphan that nothing will ever delete. Seen once in practice after the
  stored id was cleared by hand. Either make the create idempotent (search by a key the event
  carries) or ensure only one instance of the sweeper can be in flight.

### A non-ASCII character can survive the process and still arrive wrong

An organiser's name holding `â` (U+00E2) arrived in the inbox as `ā` (U+0101). The value was correct
in the database - `UNICODE()` on the character returned 226 - and correct in every process variable.
It is re-read under a different single-byte code page somewhere on the way to the mail client, and
nothing in the flow controls which.

Encode non-ASCII as NUMERIC HTML ENTITIES in the step that builds the HTML, and do it AFTER the
ampersand escape or the entities get escaped themselves:

```js
const esc = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
  .replace(/[\u0080-\uFFFF]/g, ch => '&#' + ch.charCodeAt(0) + ';');
```

Do NOT encode it in SQL instead: the flow's own escaper turns the `&` of the entity into `&amp;` and
the reader sees `&#226;` as text. Whichever layer escapes markup is the layer that must encode the
characters - one place, one pass, after the escaping.

A tooling note from chasing it: **the SQL runner truncates a response at about 4 KB and emits raw
control characters inside its JSON**, so a long `OBJECT_DEFINITION` cannot be read back in one go.
Parse with `json.loads(..., strict=False)` and fetch the definition as base64 in `SUBSTRING` slices,
then decode locally - the text comes back with its newlines and comments intact, which a
whitespace-collapsing read does not.

### Resolve an address once, and fall back rather than hard-code

Two settings named the same cancel page and nothing kept them agreeing, while the form itself could
be reached three ways: a custom path someone configured, the short code the designer minted, or the
plain form id. One function now answers for every caller and falls back in that order. Worth copying
as a shape: the configured value wins, the platform's own identifier is the safety net, and the id
always works. Anything that builds a link calls the function, so an email, a calendar invitation and
a button cannot spell the same address three ways.

### Creating a Google Meet room takes two things, and one of them is silent

`conferenceData.createRequest` in the event body creates nothing on its own. The request also needs
**`conferenceDataVersion=1` as a query parameter**; without it the body is accepted, the event is
created, and the conference is simply not made - no error, no warning, an event that looks correct
and has nowhere to meet. Both together:

```json
"conferenceData": { "createRequest": {
    "requestId": "<a value unique per request and stable across a retry>",
    "conferenceSolutionKey": { "type": "hangoutsMeet" } } }
```

The room's address comes back as `hangoutLink` on the response.

### A new SQL column does not reach a Node script until the MODEL has it

This cost two rounds in one afternoon. Adding a column to a stored procedure makes it visible to SQL
and to nothing else: the flow parses each row into a declared data model, and a script reading
`row.NewColumn` gets `undefined` while the query plainly returns it. Same for a response object -
`hangoutLink` was in Google's JSON and absent from the parsed event until the model was told.

`procesio datatype-add-attribute --id <model> --name <column> --data-type string` fixes both. The
symptom is always the same and always misleading: the data is right everywhere you look, and empty
where it is used.

### Two smaller ones

**Order of the sweepers is part of the contract.** The confirmation email is the only place a client
is given a link to join, and it was being sent before the sweeper had created the room - so it went
out without one, and nothing ever sends a corrected copy. The client's confirmation now waits for
the room, bounded by a few minutes so a calendar outage delays the email rather than losing it.

**A gate applied to one row of a pair sends the other row twice.** The same sweeper emits two
rows per booking (organiser copy, client copy) and only the client's row writes the "sent" stamp,
so the pair is retried whole if the organiser send fails. Adding the wait-for-the-room gate to the
CLIENT row alone broke that: on a tick where the room is not there yet, the organiser row is
returned and sent, the client row is withheld, nothing is stamped - and the next tick sends the
organiser row again, this time with the link. Symptom: the organiser gets the same booking twice,
exactly one sweep interval apart, and only the second copy carries the join link. Rule: when one
row of a group carries the stamp, every row of that group must sit behind the same gate, so they
leave on the same tick and the stamp covers all of them.

**An image URL copied from a social network's CDN is a signed, expiring link.** LinkedIn media
URLs (`media.licdn.com/dms/image/...`) carry `e=<unix seconds>` and `t=<signature>` in the query
string; after `e` the CDN answers 403 and a page that embedded the URL shows a broken picture with
no other change. The link worked for weeks, which is what made it look permanent. For a picture a
form or email must show indefinitely, either host it yourself or store it as a `data:` URI in the
setting that holds the URL (an `nvarchar(max)` column takes it; a 160px JPEG/PNG is 10-30 KB).
Decode `e` before blaming the form: `datetime.fromtimestamp(e, UTC)`.

**The Send Email action rejects plus-addressed recipients** (`name+tag@domain`) as "Invalid emails",
though they are valid and route normally. Worth knowing before using one as a test address.
Re-measured 2026-10-17 (`Invalid emails name+tag@example.com`, run status 40). The working route
for a plus address: a `Call API` POST to SendGrid's REST `/v3/mail/send` with a REST credential
(API key in an `Authorization: Bearer ...` header) and a Node-built JSON body
(`personalizations[0].to[0].email`, `from` = a SendGrid-verified sender, `content[0]` text/html).
SendGrid answers 202 and the mail arrives. Wrap it in a small sub-process (to, subject, html) and
call it with `Trigger Subprocess` so the caller does not wait for delivery.

**Copying a credential between workspaces.** Use `credential-copy --id <id> --from-workspace-id <src>
--workspace-id <dst>`: it keeps the values in memory, runs the connection test in the target and saves only
if that passes, because several old copies of the same provider key in different workspaces had been revoked
(401) while one still worked. Underneath, `GET /api/Credentials/{id}` (tool: `credential-get`) returns every
stored property value in clear for a user who can read it, including API-key values and SMTP passwords, so
never print it, and `POST /api/Credentials` with `{properties, gtid, gtpid, type, status, name, workspaceId}`
taken from that GET recreates the credential (measured 2026-10-17 for a REST API-key credential and an SMTP
one; 2026-11 for an SMTP one through the action). The same clear read means every user who can read
credentials in the target workspace can read the copied secret, so weigh who is in that workspace. In a list
answer the credential's id is the field `gid`, not `id`.


## `datatype-add-attribute` on a store-backing model: reported destructive, NOT reproduced (B-048 cluster 4a)

B-048 reported that `POST /api/DataTypes/attribute/{modelId}` on the data model a **data
store** is built on returns 200 for both POSTs and then breaks the store (columns read
`[]`, rows unreadable). **Re-tested live 2026-09 on a real store and it did NOT reproduce.**
The setup: create a data model, `POST /api/DataStore/from-data-model` (which gives the store
its OWN COPY model, a distinct id from the source), populate it, then add an attribute to
the store's copy model with `--force`. Result: the add landed and the store SURVIVED intact
- 6 columns, 2 rows still readable. Adding to the SOURCE model likewise left the store
untouched. So on the current platform, for a from-data-model store, the destruction is not
reproducible. It may still bite a store made a different way (or the platform fixed it since
the original measurement); treat it as a caution, not a certainty.

**Tool guard (shipped, non-blocking).** `datatype-add-attribute` detects when the target
model backs a store - it reads `GET /api/DataStore`, then each store's
`GET /api/DataStore/{id}/data-model`, and matches that model id against the target (this is
the store's OWN copy model, confirmed live). On a match it attaches a WARNING advising a
re-read of the store afterward, but it does NOT refuse (the destruction did not reproduce,
so blocking a working add would be wrong). Fail-open on any read error; `--force` suppresses
the warning.

**Related cluster-4 platform defects, and where each is handled in the tool:**
- **4b - NOT a platform defect; our request was incomplete.** The endpoint takes its target
  state from a `state` REQUEST HEADER (`true` activates, `false` deactivates); sent without
  it, it deactivates every time, which is what looked like a one-way endpoint. Established by
  comparing our call against the designer's own traffic. What remains true is only that the
  response cannot report the outcome - it is `{"value": null, "errors": []}` in every case - 
  so `process-toggle-activation` sends `--state` and still re-reads `active` from the
  list-processes projection (`GET …/{id}.status` is a different field). See the corrected
  toggle-activation sections above.
- **4c - NOT a defect; confirmed intended.** A `PUT /api/Projects` that fails validation
  answers 400 and still persists the definition. That is deliberate: unfinished work has to
  be saveable, so an invalid process must be allowed to store. The 400 carries the verdict,
  not the fate of the write. The discipline it leaves behind is unchanged - never read a
  write's echo as the outcome; re-read and reconcile. `put-projects` warns on an empty-body
  success (see the empty-body PUT note); after any process PUT, re-read and verify.
- **4d - RE-TESTED. The accounting half reproduces; the create-anyway half does not.**
  Measured on a master workspace: the active sub-workspace list returns 22, the
  `--include-removed` list returns 24, and `GET /api/Resources/used/subworkspaces` - the
  usage view - also returns **24, including both `removed` rows**. So a soft delete does not
  remove a sub-workspace from resource accounting; two deleted in 2023 were still carried
  three years later. Separately, `POST /api/Workspace` answers **HTTP 500 with the single
  body `"Unable to create sub-workspace!"` for every request shape tried** (name key
  `name` vs `workspace`, with and without `parentId`, with and without the optional fields)
  and creates nothing - five attempts left both the master's count and the account-wide
  workspace list unchanged. The older observation that the 500 creates the workspace anyway
  did NOT reproduce and may be fixed. Whether the opaque 500 IS the cap being enforced is
  not decidable from outside: the most recent successful creation is the one that brought
  the including-removed total to exactly 24. Do not quote a numeric workspace cap - the
  documented `soft/hardLimit` is a time/thread budget, not a workspace count.

### Adding an input to a SQL action: two ways it silently arrives NULL

Extending an existing SQL node (a new `@pN` on the stored procedure, fed by a new process
variable) fails quietly in two places. Both look identical from outside: the process runs,
reports success, the statement executes - and the parameter is NULL. Nothing is logged, and
the procedure's own validation sees only a missing value.

**1. `<%N%>` slots are numbered across the WHOLE action, not per parameter.** The mapping
array is not the only parameter that carries placeholders: the action's other parameters
(the ones holding the connection and the command) reference variables through the same
counter. A row added with the next free id *inside the mapping list* can therefore collide
with a slot another parameter already owns, and the engine resolves it to that parameter's
variable. Before adding a row, collect every `<%(\d+)%>` across `action["parameters"]` and
take a number no one uses:

```python
used = {int(n) for n in re.findall(r"<%(\d+)%>", json.dumps(action["parameters"]))}
slot = max(used) + 1          # row["id"], row["source"]["value"], and variable[0]["id"]
```
The destination (`p5`, `p6`) is the SQL parameter name and is independent of the slot - they
do not have to match, and forcing them to match is what causes the collision.

**2. A mapping row copied from a neighbour keeps its `attribute`.** Rows that read a field
of an object variable carry `"attribute": {"attributeId": …}`. Deep-copied as a template for
a plain string/number variable, that attribute is preserved, and asking for an attribute of a
value that has none yields nothing. Set `variable[0]["attribute"] = None` for a scalar.

Symptom in both cases: the procedure's `ISNULL(@New, existing)` keeps the old value, so a save
appears to work and changes nothing. Worth a one-off probe when a new input misbehaves - have
the procedure write what it received into a settings row, run the process directly with a known
value (bypassing the form), and read it back. That separates "the form did not send it" from
"the process did not deliver it" in one step, which guessing at either end cannot.

### A control added to a table row through the API is invisible to a save

`form-add-element` can place a control inside a dynamic table row, and it renders and works on
screen - but it is not part of the row's own field model, so a RUN_PROCESS map pointing at its
path (whether the four-segment own path or the five-segment row path) sends nothing. The fix
is a field at tab level that carries the value: an `onInput` handler on the row control writes
it there, and the save reads the carrier. Handlers on such a control DO fire; the row model
only limits what a *map* can address.

When that handler recovers the value from the DOM rather than the field model, filter the
candidates by rendered size (`getBoundingClientRect()`), because the create panel usually holds
a control with the same label. Reading the first match writes the create panel's default over
the user's choice on every save, and the symptom - the value reverting to a constant - looks
exactly like a save that never received anything.

### A radio list draws each option's record id as the input's `name`

A select/radio control fed from a list of `{name, value}` renders the option's VALUE as the `name`
attribute of the radio input, not as its `value` (every radio in the group reads `value="on"`).
That attribute is the only place an option's identity reaches the page, so page-side code that has
to act per record - a share link, a per-row control, anything keyed to the underlying id - reads it
there rather than trying to match on the visible text, which is a label and changes.

Painting per-option decoration from page-side code works the same way as everything else here: a
re-render keeps classes and strips appended nodes, so a node that has to persist is re-added by the
sweep and its press handled by ONE delegated listener. A handler bound to the button at creation
belongs to the node that got stripped, and the redrawn button then looks identical and does nothing.

### `navigator.clipboard.writeText` refuses by REJECTING, not by throwing

It needs a secure page and a real user gesture, and when either is missing it returns a promise that
rejects - a `try/catch` around the call sees nothing. Code that ignores the promise reports success
while the clipboard is untouched. Await it (or attach both callbacks), fall back to a hidden
textarea plus `document.execCommand('copy')`, and report only what actually succeeded. A synthetic
click dispatched from a script is not a user gesture, so an automated test must drive a real press
to exercise the working path.

### A button's process reads its inputs AS the press is dispatched

A RUN_JAVASCRIPT step placed first in a button's own click chain runs before the RUN_PROCESS step,
but the process still sends the values the fields held BEFORE the press: the inputs are collected as
the press is dispatched, not when the process step is reached. The symptom is a save that is always
one press behind, and does nothing at all the first time.

So anything computed FROM the press (which row was clicked, which direction a control means) has to
be written before the press lands. `mousedown` is early enough, and it is available to page-side
code: one delegated listener works out the value and writes it into the field the process reads.

Write it the way a person would - the native setter followed by an `input` event:

```js
var setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
setter.call(field, value);
field.dispatchEvent(new Event('input', { bubbles: true }));
```
Assigning `field.value` alone leaves the framework's own model untouched, and the old value is what
gets sent.

**A field the platform does not render cannot be written into this way.** A carrier field for this
purpose has to stay visible in the manifest and be hidden with CSS (clip it to a pixel) rather than
with `visible: false`, or there is no input in the page to write to.

### An EXEC argument must be a variable or a literal

`EXEC proc @Param = TRY_CAST(@p7 AS INT)` is a syntax error in T-SQL - an expression is not allowed
there. Through a SQL action it surfaces as `Incorrect syntax near '@p7'` on the whole action, with
no indication that the cast is what is wrong. Declare a local first:

```sql
DECLARE @Pos INT = TRY_CAST(@p7 AS INT);
EXEC meet.sp_MoveMeetingType @Position = @Pos, @Direction = @p8;
```
Worth knowing because a run that fails this way still returns a normal-looking result to whatever
called it; the error is only in the instance's error list.

### A dynamic table draws scaffolding rows that answer to `tr.pds-c-table--row`

Above and below the records the table renders drag targets ("Drag row before" / "Drag row after")
and empty spacers, and they match the row selector like any other row. Anything that counts rows -
a position, a first/last test - has to filter to the rows that actually hold a record (`:scope > td`
count, or the presence of a control the record rows carry). Counting all of them puts the first
record at position three, which looks exactly like an off-by-two in the code that reads it.

### Google Calendar: attendees are recorded silently unless `sendUpdates` says otherwise

Adding an `attendees` array to an event creates the invitations but notifies nobody: the guests
appear on the organiser's event and never hear about it. `sendUpdates=all` on the request is what
sends them. Same shape of trap as `conferenceDataVersion` for a Meet room - the body is accepted
either way, and the difference only shows in what does not happen afterwards.

### Field wrappers NEST, so `querySelector('label')` inside one can belong to something else

`.form-builder--element` is not a leaf: the same class wraps a field, the column that holds it, and
the tab that holds the column. Page-side code that identifies a field by its label with
`group.querySelector('label')` therefore matches an OUTER wrapper too, because the first label found
inside it belongs to a control nested somewhere below.

That is harmless while the code only reads. It is not harmless when it writes: a rule meant to clip
one hidden input to a pixel was applied to a wrapper holding 29 fields, and the whole tab collapsed -
present in the DOM, readable by script, invisible on screen. Nothing errors, and a functional test
driving the page through the DOM still passes, which is what makes it worth guarding explicitly:

```js
if (group.querySelectorAll('.form-builder--element').length) { continue; }   // leaves only
```

Related: a screenshot is the only check that catches this class of fault. When a page's content is
there but not drawn, look at it rather than at the DOM.

### The form header reserves a height the title does not fill

Zeroing the paddings on `.form-builder--form-header` does not close the band under the title: the
header carries a height of its own, and the title sits inside it. `min-height: 0 !important` plus
`height: auto !important` is what removes the rest.

### A table's columns are sized by `flex-grow`, not by `width`

The rows of a dynamic table are FLEX containers and every header and body cell is a flex item with
`flex: 25 1 0%`. A `width` on a cell therefore does nothing - not from a stylesheet, not inline, not
even `!important` - and every column ends up with the same share regardless of what it holds. That
is why a table can show five columns of empty space next to one that overflows into a horizontal
scrollbar.

Size the columns by setting a `flex-grow` per column instead; the numbers behave like proportions:

```css
.my-table th:nth-child(1), .my-table td:nth-child(1) { flex-grow: 16 !important; }  /* name */
.my-table th:nth-child(2), .my-table td:nth-child(2) { flex-grow: 7  !important; }  /* a number */
```

Two things that come with it:

- **A flex item does not shrink below its own content** (`min-width: auto`). Without
  `min-width: 0` on the cells, the columns still add up to more than the container on a narrower
  window and the last one is pushed out of view. Set it, and let the text wrap instead.
- **CSS cannot select a table by what its header says**, and these tables carry no id. Have the
  page-side script add a class to the one it means (it already locates it by header text), then
  style that class.

Check the computed `display` of a row before sizing any table in this platform: a table element
whose rows are flex boxes ignores the whole column-width mechanism you would normally reach for.

### A dynamic table can be nested inside another one, and the pair size each other in a loop

A table added to a form is itself drawn inside a host table. The outer one takes its width from its
content; the inner one takes its width from the outer. Left alone the pair settle on the widest
arrangement they can find - columns adding up to far more than the card, half of them off the right
edge - and no per-column share changes it, because the shares only divide a width that is already
wrong. Forcing a width on the inner table does nothing at all; it is being stretched from outside.

Breaking the loop takes BOTH halves, and either one alone changes nothing:

```css
table:has(.my-inner-table) { width: 100% !important; table-layout: fixed !important; }
.my-inner-table { display: block !important; width: 100% !important; }
```
The outer table can then no longer be widened by its content, and the inner one fills the width it
is given rather than asking for the width it wants.

**A table turned into a block needs its groups turned into blocks too.** `thead` and `tbody` keep
behaving as table groups, and the header row then measures itself instead of filling the table - it
came out 265px narrower than the body rows, so every heading sat over the wrong column:

```css
.my-inner-table > thead, .my-inner-table > tbody { display: block !important; width: 100% !important; }
.my-inner-table thead tr { display: flex !important; width: 100% !important; }
```

### `overflow-wrap: anywhere` also shrinks a column, which is not what it looks like

The property is usually reached for as "let long text wrap". It does more than that: it declares the
element's min-content width to be ONE CHARACTER. On a flex column that is an invitation to shrink,
and the result is headings split as "ACTI ONS" and values as "Cancell ed" in columns that had room.

Use `break-word`, which allows a break only when the word genuinely does not fit and leaves
min-content alone, and keep `anywhere` for the columns that hold something with no break point of
its own - an email address, a URL, an id. Headers want neither: `overflow-wrap: normal` plus
`word-break: normal`, applied to the header cell AND the element inside it, because the value is
drawn in a span and the property inherits.

### One grid means one column count - unless each section is given its own span

Laying a settings page out as a CSS grid compacts it immediately, but every section then inherits the
column count of the section with the most fields: the shorter ones end with empty tracks on the
right, and their fields, squeezed into a share they never needed, wrap their labels mid-phrase.

Give the grid a track count that divides evenly by every layout you want - **60 works for 2, 3, 4 and
5** - and have the page-side script walk the children, split them at each heading, and give the
fields of each section the span that fills their row exactly (three fields, span 20). Two details
that follow from it:

- **Set the spacing as padding on the items, not as `column-gap`.** Fifty-nine gaps between sixty
  tracks consume the page. Pad each item on one side and pull the container back by the same amount
  with a negative margin.
- **Skip anything with no rendered height when counting.** A section holds hidden plumbing fields
  too, and counting them makes the row come out short.

Narrow screens should ignore the per-section counts entirely - two across, then one - via a media
query on the span classes, or the exactness that helps on a wide screen turns into unreadably narrow
columns on a laptop.

## ⚠ `isValid` is a field the caller sets, not one the platform computes

A process carries `isValid`, and the designer shows it as the process's health. It is
tempting to read it as the platform's own verdict on the flow. It is not. The back end
**stores whatever the PUT body carries** and never recomputes it.

Measured on a live process, in one sitting:

| what was sent | what the server then held |
| --- | --- |
| a correct flow with `isValid: false` in the body | `false` |
| a flow with a required parameter deleted, `isValid` left at `true` | `true` |
| a body that omits the field entirely | `true` (the default) |

Three consequences, and each one bit:

* **A save does not clear a stale mark.** Repair a broken process, save it, and it stays
  flagged broken - because the body you sent was read from the server and carried the old
  flag. Nothing recomputes it on the way in. Any writer that fetches a flow, edits it and
  PUTs it back has to set the field itself.
* **Omitting the field marks broken work valid.** A desired-state save that builds a fresh
  DTO gets `true` by default, so a deliberately half-finished process is filed as a good
  one.
* **Reading back your own validation is not a check.** Validating before the PUT measures
  the flow you are about to send. It says nothing about what the server kept, and the two
  genuinely differ. Re-read the process after the save if the answer matters.

The correct value to stamp is the FE+BE verdict, never the runtime validator alone - see
the next rule for why those two disagree.

In this repo: `fevalidate.save_flow()` stamps and re-reads for the surgical writers, and
`builder._save_gate()` stamps for every desired-state create/edit.

## ⚠ `POST /api/Projects/validate` answers "valid" for flows the designer refuses to save

The runtime validator checks the runtime layer only. A process the designer marks with a
red `Please make sure that the action is defined/configured properly` - a required
parameter left empty - comes back from `/api/Projects/validate` as an **empty 200**, which
is the API's way of saying valid.

Measured on the same process: designer `REQUIRED` error on `Concatenate - Input String 1`,
runtime validator `valid: true`.

So "the validator passed" is not "the designer would save this". Anything that reports
process health, or stamps `isValid`, needs the front-end checks too. In this repo that is
`fevalidate.run_fe_validation()`, and `pre_save_validate()` runs FE first, then BE.

## ⚠ Every resource read is workspace-scoped, and the designer URL carries the workspace

`GET /api/Projects/{id}` for a process in a workspace other than the one in the
`workspaceid` header returns **HTTP 400** with `statusCode: 501` and
`"User is not authorized for the requested resource."` in the body - not a 404, and not a
403. A caller that treats 400 as "malformed id" and 404 as "does not exist" will conclude
the process is gone when it is simply out of scope.

**This is an error path the product itself never reaches, and how it avoids it is the
useful part.** A designer link is
`/admin/process/designer/<PROCESS_ID>#<WORKSPACE_ID>` - the fragment after `#` is the
workspace. Captured from the designer while pasting a link to a process in a different
workspace: it re-scopes the WHOLE session to the workspace in the fragment first
(permissions, resource usage, the process list, the datatype catalogue - every call
carrying the new `workspaceid`), and only then reads the process, with the header already
matching. It never sends a mismatched request.

So the id alone is not a handle on a process; **the pair (process id, workspace id) is**,
and any link you were given already contains both. Extract the workspace from the fragment
rather than hoping the default scope is right, and re-scope before the read - the same
order the designer uses.

### Not every admin route reads the fragment: the Document Designer reads `localStorage`

The Process Designer re-scopes from `#<WORKSPACE_ID>`. The Document Designer's edit route
(`/admin/document-designer/edit/<TEMPLATE_ID>`) does not: on load it takes the workspace
from the browser's `localStorage["workspace"]` (a plain workspace id), so a fresh browser,
or one last used in another workspace, sends the template read with the wrong scope, gets
the HTTP 400 above, and the app drops back to the template list with no error shown. A
deep link or a headless screenshot of such a route has to set that key on the app origin
first and only then open the route. `procesio ui-screenshot` does exactly that for every
route (open the app root, set `localStorage["workspace"]`, then open the target), so it
works whichever routes honour the fragment.

### What a form's load actually costs, and how to measure it

Reading a form's load as one number ("it takes twelve seconds") hides where the time goes. The
browser's own resource timings separate it in one call from the page:

```js
performance.getEntriesByType('resource')
  .filter(r => /formProcess|dataTypes|dataStore/.test(r.name))
  .map(r => ({call: r.name, start: Math.round(r.startTime), dur: Math.round(r.duration)}))
```

The shape is the same for every form here: fetch the form definition, `dataTypes`, `dataStore`,
then **`/publish` the load process and `/launch?runSynchronous=true`**. The publish happens on every
page load, before the launch, and costs a few hundred milliseconds that no change to the flow can
remove. What IS ours is the launch: it is the load process running its actions one after another.

Two measurement traps, both of which produce numbers that are simply wrong:

- **A hidden or background browser tab is throttled.** The same page measured in a hidden pane put
  the publish call sixty seconds after the page opened; fronted, it was three. Always measure with
  the tab visible.
- **The CLI is not the page.** Timing a process through a command-line launch adds process startup
  and a polling loop, and on a busy workspace the same flow measured 4s, then 8s, then 50s within a
  few minutes. Use it for A/B on the SAME minute, never as an absolute.

### A disabled action breaks the script that reads it - at parse time

`isDisabled` on an action is the engine's own skip flag, and it looks like a free way to take a step
off the path: disable the call, keep everything else. It is not free for whatever consumes its
output. A Node script receives its inputs as `<%N%>` spliced in as TEXT, so an unbound variable
leaves `const status = ;` - a syntax error, so the script fails as a whole and its own output is
empty too. The failure looks nothing like the cause: a select two steps downstream renders empty.

So a step can only be skipped along with everything that reads it, and if those consumers are still
needed the work has to move rather than be switched off - a second process, triggered when the value
is actually wanted, with its own copy of the shaping logic.

**Error route (changed in v3.0.0, 2026-10).** A disabled action on the Error route used to be
dispatched anyway. It is now skipped and the flow walks on to the next enabled action, so
disabling a step on an error branch really takes it out, with the same consequence for its
consumers as above.

## ⚠ `toggle-activation` takes the target state in a REQUEST HEADER, not a body

`PATCH /api/Projects/{id}/toggle-activation` is a **setter**, not a toggle, and the state
you want goes in a `state` request header:

| header | effect |
| --- | --- |
| `state: true` | activates |
| `state: false` | deactivates |

Nothing else in the request differs between the two directions: the path carries the id,
the body is `{}`, and the response is `{"value": null, "errors": []}` either way.

**Called without the header it deactivates every time, and still answers success.** That is
what makes this expensive to discover: there is no error, and a caller that reads the
response cannot tell "deactivated because you asked" from "deactivated because you did not
say". Measured before the header was known: four consecutive calls on an active process
left it inactive and reported success each time, which reads exactly like an endpoint that
can only ever turn things off.

It was found by comparing our request against the designer's own, which sends
`state: false` and `state: true` on alternating clicks. The preflight names it too -
`access-control-request-headers: content-type,state,workspaceid`.

Two rules follow. **Always send `state`.** And because the response reports nothing, read
`active` back from the **list-processes projection** to confirm; `GET /api/Projects/{id}`
`.status` is a different field and is not the activation flag.

### The load handler finishing is not the moment the page is painted

A form's load chain ends with a script, and it is tempting to treat that script's last line as "the
page is ready". It is not. Instrumented, the handler runs **56ms into its own frame with all the
data already in hand** - the frame is only created once the process has returned - and the platform
then writes those values into the controls one at a time, redrawing after each. That painting is
what a person sees as a form filling itself in for several seconds, and all of it happens after the
handler returned.

So a page that should appear complete has to be revealed on the DRAWING settling, not on the
handler:

- hide from the stylesheet, keyed on an attribute the page does not have yet;
- have the load handler set a first attribute when it has the data;
- have the page-side script count what is drawn (controls holding a value, options, buttons) and
  reveal only once that count has stopped growing for ~500ms;
- and cap the wait, because a page that never settles must still become visible.

**Counting alone is not enough on a page whose content arrives in stages.** A booking page briefly
holds exactly one option and nothing else, long enough to look settled; the reveal has to also
require that the page has ANSWERED the question it exists for - here, that it is either offering
times or saying there are none. Pick that condition per page; there is no generic one.

### Test a flow change on a duplicate: it is the only place the error message exists

A change that breaks a flow the page depends on shows up in the page as absence - an empty list, a
picker with nothing in it - and the page never says why. The same change on a **duplicate**, run
directly, returns the engine's own message. A merge of two queries that had failed silently in the
live page reported itself on the copy in one run:

```
Incorrect syntax near ','. Incorrect syntax near the keyword 'ORDER'.
```

which named the mistake exactly: the new column had been appended to the END of the statement,
after `WHERE`, instead of into the SELECT list. Nothing about the page could have told me that.

**A duplicate starts inactive and refuses to launch** (`Flow with id ... is inactive`), and the
toggle-activation endpoint did not change it. What did: a normal save with both flags set.

```python
flow["isValid"] = True
flow["active"] = True          # not in the flow DTO you fetch, but accepted on save
client.post("/api/Projects/validate", flow); client.put("/api/Projects", flow)
```

Use the copy to A/B as well - same workspace, same minute, which is the only way to compare on a
platform whose own variance is larger than what you are measuring. Merging two SQL reads into one
measured **3.58s vs 3.70s over three runs each: about 125ms, or 3.5%**. Worth knowing before
spending risk on it: the round trips were not where the time was.

### A control added to a row cannot be pre-filled, and an empty box will overwrite a saved value

A control spliced into a dynamic table row through the API is not part of the row's field model. Three
consequences, and the third is a data-loss bug rather than a cosmetic one:

- `put('TheControl', value)` DOES land - reading the field back returns the value - but nothing draws
  it. The model entry and the rendered control are not the same thing.
- Seeding the row's own store (`row.Actions.TheControl`) when a panel opens is also too late: the
  control has already taken its displayed value.
- So the box opens EMPTY over a stored value. If anything mirrors that box into the field a save
  reads - which is the standard workaround for these controls - the save writes the emptiness back.
  Every record edited through that panel silently lost the value.

What works is typing into it the way a person would, from page-side code: the panel leaves the stored
value on the page (`body.setAttribute(...)`), and the guard writes it into the input with the native
setter plus an `input` event. Two details that cost a cycle each: search EVERY panel, because the page
holds one per row and picking the first open one lands on the wrong panel; and guard the mirroring
handler against an empty value (`String(typed).trim() !== ''`), or the first render still wipes it.

### The form runtime's re-render is the slow part, not the flow and not the script

Measured on the same page, at the same moment, opening one side panel:

| how the value was set | when it appeared on screen |
|---|---|
| written into the input from page-side code | **151 ms** |
| assigned to the field model (`field.value = ...`) | **7794 ms** |

The handler itself finishes in milliseconds with all its data - so neither the process nor the
JavaScript is what anyone is waiting for. What takes the seconds is the platform re-rendering the
form after the assignments, and it is proportional to the whole form: a panel on a page with six
tabs, twenty side panels and several tables pays for all of it.

Worth reporting upstream rather than working around forever: a way to set many fields and re-render
once, and a re-render scoped to the element that changed rather than the whole form, would remove
most of it. Until then, anything that must appear promptly is typed into the DOM directly.

### One field assignment = one full re-render of the form. Measured.

The seconds a form spends filling itself in are not a debounce, not the flow, and not a network
call - there is NO network traffic in that window at all. They are the main thread, busy. Measured
on one page with a long-task observer, opening a side panel:

| what the handler did | long tasks | main thread busy | DOM mutations |
|---|---|---|---|
| assigned ONE field | 4 | 1646 ms | 250 |
| assigned SIX fields | 14 | ~12000 ms | 1471 |

The tasks arrive back to back in chunks of about 1.4-1.8 seconds each - one per assignment. So a
single `field.value = x` triggers a full re-render of the form, and they queue: six values written
one after another is eight to twelve seconds before the panel shows the record it was opened for.
Two hundred and fifty DOM mutations to change one text box says the pass rebuilds nodes rather than
updating them.

**It is not the amount of data.** Loading ten more table rows into the same form did not change the
per-render cost (~1.5s either way) - the variance between runs was larger than the effect.

What a form author can do, and it is only ever a reduction:

- **Write fewer values.** Every assignment is a re-render, so a handler should set only fields the
  platform actually draws from the model, and only where the value differs from what is there.
- **Move anything that exists purely for a save OUT of the open path** - read it when the button is
  pressed instead. A carrier written on open costs a full re-render for a value nobody looks at.
- **Type into the DOM for anything that must appear promptly** (native setter + `input` event):
  measured at ~150ms against ~1500ms through the model. This only holds for controls the platform
  does not draw from the model - anything model-bound is overwritten by the next render pass.

The rest belongs upstream: a re-render scoped to the element that changed, and a way to set many
values and render once, would remove the whole class of problem.



## ⚠⚠ Processing-time BILLING is readable per-workspace and per-run - and the meter is not what you'd guess

⚠ **Consumption is readable from any workspace (no admin):** `GET /api/Resources/used`
(`get-resources-used`, permission `Workspace.Read`) returns `result.time.consumed` /
`masterConsumed` (**milliseconds** of processing time spent, against a `limit.soft`/`hard`
paid-time budget also in ms), plus `result.average.platform.{total, internal, external}` - 
the platform **already splits internal (action) time from external (Call-API) time**. It
accepts `--startDate`/`--endDate`; the **no-window** call can read 0 while a same-day window
shows the real spend, so pass an explicit window. So "billing can't be seen from a workspace"
is FALSE.

⚠ **Per-run, use the instance record, not the workspace budget:** `list-instances` →
`pageItems[].timeConsumed` / `totalTimeConsumed` / `actionsConsumed` / `status`, and
`GET /api/Resources/analytics/instances/{id}/details`
(`get-resources-analytics-instances-by-id-details`) → per action
`{actionName, totalRuns, totalTime, actionExecutionTime}`. ⚠⚠ **For a status-50 instance the
per-instance `timeConsumed` equals the workspace `consumed`-delta EXACTLY** (verified against a
0-ms ambient-drift floor), so `timeConsumed` IS the billed paid-time and is attributable per
run. `get-projects-by-id-used` returned empty and `get-resources-analytics-processes` needs
non-obvious params - prefer the instance path. A **failed (status 40)** instance bills
`timeConsumed ≈ 0`.

⚠⚠ **What the meter actually counts is surprising - prove it with a positive control:**
- **In-script (`Node`) CPU is NOT metered.** A `Node` busy-looping real EE CPU billed a FLAT
  ~4 ms whether it burned 3 s, 5 s, or 20 s (wall clock confirmed the burn). Billing
  approximates a small **fixed per-action orchestration** cost (consistent with the "≈360k
  actions per paid hour" framing), **not** CPU-ms. So a "0/near-0 ms" is "not billed", not
  "meter asleep" - but confirm with a compute positive-control first.
- **`Delay` is a SUSPEND → 0 billed.** `Start→Delay(period 30 s)→Stop` billed
  `timeConsumed=0`, `actionsConsumed=0`, status 50 (33.5 s wall). The catalog description is
  literal: *"suspends the execution"* - the executor is released, so nothing accrues. Same for
  form/user-task human waits, idle schedules, API-rate-limit waits (the marketing "a 30-minute
  approval costs milliseconds" is TRUE for this reason).
- **`Call API` is a synchronous HOLD → billed by ROUND-TRIP WALL-TIME.** Its per-action
  `actionExecutionTime` tracked the round-trip (181 ms for a ~200 ms round-trip; 7 ms for a
  7 ms connect-fail) - NOT a fixed cost, unlike `Node`/`Delay`. The executor is kept on the
  blocking I/O, so a slow external endpoint bills its wait. (A "N-seconds billed for a slow
  call" figure elsewhere in the corpus is often the *external service's* elapsed latency
  relabelled "billed" under this assumption - distinguish a meter read from a stopwatch read.)

⚠ **Reconciliation to carry:** *suspend* (Delay / form-hold / schedule / rate-limit wait) = not
billed; *synchronous hold* (`Call API` on a slow endpoint) = billed by wall-time. Both public
and internal statements about "waits" are true - of different mechanisms.

⚠ **Building a `Delay` or credential-less `Call API` via the friendly `process-create` spec:**
`Delay value` is a composite and must be wrapped as a binding - `{"Delay value": {"value":
{"value": "30", "interval": 1}}}` with `{"Delay Type": "1"}` (interval 1=Second … 7=Year).
`Call API` credential is OPTIONAL (`Select REST API credentials` isRequired=false), but a
**credential-less** `Call API` with a full URL in `Endpoint` FAILS AT BINDING at runtime
(status 40, no per-action metering, ~3.5 s fixed fail-overhead - the request never fires); a
real external call needs a credentialed base URL. `Endpoint` is a path relative to that base.

⚠⚠ **Billed time is decided by a process's ACTION MIX, not by its input size - measured across four
processes at 3 input sizes × 5 runs each.** Two regimes:
- **Node + Decisional + Data-Store processes bill FLAT - independent of input size.** ~15–27 ms whether the
  input carried 10 or 500 records (a ×20–50 data span → billed ×1.0–1.1). Consistent with the flat
  per-action orchestration cost: in-script (`Node`) work over N rows is not metered, so looping more rows
  inside one action adds no billed time.
- **Processes with document-RENDERING actions (`HTML To PDF`, `Excel`/xlsx build) bill MORE as the output
  document grows - sublinearly.** One 16-action file→Excel+PDF process billed 197 ms at 10 rows → 305 ms at
  200 → 1,079 ms at 2,000 (size ×200 → billed ×5.5). These render actions do metered work proportional to
  the document (like `Call API` wall-time, unlike `Node`); the fixed orchestration floor dominates at small
  sizes, the rendering at large. So predict a process's billed cost from its action mix - which actions
  render or hold I/O - not from input size alone.

⚠ **On a SHARED workspace, read the per-instance `timeConsumed`, not the workspace `consumed`-delta.** The
measured identity (`timeConsumed == consumed`-delta for a status-50 run) holds **only when the run's own bill
dominates ambient noise**. With a concurrent session billing into the same workspace, the `consumed`-delta
**over-reads** (it captures the neighbour's ms too): seen as delta 28–33 ms against a per-instance
`timeConsumed` of 0–3 ms for the same tiny run, while a ~200 ms and a ~2,459 ms run matched their delta
exactly. `list-instances → pageItems[].timeConsumed` is attributable to one instance id and is the figure
to trust; the workspace delta is a quiet-window-only cross-check.

⚠ **Running a process 403s if the account lacks DataStore-execute on a store the process touches.** A
workspace-scoped **userpass owner** that runs pure-compute processes fine gets **HTTP 403 "Unauthorized"**
on `POST /api/Projects/{id}/run` for a process whose flow references a data store it cannot execute against
 - the same account also 403s the REST row API (`POST /api/DataStore/{id}/rows/filter`). A **workspace-bound
apikey** with the DataStore permission can run it, but such an apikey's authorization was observed to be
**intermittent** (one success, then a run of 403s in the same session - an expired/rate-limited token).
Measure store-touching processes with a credential that holds stable DataStore-execute, and read `/run`'s
status, not the launch response.

---

## Data Store - the properties a product design rests on, re-measured end to end (2026-09-03)

Everything below was measured live against throwaway stores and deleted afterwards. Where an
existing note is contradicted, the contradiction is stated.

### ⚠ A Data Store lives in EXACTLY ONE workspace. There is no master → sub inheritance.

Measured in both directions with a principal that can cross workspaces (a userpass account - a
workspace-bound **apikey answers 403 for any other workspaceid, which is a refusal of the KEY and
proves nothing about the STORE**; do not read that 403 as a scoping answer):

| store created in | visible from master | visible from a SIBLING sub | visible from its own ws |
|---|---|---|---|
| the **master** workspace | yes | **no - 404, absent from the listing** | yes |
| a **sub**-workspace | **no - 404, absent from the listing** | **no - 404** | yes |

`GET /api/DataStore/{id}` answers `404 "Data store not found."` from every workspace but the owner,
and the resource itself carries `workspaceId`. **Per-entity isolation via sub-workspaces is
therefore real**, and the converse - one store serving a master and its subs - is not expressible:
it has to be replicated per workspace, or fronted by a mediated writer.

⚠ **An id is NOT a global handle, and "the id exists here" is not an identity test.** A pack import
PRESERVES the store id, so after importing a store into a second workspace the SAME id resolves in
both - with different `workspaceId` and different contents (measured: 3 rows in the source, 0 in
the import). Distinguish two stores by CONTENT, never by id.

### ✅ Read AND write are credential-free. The native action has nowhere to put a credential.

The `Data Store` action (`02577ada-0000-0100-0000-00000000a001`) exposes exactly three settings - 
`Select Data Store`, `Operation`, `Configure Operation` (side-panel) - and **no credential setting
of any kind**. Discrimination control on the same catalogue: `Call API` carries `Select REST API
credentials` and `Execute Query` carries `Select Database Server`, both `type: "credentials"`. So
the absence is a property of this action, not of how it was read.

Corroborated three ways: (1) every shipped store-binding pack does read *and* write through this one
action (`SelectRows` including a filtered `Where`, and `InsertRows`) with `Credentials: 0`; (2) a
live valid flow doing both has **104 `credentialsTemplateId` fields, all null**, and references no
credential id in its workspace; (3) a live run of a minimal one-action writer inserted a row and
returned status 50.

⚠ **`Credentials: 0` in a pack is NOT by itself evidence** - `export` excludes credentials by
default, so that section is empty even for a flow that needs one. Judge on the ACTION's setting list.

⚠ Unchanged: a **batch** write (`POST .../rows` with a `Rows` array) is the REST API, reachable from
a flow only through `Call API` - which does need a credential. Credential-free applies to the native
row-at-a-time action.

### Export carries SCHEMA ONLY. Rows never travel in a pack.

`export --data-stores <id>` produces the usual top level (`DataTypes, Credentials, Webhooks,
DocumentTemplates, Flows, Forms, DataStores, TimeStamp`); the `DataStores[]` entry has exactly these
keys and no other:

```
Id, Name, Description, Columns[{ColumnId, Name, DataTypeId, IsList, IsPrimaryKey,
                                IsRequired, IsSystemColumn}], DataTypeId
```

There is **no rows/data key at all**, and a store export also drags its backing data model into
`DataTypes` (so a store-only selection reports `DataTypes: 1`). The four system columns are absent
from the exported `Columns` and are re-appended by the target on create. On import the id and full
schema are preserved and the store **arrives empty** - measured, with the source still holding rows.

⚠ **Correction to the older note: a Data Store CAN be named in an export request**
(`--data-stores` → `dataStoreIds`), and `DataStores` at top level is NOT always empty. The still-true
half is that a flow referencing a store does not drag it along - name it, or the pack ships a
dangling reference.

**Seed rows ship out of band, and the supported route is the CSV job.** Measured round trip:
`datastore-export-start` → `export-download` yields a CSV of the USER columns only (system columns
excluded), and `datastore-import-start` on a twin store with the same schema lands every row
faithfully, nulls included. ⚠ `import-failures` on a clean job answers **HTTP 409 "CSV import
completed without failed rows."** - an error status for a success, so branch on the message.
`datastore-from-json` is **schema inference only**: it derives columns from a JSON **object** (an
array is refused: "The JSON content must be an object, not an array.") and seeds **zero rows**; it
also infers a decimal as **Float**, not Double, so retype money columns after using it.

### Creation, column types, and the duplicate-key contract

- `POST /api/DataStore` needs only `Name` (missing → `1005 "A required value is missing."`).
- ⚠ **The primary key is mandatory only when you SUPPLY `columns`.** A create carrying a columns
  array with no `isPrimaryKey` is refused `400 "At least one column must be marked as a primary
  key."`, but a create with **no `columns` key at all succeeds** and yields a store with the four
  system columns and NO primary key. So "a store always has a PK" is false at the API.
- Column types offered by the platform's primary set: **Boolean, Integer, Float, Double, String,
  DateTime, Json, Object, Guid**. The typed schema (including a composite PK) persists on the POST.
- `datastore-delete` **cascades to the backing data model** - after deleting a store its
  `dataTypeId` answers `350 "Requested data type not found!"`. No orphan model to clean up.
- **Duplicate primary key - confirmed at both layers.** REST: `409` +
  `1006 "A row with the specified key already exists."`, and the batch is **all-or-nothing** (a
  2-row batch with one new + one duplicate key wrote **neither**; count unchanged). In a flow: a
  native `InsertRows` on a colliding key ends the instance at **status 40** with
  `Duplicate key violation: "A row with the specified key already exists."` naming the action, the
  affected-rows output null and the store unchanged; the same flow on a **fresh** key ends 50 with
  affected 1. Run the fresh-key case first - without that positive control a 40 is unreadable.

### Limits - measured, and the ones that are NOT what the flow-value figure suggests

- ⚠ **The 32 KB figure does NOT apply to store values.** A `String` column accepts and returns
  **65,535 bytes** exactly and refuses 65,536 with `502 "One or more values exceed the maximum
  allowed length."` (32 KB is a Windows **argv** ceiling on passing a body as a CLI argument, a
  different layer - call the client in process for large payloads.)
- ⚠ **That ceiling is BYTES, not characters.** 32,767 two-byte characters (65,534 bytes) is
  accepted; 32,768 of them (65,536 bytes) is refused. Size a text column in UTF-8 bytes.
- A **`Json`** column is a different, much larger store: valid JSON of **16 MB** was written and read
  back intact. ⚠ But it **normalises** what it stores - the JSON is re-serialised, so the bytes read
  back are not the bytes written (a separator gains a space). Never hash a Json column's
  round-tripped value. ⚠ And an **invalid-JSON string in a Json column fails with an opaque 502 "A
  database error occurred"**, not a validation message - do not read that as a size limit.
- ⚠ **The column ceiling is a per-row storage budget, not a column count.** Measured boundary for
  **String** columns: **172 user columns succeed, 173 fails** (`1001 "A database error occurred
  during the schema operation."`); `Json` fails at 173 the same way; but **300 Integer and 300
  Boolean columns succeed**, while 1000 Integer fails. A wide table's real limit therefore depends on
  the column TYPES, and the error names neither the limit nor the cause.
- **No row-count ceiling met**: a single store was taken to **110,003 rows**. Batch inserts of
  5,000 / 10,000 / 20,000 / 25,000 rows in one call all succeeded (2.7 MB, ~150 s at 25k), and a
  3,000-row batch padded to 3.2 MB succeeded in 1.8 s - so **cost tracks ROW COUNT, not payload
  bytes**. ⚠ One 25,000-row call failed fast with `1001 "Could not add rows to the data store."` and
  the identical call **succeeded twice on retry**: that was a transient, not a ceiling. A single
  failing sample does not establish a limit - re-run before recording one.


## `Call Subprocess` cannot receive a File variable (2026-09-03)

Attempting to pass a File-typed variable into a subprocess fails at run time, in the calling
flow, with the target's variable named:

```
Error generating fileId for variable ImportLedgerFile:
   Error parsing Infinity value. Path '', line 1, position 1..
   (and, from a re-materialised file) Unexpected character encountered while parsing value: L.
```

Tried and failed, both ways:

1. the caller's own uploaded File passed straight through;
2. the file **re-materialised inside the calling flow** (`File To Base64` → `Base64 To File`)
   so the object was created in that flow's own context - same failure, different parse
   position, so it is not about where the file came from.

The engine appears to JSON-parse the mapped value while staging a new `fileId` for the target,
and a `FileDataModel` value does not survive that. Non-file inputs map fine.

**Consequences.**

- A "thin wrapper flow that prepares inputs and calls the real engine as a subprocess" does
  **not** work when any of those inputs is a file. That is the natural shape for hiding
  configuration from an end user, and it is unavailable.
- You cannot drop the file inputs from the map to work around it: `process-edit` refuses the
  save with designer errors, because a subprocess call must map every REQUIRED input of its
  target.
- **`Call Subprocess` appears in none of the process packs shipped so far**, so there is no
  prior art either contradicting this or to lean on. Treat subprocess composition as
  unproven ground generally, not just for files.

**What to do instead** when an input must be supplied without the user providing it: change the
consuming flow so the value is optional and defaulted in place (a Decisional that branches
around the native encode, since a native File action rejects null - see
`PROCESIO-NODE-CODE-NOTES.md` §6), rather than composing two flows.

## Multi-tenancy on one master: measured behaviour (2026-09-16)

Measured on a Business (processing-time) master with a pack of throwaway entities (process
with a Node + a Call API through a named REST credential, a CPU-burn process, data model,
document, webhook, private draft form, disabled schedule) exported from one sub-workspace
and imported over the API into two empty sibling sub-workspaces. Everything was deleted
afterwards. Read these as rules about the platform, not about that pack.

### What an API import carries, and what it leaves behind

| entity | after `import` into a sibling sub-workspace |
|---|---|
| processes | land with the **same ids**, active and valid; `createdOn` is the import time |
| data models, documents | land with the same ids |
| form | lands with the same id; **`isPrivate`, draft status and disabled state survive** |
| credential (named in the export, secrets off) | lands with the same id and its **non-secret properties** (URL, option GUIDs); each workspace then holds an **independent** copy |
| webhook **entity** | ⚠ **NOT imported** (the manager's webhook flag is hard-coded off) - `GET` in the target answers 400 / statusCode 502 target `webhook` |
| webhook **binding** inside the flow | ⚠ **arrives anyway**, pointing at the SOURCE workspace's webhook id |
| schedule | ⚠ **not in the pack at all** (no section) - recreate per workspace |

⚠ **The dangling binding does not cross tenants.** Firing the source webhook id through the
anonymous `api/Webhooks/launch/{id}` ran only the source workspace's bound process; the
imported copies that carried the same binding did not start. A target needs its own webhook
(new id, new address) created and bound before its copy can be triggered.

### A credential id resolves inside the executing workspace

With the same credential id present in three workspaces and a different URL edited into each
copy, each workspace's run of the same process id called its own URL (verified through an
echo endpoint). Per-tenant configuration therefore lives in the tenant's credential copy, and
the process definition can stay identical.

### Re-importing an updated pack: what `overrideData` really does

| import | measured result |
|---|---|
| `overrideData=true`, credentials included | process updated **in place** (same id, `createdOn` kept, `updatedOn` bumped, run history kept) - ⚠⚠ **and the tenant's edited credential is RESET to the pack's value** |
| `overrideData=false` | ⚠ **200 and nothing changes** - existing entities are skipped silently, no duplicates, no warning |
| `overrideData=true` + `--no-credentials` | process updated in place **and the tenant's credential is preserved** |

**Rule:** ship updates to existing tenants with override on and every tenant-owned entity type
excluded (at least `--no-credentials`), then verify by reading `updatedOn` and content in each
tenant. Never judge an import by its 200: an override-off import "succeeds" while doing nothing.

### No version field, but each run keeps the definition it executed

Neither a process nor an instance carries a version number. The instance status body does
carry a snapshot of the action parameters as executed (a marker string changed between two
imports appeared in the older run's snapshot and not the newer one's). To tell which build a
tenant ran, compare that snapshot or stamp a build marker into an output; to tell copies apart,
only `workspaceId` and `updatedOn` differ.

### Workspace scoping of ids, instances, credentials and files

With one id present in several workspaces, every read answered from the workspace in the
header, and a delete removed only that workspace's copy. Crossed reads, each with a passing
same-workspace control:

| read | crossed answer |
|---|---|
| process that exists only in another workspace | 400, statusCode 501 "User is not authorized for the requested resource." |
| instance status of another workspace's run (same template id) | 400, statusCode 450 "Database requested information not found." |
| credential that exists only in another workspace | 400, statusCode 450 |
| `GET /api/File/download` of another workspace's run file (owner with the other header, or a key minted in the other workspace) | 400 wrapping "403 (Forbidden)" |
| same file through `[AllowAnonymous]` `GET /api/FormProcess/download`, no auth | 400 (all headers) / 400 statusCode 502 (path only) - refused for a process-run file; a public-form run file was NOT tested |
| a workspace API key with another workspace's header | 403 `Unauthorized` (projects, sub-workspace list, usage, subscriptions) |

⚠ **But `GET /api/Workspaces` with a workspace-scoped key lists every workspace the key's
OWNER can see** - names, ids and the master. A key minted by a master owner and handed to a
tenant discloses the names of every sibling tenant, even though it can read none of them.

⚠ **Tenant-visible metadata carries the master's name.** The form template body's
`workspaceName` (and an instance's) reads `<master workspace name>/<sub-workspace name>`.

### Capacity and consumption are pooled at the master

- A burst of nine 10-second CPU-bound runs queued **identically** whether all nine were in one
  sub-workspace or three were in each of three: seven started at once, the other two were
  released **one at a time** (waits of about 10 s and 20 s). The ceiling is shared across the
  sub-workspaces; a sub-workspace does not get its own pool, and one tenant's burst delays the
  others. Whether the ceiling is the master's or the cluster's was not established.
- `GET /api/Resources/used` in a sub-workspace shows that sub-workspace's `consumed`, the pool's
  `masterConsumed`, and the **master's** limit - there is no per-sub-workspace limit field.
- `GET /api/Resources/used/subWorkspaces` at **master** scope returns one row per sub-workspace
  (`timeConsumed` as a string of ms, removed sub-workspaces included) and the rows sum
  **exactly** to the master's `consumed`; at sub-workspace scope it returns `[]`; with a
  workspace API key at master scope, 403.
- ⚠ **Both usage endpoints behave as MONTH buckets, not as date windows.** A window of one
  day, of the last hour, or of the whole month to date all returned the same month-to-date
  figures; a window of a past month returned that month's totals; a window spanning several
  months (January to August) returned **0 everywhere**. Query one calendar month at a time.
- `GET /api/Subscriptions` returns the plan row on the master and `[]` on a sub-workspace.
- `GET /api/analytics/executionEnvironment/topProcesses` returned `[]` at both scopes despite
  consumption in the window; `…/concurrency` with the documented headers answered 400 /
  statusCode 502 target `workspaceId`.

### Deleting a process does not delete its run files

After the owning process was deleted, a run's uploaded file was still downloadable.
`DELETE /api/Projects/instances/{id}/dataRetention?flowTemplateId=<process>` answered 200
"Delete process instance data complete." and the file then refused from both the live and the
archived store; the instance row itself remains. Tenant off-boarding and erasure need that
per-instance purge (or a retention setting in force beforehand), not just entity deletion.

### A PROCESIO-published app tile appears in every workspace

`GET /api/FormApplication/all` in every workspace checked returned one tile with
`isProcesio: true`, owned by a PROCESIO workspace, described as importing pre-configured
processes. `GET /api/FormApplication/{id}` for it answered 500 NRE. It is a vendor distribution
surface that copies by import; nothing observed lets a workspace owner publish such a tile.


## Repointing an event-driven flow, and renaming a duplicate (variable-set-default / process-rename)

Two surgical actions on the same safe pipeline as node-set-param (fetch flow -> patch in place ->
BE validate + designer flow-lint -> PUT; --dry-run stops before the PUT, an invalid flow is never
written). Both live in handlers/nodeparams.py with pure logic in flowmodel/nodeparam.py.

- **A flow that drives an external resource keeps the resource id in a PROCESS (type 20) variable's
  `defaultValue`, not in a node parameter.** The node that consumes it references it as a `<%N%>`
  placeholder, so the literal id appears ONLY on the variable, and none of the node-* tools reach it
  (they sweep node params/settings). Changing which resource the flow acts on - a calendar event id,
  a folder, a base url - is therefore a variable-default edit: `variable-set-default --variable X
  --value ...` (`--json` for a non-string default). On a PROCESS (20) variable that is a free
  edit. On an INPUT/OUTPUT variable it is gated behind `--allow-contract-change`: the signature
  is unchanged, but the default is what a run uses when the caller supplies NOTHING, so moving
  it changes behaviour for every caller that omits the field. `--clear` removes a default and is
  gated the same way. (Both readings were argued independently - 'a default is only a fallback'
  vs 'a fallback IS the behaviour when the caller is silent'; the gated one shipped, and the
  ungated edit stays one flag away.) There is no desired-state rebuild involved, which
  matters because a full process-edit rebuild risks corrupting structured settings (decisional-case,
  extract/map params, a Call API body) the config round-trip does not preserve.

- **`duplicate-process` lands the copy DEACTIVATED** (`active=false`), whatever the source was. An
  inactive process RUNS NOTHING - a form or webhook trigger fires into the void, validate is clean,
  and the workspace list is the only place the state shows - so a "duplicated to reuse" copy is a
  silent no-op until `process-toggle-activation --id <copy> --state true` turns it on. `save_flow`
  (the surgical-edit gate) preserves `active` faithfully, so editing the copy never fixes it. The
  duplicate-process result now carries `active`/`status` and a note when it is off; always activate
  and confirm `active=true` in list-processes before calling a duplicated flow done.

- **`duplicate-process` and `form-duplicate` land as '... (Copy)'.** The DTO PUT path has no
  title-rename, so `process-rename --title ...` sets the flow title through the same gate. Safe by
  construction: the title is cosmetic, everything wires by id (same reasoning as rename-actions).

- **When a form triggers a process, the RUN_PROCESS inputMap's right-side value path is rooted at the
  form's `dataModel.id`, not the form template id.** A duplicated form inherits the SOURCE form's
  dataModel id, so the path root can differ from the new form's own id (and can even look like an
  unrelated form's id). Never hand-build that path: pass field NAMES to form-set-element-event and
  let it resolve against the live form (left = process variable name/id, right = form field name).

- **A reusable event flow hardcodes the whole event in its Call API PATCH body** (summary, start/end,
  location, description, attendees=`<%N%>`), so every run REWRITES those fields on the event. When
  repointing to a new event, rewrite that body too (node-replace-text on the exact literals), or the
  first run reverts the event to the old details. The body's date carried an explicit +00:00 offset
  next to `timeZone: Europe/Bucharest`; Google uses the absolute instant, so convert local->UTC (or
  write the local offset) when moving the date.
- **A NAMED token like `<%firstName%>` typed into an email body is NOT a variable** - it renders
  verbatim. PROCESIO substitutes only POSITIONAL `<%N%>`, and only when the SAME parameter's
  `variable[]` binds index N to a variable id (`{id:N, variableId, attribute}`). Each parameter has
  its own `<%N%>` namespace (the Send Email `To` and `Body` params both start at `<%0%>`
  independently). `node-set-param` guards the placeholder set but never writes `variable[]`;
  `node-bind-var --property Body --find "<%firstName%>" --replace "<%0%>" --bind "0=firstName"` turns
  the literal into a bound placeholder in one write (value edit + `variable[]` + designer-layer
  regenerate + validate + PUT). The value's placeholder set must equal the bound index set.
- **A reusable event flow has TWO email surfaces to adapt, not one:** the confirmation "Send Email"
  INSIDE the registration flow (fires per sign-up) AND the standalone reminder flow. Adapting only
  the reminder leaves registrants getting the old event's confirmation. Both carry the full HTML body.
- **Send Email delivers via the workspace SMTP credential (here a SendGrid cred), instance status 50
  = finished.** A finished instance means the mail was handed to SendGrid, NOT that it reached the
  recipient's inbox: internal same-domain delivery lands in INBOX, but an external consumer mailbox
  (a personal Gmail) can spam-filter a SendGrid message whose From is an unverified/loosely-aligned
  domain sender. Prove delivery by reading a mailbox you control (send a test to it and check the
  labelIds for INBOX vs SPAM); non-receipt at an external address is a sender-reputation/SPF-DKIM
  matter, not a process bug.


## ⚠ Surgical live edits: placeholder quoting, layer counts, decisional retargeting (measured 2026-09-20)

Four things a surgical writer must know, each learned from a node that validated clean and then
misbehaved at runtime - the validator does not catch any of them.

- **A Node's `<%N%>` placeholder is substituted RAW.** A string variable must be quoted in the JS
  (`` var t = String(`<%1%>` || ''); ``); a Json / list / number variable is injected as a literal and
  must NOT be quoted. An unquoted string placeholder becomes a syntax error at runtime, the Node
  reports it only through its Error output, and every downstream consumer of the Node's output sees
  the OLD value - the flow "works" and the change silently never lands. Check every new Node body
  against this before the PUT.
- **`node-replace-text --expect N` counts both layers.** A literal that occurs once in a node's
  runtime parameter also occurs once in the mirrored designer setting, so a single logical occurrence
  is `--expect 2`. A count that comes back as exactly twice what you expected is not a duplicate in
  the text; it is the mirror.
- **`node-delete` heals ports, not decisional targets.** When the deleted node was a decisional's
  branch target, the branch keeps pointing at the dead id in BOTH layers (runtime `actionid`, designer
  `target`) - retarget them by hand in the same PUT, or the branch dead-ends.
- **A Trigger Subprocess input map can pass a GUID-typed parent variable into a string subprocess
  input** (session id -> string) - validate accepts it and the runtime coerces. The reverse (string into
  GUID) is the one to test on a duplicate first.

Related: the `isValid` stamp is the writer's job ([`isValid` section above](#-isvalid-is-a-field-the-caller-sets-not-one-the-platform-computes));
a flow whose only FE error is a pre-existing designer quirk (a disabled pass-through node before Stop reads
as UNCONNECTED) can be re-stamped valid after the edit rather than left marked broken.

## `Call API` with REST credentials, binary downloads, Decisional port rules (measured 2026-09-21)

- **A `Call API` bound to a REST credential appends its `Endpoint` to the credential's base URL**; a query string in
  the endpoint passes through (since Process-Execution v3.2.0 an absolute endpoint on the base URL's own origin is
  sent as written and one on another origin is refused: see "Call API - absolute URLs" above). One credential reaches ONE host, so a flow that must call two hosts with the same
  secret (an API that answers with a download URL on another domain is the usual case) needs one credential per host.
  A `Call API` with no credential accepts an absolute URL in `Endpoint` but then needs its auth header inline, which
  is how secrets end up in node parameters.
- **Copy a secret credential-to-credential IN PROCESS, never through a file.** `GET /api/Credentials/{id}` returns
  property values in clear: read `Value` into a variable, build the new config through
  `tools/procesio/dto/credential/builder.py` (`prepare_ctx` probes `/test` and stores the result as validated) and
  `POST /api/Credentials`. The secret never touches a file, argv or stdout.
- **`Response File` (`...0008`) is a real File output** (FileModel `10c6ac59-...-121212121219`) and `File To
  Base64` (`File` -> `Base64 Content`) turns it into a string; that pair is the whole "download binary into a string
  variable" recipe.
- **A cloned Trigger Subprocess carries the SOURCE flow's instance-id output variable** (`...4f7d3be111e9`); rebind
  it to a variable of the target flow or BE validation fails with `Variable added in parameters was not found`.
- **One port per TARGET on a Decisional**: two cases that route to the same node share ONE outgoing port; a second
  port to the same destination is `Duplicate connection port`. The same rule forbids a normal port and an error
  port from one node to the same Join.
- **`Call API` Time Out minimum is 60 s** (validation `LIMIT_RANGE [60, 3600]`).
- **Adding optional attributes to a live webhook input model is safe.** `datatype-add-attribute` on the model the
  webhook maps its payload to; a payload without the field lands `null`, a payload with extra unknown fields is
  ignored. Verified by launching the webhook before and after with and without the new fields.
- **`process-create` traps closed in the builder (2026-09-21):** `Verb` words are resolved to the platform guids and
  a missing `Request Parameters` is seeded empty (`_ensure_call_api_properties`); a Node or Decisional that two
  branches converge on still needs an explicit `Join` in the config (`Action has too many input ports`).

## ⚠ Surgical live edits, part 2: single-inbound decisionals, error ports, failure-path defaults (measured 2026-09-20)

- **A Decisional accepts ONE inbound edge.** Adding a second path into an existing decisional fails FE
  validation with `Action has too many input ports`; route both paths through a Join first. A Node
  takes ONE inbound too (BE 383 `Action has too many input ports.`, measured 2026-11), and an action's normal and
  error ports cannot both go to the same action (`Duplicate connection port!`). So when an action and its error path
  must meet at a script: normal port to a Join, error port to a second Join, second Join to the first, first Join to
  the script. Another action's error port can go straight to the first Join. A Call Subprocess target was seen
  without this limit, but a Join before it costs nothing and keeps the layout readable.
- **An error port is three things, not one:** the port (`type: 1`, `data: {"isDefault": "error"}`), the node's
  `variableErrorId`, and that variable being `isError: true` of the error datatype
  (`10c6ac59-3929-49e6-99dc-121212121220`). A plain string variable there validates and never fires. A Node
  action's own **Error output**, by contrast, is a plain string variable (the JS exception text) and a JS error
  never travels the error port - it lands in that output and the flow continues with the Node's OLD value.
- **A subprocess that ends on a failure branch returns each output variable's DEFAULT.** Give a Json output
  an empty-template default (`{"emails":[],"phones":[],...}`), or every `Extract Objects` in the parent dies
  with `The input is not a valid JSON/JArray` on the null - the honest "not found" line never reaches the user
  because the parent crashed two nodes later.
- **A Map Data literal row with a single space is REQUIRED-invalid;** an empty literal is fine.
- **Reading a live instance:** `GET /api/Projects/instances/{iid}/status?flowTemplateId=<flow>&getVariables=true&getActions=true`
  (no project id in the path). `GET /api/Projects/{flow}/history` lists webhook/trigger instances only, lags
  several minutes, and does NOT list synchronous `/run` instances - keep the `/run` response if you need their
  variables. The `/run` response of a flow with no output variables carries no `variable` block at all.

### ✔ PROCESIO Call API -> Meta WhatsApp Cloud API works (2026-09-21)
Live-proven from a builder-created process: Call API node with credential=REST API
(API-key-as-header, `Authorization: Bearer <token>`), `Verb`=POST GUID, `Endpoint`=
`/v22.0/{phone_number_id}/messages`, `Request Parameters` body type=RAW json
(`body.value.RAW.value` = the JSON string `{"messaging_product":"whatsapp","to":...,
"type":"template","template":{"name":"hello_world","language":{"code":"en_US"}}}`),
Content-Type: application/json header. run-process --synchronous -> status 50,
Response Status=200, Response Body carries Meta's `wamid`+`accepted`. A Meta TEST number
sends ONLY to pre-verified recipients and the FIRST business-initiated message MUST be an
approved template (no 24h window yet).
- **Language belongs to the TURN, not to the LLM's prose.** A subprocess that words a reply must receive the
  turn's language as an INPUT (the router's detected value); inferring it from label regexes on another model's
  output defaults to one language the moment that output is a one-liner, and an empty `language` field in a
  contract is the normal value, never a signal.
- **Prompt builders and provider caching:** OpenAI's automatic prompt cache needs a byte-identical prefix of
  >= 1024 tokens. A builder that interpolates per-turn data (sessions, history, a language hint) at the TOP of the
  system prompt makes every turn a cache miss; put the static rules first and the per-turn blocks last (before
  the closing instruction). Wording unchanged, order only - verify with a line-multiset diff before the PUT.

## ⚠ Auditing a workspace: three traps on the read path (measured 2026-09-21)

- **`GET /api/Credentials/{id}` returns secrets in plaintext.** A DB / SMTP / FTP credential
  comes back as a list of `properties[]`, and the password field is an ordinary
  `{"label": "Password", "type": "password", "value": "<plaintext>"}` - the key is `value`,
  not `password`. A redaction filter keyed on field NAMES (`pass`, `secret`, `token`) walks
  right past it. Redact by the property's `type == "password"` (and its `label`), never by
  the JSON key, and never print a whole credential DTO. To reuse a DB credential for a
  direct connection, read the property in code straight into the credential store
  (`creds.set_secret`) without echoing it.
- **A process DTO can exceed the runner's 8 MB protocol line.** A flow that embeds a
  document template (Generate Document with a .docx inside) is ~10 MB of JSON; through
  `scripts/run-tool.py` the call fails with `runner_lost … protocol line exceeds 8388608
  bytes` even though the API answered 200. For such a flow, fetch in-process
  (`tools.procesio.auth.auth_headers(...)` + `requests`) or through `export`.
- **`run-tool.py` reads stdin.** In a shell `while read id; do run-tool … ; done < ids.txt`
  loop, the first call swallows the rest of the id list and the loop runs once. Iterate
  with `for id in $(cat ids.txt)` or redirect each call `</dev/null`.

Offline audit path that works: `request GET /api/Projects/<id>` per process +
`form-get` / `form-get-code` per form into a folder, then `flow-digest --in <dir> --out …
--names names.json` and `form-digest --in <forms> --processes <dir> --out …` - readable
Markdown with variables, SQL, scripts and the form↔process maps resolved to names.

## A resource delete can outlive the client timeout and still succeed

Deleting a process that has accumulated a large run history takes longer server-side than the
client's 60-second read timeout, so the call returns
`HTTPSConnectionPool(...): Read timed out` while the delete goes on to complete. Retrying then
returns the same timeout, which reads like a permanent failure and is not one.

**Never conclude a delete failed from the transport error: LIST the resource and look.** The same
applies to any long-running write here. Deletes of credentials and Data Stores, which carry no
instance history, return promptly - it is the history that costs the time.

## Put an explicit `name` on every action in a config

**A config CAN name its actions**: the builder reads `name` on an action spec and an explicit
name always wins (`dto/process/builder.py`, `explicit = a.get("name")`). When it is absent,
`dto/process/naming.py` DERIVES a label from literal config; it deliberately returns None when a
parameter is bound to a variable or a template, because it will not guess, and the action then
falls back to its generic template label. Most real nodes bind variables, so most unnamed actions
land as `Query Store`, `Node`, `Call API` - a canvas of a dozen identical boxes.

**Renaming post-hoc does not survive, and it costs the layout too.** `rename-actions` fixes the
labels on a live flow, but the next desired-state edit rebuilds from the config and the labels go
back to the template. The same edit ALSO loses the canvas positions, because position
preservation matches the live action against the name the config WOULD produce
(`_edit_ctx`): once the live label is "Seed the timezones" and the config still yields
"Query Store", the match fails and the node is re-placed. One cause, both symptoms.

So: **name the action in the config**, and treat `rename-actions` as a repair for flows you do
not own the config for, not as the way to name your own.

Names worth giving: what the statement does to which store ("Read the settings", "Stamp the
meeting as notified"), what an endpoint is for ("List the Google calendars"), what a script
produces ("Build the meeting type options"). Avoid two identical labels in one process - a
duplicate label is worse than a generic one, because the canvas can no longer be talked about.

*(Corrected 2026-09-27: an earlier version of this note claimed a config could not carry action
names at all. It can, and the claim cost a workspace its labels and its layout when configs were
re-applied after a rename.)*
## Transport import PRESERVES resource ids across workspaces (measured 2026-09-22)

Importing a `.procesio` bundle into a **different** workspace does not mint new
ids. A data store exported from workspace A and imported into workspace B keeps
its original GUID, and so does a process. After the import the same id exists in
both workspaces.

That is convenient and it is a trap:

- **A rebind that only remaps store ids does nothing**, because the ids are
  already identical on both sides. It looks like it worked.
- **What actually routes the call is the `workspaceid` HTTP header.** A `Call API`
  action against a data store carries the store id in the URL and the workspace
  in a header:

  ```
  Parameters[2].Value                     /api/DataStore/<storeId>/rows/filter?...
  Parameters[3].Value.headers[n]          {"key": "workspaceid", "value": "<workspaceId>"}
  ```

- So a process imported into workspace B, **without** rewriting that header,
  reads workspace A's data. A copy deployed for testing silently reads
  production. Nothing errors: the id resolves, the header is valid, the rows
  come back.

⚠ The header appears **twice** per action - once in `Parameters` (runtime) and
once mirrored under `CustomData.configuration[].settings[].value[]` (the designer
layer). Rewriting only the first leaves the designer disagreeing with the
runtime, which survives a save and reappears on the next edit.

**So when moving a process between workspaces, the thing to re-point is the
workspace header, not the resource ids.** Verify by exporting the target
afterwards and reading the header back - the import response is an empty body and
proves nothing.

Related: a data-store export through Transport carries **schema only, no rows**
(measured: a 49-row store exported as 7,404 bytes of column definitions). Rows
move separately via `datastore-export-start` -> `datastore-export-download` ->
`datastore-import-start`, and the import job reports a jobId rather than a row
count, so confirm by counting rows on the target.

## Data-store access control is per WORKSPACE, never per store (measured 2026-09-22)

Permissions are granted as `<entity type> -> <role>`, and the data-store entities
are **types**, not instances:

```
Data Store Schema    DataStoreSchema
Data Store Rows      DataStoreRows
```

So a key holding `Data Store Rows: Write` in a workspace can write **every store
in that workspace**. There is no per-store grant to make, and
`datastore-list-restricted` does not help: it means "the stores this caller is
restricted to" in the sense of *its workspace*, and it returns all of them (a key
scoped to a 4-store workspace lists all 4).

Measured on two keys in separate workspaces:

```
key A -> its own workspace, store it owns        READ OK
key A -> workspace B, a store there              DENIED 403
key B -> workspace A, a store there              DENIED 403
one key -> both stores co-located in ONE space   READ OK, both
```

⚠ **The consequence for design: if two datasets must be writable by different
identities, they must live in different WORKSPACES.** Co-locating them and
issuing two keys does not separate them - both keys carry the workspace-wide
role. A topology that relies on "this service cannot write that store" is only
enforced by the workspace boundary.

Least privilege *within* a workspace is still available across entity types
(a key can hold `Data Store Rows: Write` with `Data Store Schema: None`, so it
can write rows but not alter schemas) - just not between two stores of the same
type.

## Importing `tools.procesio.main` as a library is safe; the venv re-exec runs only for the program

`tools/procesio/main.py` and `agents/procesio/main.py` run themselves again under the framework
`.venv` when another interpreter started them. That step runs only when the file is the program
(`__name__ == "__main__"`). An import never starts a process and never ends the one that imports,
so `from tools.procesio.main import dispatch` works under any interpreter that has the
dependencies, and `main.dispatch(action, argv, client_builder=...)` is the in-process entry point.

A host that runs the file as the program under an interpreter it chose itself (a container image
with its own environment, for example) sets `AAT_NO_VENV_REEXEC=1`. The file then runs where it
was started.

**Why the step must sit behind that condition.** At module level it runs on import, with the
arguments of the importing script:

| the caller's arguments | what happens |
|---|---|
| some | the child reports `unknown action: <the first argument>` and exits non-zero |
| none | the child prints the action list to stderr and exits **0**: the caller looks as if it succeeded and did nothing |

The general form: **a module whose import has a side effect on the process cannot be imported
defensively.** A preamble that may `sys.exit`, start a process or change global state belongs
behind `__name__ == "__main__"` or behind a function the caller invokes.

Other tools in this framework still carry the preamble at module level. Before you import one as a
library, check its `main.py`. If the preamble is unconditional, either give it the same condition
or check the interpreter before the import: after the import there is no process left to check in.

## A host can confine a call's files to one folder (`AAT_FILE_ROOT`)

When `AAT_FILE_ROOT` is unset, an action reads and writes wherever the caller points it. When a
host sets it to a folder, every path the caller names must resolve inside that folder
(`tools/_lib/fileroot.py`):

| the caller gives | what happens |
|---|---|
| a relative path | it is taken from the root, not from the current directory |
| an absolute path | accepted only inside the root |
| `..` | followed, and refused when it leaves the root |
| a symbolic link or a junction | followed, and refused when it leads out of the root |

A refusal is the error `path_outside_root` (exit code 2). Its message and details repeat what the
caller wrote and say nothing about where the path led. A file the result names is named relative
to the root, with forward slashes.

The rule covers every way a caller names a file:

- **A path argument** (`--file`, `--out`, `--config-file`, ...) is declared with
  `type=fileroot.arg`, so the handler receives a path that is already inside the root.
  `NAME=PATH` arguments use `fileroot.keyed_arg`. Arguments where `-` means standard input use
  `fileroot.arg_or_stdin`.
- **`@path` in a JSON argument** goes through the shared loader `client.parse_json_arg`.
- **An argument that is a path or something else** (a process id, raw JSON) is resolved in its
  handler, at the point where the value is treated as a path. Under a root, a value that starts
  with `{` or `[` is raw JSON and is never tried as a path.
- **A path the handler builds from something the caller wrote**: a script named inside a plan
  file, a file named in a dump's index, a file name the server sends for a download.
- **A default place**: an export without `--output`, a download without `--out` and the usage
  guide without `--out` land in the root, not in the current directory or the tool folder.

**When you add an argument that is a path, give it one of the three types.** The test
`tools/procesio/tests/test_file_root.py` fails for an argument whose name looks like a path and
that is neither typed, nor resolved in its handler and listed there, nor listed as not a path with
a reason. The same file tries every typed argument with an absolute path, `..`, a link that leads
out and a valid relative path.

**What the root does not cover.** Files the tool reads as part of itself (package data), and the
state it keeps for itself: the user-data folder (`AAT_USERDATA_DIR`) and the edit-lock files in
the temp folder. No caller names those, so a host places them itself. The check is made when the
path is resolved, so the root must be a folder that only the call writes to: something that swaps
a link between the check and the use is not caught. On Windows, a reserved device name (`NUL`,
`CON`, `COM1`, ...) is refused in any folder, because Windows opens the device, not a file.

## A save can be refused by a limit the action's own metadata says is legal

`POST /api/Projects/validate` runs before every `process-edit`,
`variable-set-default`, `node-set-param` and the other surgical writers. It can
enforce a range that **disagrees with the range the action declares about
itself**. Seen on the `Timeout` parameter of the JavaScript action:

| source | allowed range |
|---|---|
| the parameter's own `limits` in the flow, and its designer tooltip | `{"min": 60, "max": 300}` |
| the validator, at save time | `[10, 180]` |

A process carrying `Timeout: 300` is therefore legal by the designer contract
and unsaveable by the validator. Every surgical write to it is refused - **and
the process keeps running**, because it was created by a route that does not run
this validator.

⚠ **The consequence is not "one parameter is annoying".** A single
out-of-range value anywhere in the flow blocks *every* subsequent surgical edit
to that process, including edits to unrelated variables and nodes. The error
names the parameter, not the node, and is repeated once per offending node, so
six identical lines mean six nodes rather than six problems.

**Routes out, in order of preference:**

1. `import` (`POST /api/Transport/import`) does **not** run this validator, so
   it deploys a bundle the surgical writers would refuse. This is the route to
   use when the out-of-range value is deliberate - a model-inference call that
   genuinely needs longer than the validator's ceiling.
2. Bring the value inside the validator's range, **only** when the shorter limit
   is actually acceptable at runtime. Lowering a timeout to satisfy a save is a
   runtime behaviour change dressed as a formality.

⚠ **`import` returns an EMPTY body on success** (`{"imported": true, "result":
{"raw_text": ""}}`), so it carries no evidence of what it did. Re-export and
compare; never treat `imported: true` as proof.

## ⚠ `changed` is the intent, `put` is the outcome

The surgical writers return both, and they answer different questions:

```json
{"changed": true, "isValid": false, "put": false, "errors": [...]}
```

`changed: true` means *the value you passed differs from the stored one*. It is
computed before the write is attempted and stays `true` on a refused save.
`put` is whether the PUT was actually sent. A write refused by validation
reports exactly the above - a truthful record that reads, at a glance, like
success.

**Check `put`, then re-read the resource.** The tool reports the refusal
honestly; reading `changed` and stopping is how a refused write gets recorded as
a deployment. The generalisation beyond this API: **when a result carries both
a field describing what was requested and a field describing what happened, the
one that looks like a success flag is usually the former.**

## Variable substitution into a script is LITERAL, and a json variable IS the escaping mechanism (2026-09-23)

A `Node`'s Code, a `Map Data` row's `source.value` and a `Call API` body are all
templates carrying `<%N%>` placeholders, and the engine substitutes the
variable's value into them **as raw text, unquoted, for every data type**. There
is no escaping step.

So a TEXT variable holding free-form user input cannot be read by a script:

```js
var t = <%0%>;            // value "Contact Ion Popescu" -> var t = Contact Ion Popescu;
```

fails with `Unexpected identifier 'Ion'`. A text variable is only safe in a
script when its values are themselves valid JS literals - which is why
`String(<%3%>) !== 'false'` works for a flag holding `true`/`false` and would
break the moment that variable held a word.

⚠ **The run still reports `status: 50` and `error: []`.** The node writes its
exception into its error-port variable and the flow carries on, so a broken
script looks exactly like a clean run from the outside. Assert on an OUTPUT
value, never on the status.

**The working pattern, and why it is the pattern.** Declare the input as
**json** and pass an OBJECT. The engine serialises it to JSON text, and JSON
text pasted into a script is a valid object literal with the string contents
already escaped:

```js
var t = [<%0%>][0];       // value {"v":"Contact \"Ion\"…"} -> a valid JS object
```

The json wrapper is not a convention or a quirk - it is the only escaping
mechanism available. The caller doing the serialising (an SDK, `json.dumps`,
`JSON.stringify`) is what makes the text safe.

⚠ **Substitution is SINGLE-PASS.** Text containing `<%0%>` or `<%99%>` arrives
as literal characters and is not expanded, so a value cannot reach a second
substitution and read another variable. Measured across nine hostile inputs
(quotes, newlines, backslashes, `}; var x = 1; {`, `][0]`, placeholder text,
astral-plane emoji, RTL). Worth re-measuring after an engine upgrade, because
the whole safety of passing untrusted text rests on it.

### Consequence: a form field cannot feed a json-typed process input

A form control produces a plain string. Mapping it to a json process variable
passes that string raw, and every downstream script breaks. On-platform
construction of the object is not available either - each route was tried:

| route | why it does not work |
|---|---|
| a `Node` that builds the object | reads the text variable → literal substitution → breaks |
| `Map Data` | its `source.value` is a string template with the same substitution |
| `Call Subprocess` input row | the parent side must be a PLAIN VARIABLE; a structure or an attribute path lands a value the designer rejects |
| `Call API` body | the placeholder occupies a whole leaf, so it passes a value through but cannot compose one |

**What works: serialise in the browser.** A `RUN_JAVASCRIPT` step placed first
in the control's own click chain writes `JSON.stringify(payload)` into a hidden
field, and the `RUN_PROCESS` step maps that field to the json input. The
browser's `JSON.stringify` is real serialisation, so what the platform then
pastes is always valid. Anything the page asserts in that payload (a tenant or
account id) is CLIENT-SUPPLIED and must be treated as such.

⚠ **A structured `source.value` on a subprocess row also diverges the two
layers.** The designer row is derived from the FIRST entry of the row's inline
`variable` array, so a hand-built structure shows in the designer as a plain
variable mapping while the runtime sends something else - and the next person
who opens the designer and saves silently reverts it. Runtime and designer
layers that disagree are worse than a missing feature, because the divergence
is invisible until a save destroys it.

### ✔ A PROCESIO webhook CAN serve a Meta-style verification callback (2026-09-27, corrects an earlier claim)
Meta (WhatsApp/Facebook) webhook setup GET-verifies the callback: it must return HTTP 200
with the body = the raw `hub.challenge`. A PROCESIO webhook DOES this via the designer's
**"Handshake response body"** on the webhook (Create/Edit Webhook -> Configure Response(s)):
- Response configuration method = **JSONPath**
- JSONPath input = **request.params** (PROCESIO exposes the query as an object; note it
  materialises each param BOTH dotted and underscored: `hub.challenge` AND `hub_challenge`,
  each a one-element array)
- JSONPath expression = **`$['hub.challenge'][0]`** (the `[0]` unwraps the array so the body
  is the bare challenge, not `["..."]`; `$.hub_challenge[0]` also works)
- Response status code = 200
The webhook must be SAVED for the endpoint to answer (an unsaved/creating webhook's launch
URL just hangs -> Meta times out -> "callback URL or verify token couldn't be validated").
This is a SYNCHRONOUS designer-only feature; it is NOT the async `customResponse`/launch path
(that returns an empty 200 and cannot echo the challenge). So NO external bridge/Azure Function
is needed for Meta inbound - keep it pure-PROCESIO. (An earlier note here wrongly concluded a
bridge was required; that was a procedure error - the webhook was unsaved when tested.) Real
inbound events still only flow after the Meta app is PUBLISHED + business-verified.

### Builder: webhook-triggered process + Node-built request body (2026-09-27)
Two gotchas building a webhook->parse->Call API chain via the process builder:
- **Node's timeout property is `Timeout`** (no space); **Call API's is `Time Out`** (with a
  space). Passing `Time Out` to a Node action fails validation ("no property 'Time Out';
  known: Code, Error, List Result, Single Result, Stdout, Timeout").
- **Testing a webhook process with `run-process --synchronous --payload`**: the payload maps
  to INPUT variables BY NAME, so to fill an input var `payload` you pass
  `--payload '{"payload": <event>}'`, NOT the bare event. A bare event leaves the model var
  empty; a Node then injects `<%0%>` as nothing -> `const P=;` -> "Unexpected token ';'".
- **Inject a Node-built request body into a Call API** with the `{template, vars}` param
  binding on `Request Parameters`: pass the whole body dict as `template` with `<%0%>` inside
  the form field (`{"key":"data","value":"<%0%>"}`) and `vars:["theVar"]`. The builder remaps
  `<%0%>` to a global index and binds the variable. This is the RPC pattern: a Node computes
  the full request `data` string (auth + params), the Call API just ships `data=<%it%>`.

### Webhook idempotency via a Data Store (dedup) - working pattern (2026-09-30)
To make a webhook-triggered flow idempotent against provider REDELIVERY (Meta and most
webhook sources retry on non-200/timeout), gate it on a Data Store keyed by the event id:
- Create the store with the id column as PRIMARY KEY (`datastore-create` REFUSES a table
  with no primary key: "At least one column must be marked as a primary key.").
- Flow: parse -> extract the event id -> **Data Store SelectRows** (`dsWhere:[{column, op:'equals',
  value:{var:eventId}}]`, bind `Result Rows` to a NON-LIST var) -> a Node returns
  `rows.length===0` as a boolean -> **Decisional** `[{name, to:insertNode, when:[{left:{var:isNew},
  op:'IS_TRUE'}]}, {to:join, default:true}]` -> new branch: **Data Store InsertRows**
  (`dsMap:{idColumn:{var:eventId}}`) then the real work, seen branch: straight to a **Join**;
  both branches -> Join -> Stop. Verified live: first event isNew=true+processed, a repeat of
  the same id isNew=false+skipped (no duplicate side effect).

### Meta WhatsApp inbound wiring: subscribe the APP to the WABA (2026-10-01)
Passing the webhook VERIFICATION handshake is NOT enough for inbound events to flow. Two
distinct subscriptions exist and BOTH are needed:
- **App-level** (`GET /{app_id}/subscriptions` with an app token `{app_id}|{app_secret}`):
  the `callback_url` + the subscribed `fields` (must include `messages`). Set in the app's
  Webhooks config. Shared by every WABA under the app.
- **WABA-level** (`POST /{WABA_id}/subscribed_apps`): the app must be subscribed to EACH WABA
  whose events it wants. Easy to miss - a freshly added production number sits in its own WABA,
  and until you subscribe the app there, its inbound messages never reach the callback (they go
  to Meta's default "WA DevX Webhook Events 1P App"). Verify with `GET /{WABA}/subscribed_apps`.
- **Templates are WABA-scoped**: a template approved in WABA A does not exist in WABA B -
  sending it from B fails `#132001 Template name does not exist in the translation`. Create the
  template in the sending number's WABA. API template creation can fail on a verified production
  WABA with `#2388339 "WhatsApp accounts cannot be used with this API."` - create it in WhatsApp
  Manager (UI) instead. `hello_world` (en_US) is auto-present in every WABA.
- A business-verified + PUBLISHED app is still required for REAL inbound delivery (a test number
  only delivers from its 5 verified recipients).

### ⚠ PROCESIO webhook handshake-response is NOT persistent - cannot reliably serve Meta inbound (2026-10-01, refines the earlier claim)
Measured against a live Meta WABA: a PROCESIO webhook handles POST events fine (a direct POST
to `/api/webhooks/launch/{id}` fires the bound process, verified end-to-end), BUT its GET
verification handshake does NOT persist. The designer's "Handshake response body" (JSONPath
`$['hub.challenge'][0]`) echoes the challenge only DURING the designer's active "Listen handshake"
window; afterwards the launch URL answers a GET with an EMPTY 200 (no challenge), regardless of
verify_token. Consequence: a one-time Meta verification can be passed by clicking Verify while the
designer is listening, but Meta periodically RE-verifies the callback and a WABA-level
`subscribed_apps` override verification does too - both FAIL (`#2200 Callback verification failed...
Connection timed out` / empty body), so Meta stops/never starts delivering real inbound even though
the app shows subscribed and messages are Delivered to the number. => For RELIABLE Meta inbound a
PROCESIO webhook is NOT sufficient on its own: either PROCESIO must make the webhook handshake
PERSISTENT (product gap - the feature exists but only works transiently), or front it with a tiny
always-on endpoint that answers the GET challenge synchronously and forwards POSTs to the PROCESIO
webhook (POST side works). Earlier notes claiming a bare PROCESIO webhook can serve the Meta
callback were based on the transient one-time verification, not persistent delivery.

### Meta WhatsApp: template creation via Graph API is gated on business verification
Creating a message template on a real (owned) WABA with `POST /v22.0/{WABA}/message_templates` returns error #2388339 ("WhatsApp accounts cannot be used with this API") while the Business is UNVERIFIED and the app UNPUBLISHED. The SAME call succeeds (returns `{"id":..,"status":"PENDING"}`) once business verification passes AND the app is published - no code change, just the account gate lifting. UTILITY templates then move PENDING -> APPROVED on Meta's side (minutes, sometimes longer); do NOT point a live send flow at a PENDING template (send fails "template does not exist"), keep it on an APPROVED one (e.g. hello_world) and switch after approval. Template language code is the plain locale ("ro", "en_US"); a {{1}} placeholder needs a `components:[{type:'body',parameters:[{type:'text',text:...}]}]` on send.

### Meta WhatsApp: free-form text vs template is a 24h-window rule (server-enforced)
A non-template message (`type:'text'`, also image/audio/etc. with your own content) delivers ONLY inside the 24-hour customer-service window - the 24h since the recipient's LAST inbound message to your number. Inside it, `POST /{phone_id}/messages` returns 200 + a `messages[0].id` and the text arrives. Outside it Meta returns #131047 ("more than 24 hours since the customer last replied") and nothing is delivered; a pre-approved template is then the ONLY way to open contact. Design consequence for a CRM/agent use case: an AI REPLYING in a live conversation should send free text (custom, no template approval, cheapest) - the window is open because the client just wrote; a PROACTIVE cold nudge (e.g. a deal stage-change with no recent inbound) MUST use a template. Same endpoint and 200 shape either way. So "send a custom AI-composed message" is fully supported for the reply path - build the Node to emit `{messaging_product,to,type:'text',text:{preview_url:false,body:<composed>}}` and feed `body` from the AI's output variable.

### Download WhatsApp (Meta) inbound media into a PROCESIO File variable - proven recipe
Meta delivers a media message with a media **id** (in `messages[0].<type>.id`, type one of image/document/audio/video/sticker), plus `mime_type`, and for image/document a `caption`, for document also `filename`. Downloading it is TWO hosts, so TWO `Call API` nodes and (because one REST credential reaches one host) TWO credentials:
1. **Resolve URL** - `Call API` on the Meta credential (base `https://graph.facebook.com`), `Verb GET`, `Endpoint /v22.0/<%0%>` with `<%0%>` bound to the media id → `Response Body` (json) carries `{url, mime_type, file_size, ...}`. The `url` is on `lookaside.fbsbx.com`, short-lived (~5 min), and REQUIRES the same Bearer token.
2. **Download bytes** - `Call API` on a SECOND credential whose base URL is `https://lookaside.fbsbx.com` and which carries the SAME `Authorization: Bearer <token>` API-key header, `Verb GET`, `Endpoint <%0%>` bound to the URL's **path+query** (strip the scheme+host: `url.replace(/^https?:\/\/[^/]+/,'')`, the query passes through) → bind **`Response File`** (Call API output property id suffix `...7790008`, the live unversioned Call API `cd8bd0bc-...804de`) to a variable whose datatype is the **File model `10c6ac59-3929-49e6-99dc-121212121219`**. That is the whole "HTTP binary → File var" mechanism; `file-download --instance-id/--variable-id` (or `--from-run`) pulls the exact bytes back (verified byte-identical, sha256).
Builder facts that make this expressible: the process builder's `refdata.primitive_type_id` has NO `file` primitive, so declare the File var with `{"model": "10c6ac59-...-121212121219"}` (not `type:"file"` - that alias only exists in `flowmodel/nodeparam`); a `Call API` `Verb` may be written as the word `"GET"` (builder resolves it to the option GUID `3ab385bd-f8ae-b641-9176-e7db886aec01`) and a bodyless GET needs no Request Parameters (builder seeds the empty payload); gate the download with a `Decisional` `IS_NOT_EMPTY` on the extracted media-id string (no boolean node needed); a param value given as `{"template","vars"}` binds `<%N%>` for ANY param including `Endpoint`, not just a body. Token rotation now touches THREE stores (the graph credential, the lookaside credential, and the OS secret) - refresh all three.

### Send a WhatsApp document/image FROM a process (Meta Cloud API) + reusable media id
To reply on WhatsApp with a file: upload it to Meta ONCE with `POST /v{ver}/{phone_number_id}/media` (multipart: `messaging_product=whatsapp`, `type=<mime>`, `file=@path`) -> returns `{id}` (an uploaded-media id, valid ~30 days, reusable across sends). Then send with a normal `Call API` POST to `/{phone_number_id}/messages`, RAW json body `{messaging_product:'whatsapp', to:<e164>, type:'document', document:{id:<media_id>, filename:'X.pdf', caption:'...'}}` (image/video/audio analogous with their own object). Bake the media id as a process-var DEFAULT so the flow just references it; refresh when it expires. A keyword branch (e.g. reply with an offer PDF when the inbound text matches `/ofert/i`) is a `Node` returning a boolean -> `Decisional IS_TRUE` -> a build-body `Node` -> the send `Call API`. Same 24h-window rule as any free-form message (the inbound that triggered it opens the window, so a reply always delivers). The RAW body param shape is `{"body":{"type":"RAW","value":{"RAW":{"format":"json","value":"<%0%>"}, "BINARY":"","FORM_DATA":[],"X_WWW_FORM_URLENCODED":[]}},"headers":[{"key":"Content-Type","value":"application/json","type":"TEXT"}],"queryParams":[]}` with `<%0%>` bound to the JSON-string variable the build Node produced.

## v2.79.1 / v2.80.0 production step (2026-09-15 / 2026-09-21): what changed for API clients

Aligned late (2026-11-15): no alignment was run for this step, so its changes are recorded here
from the source, by tag range (Web-Api v2.79.0..v2.80.0, Process-Execution v0.24.0..v0.25.0,
Authentication-Proxy v2.37.0..v2.38.0, Data-Store v1.0.0..v1.1.0). Released with Action-Execution
v2.68.0, Test-Action v1.20.0, node-engine v1.11.0, python-engine v1.10.0, user-playground v1.114.0.
The v2.80.0 tag is dated 2026-09-14; its post says it reached prod on 2026-09-21, so prod ran
v2.79.1 in between. `procesio server-build` / `procesio-release prod-build` now read which release
is live from `/health`.

**Web-Api**
- ⚠ **Uploads to one owner take a lock (PRC-5587, v2.79.1).** An upload to a form instance, a flow
  instance and variable, a schedule, a test action or a connector action that cannot get the lock
  answers coded error **215 FILE_LIST_LOCKED** ("The file list is being updated by another upload.
  Retry the upload.") and writes nothing. `run-process-with-file` and `run-form-with-files` retry it
  with backoff (`handlers/common.upload_retrying_lock`).
- The same file content may now sit in several file slots of one form instance: `POST api/Form/upload`
  no longer refuses a duplicate hash (PRC-5581).
- Flow validation codes **152** (a data-store binding without its store id), **153** (a column binding
  without its column id) and **154** (an unknown binding type), for the `type` / `dataStoreId` /
  `columnId` fields a parameter binding gained for Query Store (PRC-4920). A binding entry with no
  `variableId` now answers `MISSING_VAR_ID` instead of crashing the validator.
- **Sign-in (PRC-5516, PRC-5488):** 423 carries a body Web-Api builds,
  `{error: "account_locked", error_description, retryAfterSeconds}` (counted from receipt; 0 means
  unknown, not "retry now"); 428 means the account has TOTP on and the request carried no `code`.
  A sign-in carrying a stale access cookie is no longer refused with 401, and a rejected token now
  also clears the cookies (except on 406 and on a proxy 401): that was the root cause the client's
  `_clear_jar` works around, and the workaround stays. `errors.py` maps 423 `account_locked`
  (`retry_after_s`), 428 `otp_required`, 406 `otp_setup_required`, each with a hint.
- Anonymous **`GET /health`** reports `entries.self.data = {version, commit}`. The commit is the
  release tag's commit; `version` is the assembly version and does not follow the tags.
- **Swagger is generated with Newtonsoft (PRC-5519)**, so it publishes the property names actually
  sent on the wire: 10 names changed (in CredentialsDto, DataAttributeDto, DocumentTemplateDto,
  DocumentVariableDto, SimpleActionNodeDto, VariableAttributeDto and the 423 body), 7 `[JsonIgnore]`
  properties and 36 schemas left the document. The endpoint index was regenerated after it; a DTO
  written by hand from an older Swagger may carry a name the wire never used.

**Process-Execution v0.25.0**
- **Python V2 is a separate action**, not a change of "Python": Result / ListResult / Stdout / Error
  and a Timeout of 10..180 s (default 60), on the python-engine. The legacy action ("Python (Old)" in
  the palette) is unchanged: one `Output`, no timeout. Ruby and Node moved their Timeout from
  60..300 to 10..180 s, and Node gained `Stdout`. Detail: `PROCESIO-PYTHON-ACTION-NOTES.md`.
- ⚠ **Engine errors fail the action; user-code errors do not.** The script engine client raises
  1001 (not configured), 1002 (timeout; the wait is the action's Timeout + 15 s), 1010 (unreachable)
  and 1011 ("<engine> engine returned HTTP N"), and never retries, because user code is not
  idempotent. An exception inside the script still lands in `Error` with the run going on.
- ⚠ **Decisional:** a trailing logic operator on a case's last condition is ignored. A case is a
  flat, ordered list folded into an OR of AND-groups; each condition's `logicOperator` joins it to
  the NEXT one (LogicOperators NONE 0 / AND 1 / OR 2), and **NONE stops the walk**, so every
  condition after a NONE is ignored without a word. The process builder wrote `or` as 0 (NONE)
  until 2026-11-15: a process it built with an OR between conditions evaluated only up to that
  OR. Fixed (`or` is 2), and `flow-lint` flags `DECISIONAL_TRUNCATED` on existing processes.
- ⚠ **An empty string for a non-string input becomes null** (TypeConverter), for every type, not
  only numbers. A REQUIRED non-nullable value type (bool, Guid, enum) left empty fails the action
  with "Input 'X' is required but was empty." This applies to custom actions too: declare an
  optional `DateTime` / `Guid` / enum input nullable, since an optional non-nullable one silently
  receives `default(T)`; a check box stays `bool` with `DefaultValue = false` (a `DefaultValue` on
  `bool?` fails upload, Error 259).
- **Send Email (SMTP):** an attachment that resolves to null is skipped; the mail goes out without
  it and the action reports success. A credential select value that is not a GUID is skipped
  instead of throwing.

**Authentication-Proxy v2.38.0:** forgot-password and complete-account match the email exactly,
ignoring case (before, a 200 sent no mail when another account's email contained the address, and
a capital letter gave 401).

**Data-Store v1.1.0:** the CSV export quotes a field that holds a bare CR or LF (PRC-5212).

### Later behaviour no wave section recorded (found 2026-11-15)

- **Web-Api v3.0.0, signing:** `POST envelope/{id}/void` is gone, `my-session` no longer returns
  `formId`, and `POST envelope` is refused for an element whose document the designer set: such an
  element goes through `envelope/from-template`, then `send`.
- **Web-Api v3.0.0, admin:** `PUT api/Workspace/any/{workspaceId}` and
  `POST api/Workspace/{masterId}/sync` (Admin only, hidden from Swagger) return a
  `WorkspaceNameSyncReportDto`. Not exposed by the tool.
- **Database migration deployed 2026-10-22:** sub-workspaces that existed before their master turned
  on two-factor authentication now enforce it too, so their members without OTP get **406**, not only
  members of sub-workspaces created later. The same deployment repointed custom actions still
  recorded on the old NuGet store to the current one (Action-Execution v3.0 downloads each package
  from the row's `NugetPath`): a custom action uploaded before October that fails to download has a
  stale path, and a re-upload fixes it.
- **Web-Api v3.1.0 (PRC-5879):** the workspace File data type could be cached without its
  properties, so a File property mapping came back empty until the cache expired. Intermittently
  empty File properties before 2026-11-02 were this bug.
- **Process-History v3.3.0 (2026-11-12):** a File value pointing at a file owned by an instance
  already archived (a file read from a Data Store row, for example) blocked that instance's move to
  history on every attempt. It now uses the existing cleanup copy, which is also what keeps a File
  stored in a Data Store row readable after its first instance is archived.
- **Query Store at run time:** the Timeout is clamped to [60, 1800] s without a message (as measured
  then; the Data-Store runtime code was not read since). For Execute Query V3 the engine clamps only
  the lower bound (`Timeout ?? 1800`, `0` = no timeout, below 60 becomes 60, no upper clamp, read in
  source `DbExecuteQueryActionV3.cs`); the 60..1800 range comes from the template property `Limits`
  and is enforced at save by the designer and Web-Api, not by the action. The designer's range check
  is the only refusal, so a value written over the API outside it may run clamped (Query Store) or
  unclamped (Execute Query). The raw-query path of Data-Store skips the per-table row cap (`MaxRowsPerTable`) and the
  system-column stamping (its own known-issues list).
- **Resource-Tracking v3.0.0:** with `ExecutionEnvironmentAnalytics:Enabled = false` (an on-prem
  setting) the analytics endpoints answer empty objects: empty analytics there is not proof of no
  usage.

## v3.0.0 production wave (2026-10-21): what changed for API clients

Every backend service now runs on .NET 10. Unchanged for clients: Newtonsoft serialization
(casing, nulls, dates), `x-version: 1.19`, Swagger at `/swagger/v1.19/swagger.json`. Swashbuckle
moved 6.3 -> 8.1.1 and about half the operations lost the "Permission required: X" text from
their summary/description, so do not derive permissions from Swagger text alone.

### Pagination (every list endpoint, all services, Data Store rows/filter included)
- A `pageNumber` past the end returns the LAST page again (it used to return an empty page).
  The envelope `{totalItemCount, pageNumber, pageItemCount, pageItems}` is unchanged and
  `pageNumber` echoes the page actually served.
- Stop a paging loop at `ceil(totalItemCount / <requested page size>)`. A loop that waits for an
  empty page never ends while data exists. Use the size you sent, not the echoed
  `pageItemCount` (it shrinks to the total on page 1).
- An oversized `pageNumber` is clamped, never a 400: when `(pageNumber-1)*pageItemCount`
  overflows int32 the server uses `int.MaxValue / pageItemCount + 1`, i.e. the last page.
- `totalItemCount: 0` returns no items; with `pageNumber > 1` some services report `pageNumber: 0`.
- Unchanged: `pageNumber <= 1` is page 1; `pageItemCount <= 0` returns every item.
- The tool has no auto-paging loop, so nothing in it can spin; a caller adding one must apply
  the stop rule.

### Errors and timing
- An unhandled 500 now returns `[{"statusCode":100,"value":"An unexpected error occurred.","target":null}]`
  instead of the raw exception message (which could carry SQL text or "Object reference not
  set..."). Any note in this file quoting exception text from a 500 describes the older body;
  diagnose from the request shape and a read-back, not from the 500 text.
- The synchronous random delay (50-200 ms) now runs only on error and refusal responses (auth
  failures, URL launchers, the restricted Data Store list). Successful calls and anonymous auth
  no longer pay it, so successes are faster and a latency gap between success and refusal is
  expected.

### Response compression
- About 30 large GET reads are compressed, Brotli or gzip chosen from `Accept-Encoding`, no
  minimum size: Actions, Actions/node, Actions/restricted, Credentials/types, DataTypes,
  DocumentTemplate/{id}, the Form* / FormApplication* / FormProcess* / FormTemplate* families,
  Notifications, Projects list and `{id}`, Projects/{id}/instances, /history, /archive,
  Webhooks; URL launchers only when they return a form template. Headers:
  `content-encoding: br`, `Vary: Accept-Encoding`.
- `requests` always decodes gzip and advertises br only when the `brotli` package is installed,
  so Python clients need no change. A raw client that advertises br must decode it.

### New and changed parameters and fields
- `GET /api/Projects/{id}?variablesOnly=true` returns `{flow}` with the variables but no
  actions, canvas or webhooks (and skips the webhook look-up); a large flow shrinks about 10x.
  Older servers ignore it, so it is safe to send. The tool uses it (`VARIABLES_ONLY` in
  `client.py`) in every lookup that only reads a flow's variables.
- `GET /api/Projects/instances/{id}/status`: `getActions`, `getVariables`,
  `getInternalVariables`, `addExtras` all default `true`, and `addExtras` costs 2-6 backend
  look-ups. A status poll should send all four as `false` (the tool's `run-process` poll does,
  then reads `/output`).
- `GET /api/Users/me` adds `otpEnabled`; sub-workspace list/detail rows add it too and a new
  sub-workspace inherits the master's flag. The 406 for a workspace that requires 2FA is unchanged.
- `GET /api/analytics/executionEnvironment/concurrency`: `workspaceId` moved from a header to a
  required, repeatable query parameter.
- `GET /api/Resources/analytics/processes/{id}/details`: a real process with no rows returns `[]`.
- `PUT api/Workspace` can rename the master (Owner / Co-Owner); `canExceedPaidTime` and
  `maxThreads` are nullable and omitting them keeps the stored values; workspace names are no
  longer unique.
- Anonymous endpoints: an expired access cookie plus a refresh cookie gets a 307 back to the same
  URL with new cookies, so a cookie client must follow redirects and keep the jar.

### Auto variables (type 50)
- `FlowVariableType.Auto` / `VariableOrientation.AUTO` = 50, serialized as `"type": 50`.
  Engine-written and read-only: clients cannot create one, and the tool refuses to retype or
  re-default a SYSTEM (40) or AUTO (50) variable, with no override.
- **Not shown in the web app** (checked 2026-10-29): the run view's Variables tab lists only
  Input / Internal / Output variables, so auto variables (and the `{Action}_InstanceId` type-20
  one) are visible over the API only (`get-instance-status --variables`).
- Created on the INSTANCE from action settings meant for it, named `{ActionName}_{PropertyName}`
  (`_2`, `_3` on a clash, 64-char cap), value in `defaultValue`. Instance, history and archive
  reads always return them (no `getInternalVariables`); they survive data-retention cleanup like
  SYSTEM values, while PROCESS (20) values are still deleted.
- **Measured live in prod:** on 2026-10-21 the engine already created these variables with the new readable names (`Call_Subprocess_InstanceId`, `Call_Subprocess_ChildInstanceId` holding the child's id, `Call_Subprocess_ChildInstanceIdList`) but typed them 20 (PROCESS), because the Call Subprocess template still served those settings as `ignore`. From 2026-10-22 the template serves `auto` and new runs type `Call_Subprocess_ChildInstanceId` and `Call_Subprocess_ChildInstanceIdList` as **50 (AUTO)**, holding the child's id; `Call_Subprocess_InstanceId` stays 20 because its setting is still `ignore`. Instances started before the fix keep type 20, so a reader that must cover older history should match by NAME, not by `type == 50`. Survival through data-retention cleanup is confirmed in the source (Process-History, Process-Monitor and Process-Execution keep AUTO values the way they keep SYSTEM ones), not measured on a cleaned-up instance.
- Only Call Subprocess uses it today: two new OUTPUT settings, "Call subprocess child instance id"
  (`...a03fe3`) and "Call subprocess child instance id list" (`...a03fe4`). Prod serves them as
  setting `type: "ignore"`; the FE also knows a setting type `"auto"` it treats exactly like
  `ignore`. The started-flow slot `...a03fe2` stays `ignore`. The child instance ids are kept
  after the parent resumes. Detail: `PROCESIO-INSTANCE-HISTORY-NOTES.md`.

### Schedules
- `recurrence.timeZone` now applies to DAILY (4) .. YEARLY (7) as well as CRON (8); the local
  clock drives the calendar rules, `startDate` / `endDate` / next run stay UTC, a missing zone is
  UTC, an unresolvable id fails the recurrence. Full rules: the Scheduler sections above.
- The FE always sends `timeZone` now and disables Save for an inactive target process (FE only:
  the API does not refuse it).
- Tool: `--timezone` works on daily..yearly and is a usage error on ONCE / MINUTES / HOURS.

### Data Store (Data-Store v3.0.0 and the Web-Api write path shipped without an announcement)
- Row values are typed before SQL; Integer accepts whole numbers only, Boolean accepts `1`/`0`;
  two error formats. Full rules: "Data Store row values are typed before any SQL runs" above.
- Each rows request loads the store's metadata: a database/table that does not match it is an
  anonymous 400; metadata unreachable is 503. Duplicate column aliases on create are refused.
- Personal (no-workspace) stores live in a `dsi_<b64 userId>` database; Query Store on a personal
  workspace is no longer refused (save/validate/duplicate/test no longer return 1008).
- Anonymous `GET /api/DataStore/restricted` returns an empty page unless the caller names a
  public, enabled form template (`formTemplateId` / `formWorkspaceId`). Signed-in callers unchanged.
- **Query Store action:** the query now runs as one batch of `;`-separated statements, no
  transaction, at most one row-returning statement, a misspelled `@param` reads as NULL silently.
  User variables (`SET @v`) work, except a text variable compared with a text column: a collation
  mismatch makes it fail with the generic "The query could not be executed." (measured 2026-10-22);
  add `COLLATE utf8mb4_0900_ai_ci` to that comparison. Detail: `PROCESIO-QUERY-STORE-NOTES.md`.
  Fixed by Data-Store v3.1.0 plus its conversion script (prod, 2026-11-03): see the v3.1.0 / v3.2.0
  wave below.

### Execution
- A disabled action on the Error route is skipped (it used to be dispatched).
- Data-model mapping from a null source nulls only that attribute and keeps the rest of the object.
- Generate Document / HTML to PDF: pinned the `froala-editor` package at version 5.5.0, CSS kept as written, data-URL
  images no longer truncated. Date Difference rewritten with the same semantics. Blob copies are
  server-side.

### New actions and credentials
- **GUID Converter** (`77f61c6d-0000-0200-0000-00000000b001`), **Azure Storage** connector
  (`83838383-0000-0000-0000-aaaaaaaaaaaa`) and the ROOT credential template **`Azure Storage
  Account`** (`AZURE_STORAGE` = 10), distinct from the derived `OAuth2 (REST API) / Azure Storage`.
  Redis is still not activated in prod. Derived templates no longer break `Credentials_Rest`
  uploads with `TEMPLATE_ERROR`. Detail: `PROCESIO-CONNECTORS-NOTES.md`; offline catalog
  `dto/data/action_catalog.json` refreshed to 238 actions.

### Custom actions
- Hosts are net10.0; Action-Core 2.x ships `net8.0;net10.0`; a multi-target package now passes the
  upload validator; the AI credential types moved namespace in 2.1; `ActiveNugetStore = None`
  answers 1013 FEATURE_DISABLED. Detail: `PROCESIO-CUSTOM-ACTION-NOTES.md`.

### Document signing
- The API is live in prod: 24 routes under `api/form/signing`, a public set under
  `api/form/signing/public/*` authenticated by the `x-signing-token` header, envelope statuses
  DRAFT / SENT / IN_PROGRESS / COMPLETED / DECLINED / VOIDED (+ EXPIRED effective), order modes
  NONE / SEQUENTIAL / MIXED (removed in v3.2.0: see the v3.1.0 / v3.2.0 wave), errors 710-719, `FormAssigneeType.SIGNER = 3`, signing tasks in
  `api/Form/assigned`.
- (Superseded on 2026-11-02, the element is usable since user-playground v1.116.0 and form-runtime v1.32.0: see the v3.1.0 / v3.2.0 wave.) At v3.0.0 the form element was NOT usable in prod: the prod ui-builder (0.185.0) hides `document-signing`
  and the prod playground does not wire its host events to `api/form/signing/*`. The tool covers
  the routes only through generic endpoint actions; no curated support and no form golden.

### Shipped without an announcement
- **Process-History v3.0.0:** a failed history insert no longer deletes the runtime row (the
  instance used to vanish from both stores); a retry no longer overwrites archived variables with
  an empty list; instances move from `/instances` to `/history` faster.
- **Data-Store v3.0.0:** the typed-value, metadata and personal-store changes above.

### Endpoint snapshot
- `data/endpoints.json` is now 295 operations (was 247): +24 signing routes, the Data Store
  family, ApiKey label PUTs, ApiKeyMaster, Schedules/validate-crontab; nothing removed. The tool
  exposes 442 actions.

## Running and debugging a process: what the UI does and what the API refuses (live, 2026-10)

Measured on procesio.app while scripting a tutorial that runs, watches and debugs a small flow.
Reported to engineering as product and docs findings; until they change, plan around them.

- **Breakpoints are stored on the action** as `action.breakPoint.enabled`. In the designer the
  toggle is the "Toggle debug breakpoint" icon at the top of an action's properties (a red dot on
  the node). Toggling it is an unsaved change, and Run stays disabled until Save.
- **A breakpoint pauses AFTER the marked action has run**, not before: its output already exists
  and its input can no longer be changed. To change what goes INTO an action, put the breakpoint
  on the action before it. Undocumented.
- **"Run in debug mode"** is in the Run button's dropdown. The debugger lives in the INSTANCE view
  (`/admin/process/<processId>/details/<instanceId>`), not the designer: status "debugger paused",
  a DEBUG MODE bar with step and continue, and a pencil per variable in the Variables tab (file
  variables get "Update file"). The bar's buttons carry wrong aria-labels (step = "Add nested
  item", continue = "Run"): select them by position or icon, not by label.
- **Debugger API** exists: `POST /api/Debugger/instances/{id}/operation` and
  `PUT /api/Debugger/instances/{id}/variables`. Their body shapes are not mapped yet.
- **The instance endpoints need `flowTemplateId`, although the spec marks it optional** (measured on
  prod). Without it `POST /api/Projects/instances/{id}/stop` answers 400 "Stopping process failed." and
  leaves the run as it was, in every state tried: running (30), published and never launched (1),
  paused in the debugger (45). `GET .../status` answers 400 code 450, `GET .../output` 500, and
  `DELETE .../dataRetention` 400 code 113. None of these names the parameter. With it all four work
  and stop takes the run to status 6, which is why the UI's Stop instance button always worked: it
  sends the parameter. The curated actions and the generated wrappers now refuse the call without it
  (`autogen.REQUIRED_QUERY`). A process id that is not this instance's gets the same 400 on stop, and
  stopping a run that has already ended answers success. The status and output errors also come from
  a run whose data is gone, so on their own they do not prove the parameter is missing.
- **A debug run pauses with no debug client attached:** `POST .../instances/{id}/launch?debugMode=true`
  with `connectionId: null` reaches status 45 once the marked action has ended, so a breakpoint on a
  long Delay pauses only after the wait. On the action, `breakPoint` is the object `{"enabled": true}`.
- **An instance stuck in "starting" (status 1) CAN be stopped over the API** (measured 2026-11, a
  backlog of them with 0 actions, every call answered 200): `stop-instance --id <iid>
  --flow-template-id <pid> --workspace-id <ws>`. Find them with
  `list-instances --id <pid> --status 1`. Status becomes 6 and the instance drops out of the
  `/instances` list shortly after, so that list shrinks while you page it: re-read it right before
  acting. `updatedOn` does not move on a stop, so it cannot date one. A process queried in the wrong
  workspace answers an EMPTY page, not an error, so an empty list does not prove there are no runs.
  Status 6 is not proof of a stop call either: a run can reach it by itself within milliseconds.
- **Test Action results arrive over the push channel** (`notifications.procesio.app`), as do live
  status updates in the instance view. With that host blocked (a browser `block_urls` rule, or a
  corporate proxy) Test Action shows "We are sending the request" forever, with no time-out.
- **Testable actions**: the catalog's testable flag is the truth, not the 2023 docs. Not testable
  today: Decisional, AI Decisional, For Each, Join, Delay, Start, Stop and the subprocess calls.
  Generate Document and Map Process Data are testable.
- **"Execution time breakdown"** (2023 docs wording) is not per action: the instance view shows
  processing time and action runs for the whole run. A Delay waits without using processing time.
- **Data retention** is set per process (canvas sidebar: on success / on error / on stopped by
  user, each Never, At end of runtime or At move to history) and per run (instance tab "Delete
  data of the instance"). There is no fixed platform-wide purge period to quote; do not state one.
- **Process notifications**: `post-projects-notifications` takes the FLAT object
  `{id, emailList, isEnabled, onSuccess, onFail}`. The wrapped shape that the GET returns is
  refused with 400. The email address survives switching notifications off.
- **The instance view does not refresh by itself, by design** (not a bug, do not report it): it
  shows the run as it was when the view was opened, so a finished run keeps showing "running"
  until Refresh instance is clicked. Refresh instance disappears once a run has ended, so a
  script should click it and then wait for the status text, not for that button.

## Process Designer shortcuts and canvas behaviour (live and app code, 2026-10)

Checked on procesio.app and in the designer's JavaScript (its hotkey map and canvas key
handlers) while scripting a tutorial. The hotkey map is picked from the OS when the app loads,
so faking the platform in a running page proves nothing.

- **Save**: Ctrl+S, Cmd+S on a Mac. Shows "Successfully saved", the same as the Save button.
  Leaving with unsaved changes asks first. The v2.0.5 release notes mention a save shortcut
  without naming it.
- **Copy and paste actions**: Ctrl or Cmd + C / V, only while the canvas has focus (click the
  node itself right before). The copy lands where you last clicked and gets "(1)" in its name a
  moment after the paste.
- **Add to a selection**: Ctrl+click on Windows; on a Mac it is **Option+click** (confirmed by a
  Mac user). Cmd+click does nothing. Dragging one selected node moves the whole selection.
- **Double-click** a toolbar action's name (search results too) to drop it in the middle of the
  visible canvas. Aim at the name: a double-click on the empty part of the row may add nothing.
- **Hover an action** to see its Description as a tooltip, only when the description is not
  empty (actions from the toolbar bring a default one).
- **Variables**: clicking a variable pill opens Edit Variable; the field picker's "+" then
  "Create variable" opens the dialog with the field's type already chosen.
- **Shapes** (toolbar Shapes tab): Rectangle, Ellipse, Diamond; fill colour, opacity, title and
  its alignment, Bring to front / Send to back. Double-click a shape to write in it, Enter saves.
  No docs page covers shapes. The toolbar remembers Actions vs Shapes per user.
- **Duplicate** (process list row menu) gives no message, collapses the group in the list, and
  the copy starts deactivated. "Copy input variables (JSON)" is in both the row menu and the
  designer's title menu (the title menu opens from the chevron, not the title).
- **Undocumented shortcut**: Shift+Alt+F, "Beautify content in editor".

## Decisional, Join and Delay: designer and runtime behaviour (live, 2026-10)

Checked on procesio.app with throwaway processes while scripting a tutorial; every runtime line
below comes from a real run.

- **Connecting a Decisional on the canvas**: hover the diamond, rest on its RIGHT tip (the
  bounding square of the rotated 48 px node, so about +31 px from the centre), then drag to the
  target. Each connection adds a case ("Case 1", "Case 2"), pre-targeted, "(not configured)" until
  it gets a condition. The connection opens the target's properties panel.
- **The dot under the diamond is the ERROR port, not the default port.** Dragging from it draws a red
  dashed "Error" connector and saves `Ports[].Type = 1, Data.isDefault = "error"` plus a
  `VariableErrorId`, yet the properties panel lists that target as **Default**. At runtime it is
  broken: on the first item where no case was true the run ended with status 50 after 2 actions and
  nothing counted, silently. The docs (how-to/decisional) still show a "Drag to an action to set the
  default path" handle there. A real default (`Type 0, isDefault: "default"`, drawn as a blue
  "Default" label) can be built over the API (`branches: [..., {to, default: true}]`); no working
  designer gesture for it was found. Reported as a product gap; do not teach the lower dot.
- **Case Configuration** (click a case card): Name, Advanced Filtering Builder (Add condition / Add
  group; left operand only from the variable picker, operator list equals ... is not empty, right
  operand typed or picked), Target "Go to". The Default card cannot be clicked there. Case cards
  reorder by dragging their number. The properties-panel cards sit behind the window in the DOM,
  so scope selectors to `.pup-c-case-selector` while it is open.
- **Only the first true case runs**: with cases "> 1000" then "> 10", an input of 5000 took only the
  first branch.
- ⚠ **Inside a case, conditions fold into an OR of AND-groups, and NONE stops the walk.** Each
  condition's `logicOperator` joins it to the next (NONE 0 / AND 1 / OR 2); a NONE before the last
  condition makes the engine ignore everything after it, with no error. The last condition's
  operator is ignored (Process-Execution v0.25.0). `flow-lint` reports `DECISIONAL_TRUNCATED`; see
  the v2.79.1 / v2.80.0 section for the builder bug that wrote OR as NONE.
- **No Default**: tooltip "Stop the process if none of the conditions will be fulfilled. In a
  Foreach it will go to the next iteration." Both verified: inside a For Each the loop moved on to
  the next item; outside a loop the run ended with status 50 (finished, not failed) and ran nothing
  after the Decisional.
- **Join** goes on when any one branch arrives (a loop body whose Decisional fires one branch per
  item ran every iteration through it), and has a single way out. A Decisional case may target a
  Join placed earlier in the flow: Join + Decisional is the Do While pattern.
- **A Stop cannot be dropped inside a For Each frame** (the drop does nothing; any other action
  lands).
- **Delay**: "Wait for a specific period of time" (amount + unit) or "Wait until" (a DateTime in
  UTC); Runtime Amount / Runtime Interval set the wait from variables. A run with three 5-second
  waits showed 15 s between Start time and Last update and a Processing time of 00:00:00.01: time
  spent waiting in a Delay is not processing time.
- **Run with no inputs** starts at once and shows a "Process completed" toast within about 2 s,
  while the run is still waiting (it finished 15 s later). Treat that toast as "started".

## Error path, Throw and process timeout: designer and runtime behaviour (live, 2026-10)

- **What takes the error port.** Only an action that cannot finish: a host that does not resolve
  (`Name or service not known (<host>:443)`, error code 400 in the error variable) or a connection
  that hangs until Call API's own `Time Out` (`The request was canceled due to the configured
  HttpClient.Timeout of 60 seconds elapsing.`). **An HTTP error answer is a success:** a Call API
  that got `503` finished with status 50, `Response Status` = 503, and the error path never ran.
  To retry on a bad status, branch on `Response Status` yourself.
- **Call API takes ONE incoming connection.** A retry that loops back into the same action fails
  BE validation with 383 `Action has too many input ports.`; meet the start and the retry in a Join
  placed before the call. (The docs picture of a "retry path to the same action" skips this.)
- **Drawing the error path in the designer:** the error port is a grey bullet about 63 px under the
  node centre, and it is draggable only while the action is SELECTED (click it first; tooltip
  "Drag to an action to set the error Path"). Hovering shows the bullet but it vanishes as the
  pointer moves onto it, and a drag that starts there pans the canvas instead.
- **The error variable** is created with the path, named `on<ActionNameInPascalCase>Error`
  (e.g. `onGetTheRatesError`), type Error (`10c6ac59-…-121212121220`), internal, listed on its
  own **Error** tab in Process variables. Edit Variable can rename it and set it as Input/Output.
  Its value at runtime: `{"message", "code", "actionName"}`; after a retry loop it holds the LAST
  failure.
- **Throw** (`eec71c30-…`) has an output port, so it must still be wired to a Stop. Its `Custom
  Message` defaults to the literal "An exception occured." (sic); picking a variable with the
  field's plus APPENDS a chip after the existing text, it does not replace it, so clear the text
  first. Text and chips mix: `"Gave up after 3 tries: <%0%>"` with the error's `message` attribute.
  At runtime the run ends status 40 ("failed") and the instance's Action errors list both the
  failed action's error and the Throw's message.
- **Process timeout** (Edit process properties > `Timeout (sec)`, flow field `timeout`): tooltip
  range 10 s to 2,678,400 s (31 days), 0 = none; below 10 the field says "Timeout value is not
  valid." It saves with the process (designer Save and PUT both persist it). **It was never seen
  to stop a run:** with `timeout` 10, a 64 s run of Delay waits, a 4-minute run of hanging calls,
  a 20 s Node busy loop (designer Run and API run, sync and async) and a 107-action runaway loop
  all ran on; the instance record shows `timeout: 0`. `timeConsumed` on an instance is
  MILLISECONDS of processing (235 = "Processing time 00:00:00.24"), and Delay waits, hanging HTTP
  and Node execution add almost nothing to it, so if the timeout is measured against processing
  time it is practically unreachable. Open question for Engineering; do not promise in docs or
  videos that it stops a run.
- **Stop a runaway run with `stop-instance --id <instance> --flow-template-id <process>`**, or with
  the instance view's **Stop instance** button (status 6, "stopped"). Keep a retry counter in every
  loop.

### SaaS apps (HubSpot, Airtable, Smartsheet, Jira, Typeform...) are REST API credential + Call API (2026-10)
- **There are no dedicated actions** for these apps in the catalog (`GET /api/Actions`, 238 actions, none
  named after a SaaS). The docs' "Integrations" pages all use one pattern: a REST API credential holding
  the app's base URL and token, and a Call API action per step (endpoint relative to the credential's URL).
- **Header format that works for most of them:** API key authentication, Key `Authorization`, Value
  `Bearer <token>`, Header ticked. Jira Cloud is the exception: Basic authentication, Name = the
  Atlassian account email, Password = an API token.
- **Check a base URL and header format without a real secret:** `procesio credential-test` with a fake
  token. Each API answers 401 with its own recognisable body (HubSpot `INVALID_AUTHENTICATION`
  "Authentication credentials not found", Airtable `AUTHENTICATION_REQUIRED`, Smartsheet errorCode
  `1002` "Your Access Token is invalid."). Test connection saves nothing.
- **Docs lag:** the HubSpot page still uses the `hapikey` query parameter (HubSpot retired API keys in
  2022; it answers 401 "The API key provided is invalid"); use a private app token as Bearer. Airtable
  replaced API keys with personal access tokens. Smartsheet's base URL is `https://api.smartsheet.com/2.0`.

### Robots and OCR services (UiPath, SenseTask): run API, Call API and a webhook (2026-10)
- **No dedicated actions** for RPA or OCR services in the catalog. Both directions use the generic pieces:
  the robot calls the process's run endpoint; the process calls the robot's API with Call API; an OCR
  service pushes its result into a PROCESIO webhook.
- **An outside caller with an API key needs THREE headers:** `key` (the key's name), `value` (its secret)
  and `workspaceid`. With `key` + `value` only, `POST /api/Projects/{id}/run` answers `403 Unauthorized`
  (the public "integrate with UiPath robots" page lists only the two). `?runSynchronous=true&secondsTimeOut=N`
  with body `{"payload": {...inputs}}` returns `{instanceId, status, variable, error}` (status 50 = finished).
  A Double input prints with a decimal in a Concatenate (`980` -> `980.0`); use Integer for whole amounts.
- **Client-credentials OAuth is a Call API step, not a credential.** The REST API credential's "OAuth 2"
  method is the authorization-code flow only (Auth URL, Access Token URL, consent). For an API that issues
  tokens to a confidential app (UiPath External Application with application scopes), POST to the token
  URL with an `X_WWW_FORM_URLENCODED` body (`grant_type=client_credentials`, `client_id`, `client_secret`,
  `scope`), Extract Objects `$.access_token`, then send `Authorization: Bearer <token>` on later calls.
- **UiPath Automation Cloud specifics:** token URL `https://cloud.uipath.com/<org>/identity_/connect/token`
  (scopes `OR.Execution OR.Jobs` to find a process and start a job); an unknown organisation answers
  `302` (a redirect, not JSON), so the next Extract Objects fails with "The input is not a valid
  JSON/JArray"; a bad client answers `400 {"error":"invalid_client"}`. Orchestrator calls go to
  `https://cloud.uipath.com/<org>/<tenant>/orchestrator_/odata/...` with header
  `X-UIPATH-OrganizationUnitId` = the folder id: `GET Releases?$filter=Name eq '<process>'` then
  `POST Jobs/UiPath.Server.Configuration.OData.StartJobs` with `{"startInfo": {"ReleaseKey", "Strategy":
  "ModernJobsCount", "JobsCount": 1}}`. Only unattended robots can be started from outside. The docs page's
  token step (refresh token + user key from "API Access") is UiPath's older method.
- **A webhook's data model comes from a sample.** `webhook-create` needs `sample` (or the UI's Start
  listening on a real event). An OCR service that does not publish its payload (SenseTask) has to send one
  real event first; do not invent the structure.

### RSign (RPost e-signature): shipped processes, not actions or a credential type (2026-10)
- **No RSign action and no RSign credential type** in the catalog. The integration is four ready-made
  processes that a dashboard card ("RSign: Import already configured RSign processes", Open App) installs:
  `RSign/Send Envelope From Template`, `RSign/Get Envelope Status`, `RSign/Get Envelope Download Signed
  Documents`, `RSign/ RPost Webhook`. The card opens a PROCESIO form app ("RSign Import") with two tabs:
  Automatic Import (asks for a username and password, then creates a NEW workspace named `RSign_<random>`)
  and Manual Download (a bundle you import into a workspace you choose).
- **Each process logs in on every run** with Call API `POST https://{Base_URL}/api/V1/Authentication/AuthenticateIUser`
  (body `ReferenceKey`, `EmailId`, `Password`; `Base_URL` = `webapi.rsign.com`), Extract Objects `..AuthToken`,
  then sends the token in an `AuthToken` header: `POST /api/V1/Envelope/SendEnvelopeFromTemplate`
  (`TemplateCode`, `TemplateRoleRecipientMapping[{RoleID, RecipientEmail, RecipientName, DeliveryMode}]`,
  `UpdateControls`), `GET /api/V1/Envelope/GetMasterEnvelopeStatus/{envelope}`,
  `GET /api/V1/Manage/GetDownloadedTerminatedAndIncompleteExipredDocument/{envelope}` (then `..Base64FileData`
  -> Base64 To File). The webhook process is an empty Start -> Stop: RPost configures the callback.
- **The RSign login travels as plain run inputs** (email, password, reference key), so it lands in each
  instance's input values. To keep it out of run history, move it into a REST API credential or a
  sub-process before real use.
- **What a real run needs, all from RPost:** an RSign account with API access (reference key + user login),
  units on it, and an RSign template (template code, role ids, control ids). Ad hoc document upload is out of
  the shipped processes' scope. Without an account none of it can be exercised; a run with a made-up login
  still ends at status 50 (finished): the Call API answer is not checked, so check `statusCode` yourself.
- **Moving the processes between workspaces:** `procesio export --processes all` from the imported
  workspace and `procesio import` keep the process ids (the same ids exist in every imported workspace).

### Read Mailbox output, and a regex match feeding a Data Store lookup (2026-10-29)
- **Read Mailbox `Result`** is a list of the system model **`InboundEmailInformation`**: `sender`, `subject`, `body`,
  `to`, `cc`, `bcc` (strings), `sendDate` (DateTime), `id`, `size` (Integer), `status`, `importanceLevel` (strings),
  `fileIndexes` (list of Integer). Type a `For Each` item variable with that model and map `email.subject` /
  `email.body` / `email.sender` by path. The docs page does not list the fields; read them with `datatype-get`.
  Its `Filter` takes one `name: value` per row (`from:`, `subject:`, `deliveredAfter`...); a `from:` filter on a test
  sender is a cheap guard that keeps a demo flow from ever answering a real person.
- **RegEx Extract returns EVERY match, duplicates included.** Searching `subject + body` for an id that appears in
  both gives a two-element list. A Data Store `Where` with `equals` bound to that list fails at run time:
  `Data Store Decisional condition on column '<col>' (String): value '[...]' is not a valid String.` Put a
  **Get Element** (index 0) between them and bind the scalar.
- **Get Element on an empty list fails** with `Index exceeds the list's size.` Give it an `onError` branch (e.g.
  forward the item to a person) when "no match" is a normal case: the run then finishes at status 50 with the error
  recorded, instead of stopping at status 40. Inside a For Each, the error branch needs its own target action
  (one incoming connection per action) and then joins the other branches.

## List, text, number and date actions: measured behaviour (live, 2026-10)
- **Palette folders:** List, Numerical, String (with sub-folders RegEx and URLs) and DateTime. Search by name
  filters actions, not folder names, and shows each hit under its folder. A few names exist twice in different
  folders (Add, Contains, Get Index, Length, Concatenate): in a `process-create` config pin those by template id.
- **Select options take their option VALUE in a builder config, not the label** (a label fails the designer gate
  with `VALUE_INTEGER`): First/Last N `Sorted:` 1 Unsorted / 2 ascending / 3 descending; Sort `Input Order (A/D)`
  `ASC` / `DESC`; Update DateTime `Unit Of Time` 1 Year ... 3 Day ... 6 Seconds; Date Difference `Unit of Time`
  4 Day ... 8 Year; Get Week Number rules 1-3; Language fields take a culture (`ro-RO`, `en-US`).
- **Side-panel actions build from their inner labels.** RegEx Extract / Validate / Replace, Similarity Search, Filter,
  Simple Filter and Sort Data Model keep their fields inside a side panel; `params` keyed by the inner labels
  (`RegEx expression`, `String to extract from`, `Filter JSON configuration`...) build and run.
- **Sort changes the list in place** (input and output are the same variable). **First N Elements' `Sorted:`
  option sorts only the N items it returns**: on an unsorted list it takes the first N, then orders them.
- **Zero-based positions:** Get Index, Get Element, Substring (`Input Position`) and Take From Middle
  (`Index starting at`). List To String renders a number list as `[1200,1200,640,250,80]`.
- **Contains (list)** takes the item as text and matches a number list (`"1200"` in a Double list is true).
- **To Title Case leaves a word written in capitals unchanged** (`ȘTEFAN popesku` -> `ȘTEFAN Popesku`): run
  To Lower first. Normalize Diacritics turns `Ș` into `S`. Trim Start / Trim End trim one side.
- **RegEx Validate is a search, not a whole-value match** (`[0-9]+` on `order 4521` is true); anchor with `^...$`
  for a full check. RegEx Extract and Between return LISTS. Patterns without backslashes (`[0-9]`, `[.]`) avoid
  escaping trouble when a config passes through a shell.
- **Similarity Search** (threshold 0-1, default 0.85, limit 100) found a one-letter typo at 0.8 and returned only
  the close name. Simple Filter `{"MatchType":"Contains","FilterExpression":"x","KeepIfTrue":true}` and Filter
  `{"FieldMatches":[{"FieldName":"city","MatchType":"Exact","FilterExpression":"x","KeepIfTrue":true}]}` both keep the
  matching items.
- **⚠ Sort Data Model compares numeric fields of a Json list as TEXT:** `amount` 1200 / 250 / 80 sorts Asc as
  1200, 250, 80 and Desc as 80, 250, 1200. Sort numbers with Sort on a number list, or pad them.
- **Modulo takes Integers only** (a Double variable fails the BE validator with a data type mismatch). Round,
  Round Up and Round Down take a digit count (246.912 -> 246.91 / 247.0 at one digit up / 246.9 down).
- **String To Number** parses `1234.56`. **String To DateTime** with `Format` `dd.MM.yyyy` reads `05.11.2026`.
  Update DateTime accepts a negative amount (goes back). Format DateTime takes a .NET pattern
  (`dddd, d MMMM yyyy`, `en-US` -> `Saturday, 5 December 2026`); DateTime To String takes a standard letter
  (`D` in `ro-RO` -> `sâmbătă, 5 decembrie 2026`). Today returns midnight UTC; UTC Now carries the time.
  Date Difference / Time Difference count whole units from the first to the second date.

## Checking an email address in a process: format, MX lookup, Decisional on a json answer (live, 2026-10)

- **No-credential MX lookup.** Call API `GET https://dns.google/resolve?type=MX&name=<domain>` (Google's public
  DNS-over-HTTPS JSON API) answers `Status` 0 with an `Answer` list of `{name, type: 15, TTL, data: "<pref> <host>."}`
  for a domain that takes mail, and `Status` 3 (NXDOMAIN) with an `Authority` block and no `Answer` for a domain that
  does not exist. A domain can also publish a "null MX" (`data: "0 ."`, RFC 7505: it accepts no mail), which still
  has an `Answer`, so a check that only looks for `Answer` lets it through.
- **The domain from an address**: RegEx Replace, expression `^.*@`, Replace with empty, gives the part after the at
  sign as a plain string (RegEx Extract returns a list, which a URL template cannot use directly).
- **Format**: RegEx Validate with `^[^@ ]+@[^@ ]+[.][a-z]{2,}$` and Ignore case writes a boolean into its Validation
  result; a Decisional `IS_TRUE` on it routes. A character class `[.]` avoids backslashes, which are easy to lose when
  the pattern travels through shell heredocs and JSON.
- **Decisional on a json variable that has no data model**: a `{var, path: ["Answer"]}` operand is refused by the BE
  validator (`Error converting value "Answer" to type 'System.Guid'`: a path step is an attribute id of a data model).
  `CONTAINS` with the right operand `Answer` on the bare json variable saves and works at runtime (the value is
  matched as text).
- **Opening a side sub-panel marks the process changed.** Opening RegEx pattern (RegEx Validate) or Configure Request
  (Call API) and closing it without touching anything greys out Run ("Please validate the process to ensure
  consistency checks before running") until Save. Save first, then Run.
- **Duplicate Stop names get a suffix on save**: three actions named `Stop` come back as `Stop`, `Stop (1)`,
  `Stop (1) (1)`. Give each Stop its own name in an API-built process if the canvas is shown.
- **Instance view side list** ("View all instances"): its rows have no Show details button; clicking the run's id
  opens it in the same view (the small icon beside the id opens a new tab). Its search box is a placeholder
  (`Search by id`), not text.

## Find Duplicates and DeDuplicate: list deduplication, measured behaviour (live, 2026-10)

Two Lists actions. **Find Duplicates** (template `327684ea-6ec3-4e73-a38e-de2a7c08fa4e`; the action tree
names the same template "Duplicate Identification", so the docs' "Duplicate identification" how-to is this
action) checks a list of objects. **DeDuplicate** (`d32f8c2f-1a0b-4da3-8bff-d6c8e8fcc72d`, "DeDuplicate list"
in the tree) checks a list of plain values. Both take `List to process`, the code-editor string
`Duplicate identification JSON configuration` (required on Find Duplicates, optional on DeDuplicate), and give
`Duplicates found`, `Duplicates correlation` and the required `Deduplicate list`.

- **Find Duplicates config**: `{"IdField": "id", "FieldMatches": [{"FieldName": "email", "MatchType": "Exact"}],
  "Sort": [{"Field": "name", "OrderType": "Asc"}]}`. **`Sort` must be a JSON array.** The docs show it as an
  object, which fails the run (status 40) with `Cannot deserialize the current JSON object ... into type
  'System.Collections.Generic.List`1[...DeDuplicate.SortSettings]'`. Sort orders both the deduplicated list and
  Duplicates found.
- **DeDuplicate config** is flat: `{"MatchType": "Similar"}`. An empty config behaves like Exact.
- Several `FieldMatches` rules are ANDed: a row is a duplicate only when every rule matches.
- The FIRST occurrence is kept. `Duplicates correlation` is `[{"MainID": "<id as a string>", "CorrelatedIDs":
  ["..."]}]`; for DeDuplicate the MainID is the value itself.
- **Exact compares case-insensitively** (`Mark.Ellis@Example.org` = `mark.ellis@example.org`) but does not trim:
  `"Sales "` is not `"Sales"`.
- **Similar** removes spaces and punctuation, ignores case, reads ` at ` as `@`, and ALSO matches when one
  cleaned value contains the other, for any value (the docs mention containment for phone numbers only). So
  `Report` matches `Reporting`, `ana@example.com` matches `hana@example.com`, `Fabrikam` matches `Fabrikam GmbH`.
  Expect false positives on short values; check the correlation before dropping rows.
- `IgnoredTerms` is a literal, case-sensitive substring removal. With Exact, removing `GmbH` from
  `Fabrikam GmbH` leaves a trailing space, so it still does not equal `Fabrikam`; remove `" GmbH"` instead.
- Fuzzy (`"FuzzyAlgorithm": "Levenstein"`, `"FuzzyThreshold": 0.7`), Contains, Soundex (`"SoundexDistance": 4`)
  and SimilarWordMatch (`"SimilarFirstNwords": 1`) all run as documented.
- **DeDuplicate rewrites a numeric-looking string with a leading zero as an octal number**: `"0721000111"` comes
  back as `"121897033"`, `"0040721000111"` as `"4416864329"` (seen with an Object-list input; a String-list
  input not tested). Do not feed it phone numbers or codes with leading zeros.
- UI: an Object-list variable's default value shows as `[object Object],[object Object],...` in the designer's
  Run dialog and in Edit Variable's Default value field (saving that field would overwrite the list with the
  text). The default itself is intact: an API run with `{}` uses it. A process with no input variables starts
  at once from the designer's Run button, with no dialog.


## SMTP credentials and Send Email: ports, encryption, sender (measured 2026-10-29)

- **Outbound e-mail (SMTP) `Encryption` is None / TLS / Auto, and it is port-sensitive.** Measured with
  `POST /api/Credentials/test` against a commercial relay: port 587 (and 25) connects with all three; port 465
  (implicit TLS) connects ONLY with **Auto**. With None or TLS on 465 the test request never answers (the client
  times out after 60 s), which reads like an outage. Rule: 587 -> TLS, 465 -> Auto.
- **A wrong login answers state `125 CONNECT_TO_SMTP_ERROR`** with "Couldn't connect to SMTP. Either authentication
  or connection data is invalid." followed by the server's own reason (e.g. `535 5.7.3 Authentication
  unsuccessful`). In the UI that text sits in a read-only textarea (not DOM text): a script waits on the state
  badge, not on the message.
- **Send Email `From (Entity)` left empty falls back to the credential's `From`** (the mail arrived from the
  credential's address, display name from `From (Display Name)`).
- **A sender the relay does not accept fails the run (status 40) with the relay's own text as the action error**,
  e.g. SendGrid's "The from address does not match a verified Sender Identity...". On SendGrid's relay the
  credential is `smtp.sendgrid.net`, 587, user `apikey`, password = an API key with Mail Send.
- **Call API `X_WWW_FORM_URLENCODED` body with `<%N%>` placeholders in the values** goes out as
  `application/x-www-form-urlencoded` with the variables filled in (checked against a public echo service);
  this is the shape an SMS provider's `/send` endpoint takes (e.g. SMSO: base `https://app.smso.ro/api/v1`, key in
  the `X-Authorization` header, form fields `to`, `sender`, `body`; `GET /credit-check` is a free smoke test).
- The docs.procesio.com integration pages still name the credential types "Rest API Configuration" and
  "SMTP Server Configuration"; the type list now says "REST API" and "Outbound e-mail (SMTP)".
- **A Node that feeds several Send Email fields needs a data-model result variable.** `Single Result` writes one
  variable, and an attribute path on a `json` variable is refused on save: `Error converting value "corp" to type
  'System.Guid'` at `Variable[0].attribute.attributeId`, because the attribute must be a real model attribute.
  Declare the variable with `"model": "<data model name>"`, return an object from the Node and bind
  `{"var": "mesaj", "path": ["corp"]}` on To, Subject and Body. Measured on a sent mail (2026-11). This keeps one
  Node instead of one per field. Use a plain-text body when the values come from a visitor, so they cannot become
  HTML, and read the delivery in SendGrid's `GET /v3/messages?query=to_email="<address>"`: a child run's status 50
  only says the relay accepted the mail.

## Get File Data and row-by-row criteria loops

See [PROCESIO-GET-FILE-DATA-NOTES.md](PROCESIO-GET-FILE-DATA-NOTES.md): the two layers of Get File Data's Column Definition the builder does not write, and the designer-only checks (For Each body back-connection, Decisional operand types, Validate before Run).

### Export / import in the UI: what travels, and what Override data really does (2026-10, measured)
- **Where:** the `Import / Export` button at the bottom of the admin left menu (not in the Process Designer).
  It opens "Select action" with Export and Import. API and UI both need the workspace Admin role.
- **Export dialog:** file name (default `export`, `.procesio` appended), an `Export all` toggle, one checkbox
  per type with `ALL | SELECT ITEMS`. Select items adds a tab per type ("Processes (n)", "Data models (n)",
  "Credentials (n)") with a searchable table. `Export with sensitive data` appears only once Credentials is
  ticked. After Export the footer button turns into `Close`; the file is handed over through
  `URL.createObjectURL` (no server download URL).
- **Import dialog:** a drop zone with `Choose file` (no `<input type=file>` exists until the button is
  clicked), `Override data` (default off), `Import all` plus Processes, Data models, Data stores,
  Credentials, Documents, Forms, all unticked by default (no Webhooks checkbox: webhooks ride inside flows).
  Success is the toast `Import completed`.
- **A process exported alone carries neither its data model nor its credential** (`DataTypes: 0`,
  `Credentials: 0`); select them too.
- **Without sensitive data** a credential travels with its settings (URL, key name, header flag) and its
  secret value `null`. **With it**, the secret is in the file in an encrypted form and works after import.
  An exported credential also carries its creator's `firstName` / `lastName`.
- **Override data off:** a resource whose id already exists is skipped (a process renamed after the export
  keeps its new name). **On:** it is replaced by id, whatever its name.
- ⚠ **Override on + a credential exported without sensitive data empties the working credential's
  secret.** Runs then send the auth header with no value (seen against an echo service). Untick
  Credentials on import (`importCredentials=false`) to keep the existing one; re-importing a sensitive
  export restores it.
- **Ready-made use cases:** the docs moved them under `docs.procesio.com/docs/marketplace/...`; a page ends
  with its `.procesio` file. The in-app PROCESIO Library (`/FlowZy/Marketplace/Usecases`) is a form app that
  takes 30 to 40 s to load and never finishes with the push channel blocked. The docs say its `Get free`
  imports into a NEW `MarketPlace_...` workspace (not tried: it creates a workspace).

## Designer behaviour seen while filming (2026-10-29)

- **Run greys out after you only LOOK at configuration panels.** Opening a node's
  properties or a side panel (Configure Operation, Configure Request) marks the process
  dirty even when nothing is changed; the Run button then disables with the tooltip
  "Please validate the process to ensure consistency checks before running." Despite the
  wording, a clean **Validate** did NOT re-enable it (twice); **Save** did. Validate also
  surfaces designer-only errors the API create accepted (a non-list `Result Rows`, see
  above), and while one is open Run stays disabled. A `goto` to the same designer URL does
  not reload the page (only the hash would change), so it does not clear this state.
- **A For Each frame draws its own inner Start**, about 23 px in from the frame's left edge
  at the children's row, and the designer then labels the process's real Start "Start (1)".
  Children of the frame are positioned RELATIVE to the frame (screen = frame position +
  child position + 24 with no pan), so leave the first ~150 px of the frame free or the
  inner Start overlaps the first child. The frame's size is `customData.areaSize`.
- **Node code editor:** with the caret inside the small editor in the properties panel,
  Esc enlarges it to a full-page editor and Esc again collapses it. Ctrl+/ toggles a line
  comment (Monaco). Editor lines render spaces as U+00A0, so match code text with
  `has-text` (whitespace-normalised) rather than exact strings.

## OnPrem Agent v1.0.3 and its two actions, measured end to end (2026-10-29)

Run for real: the shipped agent (`OnPremAgent_Net6_1.0.3`) in a .NET 6 runtime container, the
two shipped NuGet packages installed in a workspace as custom actions, one process
(CMD -> Delay -> Get Results). The behaviour below was measured, then confirmed in the
decompiled agent and action code.

- **The actions install like any custom action.** `OnPremCMD.0.0.11.nupkg` and
  `OnPremGetResults.0.0.11.nupkg` go in with `customaction-upload`; a workspace without the
  OnPrem subscription has neither action in its catalog until then. Inputs are addressed by
  their LABELS in `customaction-test --values` ("On premise agent SID", "On premise agent
  secret key", "Endpoint", "Time out (seconds)", "Working directory", "Commands to execute",
  "Task ID"), not by the C# property names.
- **The agent registers itself** at start with its host name and `SecretAgentKey`; nothing
  is created in PROCESIO first. A wrong key and an unknown agent name fail the same way, with
  the raw SQL text `Cannot insert the value NULL into column 'AgentGUID', table
  '...AgentTasks'`: read that message as "agent name or key does not match".
- **Task status is not a completion signal on Linux.** The agent's command runner is an
  `async void`, so on Linux (where it awaits writing the temporary script) the task is
  marked 2 (SuccessfullyExecuted) as soon as the command starts; Data results is still
  null at that moment and fills in when the command ends. Wait on Data results / Error
  results, not on status 2.
- **A failing command still ends with status 2** (both platforms): standard error lands in
  Error results and does not change the status. Status 3 only appears when the runner itself
  throws. Always read Error results.
- **The agent writes its temporary script into the working directory** (`<random>.sh` or
  `.bat`, deleted afterwards), so a listing of that folder taken by the command itself shows
  it. Point listings at a pattern, not at the whole folder.
- **Time out (seconds)**: 0 or less becomes 600 s (action code). A process built over the
  API with a NUMBER in the node's designer configuration shows the field EMPTY in the
  designer (the runtime still gets the value); store the designer value as a string.
- **Custom action icons must exist in the app's icon font.** An icon name the font lacks
  (`terminal`) draws a blank node in edit mode; the node's own `customData.icon` is used only
  in the instance view. `dns` works. The icon cannot be changed after upload: delete and
  upload again (new template id, so processes using it must be rebuilt).

## Data retention (once "HIPAA mode") behaviour (2026-10-29)

- "HIPAA Mode" in the 2025 release notes is the feature now called **Data retention**, and it
  is on every installation, cloud or self-hosted (product owner, 2026-10-29).
- Changing a value in the designer's Data retention panel is NOT stored until the process is
  saved (Run greys out meanwhile); `PATCH /api/Projects/{id}/dataRetention` stores it at once.
- With delete-on-success = At end of runtime (1), a successful run's variable values are
  deleted as soon as it ends. On 2026-10-29 `get-instance-status` on such a run answered 400
  "Database requested information not found" and `get-instance-output` 500; on 2026-11-22
  both answered 200 with status 50 and null values (the instance record survives, the values
  go). The synchronous run response usually comes back with null outputs too (measured
  below): the deletion races the caller's read, so setting 1 is unsafe on any process whose
  outputs a synchronous caller reads (a form, an API client, a gateway process behind a
  form). A Call Subprocess parent is NOT hurt by its child's setting 1 (below). At move to
  history (2) keeps the outputs for the caller and still deletes the run data a few minutes
  later (measured: still readable at 241 s, gone at 301 s).

### Reproduction on a minimal pair, and why (2026-11-22)

Measured on prod with a child that returns a constant from a Node action and a parent that
runs it with Call Subprocess and maps its output, plus a slow variant of each (the child
busy-waits 3 s; `await` on a timer is not awaited by the Node action, it returns null). 25
synchronous runs (`POST /api/Projects/{id}/run?runSynchronous=true`) per cell, in a pass of
20 and a repeat of 5. "x / y" is the setting on the process run / on its child; "lost" means
the run answered `{"status": 50, "variable": {"value": null}, "error": []}` (finished, no
error, null outputs).

- **1 on the process run: 99 of 100 lost** (child alone 25/25, parent 1 / 1 24/25, both slow
  variants 25/25). Afterwards `get-instance-status` shows the output's `defaultValue` null and
  `get-instance-output` answers `"variable": {"value": null}`, both 200 with status 50, even
  for a run whose synchronous answer did carry the value. AUTO variables survive (the
  parent's `<action>_ChildInstanceId` still holds the child's id), as the source says.
- **Parent 0, child 1: 0 of 50 lost.** Call Subprocess maps first and deletes after: a child
  started by Call Subprocess skips its own end-of-runtime delete (`AffectsParentFlow()`), and
  the parent's output mapping deletes the child's data once it has read it
  (`ApplySubProcessDataRetentionRules`). So the "parent lost the child's output" seen in the
  gateway case above was the PARENT's own delete, seen by its synchronous caller.
- **Parent 1, child 0: 18 of 25 lost (25 of 25 with the slow child).** The race:
  Process-Execution writes FINISH to the instance cache and only then deletes the values
  (`BaseRunningStatusHandler.SetFinish`, then `FinalizeFlowInstance.FinalizeFlow`), while
  Web-Api's `WaitForInstanceStatus` polls Process-Monitor until it sees FINISH and answers
  from that poll. Nothing orders the two; the runs that keep their output are the ones whose
  poll got there first.
- **2 and 0: 0 of 100 lost each**, and status / output read `child-ok` afterwards.
- **A delay does not help**: a slower child loses as often, and a later read of the status
  finds the values already deleted.
- **Form RUN_PROCESS** (`POST /api/FormProcess/{form}/{process}/publish`,
  `.../{instance}/launch?runSynchronous=true`, then `GET .../{form}/{process}/{instance}/variables`),
  20 runs each: on 1, 20/20 lost for the child and 20/20 for the parent (launch `value: null`,
  `/variables` `defaultValue` null); on 2 and 0, 0 of 40 lost. The form launch uses the same
  wait (`FormProcessManager`).
- **`get-instance-output` answers in the run-response shape** (`{"instance": {"instanceId",
  "status", "variable": {<name>: <value>}, "error"}}`), not a `variables` list; `get-instance-status`
  carries each value in the variable's `defaultValue`. A reader that looks for `value` in the
  status list sees null for every run.
- **"Secure output retrieval"** (the 2025 notes' description of HIPAA mode) does not exist as an
  endpoint or mechanism in the source: HIPAA appears only in a comment, a tooltip and a
  migration file name, and `GET /api/Projects/{id}/instances/{instanceId}/customResponse`
  rebuilds from the deleted values. The only result written before the delete is a webhook
  custom response, for webhook-started runs (read in the source, not measured).
- **Rule:** never put 1 on a process whose outputs a synchronous caller reads; use 2. A child
  that only a Call Subprocess parent reads may use 1, as long as the parent is on 2 whenever
  something reads the parent synchronously.
- Reported to PROCESIO engineering as Ryver topic **4793013** in the PRC - Engineering team
  ("Data retention "At end of runtime" returns empty outputs to synchronous callers"), with the
  suggested fix: deliver the outputs to the synchronous caller (and the parent) before the delete.

## For Each frame layout and the loop's instance view (2026-10-29)

- **The layout engine sizes a For Each frame for ONE row.** When the loop body fans out (a
  Decisional into three branches), the created frame (`customData.areaSize`, here 416 x 200)
  covers only the top row and the other branches are drawn outside the shaded box. Set
  `areaSize` yourself to cover every child (children are frame-relative, see above) and PUT
  the flow back.
- **The frame centres its inner Start vertically**: the inner Start (and the frame's in and out
  ports) sit at `areaSize.height / 2`. Put the loop's main row at `height / 2 - 24` and fan the
  branches above and below it; changing the height moves the row, so recompute both together.
  Branch labels sit on the vertical segment near the Decisional: leave about 170 px between
  branch rows or a label overlaps the caption of the node above it.
- **The instance view of a loop run marks the LAST item's path**: the canvas shows the checks
  for the branch the final item took (the other branches show a plain outline, not a check).
  Do not read it as "the other branches never ran"; check the per-item effect (here, the
  emails each branch sent).
- **Send Email's Subject picker (the plus) lists a data-model variable's attributes**; picking
  one stores the Subject as `<%N%>` with `variable[N].attribute.attributeId` set, so literal
  text plus a picked attribute is a valid, bound template.

## Plan usage, limits and the Analytics pages (seen while filming, 2026-10-29)

- **Where usage is shown.** A sub-workspace dashboard has a "Workspace usage" card (processing time in
  hours, a month picker, average platform and custom action time). The MASTER dashboard has "Plan
  details" (plan name, monthly processing time, "Buy resources", "Your SaaS Agreement"), a "Plan usage"
  bar ("Processing time resets on <1st of next month>"; the info icon's tooltip is "Remaining processing
  time: hh:mm:ss") and a per-workspace "Workspace usage" list. The personal workspace shows the same Plan
  details card for its own plan.
- **Analytics lives in the sub-workspace, not the master**: sidebar More tools > Analytics
  (`/admin/analytics`). "Processes Analytics" has PROCESS NAME, TOTAL PROCESSING TIME, TOTAL PROCESS
  RUNS, ACTION RUNS, LAST UPDATE and "View instances" per row, a month picker, no search, sorted by last
  update. "View instances" (`/admin/analytics/instances/<processId>`) lists the runs: INSTANCE ID,
  PROCESSING TIME, ACTION RUNS, STARTED ON, LAST UPDATE, SUBMITTED BY, STATUS, and "Show details" (the
  run's own instance view). Its range picker defaults to "Last 3 days" (Last hour ... Last year, or a
  month). Deleted processes are rolled into one "Deleted Processes" row.
- **Both tables pick runs up minutes late** (a run was missing for 3 to 5 minutes, then appeared), and
  the page size chosen at the bottom stays for the rest of the browser session.
- **Action runs leave out Start, Stop and Delay**: a Call API followed by a 5 s Delay reads 1 action run
  and a processing time that rounds to 00:00:00.00, while STARTED ON and LAST UPDATE are 5 s apart.
- **A run can be recorded with 0 action runs and 0 processing time** although it did the same work as
  its neighbours: two of three `run-process --synchronous` runs of one process, and later one of seven
  asynchronous runs, while every other run read 1. Run a few more than you need when the counters
  matter on screen.
- **"Record time analytics" (master > Workspaces > Edit > Resource Tracking) does not gate the Analytics
  pages**: process and instance analytics fill in with it off. It is off for a new sub-workspace, has a
  "Time analytics end date" and a "Time analytics storage limit", and is the `isRecordingEnabled` flag of
  `GET /api/ResourceTrackingConfig`; the per-action breakdown `GET /api/Resources/analytics/instances/{id}/details`
  stays `[]` while it is off.
- **Soft and hard limits, as the UI states them**: the soft limit is the plan's monthly processing time;
  past it processes keep running and the extra time is charged; the hard limit is "30% processing time
  on top of your current plan" (tooltip in the workspace form). `GET /api/Resources/used` returns
  `limit.hard` as that 30% EXTRA in ms (a 100 h plan: soft 360000000, hard 108000000), not as the total.
  At the hard limit the app's banner says "Process execution is currently suspended until usage resets."
- **Per-workspace execution setting**: master > Workspaces > Edit > General > "Process execution
  settings:" offers "Suspend process execution on workspace when Company workspace resources reach soft
  limit to avoid extra cost generated." (the default seen) or "Do not suspend ... until the hard limit".
- **"Request upgrade" is now "Buy resources"**: the dialog "Buy resources - <Plan> Plan" picks a monthly
  amount (from "1 hour/month"), is "Paid annually", shows "Total to be paid (without VAT)", allocates the
  hours to a new or an existing workspace and ends in "Continue to payment" (2Checkout). The bundle
  still carries a "Request Upgrade" button text linking to the pricing page, not shown on any dashboard
  seen. `/admin/execution-analytics` exists only for a master on a Thread licence (it redirects otherwise).

## Approval forms, form-to-form triggers and the task inbox (live, 2026-10)

Measured while building a two-step approval (an entry form, then a user-task form with an
approval control), every point from a real submit and approve in the form runtime.

- **The runtime URLs.** A form opens at `https://forms.procesio.app/forms/<formTemplateId>#<workspaceId>`
  (a private form uses the PROCESIO session). The task inbox is `https://procesio.app/admin/form-assignments`
  (sidebar Forms & Tasks > Assigned to me), and Review opens
  `https://forms.procesio.app/forms/assignments/<formInstanceId>#<workspaceId>`.
- **When the person who opens a user-task form is also its approver, the form skips the first step.**
  The submit button of the unassigned section is not rendered, Approve and Reject show at once, and
  Approve submits the fields and the approval together. Moving the approval into its own section
  assigned to the approver does not change it. So one account cannot play "submitter, then approver"
  on ONE form.
- **Two forms do it with one account**: an entry form (type general) whose submit button has a
  `TRIGGER_FORM` click event (`form-create` event `{on: click, do: form, formId: <approval form>,
  mapping: [{to: <approval form field path>, from: <entry field name>}]}`), and a user-task form holding
  read-only copies of the fields plus an approval section assigned to the approver. On submit the
  approval form's instance appears in Assigned to me at the approval step ("pending action", step name
  = the approval section's label) with every mapped field filled. Mapping orientation, verified:
  `left` = the TARGET form's field path, `right` = the SOURCE form's field.
- **An approval control has no `value` config.** Its outcome lives in the `response` and `comment`
  configs, so a RUN_PROCESS map addresses them as
  `{formDataModelRoot}.{FIELDS_NS}.{approvalElementId}.{responseConfigId}` (and `commentConfigId`);
  `form-create` resolves names only for `value` configs, so read the live form and wire these with
  `form-set-element-event`. Wired on `afterapprovalsubmit` (`AFTER_APPROVE_OR_REJECT`), the process
  receives the response (stored upper case, `APPROVE`/`REJECT`; compare case-insensitively) and the
  comment, and runs after both Approve and Reject.
- **`commentRequiredOnReject: true`** keeps Reject disabled (pale) until the comment box has text;
  Approve stays enabled.
- **Removing a task that waits**: `get-form-assigned --awaitingAction true` lists them (`id` = the form
  instance), and `delete-form-by-id --id <instance>` removes it from Assigned to me.
- **Assigned to me lists every open task of the account in the workspace**, other people's test tasks
  included. An automated click on "the first Review" can approve somebody else's task: type the form
  name in the inbox search and scope the click to the row (`tr:has-text("<form name>") >> ...Review`).
- **Data Store `Result Rows` takes a LIST json variable now**: a `json` variable with `isList: true`
  saves, validates and runs (SelectRows returns the matching rows), and the designer shows "Error:
  data type mismatch" on the property when the bound json variable is NOT a list. This supersedes the
  earlier "must bind a non-list variable" observation for the current build.
- **A new task can be missing from Assigned to me for a while.** Once, a task created by a form
  trigger was listed by `get-form-assigned --awaitingAction true` but the inbox page opened about
  40 s later still showed "You have no assignments yet!" (Showing 0 out of 0). Switching the Open /
  Completed tabs refetches the list; an automated take should retry that way before failing.

## Webhook query parameters, and a webhook as a tracking pixel (2026-10)

A webhook launch answers **any verb**, a plain `GET` included, with `200` and an empty
`application/json` body, so an `<img src="<webhook URL>?id=...">` in an HTML email fires the
process when the mail app loads the image. Verified end to end with a real email: SendGrid-backed
SMTP delivered the tag untouched, and loading its `src` ran the bound process within seconds.

| ⚠ trap | what happens | do this |
|---|---|---|
| `webhook-create` with `hasQuery: true` | saved as `hasQuery: false`; `webhook-edit` does not change it either | create the webhook in the UI: Advanced configuration, tick **Query parameters**, Start listening, call the URL once (any `?k=v`), Save. Then `hasQuery` reads back `true` |
| the Query parameters checkbox | a mouse click on it only focuses it the first time | click it, then press Space; check the box's `--checked` class |
| a binding with ONLY a Query variable (`variableType: 2`) | every launch creates an instance that stays at status 1 (starting), 0 actions, forever | bind like the designer does: three input variables, `<name>` = Body (3), `<name>_params` = Query (2), `<name>_header` = Header (1) |
| a Body-only binding | runs, but the variable holds only the (empty) body, never the query | as above |
| a `/` in a webhook name | the UI refuses it ("special characters are not accepted"); REST accepts it | name webhooks with spaces |
| the webhook's edit panel | shows the URL and "Listen for another event", not Advanced configuration | the query setting is visible only while creating |

**What the process receives.** `<name>_params` is a list of name/value pairs, values always a list:
`[{"Key": "id", "Value": ["<the id>"]}]`. `<name>_header` is an object of lists. Read one value with
JSON Mapper (Extract Objects), Query `$[0].Value[0]`, Result bound to a string variable.

**Every load is a launch.** A second load of the same URL ran the process again (an update of
the same row moved to the newer time). A mail app that blocks images never calls it.

**SendGrid SMTP adds its own open-tracking pixel** (`url<n>.<domain>/wf/open?upn=...`) to every
HTML body it relays. It is SendGrid's, not the process's; it does not interfere with a webhook pixel.

## Data Store node built over the API: the designer shows "Select Data Store" empty

The builder saves the store id in the action's `customData` setting with `options: []`. The run
works, but the designer's dropdown has no label for the id and shows blank, which looks
unconfigured on screen. Put the store in that setting's options before a PUT:
`{"name": "<store name>", "value": "<store id>"}`; the dropdown then shows the name. A `guid`
variable mapped into a String column of a Data Store insert is stored as its text form.

## Designer Schedules tab, saving a scheduled process, and an SMTP credential's login (live, 2026-10)

- **The process designer's Schedules side tab lists every schedule in the workspace**, not only
  the schedules that target the open process (seen with a schedule of another process in the
  list). Each card's switch enables or disables that schedule at once (the card then shows the
  next run). Anything that clicks in that panel by position can therefore hit another process's
  schedule: filter with the panel's search box first, then act inside the card that carries the
  schedule's name.
- **Saving a process that a schedule targets asks first**: "Save changes? This process is part
  of a schedule. Are you sure you want to save?" with Cancel / Save Changes. Nothing is saved
  until Save Changes is clicked.
- **Opening a Call API action's Configure Request panel can mark the flow as changed** without
  any edit: the Run button greys out until the process is saved again (observed in the
  designer; the saved flow still runs the same).
- **An "Outbound e-mail (SMTP)" credential needs a Username.** Creating one with an empty
  Username is refused `400` with statusCode 113 "Required credentials fields should not be
  empty." target `Username`, even for a server that takes no login.
- **A public test SMTP server is not a dependable demo target.** A free no-login SMTP sink that
  answered nothing on ports 25, 587, 2525 and 465 made Send Email fail after about two minutes
  with "The operation has timed out.", and the credential's /test probe timed out as well. Use
  a real, tested SMTP credential and a mailbox you control for anything that must arrive.
- **A Query Store date filter for "yesterday"** works on a DateTime column with
  `WHERE DATE(<col>) = CURDATE() - INTERVAL 1 DAY`; `CURDATE()` is the server's UTC date, so a
  run scheduled early in the morning on a Europe/* clock still sees the right day.

## Form logic: events, charts, stepper and designer publish (measured 2026-10, form-logic tutorial build)

- **Node action: a string variable injected as `<%N%>` lands unquoted.** `const s = <%0%>;` with a string
  input becomes `const s = Afternoon;`, the script throws, and the run still ends **success (50)** with the
  output `null` (an API run shows every variable `null`). Quote it: `const s = '<%0%>';`. JSON and number
  variables inject fine unquoted. A Node returning an array must bind **List Result**; an array returned into
  **Single Result** also comes back `null`.
- **Chart fed by a process.** Map the process output into the chart's `seriesSourceValue` config
  (`form-set-element-event ... --config '{"outputMap":[{"left":"<procVar>","right":"<chart>.seriesSourceValue"}]}'`
  resolves the element-config path). The value must be **JSON text** (a string output, e.g. Node
  `return JSON.stringify([...])`); a list output reaches the chart and draws nothing. The chart's `height` needs
  a CSS unit (`"300px"`): a bare number draws an empty card. A stepper's `onStepChange` (Trigger process) is a
  good place to load it: the chart element itself has no events.
- **Stepper built over the API**: the stepper's `steps` config keeps the template default `["Step1","Step2"]`,
  so the designer shows only two step headers even when three `step` children exist; set it to the step
  labels. A `button` nested in a step is created with `section: "footer"` and renders after every other field
  of that step; set `section: "body"` to keep it where it was declared.
- **`goToNextStep()` / `goToPreviousStep()` on an API-built form: fixed in the tool on 2026-11-15.** The
  runtime builds a callable only for a data-model attribute of type FUNCTION
  (`1c2fd144-836e-419a-aa25-9e624a4c7e40`, `hidden: true`, as the designer writes it); the builder wrote
  these as strings, so the call threw `... goToNextStep is not a function` and the published form greyed
  out every control after that JS error. `form-create` / `form-edit` / `form-add-element` now write
  FUNCTION, and a form built only over the API advanced its stepper from `goToNextStep()` on the live
  runtime (measured 2026-11-15). A form built by the tool BEFORE that date still carries the string type:
  rebuild it with `form-edit`, or open it in the designer, Save, Publish.
- **Designer: Publish is disabled after any edit until you Save.** Save stores the template as a draft
  (`status 0`); Publish sets it back to `1`. A reset script that restores a form over the API must also send
  `--status 1 --state true`.
- **Trigger form is only offered on form-level events** (onLoad, onBeforeSubmit, onAfterSubmit), not on element
  events (those offer Trigger process, Trigger JavaScript, Map form variable, Data store operation). In its
  "Map forms data" panel the target form's field shows as an `Unknown` chip, yet it works: an onAfterSubmit
  Trigger form created a submission of the other form carrying the mapped value. Read submissions with
  `get-form-by-pid-all --pid <formId>`; values sit in `data.valueMap`, keyed by each element's value-config id.
- **Interval (ms)** is shown only on `onReady` triggers (the chat has one); every trigger has Debounce (ms).
- **Query-string prefill also works for a select** (`?session=Afternoon` picks the option), not only inputs.
- A public form opened in a browser that is signed in to PROCESIO shows `Workspace: <the user's personal
  workspace>` in its header; signed out, no workspace line.
- After a submit attempt with an empty required select, its "This field is required." stays visible even
  after an option is picked (the value is taken; only the message is stale). Avoid the empty required field.
- Designer element overlay: the copy icon (`.form-builder--element--overlay--header--left`) duplicates the
  element right below it with the same label and settings and a new name (`input1`); the overlay's cross
  deletes the element at once, no confirmation. Duplicating then deleting by position deletes the original if
  the selector picks the first match: address the copy by its new id.

## Webhooks in the UI: listen vs manual, answering the caller, filter rules; API keys and the run call (2026-10-29)

Measured on the live web app and the Web API.

**Creating a webhook (Automation > Webhooks > Create webhook)**
- The name refuses special characters, `/` included ("Error: special characters are not accepted"). The API
  (`POST /api/Webhooks`) accepts a name with `/`, so an API-made webhook can carry a name the UI rejects.
- Two ways to get the payload shape: **Start listening** (default) or, in the button's arrow menu, "I want to
  manually define webhook payload" (a JSON editor, then Generate data model). `GET /api/Webhooks/{id}` shows
  `type: 0` for listen and `type: 1` for manual.
- ⚠ **Only a listening webhook has Configure Response** (Handshake response body, Custom response body). A
  manual-payload webhook shows no Configure Response at all, in create or in edit, and its
  `customResponseConfig` stays `null`.
- **Advanced configuration > Capture on webhook: Headers, Query parameters** (both ticked by default, listen
  mode only; DTO `hasHeader` / `hasQuery`). With them on, assigning the webhook creates three variables: the
  payload one plus `<name>_params` and `<name>_header` (Json).
- Start listening is disabled while Configure Response is open ("Close Configure Response panel to Start
  listening for events"). The listen screen runs a 5-minute timer and receives the sample event over the push
  channel (`notifications.procesio.app`): a browser that blocks it never sees the event, although the POST to
  the launch URL answers 200.

**What the caller gets back**
- Custom response body, Static response (JSON), defaults to `<%request.content%>`: the caller gets its own
  request echoed (`customResponseConfig: {"configType": 1, "config": "<%request.content%>"}`). Ctrl+I in that
  editor opens a selector with `request.content`, `request.headers`, `request.params` and `response.content`
  (list<Object>).
- ⚠ **`<%response.content%>` makes the launch wait for the process** and answer with the process's own
  Custom response (designer side tab Custom response, flow field `customResponse`) as a JSON list, e.g.
  `["Welcome, Ana"]`, in about 1.1 to 1.4 s for a one-action process.
- A manual webhook, or one without that template, answers an empty 200 at once, even when the bound process
  sets a Custom response.
- ⚠ **With `<%response.content%>`, an event the filter rules reject gets no HTTP answer at all**: the call
  was still open after 400 s. A malformed template (a stray `>`) also left the launch hanging.

**Assigning (designer side tab Webhooks > Assign webhook)**
- The local variable is an **input** variable (`type: 10`) of the webhook's data model, renameable in the
  panel; the binding's `webhookVariables` entry is `variableType: 3` (Body).
- Filter rules: the left operand picks an attribute of the payload, operators start with equals / does not
  equal / contains / belongs. A non-matching event starts no instance (without `response.content` its caller
  still gets an empty 200).
- A webhook-started instance shows `Submitted by: Webhook: <name>` in Process instances.
- ⚠ **Unassigning (clear Select webhook, save the panel, save the process) also removes the webhook's
  variables from the process**; actions bound to them are left pointing at nothing.
- Deleting a webhook still bound to a process is refused: `400`, `statusCode 501`, "User is not authorized
  for the requested action.", target "Webhook with the id : <id> is used inside flows".
  `GET /api/Webhooks/{id}/used` lists the processes that hold it.

**API keys (Automation > API Key)**
- Up to 25 keys at a time (page text). Create API Key asks for an optional **Name** (DTO `label`); the
  generated **Key handle** is DTO `name`. The value is shown in the table once, with a warning that it is
  encrypted after you leave the page; a pencil renames, the bin asks "Revoke API key?" (Revoke).
- `POST /api/Projects/{id}/run` with headers `key` = the handle, `value`, `workspaceid` and body
  `{"payload": {<inputs by name>}}`. A `workspace` header with the workspace NAME (as the public docs page
  describes) answers 403. `?runSynchronous=true` answers with the process's Custom response body as it is
  (a bare JSON string such as `"Welcome, Ana"`) when one is set; without it you get `{"instanceId": ...}` at
  once.
- CORS on webapi allows the origin `https://procesio.app` for both the launch URL and the run call, with the
  headers `key, value, workspaceid`, so a page on procesio.app can send either request with `fetch`.

## Forms: user task forms, assignees, approvals and the task inbox (live, 2026-10)

- **Type**: `type` 0 = user task, 1 = general (list badge "user task" / "general"). Assignees live on a
  `section`, a stepper `step`, `tabs` and a data `table` (`assignee`, `assigneeReplacement`); the `approval`
  element has its own `approver`, `approverReplacement`, `commentRequiredOnApprove`, `commentRequiredOnReject`.
  `form-set-element-config` sets all of them and re-derives the form's top-level Assignees.
- **A form with assignees is private only**: the designer greys out Make form public. Preview as lists the
  assignees plus "Unassigned member"; for an unassigned member an approval is drawn greyed out, and a section
  with visibility "Only task assignees" is not drawn at all.
- **A user assigned to a later step sees all their steps at once** when they open the form's base URL (the
  approval replaces Submit), so one account can never send a task to its own inbox through the page. A form
  whose earlier section is assigned to someone else shows that section read only.
- **What the page sends on Submit**: `POST /api/form` with `{id, pid, chainId, chainStage, chainData[0]{startOn,
  state, userId, elements, valueMap}, workspaceId, name, data{elements, valueMap, ...}, nextStep,
  overrideAssignees[{stepId, orderId, users[{userId}], type}]}` (type 1 = assignee, 2 = approver). The CLIENT
  sends `overrideAssignees`, and the server keeps them as the instance's assignees: changing the template's
  assignee afterwards does not move a pending task. The form snapshot travels twice (`data.elements` /
  `data.valueMap` and `chainData[0].elements` / `valueMap`); the review page draws the answers from `data`.
  Replaying a captured body with new `id`/`chainId`, new answers and the wanted user in both snapshots and in
  `overrideAssignees` files a real pending task (a test fixture for the inbox with a single account).
- **Inbox**: `GET /api/Form/assigned?awaitingAction=true` is the Open tab; without the flag it also lists
  instances the caller submitted. UI: `/admin/form-assignments` (Open / Completed, Review button), the review
  page is `forms.procesio.app/forms/assignments/<instanceId>`. The inbox is per user, so every test run by the same
  account in the same workspace lands in one list; its search box filters by form name after a short debounce
  (about 3 s), and leaving the page drops the filter.
  The Completed tab's first load can take about half a minute (then it is fast for a while), and while it
  loads it shows its empty state ("You have no assignments yet!"), not a spinner: wait for a real row,
  not for the page, before reading it or filming it.
- **Assignment email**: from `nocode@procesio.com`, subject "Form action request from <name>", body "New Form
  Assignment ... Complete form", link `procesio.app/admin/form-assignments/<instanceId>#<workspaceId>`. Sent with
  no configuration. "Set form notifications" (designer right rail) is separate: addresses + submitted / failed.
- **Comment required on reject**: the comment placeholder becomes "(required on reject)" and Reject stays
  disabled, with the tooltip "Please make sure that required comment is set", until a comment is typed.
- **Submissions**: `/admin/forms/submissions/<formId>`; the default view shows submitter, stage, assignees,
  approvers, step; View data shows one column per field. Export to Excel downloads
  `export_form_<name>_<ms>.xlsx` (sheet "Data": Submission date, one column per field label, the approval as
  "Approved (<comment>) by <user> at <date>"). Deleting the form template deletes its instances too.
- **Dashboard app** ("Mark as an application", designer right rail): a `FormApplication` with `type` 2, needs a
  name and an image (upload, or a URL; an `.ico` URL renders as a broken image). It saves on its own (no form
  Save/Publish); remove with `DELETE /api/FormApplication/{id}` (`get-formapplication-all-by-pid`). Apps with
  `isProcesio: true` (for example the RSign card) belong to another workspace and show on every workspace
  dashboard: these are the "global forms" PROCESIO publishes; the endpoint that publishes them is internal.

## Data Store in the designer, the viewer and forms: seven measured behaviours (2026-10)

Measured while filming a Data Store tutorial in a clean workspace (UI and REST, same build).

- **A Data Store action's store list is frozen when the action is DROPPED.** The node saves the option list the
  `OnReady` event returned (`POST /api/actions/event`), and reopening the designer does not ask again: a store
  created after the drop never appears in that action, reload or not. An action built over the API (process
  builder, `put-projects`) never ran the event, so its list is EMPTY ("No data available"). Drop a fresh action
  from the toolbox after the store exists. The form designer's "Select data store" list is live (it has a
  reload button), so this is a process-designer trait only.
- **The store-name rule differs between UI and REST.** Create Data Store refuses `/` ("Error: special characters
  are not accepted") and spaces ("Error: space is not accepted"); `POST /api/DataStore` accepts both.
- **Form events do not run in Preview.** Preview made no call to `api/Form/dataStore/.../rows`, so a table fed by an
  `onLoad` Data store operation stays empty there; the published form URL
  (`https://forms.procesio.app/forms/<formId>#<workspaceId>`) runs it. Save leaves a draft; Publish is needed.
- **A form table is fed through its `value`, not the element.** In "Map data and filter rows", Rows must point at
  `form > fields > <table> > value` (the list); picking the table node itself saves a 3-segment path that renders
  "Row is empty". Give the heading and the table different names, or the picker shows two identical entries.
- **The anonymous form path reads AND writes every store in the workspace.** With only the public form's
  `formTemplateWorkspaceId` + `formTemplateId` headers (no auth), `POST /api/Form/dataStore/{id}/rows/filter`
  returned 200 for a store the form does not reference, and `POST /api/Form/dataStore/{id}/rows` inserted a row
  into it (`affectedRows: 1`). Extends the read-only measurement above to writes.
- **The viewer shows DateTime values as UTC converted to the browser's zone.** A value written
  `2026-10-01T09:00:00` displays as 12:00 PM in a UTC+3 browser, and Edit Mode's date picker shows the shifted
  time too. Committing an edit to another column of that row left the stored value unchanged.
- **A process with no input variables runs at once** from the designer's Run button (no Run Process dialog), and a
  CSV import into keys that already exist updates those rows (UpdatedOn changes, the count stays the same).
- **Where builder:** the badge between two conditions toggles AND/OR, and its tooltip reads "AND has priority over
  OR in evaluating conditions". Measured on a Select: `City = X OR Amount > 1000 AND Paid is false` returned the
  AND-first count. `is false` takes no value; the operator list depends on the column type.

## Form Designer in the web app: behaviour seen while filming a form tutorial (2026-10)

UI facts of the Form Designer (`/admin/forms/designer`), measured by driving it, not from the docs:

- **A new form is private** (`isPrivate: true`) and is a draft until Publish. Publish shows only a toast ("Form was published successfully."), no dialog, and creates **no** `CustomUrl` entity: the Share form panel shows `https://forms.procesio.app/forms/{formId}#{workspaceId}`. No custom-URL or short-link field appears in the designer when the workspace and master have no custom URL configured (`GET /api/CustomUrl/MasterWorkspace` and `/Workspace` both empty).
- **Custom and tiny URLs in the UI: two names in the master, then one per form.** With the MASTER workspace active, the sidebar has **Custom URLs** (`/admin/custom-urls`; the route redirects to the dashboard from a sub-workspace): "Customize Master Workspace URL" (input, Generate, Save, delete) and "Sub Workspace custom URL" (pick a workspace, then its own input, Generate, Save, delete). Each Save toasts "Custom URL was saved."; a taken name toasts "This custom URL is already taken."; allowed characters are A-Z, a-z, 0-9, `_` and `-`. The designer's right-hand rail then shows a **Custom URL** tab (`button[aria-label="Custom URL"]`, icon `dataset_linked`) on a SAVED form, and only when both names are set (store getter `isCustomEntityUrlAllowed` = master URL and sub-workspace URL both non-empty, loaded with the workspace). Saving the form's part there ("Customize Form URL") mints the tiny code, shown read-only as "Tiny Form URL", and the share menu (header share icon, and the form list's row menu) gains "Copy/Open **tiny** URL" and "Copy/Open **custom** URL". The three addresses all open the same form: `forms.procesio.app/forms/{id}#{ws}`, `forms.procesio.app/{tiny}`, `forms.procesio.app/{master}/{workspace}/{form}`; a form custom URL works on an already published form with no new Publish. The personal workspace has no master, so it never gets a custom URL (see the personal-workspace note above). Read back over the API: `GET /api/CustomUrl/Workspace/master` (the master's record, readable from a sub-workspace, where `GET /api/CustomUrl/MasterWorkspace` answers empty), `GET /api/CustomUrl/Workspace`, `GET /api/CustomUrl/FormTemplate/{formId}`; delete by the RECORD id (`DELETE /api/CustomUrl/MasterWorkspace/{id}` scoped to the master workspace).
- **Share form** holds Form URL, Iframe embed code, and two switches, `Make form public` and `Hide branding` (the "Built with PROCESIO" bar under a published form). The switches are `input[role=switch]` of zero size inside a `label`; click the `.pds-c-input-group--selection` span next to them.
- **The form list groups by the name part before "/"** into a folder row that starts collapsed. A search that matches one form shows it flat; two or more matches come back grouped and collapsed again, so a script must open the folder row.
- **Duplicate** (row menu) makes "<name> (Copy)" as a disabled draft (`status 0`, `state false`). Delete asks for confirmation ("Delete "<name>" form?").
- **Heading and Paragraph text are Monaco editors** in the element settings (a 1-px hidden textarea): click `.monaco-editor .view-lines`, then select all and type. A heading's text field is not an `<input>`.
- **Drop slot rule:** dropping a toolbar element over an existing element inserts it BEFORE that element. To append at the end, drop just under the last top-level element (in the gap above the button row); dropping on the button row itself does nothing. Drag from the element's preview card in the toolbar, not from its label text.
- **Save and Publish in the topbar** (read in user-playground `modules/Form/components/Topbar` and `Builder`, confirmed by driving them on 2026-11-30): both send `PUT /api/FormTemplate` with the definition rebuilt from the designer's own state: `dataModel` re-read from the data type of the form's first variable, the saved queries no event uses dropped, `code` AES-encrypted again. Publish is the same save with the published status, and it stays disabled until the form counts as saved. The buttons are `.pup-form-builder-topbar button.pds-c-button`; their text content holds more than the visible word, so match "Save" / "Publish" as a substring (an anchored regex matched nothing). `procesio form-designer-save` presses them and confirms each by the PUT's answer.
- **Columns** starts with four columns; the settings list them with a delete icon each. A field dropped on `#column1` lands inside it.
- **Select input > Data Source**: Source type is Static list, JSON or URL; a static list is a Label/Value table that adds an empty row after each filled one (`input[placeholder='Insert label']`, `'Insert value'`).
- **Button** default Action is Submit; a published form's submit shows the Personalize messages text "Upon submission (no approval pending)" and lands in Submissions with one column per field.
- **Theme > Colors** has a Light and a Dark set. A viewer in dark mode (the app's appearance menu: Light, Dark, System, high contrast; the public form page has the same menu) gets the Dark set.
- **Custom CSS classes**: every class name in the form's CSS (Switch to code > CSS) is offered under the element's Styling > Apply CSS classes, and is put on the element's wrapper div (so style the inner control, e.g. `.pill button {...}`). The theme's own border radius wins unless the rule is `!important`.
- **Date-time input** settings: Mode, Inline view, Min/Max value, Available and Disabled intervals, Minute interval. The picker on the live form has a "Today" button.
- **File upload** settings: Allow multiple files upload; Validation holds Required, Max file size, Allowed file types.

## v3.1.0 / v3.2.0 production wave (2026-11-02): signing in forms, feature flags, the collation fix

Backend services went to v3.1.0 on 2026-11-02 (Web-Api also v3.2.0 the same day, Process-History
v3.1.0 on 2026-10-27 and v3.2.0 on 2026-11-02); user-playground v1.116.0 (pins ui-builder 0.194.0,
design-system 0.158.0); form-runtime v1.31.0 (2026-10-28) and v1.32.0 (pins ui-builder 1.46.0,
design-system 1.37.0). The tool was aligned on 2026-11-03 (previous alignment: the v3.0.0 wave above).
`procesio-release report --since <date>` reproduces every check below.

### What was not announced
- ⚠ The Releases PROD posts are not the full list: form-runtime v1.31.0 and v1.32.0 (the public form
  host, where document signing actually runs for whoever fills a form) and ui-builder v1.43.0 reached
  prod without a post. Diff the PROCESIO org's stable GitHub releases against the posts
  (`procesio-release unannounced`) every wave.
- Pre-releases then pending (not prod): Web-Api v3.3.0-rc.1 (`GET api/Workspace/{parentId}/subworkspaces/limit`
  -> `{maximumSubWorkspaces, subWorkspaceCount}`; 403 "Unauthorized" on sub-workspace reads for a
  `parentId` that is neither the active workspace nor its master; master-create refusals forwarded),
  Authentication-Proxy v3.2.0-rc.1, Test-Action v2.1.0-rc.1 (infra). Re-check at the next wave.

### Two ui-builder lines in prod at once
- ⚠ Forms are DESIGNED on the legacy line (user-playground pins ui-builder 0.x) and FILLED on the main
  line (form-runtime pins 1.x): user-playground v1.116.0 redirects every form route (public, private,
  assignments, submissions) to form-runtime. The FormBuilder mock is the same on 0.194.0 and 1.46.0
  (only formatting differs), so the goldens fit both; behaviour still differs between them: only the
  main line has the dynamic-row fix below, and custom CSS is unscoped in FILL/APPROVE on the legacy
  line but scoped on the main one. A signer placing their own signature spot was legacy-only until
  ui-builder 1.47.0 (form-runtime v1.33.0).
  `procesio-release fe-pins` reports both pins and whether the tool's mock still matches them.

### Feature flags (`GET /api/Features`)
- Answers `{customActions, dataStore, forms, executionEnvironment}` to any signed-in caller (no
  permission). `customActions` is "a NuGet store is configured"; the other three come from the
  Web-Api `FeatureFlags` configuration section, and a flag that section leaves out counts as OFF. Prod
  had all four on (2026-11-03). `procesio features` reads them.
- ⚠ A switched-off feature answers HTTP 400 `[{"statusCode":1013,"value":"This feature is disabled on
  this environment.","target":"DataStore"|"Forms"|"ExecutionEnvironment"}]`, never a 404. The tool
  reports it as error code `feature_disabled` with `features_disabled` and a hint; no argument fixes it.
- `dataStore` off: every Data Store, row, CSV and form-data-store endpoint (lists too). `forms` off:
  every form controller, including signing and the anonymous form endpoints, custom URLs that resolve
  to a form, and the restricted data-store read for a form. `executionEnvironment` off: its analytics,
  Thread subscription plans, and changing `maxThreads` on a Thread-licensed workspace.
- ⚠ With `dataStore` off, saving or duplicating a process that holds a Data Store or Query Store action
  is refused with 1013 (drafts too); with `forms` off, the same for a Form Trigger action. Import skips
  those flows and export leaves the stores or forms out. Gated operations disappear from Swagger.

### The Web API's coded error list
- ⚠ The Web API's own refusals are a JSON LIST `[{"statusCode": <code>, "value": "<message>", "target":
  <field or feature>}]` (codes from its error_config: 502 invalid parameters, 711-716 signing, 1013
  feature disabled, ...). The tool used to report these as a bare "HTTP 400"; since 2026-11-03 the
  message is `value (code N) [target]` and `details.procesio_codes` lists the codes. Verified live:
  `GET api/form/signing/envelope/{id}/document?version=bogus` -> "Invalid request due to missing or
  incorrect resource parameters. (code 502) [version]".

### Document signing in forms: usable end to end
- The element is live since user-playground v1.116.0 + form-runtime v1.32.0 (the API since v3.0.0).
  Golden `dto/form/elements/document-signing.json`, recipe `FORM-DEV-GUIDE/11-DOCUMENT-SIGNING.md`,
  lint `formlint.lint_document_signing`, upload `form-signing-upload-document`.
- Contract changes on the envelope: `orderMode` is REMOVED (v3.2.0; ignored if sent, absent from
  responses); signing order is the parties' `orderIndex` (lowest first, equal values sign in
  parallel). `SigningPartyDto.declineReason` (read-only) carries a declined signer's reason.
  `SigningSessionDto.placesOwnSignature` + `SubmitSignatureDto.signatureSpot {page,x,y,w,h}`: a
  signer the preparer placed no SIGNATURE spot for sends one when signing.
- New answers: sign without a required `signatureSpot`, or a send that dropped a signer the designer
  named -> 400 714; `signatureSpot` from a signer who already has a spot, a spot off the page, a draft
  spot on a missing page or for an unknown party -> 400 715 (was 409 711); `document?version=` outside
  `current|signed|source|my-step` -> 400 502 (was served as current); a send with NO signers completes
  at once (SENT, DOCUMENT_STAMPED, COMPLETED; 200) instead of 409; an unrenderable document -> 400 716
  and the envelope stays DRAFT. Signatures are stamped at their own aspect ratio; a block's rows print
  as close lines above the signature; signing e-mails come from the platform's system e-mail workspace.
- ⚠ The element never sends the envelope: the host does it at form submit. A submission made only over
  the API must call `POST api/form/signing/envelope/{id}/send?formId=<form instance id>&rowVersion=<n>`
  itself, or the signers are never notified.
- Public signing uses the `x-signing-token` header returned once by the public envelope create; there
  is no public decline. `FormAssigneeType.SIGNER = 3` is written only by the Web API (SIGNER assignees
  sent with a submit are dropped); a submission at its signing step lists as "pending signature".
- The upstream API reference (`docs_info/API-DOCUMENTATION/endpoints/07-forms.md`) was corrected on
  2026-11-03 (no `OrderMode`, the 400 714/715 answers above, 409 712 as "try again", 204 on a draft
  discard) and re-synced with `procesio-release api-docs-sync --write`.
- Own-signature placement reached the prod form runtime on 2026-11-04, unannounced: form-runtime
  v1.33.0 pins ui-builder 1.47.0, which also drops the "Every signer needs a signature on the document"
  block, so a SIGNATURE spot per signer is optional. Measured: over the API a signer seeded with no
  spot gets `placesOwnSignature: true`; their sign answers 400 714 without `signatureSpot`, 400 715 past
  the last page, and COMPLETED with a signed PDF once placed. In the runtime: click to place, then the
  Sign dialog. Upstream's element reference (ai-ready `FE/.features/forms/document-signing.md`)
  describes this, and its other facts are in the recipe.
- A FILLER with no spot and `setupEditable: false` on a public form was stuck on v1.33.0 (no Sign
  button, the submit blocked). Fixed in form-runtime v1.34.0 (ui-builder 1.49, PRC-5954, prod
  2026-11-16): measured 2026-11-30, the filler clicks the PDF to place the block, signs, and gets Place
  again. The lint warning for it was removed then (see the v3.3.0 wave section).

### Data Store collation (measured 2026-11-03)
- Data-Store v3.1.0 creates databases and tables in `utf8mb4_0900_ai_ci`, the driver's session
  collation, so `SET @c = 'x'; ... WHERE TextCol = @c` works in a Query Store script on a NEW store
  (measured: status 50, `COLLATION(col)` = `utf8mb4_0900_ai_ci`).
- Stores created before 2026-11-02 are NOT converted by the release itself: they keep
  `utf8mb4_general_ci` and the comparison keeps failing with "The query could not be executed."
  until `9_datastore_v3.1_ConvertDataStoreTablesToUtf8mb40900AiCi.sql` (DataBase-Update) runs on that
  installation. On prod it ran on 2026-11-03, a day after the release: a retest on a store from
  2026-09 then answered `COLLATION(col)` = `utf8mb4_0900_ai_ci`, and `SET @c = '<value>'; ... WHERE
  TextCol = @c` matched its row with no `COLLATE`. On any other installation (on-prem, client), check
  `SELECT COLLATION(col)` and keep `COLLATE utf8mb4_0900_ai_ci` on a text-variable comparison while a
  column still answers `utf8mb4_general_ci`. The script stops with 1062 on keys that collide under
  the new collation.
- ⚠ The new collation is NO PAD: trailing spaces count (`'abc'` and `'abc '` are different keys, and a
  filter without the space misses a value stored with one). Comparisons stay case- and
  accent-insensitive, `Æ` equals `AE`, and emoji are distinct.

### Workspaces and accounts
- `POST api/Workspace` (sub-workspace create; Swagger now says MasterWorkspace.Create, was .Write),
  `PUT api/Workspace` and `PUT api/Workspace/any/{workspaceId}` return the Authentication-Proxy's
  refusal with its status and text, e.g. 400 "There is already a sub-workspace with this name.",
  "There are too many subworkspaces in the selected master workspace.", "Invalid workspace name.",
  "The default workspace configuration is required.", "Invalid default workspace configuration.". A
  5xx or bodyless refusal keeps its status with "Unable to create sub-workspace!" / "Unable to update
  workspace!". Before: a generic 500, and a rename was saved before that 500.
- A workspace PUT without `defaultWorkspaceConfiguration` keeps the stored defaults (200).
- Deleting a sub-workspace frees the master's slot at once; before, the master kept counting it for up
  to 24 h and a master at its limit could not create a new one.
- Account-activation and complete-account links expire after 48 h (was 72 h).

### Connectors, data types, custom actions, history
- ⚠ OAuth2 credential authorization: the `state` is bound to the user who started it, valid for 10
  minutes and usable once, and the callback needs that same user's PROCESIO session in the browser.
  Start and finish it in one signed-in browser. Failures redirect with `?error=` "Sign in to PROCESIO
  in this browser, then authorize the credential again." or "Request is not valid. The authorization
  expired or was started by another user. Please authorize again."
- `POST api/DataTypes/generate` and `generate/file` (a data model from a JSON sample) no longer type
  file-shaped objects as File (only webhook payloads get File detection), and an empty array becomes a
  list of Object instead of being dropped.
- ⚠ A custom action (.nupkg) that declares an `AZURE_STORAGE` credential (bound through
  `Credentials_Custom` by template GUID) receives NULL, with no error and no log line: Action-Execution
  has no builder for it (documented as a known gap in v3.1.0). The built-in Azure Storage connector,
  which runs in Process-Execution, works.
- Process-History: a move to history now writes everything to history first and deletes the live copy
  last; a step that cannot read its data stops for a retry instead of archiving with gaps, so such an
  instance stays under `/instances` longer (still force-moved after 7 days).
- Call Subprocess: the parent's child link (a Redis key) is removed when a child ends, also when it is
  stopped by the user. No API reads it; instance lists, outputs and counts are unchanged.
- Query Store reference errors, raised before the query runs (chip bindings): "The query references a
  Data Store that is not available. It may have been deleted, or it may belong to another workspace.",
  "A column referenced in Data Store '<name>' no longer exists. It may have been deleted or
  re-created.", "The query contains a reference that is configured more than once. ...", "... that
  cannot be read. ...", "... that is no longer configured. ...". In a run the action ends in ERROR
  with "Error while building input model: <message>". Script actions (Node, Python, Ruby, JavaScript)
  are not affected; the release note "CodeEditorMapper rethrows a binding failure" was a docs fix.

### Form runtime behaviour (form-runtime v1.31-v1.32, ui-builder 1.44-1.46)
- An unresolved loop or child element value reaches a process data-model value as `null` (was
  `undefined`).
- A form script's first data-store operation loads the stores; with none available it throws "Data
  store operations are not available.".
- Submit, validation and triggers flush pending debounced inputs instead of waiting fixed delays, and
  form-level assignee triggers finish before the submit.
- Dynamic rows (main line only, so filling): the "loop item" / "loop fields" mapping attributes return
  the correct OUTER row when a trigger fires inside a nested row, and a script in a nested row that
  writes an outer-row field writes the right row.
- The signature dialog offers Draw / Upload image / Type; an uploaded image is redrawn as a PNG of at
  most 500 px. No config key controls it.
- The instance view no longer loads full action configurations (a UI change; no API parameter).

### Tool changes for this wave
- `features` action; error code `feature_disabled`; coded error lists parsed for every action.
- Form goldens regenerated from ui-builder 1.46.0 (mock, enums and theme in `docs_info/`, vendored
  `docs_info/ui-builder-main` refreshed): +`document-signing`; every control gains a `class` config (CSS
  classes on the wrapper; the builder takes `classes`); icon +`disabled`, side-panel +`buttonTooltip`,
  stepper +`goToPreviousStep`/`goToNextStep`; chart select `options` and placeholders as text. The
  generator now carries `options`/`accept`/`maxFileSizeMB`/`uploadEvent`/`downloadEvent` and resolves
  `FormBuilderEvent.*`, exported constants and `JSON.stringify(...)`.
- `form-signing-upload-document`; `lint_document_signing` on every form write.
- `data/endpoints.json` 296 operations (+`GET /api/Features`; the custom-URL operations now tag
  `CustomUrl`; signing summaries describe v3.2.0). `docs_info/API-DOCUMENTATION` mirrored from the
  upstream reference (now split into forms, documents, credentials, data store, data types, custom URLs,
  subscriptions, webhooks, notifications/API keys/transport, SignalR), with the tool's own measured
  additions re-applied by `procesio-release api-docs-sync` (overlay) and both indexes regenerated.

### Action-Core v2.2.0 (tagged 2026-11-03, not announced): a library prod can't use yet

Analysed on 2026-11-04, after this wave's alignment. Every service's latest stable tag still
references 2.1.0, so connectors stay on 2.1.0 with Newtonsoft.Json 13.0.4. ⚠ A package compiled
against 2.2.0 doesn't load on a 2.1.0 host, even if it uses nothing new: the rule and the
measurements are in `PROCESIO-CUSTOM-ACTION-NOTES.md`. The internal `procesio-release core-pins`
reads the versions and says when that changes.

| Service | Latest stable | Action-Core there | Where the 2.2.0 work is |
|---|---|---|---|
| Action-Execution (loads custom packages) | v3.1.0 | 2.1.0 | `main`, no tag |
| Process-Execution | v3.1.0 | 2.1.0 | `main`, no tag |
| Web-Api | v3.2.0 | 2.1.0 | v3.3.0-rc.2 |
| Test-Action (does not load custom packages) | v2.1.0 | 2.1.0 | `main`, no tag |
| user-playground (designer) | v1.116.0 | n/a | v1.117.0-rc.2 |

Measured on prod, read-only:

- ⚠ **The credential `label` filter is ignored with no error.** `GET /api/Credentials/list/{templateId}/count`
  gave the same count with and without a label no credential has, and `/list/{templateId}` and
  `/list/{templateId}/restricted` returned the same rows both ways. A caller trusting the filter gets
  every credential of that type. Rows have no `label` key either.
- The live Swagger (v1.19) has no `label` parameter on those routes, no `label` on `BaseCredentialsDto`
  and no schema with `credentialDefaults`. The live action catalog has no credential control with
  `credentialDefaults`, though Swagger is the stronger evidence because that key is left out when null.
- `URL` on the REST API credential template is still `isRequired: true`.
- `GET /api/Credentials/types/{id}` gives `be_id` only on nested children, and options have `name` and
  `value` with no `be_value`. The bundled API reference describes the next Web-Api, so these points carry
  a "not on prod yet" mark there.

Read in the source, or not measured:

- The next Action-Execution release moves to Process-Execution's HTTP client. Its known-issues entry
  says date-like strings in a custom action's request body will be sent as written instead of being
  reinterpreted as dates. (Measured since: true from Action-Execution v3.2.0, see the 2026-11-16 wave
  section, "Date-like strings on the way into a custom action".)
- Upload codes 270 to 273 for `CredentialDefaults` start at v3.3.0-rc.2. `errors.py` already prints
  coded lists, so they need no code.
- Main-QA could not be measured: the tool has no working login there, so v3.3.0-rc.2 is unverified live.

What moves when the hosts do, including the `label` gaps in `credential-create`, `credential-edit` and
`credential-copy`, is parked in the internal spec `todo/procesio-action-core-2-2-adoption.md`.

## Form Trigger and approval tasks raised by a process (live, 2026-11)

Measured on a process that holds an invoice and asks a person, driven through the real form runtime.

- **Binding.** `"Form Template": "<form template id>"` as a literal. `Form Id` needs a **guid**-typed
  variable (a string one fails validation with statusCode 142), `Result` a boolean.
- **It carries no data.** `TriggerFormAction` creates the instance from the template's own `Data`, and the
  action has no field mapping, so a process cannot prefill the task. Keep the held record in a Data Store and
  load it with a form-level `FORM_LOAD` `RUN_PROCESS`. Pass the field's current value as an input, so that
  reopening the task keeps showing the same record instead of the next open one. Several open tasks are
  therefore not tied one to one to records unless the record is stored per instance.
- **Tying a task to its record, one to one (measured with two open tasks, the newer opened first).** `Form Id`
  is the same GUID the review page holds as `instance.id`. Store `Form Id` on the record, and give the `FORM_LOAD`
  process an input mapped to the data-model path `<root>.<instance attr id>.<id attr id>` (read the ids from
  `Data.dataModel` of the form, under `instance` > `id`). The loader then finds the record by task id, and each
  task shows its own record whichever is opened first. Raise the task after the checks have finished, and write
  the record right after it, so a failed check leaves no task behind.
- **A task is a snapshot.** A template edit, events included, does not reach an instance raised earlier.
  When testing, delete the pending task (`delete-form-by-id`) and raise a new one.
- **Check that the record is still open before applying a decision (measured).** A decision can arrive for a record
  that stopped waiting for one: a task left open across a reset, a second tab, a repeated call. Without a check, a
  repeated approve produced the same document again, and a late reject marked an already issued record as rejected.
  Read the record first, and let a Decisional refuse anything not in the waiting status, with no write.
- **`FORM_LOAD` with `RUN_PROCESS` runs on the review page** (`forms/assignments/<instanceId>`) and its output
  map fills read-only fields. Write it with `form-update --data-file '{"events": [...]}'`, map rows as in
  FORM-DEV-GUIDE 06 (variable GUID left, value path right). `form-set-element-event` covers element triggers
  only.
- **On the review page every field outside a section assigned to the viewer is read only**, whatever its own
  `readonly` says, and nothing marks why. For corrections the approver makes, put those fields in a `section`
  with `assignee` set to the approver. Approve still submits fields and decision together, with no extra step.
- **Names that resolve in `form-set-element-event`:** `decision.response`, `decision.comment` (approval element
  named `decision`), `instance.currentUser.email`, `someParagraph.label`, `someViewer.src`.
- **A process can render a table in a form:** return an HTML string and map it to a paragraph's `.label`.
- **A File output mapped to both a `file-upload` value and a `file-viewer.src`** gives a download row and an
  inline PDF. Before the first run the upload shows its normal drop zone.
- **Two `heading` elements merge** into one line in the form header. Use one, and an `h3` in a paragraph for the
  rest.
- **To widen a form:** `.form-builder-view--content` carries the side padding (20 percent of the viewport), so
  overriding only the form's width pushes it off the right edge. Override that padding too, then set
  `.form-builder-view--content--form` and `--image` to `width: 100%` with a `max-width`.
- **Never `justify-content: center` on `.form-builder-view--content`.** It is a flex **column** with
  `overflow-y: auto`, so that centres vertically. Once the content is taller than the viewport, its top sits above
  the scroll origin and cannot be scrolled to: at a 900 px viewport the first controls of a long form were simply
  unreachable, with no error. It looks fine until a form's content grows, for instance a process-rendered table. To
  centre the form use `justify-content: flex-start; align-items: center`. A click from the `web` tool then times
  out on the hidden control, which is how this shows up in a test.
- **A top-level `button` renders after everything else in the form**, below any `columns`, whatever its place in
  `elements`. To keep a button beside the field it belongs to, put both in a `columns` row.
- **A `file-upload` has no `input[type=file]` until the chooser opens.** `web` `upload` times out on it; use
  `upload_via_chooser` with `button:has-text('Select file')`. To map the file into a process, bind the input
  variable of model `FileDataModel` to the upload's field name in `form-set-element-event`.
- **`goto` to the same URL with only a hash does not reload**, so a filled form stays filled between runs of a
  `web` step list. Go to `about:blank` first.
- **Which ids `process-edit` keeps (measured live, 2026-11).** Variables keep their id by name, ignoring case,
  through the same config, an added variable, and a change of type, `isList` or direction, so a form's
  `RUN_PROCESS` maps stay valid and need no rewiring. A new id goes to a variable that is really renamed, or removed
  and added back, to the generated `<actionId>_error` variable of each `onError`, and to every node, on every edit.
  A case-only rename keeps the id but needs `--allow-remove`, because the removal check compares names exactly.
  `node-replace-text` and the other `node-*` edits keep the ids. To check this yourself, compare variable by
  variable: an `all(...)` over the list fails on the error variable alone and reads as if every id changed. An edit
  that removes an action or variable also needs `--allow-remove`, otherwise nothing is saved and the old process
  keeps running. Actions are matched by name too, so renaming one counts as removing it.
- **A failed read of the live process stops `process-edit`.** The edit needs the live variable ids, so without
  them it writes nothing and reports the read's own status: going on would give every variable a new id and leave
  the removal check nothing to compare against. `--dry-run` still previews, with new ids, and names the failure in
  `live_read_failed`, so check that key before trusting the ids in a preview.
- **`User is not authorized for the requested resource.` can just mean a wrong id.** `GET /api/Projects/{id}` answers
  a process id it does not know with HTTP 400 and that text (`statusCode` 501, `target` `flow`), not 404. Check the
  id and the workspace before looking at permissions.
- **Verifying a private form when the saved browser session expired:** the runtime authenticates with the
  `__Host-procesio.access` cookie on the Web-API host, so a `web` storageState holding the CLI's cookie for that
  host opens private forms and the task inbox as the same user. The access cookie lives about 30 minutes. Never
  print it, and delete the temporary session afterwards.

## A process title comes back with Latin-1 letters as HTML entities (measured 2026-11)

A process saved with a title containing `Î` came back from `GET /api/Projects` with the letter as
`&#206;`. `ă`, `ș` and `ț` (outside Latin-1) stayed as written, and `î` in the process description was
not touched. Other Latin-1 letters in a title were not tested, so assume they behave the same. Choose a
title without one, or decode it before comparing names.

### Retry a Call API once inside a process (measured 2026-11)

- **`Time Out` on `Call API` accepts 60-3600 only.** A smaller value is refused by the designer
  validation (`LIMIT_RANGE`, "Please make sure that the value is between 60 and 3600"), so a
  "give up after 10 s" retry cannot be expressed with it; leave it at the default and retry on the
  status instead.
- **Pattern that saves and runs:** `Call API` (status -> integer var) -> rule `Decisional`
  (`EQUALS` 200 -> continue; default -> a `Join`) -> `Delay` (`{"Delay Type": "1", "Delay value":
  {"value": {"value": "3", "interval": 1}}}`) -> second `Call API` into the SAME body variable and a
  second status variable -> `Join` -> the parser, which takes `[retry][0] || [first][0]`. Give the
  first call `onError` -> the retry `Join`, so a connection failure or time-out also retries.
- **Never point an action's normal edge and its `onError` at the same node, a `Join` included** (measured
  on production 2026-12-15). The back end rejects
  the save with `Duplicate connection port! SourceId:<action>, DestinationId:<node>`. Route the error
  edge into a `Join` of its own, then that `Join` into the shared one.
- **`Call API` follows redirects.** A URL the server answers with 302 comes back as the 200 of the
  page it redirects to, so do not read "not found" from the status alone; check the body too.

### One email per person from a list, inside a process (measured 2026-11)

- **Shape that saves and runs:** a `Node` returns an array of plain objects through **`List Result`**
  into a list variable typed with a data model (create the model first with `datatype-create`, all
  string attributes) -> `For Each` (`For Each Item` = a NON-list variable of the same model, `In List`
  = the list, `Action timeout` set: the designer refuses an empty one) -> `Send Email` with `To`,
  `Subject` and `Body` bound to the item's attributes by path (`{"var": "item", "path": ["<attribute
  id>"]}`), `Body is Html` = true -> a `Data Store` InsertRows bound the same way -> back to the loop.
  Verified end to end: one real email out, one log row in.
- **Keep one bad address from stopping the batch:** give `Send Email` an `onError` edge into its own
  `Join`, and its normal edge into a second `Join`; the second `Join` leads to the log insert. A
  failed send then still writes its log row, so the next run does not retry it forever and the rest of
  the list still goes out. (A normal edge and an `onError` edge into the SAME node fail the save with
  "Duplicate connection port".)
- **`create-schedule` answered HTTP 500 (code 100)** for a cron schedule whose `recurrence` carried
  `isEndDate: true` plus an `endDate`. The same call with `isEndDate: false` and a `notification`
  block shaped like an existing schedule's (`emailList`, `isEnabled`, `onSuccess`, `onFail`) saved.
  Copy the shape of a schedule that `get-schedule` returns, and stop or delete a time-boxed
  schedule yourself when its window ends.

## Self-documentation fields: process purpose, action purpose, canvas shapes (measured 2026-11-11)

Measured with a PUT/GET round trip on a test workspace and read from the canvas-engine and
user-playground source. The tool writes all three on every `process-create` / `process-edit`
(`dto/process/selfdoc.py`, `layout/areas.py`); this section is the wire contract.

- **Process purpose** = the flow's `description` (top level, beside `title`). Persists on POST
  and PUT, as sent. The builder used to send `""` when an edit config omitted it, which
  overwrote the live purpose; it now carries the live value over.
- **Action purpose** = `actions[].customData.description`. `ActionDto` has no description field;
  the designer keeps it in `customData`, edits it in the Properties panel "Description" field and
  shows it as the node's hover tooltip. When an action is dropped on the canvas the designer fills
  it with the template's catalog caption (`GET /api/Actions` -> `description`, e.g. "Generates a
  GUID value."), so a description equal to that caption documents nothing. The builder never wrote
  this field before; it persists exactly as sent.
- **Canvas shapes** = `canvasData.shapes[]`, each exactly `{id, kind, position {x, y},
  dimension {width, height}, title, text, zIndex, style}`. `kind`: 0 rectangle, 1 ellipse,
  2 diamond. `position` is the TOP-LEFT. `zIndex` is clamped into the shape band [-1000, -1]
  (connectors are 0), so shapes always draw behind lines and nodes. `style` keys: `fillColor` /
  `borderColor` / `titleColor` / `textColor` (PIXI numeric colours), `fillAlpha` 0..1,
  `borderWidth`, `radius`, `titleAlign` (0 left, 1 centre, 2 right), `titleFontSize`,
  `textFontSize`. The title is drawn at the top, the text wrapped under it at 12px.
  `canvasData` also carries the viewport `{x, y, zoom}`.
- **The designer rebuilds both blobs from fixed keys on every save**: `customData` from the node
  (`type, name, description, icon, position, configuration, inputPorts, outputPorts, wasDropped,
  areaSize`) and `canvasData` from the viewport plus each shape's `toModel()`. Any extra key placed
  in either is lost on the next designer save, so nothing (a group id, a fingerprint) can be hidden
  there. Which actions an area holds has to be read geometrically: the rectangle that contains the
  action's centre.
- **Where things are drawn (measured on designer screenshots, 2026-11-11).** Every stored position
  is a TOP-LEFT in one coordinate space: a square / circle / diamond action's `position` is the
  top-left of its 48 px icon, with the name centred under the icon; a For Each's `position` is its
  frame's top-left, `areaSize` the frame, and its name sits about 26 px under the frame; a shape's
  `position` is its top-left. So an action's centre is `position + 24`. (An earlier reading of the
  canvas-engine source took an action's position for its centre; fitted that way, every area sat
  24 px up and left of its actions with their labels on its bottom border.)
- **Designer view = `canvas * zoom + (viewport.x, viewport.y)`**, with the stored `canvasData`
  viewport (a process the tool saved opens at 0, 0, zoom 1, so canvas (0, 0) is the window's
  top-left, under the 64 px header and the 80 px left toolbar). Dragging on EMPTY canvas pans it
  1:1 in screen pixels; Ctrl + wheel zooms. The pan stops as soon as the pointer leaves the canvas,
  so a scripted drag must keep both ends over the canvas. There is no fit-to-screen control.
  `process-screenshot` uses exactly this to frame a process.
- **The auto-layout engine writes an action's CENTRE into `position`.** The designer draws that
  point as the icon's top-left, so every top-level square action lands 24 px right and down of
  where the engine meant it. Between two square actions this cancels out. Next to a For Each
  (whose frame the engine does write as a top-left) it does not: the connector into and out of the
  loop has a visible 24 px jog. The For Each children's offsets (`FE_TOP`, `FE_START_PAD`) were
  calibrated on stored values from real processes, so a fix has to convert top-level actions only.
- The designer does NOT move shapes when a user drags actions; a re-layout through the tool does
  (`adapter.layout_flow` re-fits them).
- The platform rewrites some stored settings: a For Each `Action start time` sent as
  `2010-01-01T00:00:00Z` comes back `2010-01-01T00:00:00.0000000Z`. Any comparison of "did this
  action change" across a save has to normalise timestamps (and number vs string) first.

## Forms: `PUT /api/FormTemplate` replaces the whole template - a field left out is cleared

Measured on a QA build that has form queries: a PUT that omits a top-level field the GET
returned does not keep it, it clears it, and still answers 200. `Data` omitted -> the design
is gone (`null`); `Assignees` omitted -> no assignees; `IsPrivate` omitted -> the form becomes
public; `queries` omitted or `null` -> every saved form query is deleted, and form events that
run one then fail with `404`, code `1004`, "Query not found for this form template.".
`PUT /api/DataStore` behaves the same way for `columns` and `description`.

So a client that builds its PUT from a fixed key list silently drops every field it does not
list. The surgical form saves echo `queries` through `_OPTIONAL_PUT_KEYS` in
`handlers/form_code.py`, only when the GET returns it (older builds have no such field).
When the platform adds a new top-level template field, add it there too.

## Call API endpoints and synchronous runs: two traps (measured 2026-11-23)

- **A Call API endpoint keeps only one of a repeated query parameter.** An endpoint such as
  `/gmail/v1/users/me/threads/{id}?format=metadata&metadataHeaders=From&metadataHeaders=Subject` reached
  Gmail with the list collapsed, and Gmail returned no header at all. Ask without the repeated filter and
  filter the answer in a Node step, or pass the values in a form the API accepts as one parameter.
  The cause, in Process-Execution's source (`ExtractQueryParametersIfAny`, unchanged in v3.2.0): the
  query of a RELATIVE endpoint is parsed into a dictionary and a repeated key is joined with commas into
  one pair (`metadataHeaders=From,Subject`); an ABSOLUTE endpoint on the credential's origin with a
  repeated key fails outright with .NET's duplicate-key message.
- **A process with a Custom response, run synchronously, answered an empty body.** The Custom response was
  bound to an output string variable; `run-process --synchronous` (`POST /api/Projects/{id}/run?runSynchronous=true`)
  came back as `{"raw_text": ""}`. Without a Custom response the same run answers
  `{instanceId, status, variable: {<outputs>}, error}`, and a caller reads `variable.<output>`. The cause was
  not investigated; a caller that needs the outputs should not set one.


## Readers, runs, schedules and the save gate: what a test campaign changed (2026-11-25)

Learned when agents with only this tool built the same resources an AI assistant was asked to build,
and every result was verified independently. Each item names the rule, not the case.

- **A process GET wraps the flow.** `GET /api/Projects/{id}` answers `{"flow": {...}}`, and the tool's
  own saved answer adds `{"result": ...}` around it. A reader that takes the wrapper for the flow finds
  no actions and reports an empty graph or zero nodes with exit 0. Every reader now unwraps first and
  refuses input that has neither `actions` nor `flows`; `read-flow-graph`, `inspect-flow`, `layout-flow`
  and `verify-layout` accept a live process id.
- **Canvas areas and For Each frames are different things.** Areas are rectangles with a title in
  `canvasData.shapes`, and an action belongs to one by geometry. `area`-type actions are For Each frames,
  and their children are parented to them. `verify-layout` reports them apart (`areas`, `containers`,
  `area_titles`, `area_shapes`, `notes`).
- **Data Store column types are platform GUIDs** (boolean ...210, integer ...211, float ...212, double ...213,
  string ...214, datetime ...218, json ...220, object ...221, guid ...222, all `0317bfee-b2f5-4bde-bfe8-121212121xxx`;
  a data model id also works). A create or update with columns needs at least one `isPrimaryKey: true`,
  otherwise 400 / statusCode 502 / target `Columns`; a create with no columns needs none. `datastore-create`
  accepts type names and refuses a keyless column list before any request.
- **One action template's labels can be read cheaply.** `GET /api/Actions/{id}`, or
  `GET /api/Actions?actionFilter=<text>&getFullAction=true` (case-insensitive contains), return only the
  matching templates in full, instead of the ~280 KB catalog. Custom connector actions come from
  `GET /api/Actions/node?getFullAction=true&isCustom=true`. Setting `direction`: 1 input, 2 read and
  rewritten, 3 output; settings of type `ignore` / `auto` are written by the engine. Template names
  are not unique (list "Add" and number "Add"), so bind by `actionId`. `list-actions-catalog --template`
  returns one template's labels.
- **Runs leave the run list within minutes.** `GET /api/Projects/{id}/instances` holds live runs only;
  finished ones are under `/history`. `list-instances` now reads both, live first (the platform writes the
  history row before deleting the live one, so a run moving during the read is seen twice, not missed),
  merges newest first and tags each row's `source`; `--live-only` keeps the old read. `run-process`
  without `--synchronous` only starts the run and returns `{instanceId}`; the tool adds a `next` hint.
  Details: `PROCESIO-INSTANCE-HISTORY-NOTES.md`.
- **Run records do not describe the process.** On a run, `isValid` is false, `description` null and
  `active` false even for a valid, documented, active process; `get-instance-status` leaves the first two
  out (`omitted_fields`). Read them from the process.
- **Schedules.** `PATCH /api/Schedules/{id}/status?enable=true|false` answers 200 with an empty body.
  `GET /api/Schedules/{id}` has `status` but no next run time; only the list rows
  (`GET /api/Schedules?searchName=`) carry `nextDate`, `previousDate`, `endDate`, `processName`, `recurrence`
  and `recurrenceType` (UTC, no zone suffix). `nextDate` is null while a schedule is inactive.
  `set-schedule-status` reads both back. A create still ignores `"status": false` (the schedule comes
  back active), so disable it right after creating it.
- **The save gate on surgical writers.** `node-*`, `variable-*` and `process-rename` refuse a save that
  ADDS a blocking finding (runtime-validator rejection, a new designer error such as CODE_ERROR_SCOPE,
  a new leftover customData placeholder): `validation_failed`, exit 2, nothing written, the report in
  `details`. `--force` saves it stamped invalid. Findings the stored process already had do not block.
  A dry run reports `blocked` / `blocked_reasons` / `would_save`. `process-create` and `process-edit`
  (also `--dry-run`) return the gate report as `validation`, and a preview's `forced` reflects the flag.
  `sql-parameterize`, `sql-convert`, `rename-actions` and `relayout-process` share the same gate
  (`fevalidate.gate_save`); `rename-actions` compares findings without the node label (a rename changes
  only labels) and its one `--force` also skips the optimistic-concurrency check; `--no-validate` on
  rename/relayout skips only the runtime validator.
- **Decisional operators need their full runtime names.** `GREATER_THAN_OR_EQUAL` (no `_TO`) fails back-end
  validation with "Decisional action: ... Exception was thrown" (status 100), and the designer check does
  not catch it. Numeric `LESS_THAN` / `GREATER_THAN_OR_EQUAL_TO` on Integer operands validate and route
  correctly (measured 2026-11-25).
- **Setting a variable in a built process** uses the config's `mapData` (`{dest: source}` or
  `[{to, from}]` for an attribute), not a string action used as a setter. The `<actionId>_error` variable
  that `onError` creates can be referenced by other actions of the same config, including `.message`.
- **A form's public link is its own record, not part of the form save.**
  `POST /api/CustomUrl/FormTemplate {workspaceId, entityId: <form id>, entityType: 1, type: 3, url: <slug>}`
  returns the record with `tinyUrl`; the form POST and PUT ignore the form's own `CustomUrl` field. A personal
  workspace cannot hold one (400 `[{"statusCode": 1008, "value": "Not working on workspace."}]`), and a slug
  is unique per workspace (400 "Duplicate Entry. Please provide unique data."). Two addresses reach a
  public form: `<forms host>/<tinyUrl>` and `<forms host>/forms/<form id>#<workspace id>` (all zeros for a
  personal workspace); the slug alone or a bare form id shows "Form not found". The forms host answers
  HTTP 200 for every path, so prove a tiny URL with `GET <web api>/<tinyUrl>` instead: 200 with the form,
  404 unknown, 400 draft or disabled, 401 private. `form-create` / `form-edit` do all of this with
  `publicUrl` in the config and return it as `public_url`. `GET /api/CustomUrl/FormTemplate/{id}` for a
  form without a link answers 200 with an empty body.
- **Form submit maps.** RUN_PROCESS `inputMap` / `outputMap` sides are objects `{value, isList, path}`
  (`path: {}` on the process side, `null` on the form side); the designer writes `MAP_FORM_DATA` and
  Data Store maps as bare strings. A form's messages (thank-you text and title) are `Data.messages`, set
  with the config key `messages`. FormProcess calls are scoped by `formTemplateWorkspaceId`, which must be
  the form's own workspace (all zeros for a personal one).

## Data Store rows over REST and Query Store functions (measured 2026-11-29)

- `datastore-add-rows`: a DateTime value with a trailing `Z` (`2026-11-29T12:00:00Z`) is refused with 400 code 502 "One or more values are incompatible with the column type"; `2026-11-29T12:00:00` (UTC, no zone) is accepted. A Json column refuses a bare string ("Value for column '<c>' must be a valid JSON value."): send JSON TEXT (`json.dumps(value)`), which stores the value; objects and arrays are accepted as such. A duplicate key answers 409 code 1006 "A row with the specified key already exists." Composite primary keys are accepted on `datastore-create` and enforced on the whole tuple.
- Query Store and saved form queries accept `RANDOM_BYTES(n)` (OpenSSL random), so a session token can be drawn in SQL: `LOWER(HEX(RANDOM_BYTES(32)))` (64 hex characters, not guid-shaped) and stored as `SHA2(token, 256)`. A multi-statement Query Store that reads the page payload with `JSON_EXTRACT(@r, ...)`, draws the token, writes the session and returns one row ran in one call (status 50).
- Tool usage: `credential-create`, `process-create` and the other DTO actions take `--config-file <path>` (not `@path` in `--config`); `form-run-saved-statement` takes `--params '<json>'`.

## Credential labels on prod (Web-Api v3.3.0, measured 2026-11-30)

A credential instance carries `label`: the connector type it is labelled for. A custom action
whose credential component names a connector type (Action-Core 2.2 `CredentialDefaults`) lists
only credentials with that label, through `GET /api/Credentials/list/{typeId}?label=...` (and
`/count`, `/restricted`). Measured in the test workspace on a `zzz_` REST API credential:

- `label` on create is stored (trimmed) and read back on `GET /api/Credentials/{id}`; the list
  filter returns only labelled rows, and a label nothing has returns no rows (7 rows without the
  filter, 0 with an unknown label, so the filter is really applied, unlike v3.2.0, which ignored
  it).
- **A PUT without `label` wipes it**: the server stores an absent or empty label as null
  (`CredentialsInstanceService.NormalizeLabel`). `credential-edit` is desired state over
  `PUT /api/Credentials`, so it now reads the current label and sends it back unless the config
  names one (`null` or `""` clears it); `credential-copy` carries it. A label has at most 50
  characters (the column is `VARCHAR(50)`): 51 is refused with 400 code 131 "The credential label
  can have at most 50 characters." (target `Label`), 50 is stored whole (measured 2026-11-30). The
  config schema refuses a longer one before any request.
- The REST API template's `URL` is no longer required (`validations.isRequired: false`); options
  carry `be_value` and top-level fields `be_id` (the keys `CredentialDefaults` match on).
- `credentialDefaults` exists on action properties in v3.3.0 (`TabPropertyDto`), omitted when
  null, so the live catalog shows none until a connector declares it. Upload refusals 270-273
  (defaults on a non-credential property, malformed, unknown `be_id`, a secret field) get a hint
  from the tool's error mapping; they were not triggered live (no 2.2 connector built yet).

## v3.3.0 production wave (2026-11-16 / 17): the Call API origin rule, credential labels, saved queries in forms, the sub-workspace ceiling

Aligned 2026-11-30 (the previous alignment ran to 2026-11-15, `todo/done/procesio-2026-11-15-release-alignment.md`).
Prod runs Web-Api v3.3.0 (`procesio-release prod-build`). Spec: `todo/done/procesio-2026-11-16-release-alignment.md`.

**Released (Releases PROD posts).** 2026-11-16: Web-Api v3.3.0; Process-Execution, Action-Execution v3.2.0 and
Test-Action v2.2.0, all on Action-Core 2.2.0; Authentication-Proxy, Process-Monitor, Data-Store, Webhook-Service
v3.2.0; Process-History v3.4.0 (v3.3.0 on 2026-11-12); Scheduler, System-Notifications, Resource-Tracking v3.1.0;
user-playground v1.117.0. 2026-11-17: user-playground v1.118.0. Libraries: ui-builder 0.199-0.203 and 1.50-1.52,
procesio-design-system 0.161.0 / 1.39.0. **Not announced:** form-runtime v1.34.0 (2026-11-16, the public form
host, as every time) and External-Adapters v2.2.0 (2026-11-19; S3 / MinIO uploads of a stream of unknown length,
used by no prod service yet). **Pending pre-releases:** Web-Api v3.4.0-rc.3, Process-Execution v3.3.0-rc.4,
Process-History v3.5.0-rc.1, Process-Monitor v3.3.0-rc.1, Authentication-Proxy v3.3.0-rc.1, user-playground
v1.119.0-rc.3, form-runtime v1.35.0-rc.1, node-engine v1.12.0-rc.1.

**Checks (2026-11-30).** The designer (user-playground v1.118.0) pins ui-builder 0.201.0 and the runtime
(form-runtime v1.34.0) 1.51.0; the tool's mock, goldens and shell theme match both. `core-pins`: `can_move`
(the connector builder still pins 2.1.0, which loads). Upload namespace lists: no drift against Web-Api v3.3.0
(37 / 70). The form-code passphrase is unchanged on Main-PROD, QA and DEV. Swagger v1.19: 298 operations, the
index in step; against the 2026-11-02 baseline the wave adds `GET /api/Workspace/{parentId}/subworkspaces/limit`,
`POST /api/Form/dataStore/query/{queryId}`, `query:label` on the three credential list routes, typed answers
on the two sub-workspace reads, `label` on CredentialsDto and `queries` on FormTemplateDto (baseline re-saved).
Live action catalog: nothing new. All four feature modules on; 36 credential types. `refresh-endpoints`,
`ui-builder-sync` and `api-docs-sync` (ai-ready 2026-11-27) wrote nothing new: the same-day credential-label work
had already run them.

**Measured on prod in this alignment** (throwaway `zzz_` resources in the test workspace, deleted after):
- Call API on a REST credential (Process-Execution v3.2.0, PRC-5962/5963): relative endpoint appended to the base
  URL with its path; absolute on the base origin sent as written; absolute on another origin refused before sending.
  Written into "Call API - absolute URLs" above, with the no-base-URL case (the endpoint is then the whole URL and
  the credential's secret goes to it) and the cause of the repeated-query-key collapse.
- Credential `label`: at most 50 characters (51 refused, 400 code 131; 50 stored). The tool said 255; the config
  schema and the error hint now say 50.
- Sub-workspace ceiling: `subworkspaces/limit` answers `{maximumSubWorkspaces: 22, subWorkspaceCount: <n>}`; the
  count can exceed the maximum and is not the list's row count. See the note at the top of the sub-workspace cap
  section.
- Document signing: a public form's FILLER with no spot and `setupEditable: false` now places their own block and
  signs (form-runtime v1.34.0, ui-builder 1.49, PRC-5954); `formlint` no longer warns about it.
- Deleting a form leaves its CustomUrl record: `GET /api/CustomUrl/FormTemplate/{formId}` still returns it, the slug
  stays taken and `GET <web api>/<tinyUrl>` answers 400 (not 404) until
  `DELETE /api/CustomUrl/FormTemplate/{recordId}` removes it (then 404). Clean up a throwaway form's link that way.
- `/status` with `isArchived=true` on a same-day run: 400 code 450; the plain read with `getVariables=true` carries
  the values (corrected in `PROCESIO-INSTANCE-HISTORY-NOTES.md`).

**Read in the source, not measured:**
- Web-Api v3.3.0: a predefined OAuth2 credential's URL is always required (400 code 113 "Required credentials
  fields should not be empty.", target the URL field); a present base URL must be absolute http(s) (code 112, now
  "The base URL must be an absolute http or https URL."); a test connection with no base URL needs an absolute test
  endpoint (code 128 "This credential has no base URL. Enter an absolute test endpoint to test it."). Credential
  refusals that used to come back with an empty message now carry one: 116 "The credential configuration is not
  valid.", 149 "The value is not in the expected format.", 201 "File size exceeds the allowed limit!", 203 "File
  extension is not permitted!", 204 "File name is invalid.", 209 "File not found. Please check if any files were
  uploaded.", 210 "File upload to bucket failed!", 450 "Database requested information not found." (the tool
  prints the server's text, so no mapping was needed).
- `POST /api/Form/dataStore/query/{queryId}` (anonymous, behind the Data Store and Forms flags) runs a form's saved
  query; a template save validates every query (400 code 502, target `queries[i] '<name>': <problem>`). Already in
  `PROCESIO-FORM-QUERIES-NOTES.md` and `form-run-saved-statement`.
- Sub-workspace reads are scoped (403 `"Unauthorized"` outside the active workspace and its master; measured for
  `limit`); a failed MASTER-workspace create is now rolled back, and the owner lookup says "User doesn't exist as a
  Procesio user.".
- Process-Execution v3.2.0: headers are reset for every request (PRC-5968); a Verb that is not a guid now fails with
  "Property 'Verb': expected a verb id (GUID), received <shape>." (PRC-5966); a redelivered Delay wake-up or
  custom-action result inside a Call Subprocess child is acked under the instance that holds the launch message, so
  the child's current action no longer risks running twice (PRC-6039/6040/6054).
- Action-Execution v3.2.0 runs the same HTTP client as Process-Execution (custom actions follow the Call API rules;
  date-like strings in an object body are sent as written). Recorded in `PROCESIO-CUSTOM-ACTION-NOTES.md`.
- **Date-like strings on the way into a custom action (measured on prod 2026-11-30).** A builder-generated
  action compiled against Action-Core 2.2.0 POSTed two string inputs to an echo service, which returned the
  body it received. Only the HTTP client is clean; two earlier steps rewrite a timestamp that carries an offset:
  - **Built inside the process** (Concatenate of two non-date pieces into a string variable, bound to the
    action): `2026-11-30T10:00:00+02:00` was sent exactly as written. So the action's HTTP client keeps
    date-like strings.
  - ⚠ **Through the run payload** (`POST /api/Projects/{id}/run`, `payload` value for a `string` input
    variable): `2026-11-30T10:00:00+02:00` was STORED in the variable as `2026-11-30T08:00:00+00:00`
    (normalized to UTC) before any action ran; the action then sent that value unchanged. A date-only
    `2026-11-30` survived. The AAT tool sends the payload untouched (`run-process --dry-run` shows it), so the
    rewrite is server-side.
  - ⚠ **As a literal on the action's string input** in the flow: the same timestamp reached the action as
    `11/30/2026 08:00:00`, i.e. parsed as a date, moved to UTC and printed in the invariant culture.
  So a process that must pass a timestamp with an offset through verbatim gets it from inside the process
  (a data source, a script, or pieces that are not date-like) rather than from a run input or a node literal,
  or the receiver has to accept the UTC form.
- Process-History v3.3.0: a file whose original is gone reuses its cleanup copy, so the move to history stops
  failing. Process-Monitor v3.2.0 turns the archive off on on-prem too (archive reads answer 403 "Archive storage
  not enabled." where it is off). Scheduler / Resource-Tracking read Redis readiness live. The rest is deployment
  (secrets, Vault overlays, storage placeholder names).
- Database scripts (DataBase-Update): the three v3.3 scripts (form template `Queries`, credential `Label` and
  property `CredentialDefaults`, the REST URL made optional) and PRC-6024 (the documentation URL of 66 platform
  actions, applied on QA only) are in the per-environment folders; one client installation still had the v3.3
  scripts pending at the end of November. An installation that has not run them answers without `label` /
  `queries` and still requires the REST URL.
- Front ends: see FORM-DEV-GUIDE 06 (Data Store events lock the form), 08 (condition GROUPS in an event's
  conditions are dropped by form-runtime v1.34.0, so a group-only guard always runs, PRC-6000, fixed in
  form-runtime v1.35.0 (2026-12-10, on production); the `#procesio-splash` overlay; large integers), 09 (the stylesheet's inline `onload` needs
  `'unsafe-inline'` under a CSP), 11 (signing) and 12 (the designer's "Copy trigger ID" only from ui-builder
  0.202; `submit()` needs a footer submit button), and the prefill rules in `dto/form/description.md`. The
  designer refuses a carousel inside a carousel; `formlint` now flags one. user-playground also prefills a new
  credential from an action's `credentialDefaults`, filters the dropdown by label and selects the credential it
  created; no change to the process JSON, canvas data or the designer's save checks was found.

**Coming (pre-releases, as of 2026-11-30):** every item listed then has shipped: see the section
"v3.4.0 / v3.5.0 production wave (2026-12-09 to 2026-12-15)" at the end of this file (process versions,
the audit log, Execute Query to File, the crash guard, DNS in the Node sandbox, the condition-group fix
and the page requests for embedded forms).

**What the tool changed:** the credential label limit (schema, hint, tests); `formlint` drops the signing dead-end
warning and adds the nested-carousel rule (tests); the Call API, Verb, repeated-query, sub-workspace, instance
status, custom-action and signing notes; the advisor roadmap; the process-versioning and Action-Core 2.2 specs.

## Credentials - what each read returns, and which one is safe to show a caller that may not read a credential

Read from the Web-Api source, not from a live answer:

- **`GET /api/Credentials`** (the list) returns the base object of each credential: `gid`,
  `gtid` (its type), `gtpid`, `name`, `tname` (the name of its type), `type`, `status`,
  `description`, and the ownership fields. No `properties`, and the service reads the rows
  without decrypting them.
- **`GET /api/Credentials/types`** returns each type WITH its `properties`, and a property
  has a `value` beside its `label`, `placeholder`, `options` and `configurations`. A type is
  a template, so the value is a default and not a user's secret, but nothing in the contract
  says a derived type never ships one worth keeping. Do not pass this answer on whole.
- **`GET /api/Credentials/list/{typeId}`** and its `/restricted` twin return base objects
  too, except for the REST API family, where each row keeps the one property that holds the
  base URL.
- **`GET /api/Credentials/{id}`** returns the protected fields decrypted.

`list-connection-names` and `list-connection-type-names` are the two actions for a caller
that only has to know WHICH credentials and types exist. Each builds its rows from named
fields (`id`, `name`, `type`, `typeName`, `typeId`; for a type `id`, `name`, `type`,
`parentId`) instead of copying the answer, so a field the API returns today or adds later
cannot be in the output. `tests/test_connection_names.py` plants a marker in every other
field and fails when it comes out. `list-connections` and `list-connection-types` stay the
whole answers, for a local caller with its own account.


## v3.4.0 / v3.5.0 production wave (2026-12-09 to 2026-12-15): process versions, audit log, Execute Query to File, the crash guard

Aligned 2026-12-15. Prod runs Web-Api v3.5.0 (`procesio-release prod-build`). Spec: `todo/done/procesio-2026-12-release-alignment.md`.
"Measured" means measured on production on 2026-12-15 with throwaway resources; "read in source" means read in the
tagged repositories, not exercised live.

**Released.** Web-Api v3.4.0 (2026-12-09 / 12-10), Process-Execution v3.3.0 (12-10), Process-Monitor v3.3.0 and
Process-History v3.5.0 (12-09), user-playground v1.119.0, node-engine v1.12.0 (2026-12-02), Web-Api v3.5.0
(tagged 12-11, on production 12-15), System-Notifications v3.2.0 and the AI assistant (12-15), External-Adapters
v2.2.0 (11-19, backs the streamed file). form-runtime v1.35.0 (12-10) is the public form host and, as every time,
was not announced. Contents: process versions (PRC-1037), the Entity Audit Log (PRC-4668), the action
`Execute Query to File` and streamed Export To XLSX / CSV (PRC-5956), the crash guard (PRC-6092), host names
resolving again in the Node sandbox (PRC-6084), condition groups and page requests in the form runtime.

**Breaking for an API client** (read in source; item 1 also measured):
1. `GET api/Projects/{id}` answers the ACTIVE version's design when the process has an active version; `?draft=true`
   answers the draft. `PUT api/Projects` always writes the draft. A read-modify-`PUT` loop that reads without
   `draft=true` overwrites the draft with the active version's design, silently.
2. A process answer lost `parentId`, `status`, `currentActionId`, `debugMode`; an instance answer (publish,
   status, lists, history) lost `description`, `isValid`, `active`, `isNotification`, `canvasData`. Both gained
   `versionId`, `versionNumber`, `versionName` (null = the draft ran); a process answer also `activeVersionId`,
   `activeVersionNumber`, `activeVersionName`. Read with `.get`, never by key.
3. `isValid` is forced true in the reads and restricted lists of a process that has an active version; `PUT` still
   stores the `isValid` it is sent (the back end never computes it).
4. `PATCH api/FormApplication/{id}?state=` accepts only `ENABLED` or `DISABLED` (400, code 502); a missing `state`
   used to disable the application and answer 200. `POST`/`PUT api/FormApplication` with a `type` outside
   `FormApplicationType` is 400 (502).
5. `POST api/Projects/{id}/duplicate`: unexpected failures are now 500 (the catch-all `BadRequest(ex.Message)` is gone);
   not authorized is the standard error array (501, target `flow`), no longer plain text.
6. Bearer tokens: see PROCESIO-AUTH-NOTES.md. Only clients in `BearerClients:AllowedClients` (shipped:
   `procesio-ui`, `procesio-mcp-server`) are accepted since Web-Api v3.5.0; any other client gets 403 and cleared cookies.
7. A Call Subprocess child, a schedule, a webhook and a form run the ACTIVE version of their process (read in source).

### Process versions (PRC-1037)

How the tool handles it: see PROCESIO-PROCESS-VERSIONS.md. The platform contract:

- **Draft vs active.** The draft is the process itself (what the designer edits and `PUT api/Projects` writes). A
  version is an immutable copy of Variables, Actions, Ports, CustomResponse, CanvasData and Timeout; it does not copy
  title, description, `Active` or data retention. Until a user sets a version active, every trigger runs the draft;
  once one is active the process never goes back to running the draft, and editing the draft changes no live run until
  a new version is saved and set active. Only a person or a client call to `set-active` activates one.
- **Routes** (entity ProcessDesigner; no feature flag and no `[NonController]` left in v3.4.0 and v3.5.0, switched on
  by commit 7494ea55 on 2026-12-03; they were off in the rc builds):

  | Call | Notes |
  |---|---|
  | `POST api/Projects/{id}/versions` body `{name (required, max 50), description?}` | saves the draft as a new version; needs a saved, valid draft; Update permission |
  | `GET api/Projects/{id}/versions` | summaries, highest number first; an unreadable process answers an empty list |
  | `GET api/Projects/{id}/versions/{versionId}` | `{version, flow}`; the process id as `versionId` is not found |
  | `PATCH api/Projects/{id}/versions/{versionId}` body `{name, description?}` | rename; a missing description stores "" |
  | `POST .../versions/{versionId}/restore` | copies the version onto the DRAFT; empty 200 |
  | `POST .../versions/{versionId}/set-active` | answers the summary with `isActive` true; the draft cannot be set active |
  | `DELETE .../versions/{versionId}` | the active version cannot be deleted |
  | `POST api/Projects/{id}/instances/publish/{versionId}` | runs that version; the PROCESS id as `versionId` runs the draft; plain `instances/publish` runs the active version, or the draft if none |
  | `GET api/Projects/{id}?draft=` / `restricted?versionId=` | see above; for `restricted` the process id means the draft |
  | `POST api/Projects/{id}/duplicate?versionId=` | the copy gets that version as its own draft and as its own version 1, not active |

- **Limits and errors** (400 with `[{statusCode, value, target}]`): at most 20 versions per process (472
  ENTITY_LIMIT_REACHED; the import does not enforce it, so a later save is refused), name at most 50 characters
  (146 OVER_NAME_SIZE_LIMIT; empty name 461 EMPTY_NAME), description column 21845, unknown version or process 450
  DB_ENTRY_NOT_FOUND / 502 INVALID_REQUEST (target `flow`), invalid draft on save 373 FLOW_IS_INVALID, concurrent
  change 474 ENTITY_CONCURRENT_CHANGE (retry), deleting the active version 473 ENTITY_IN_USE, the Data Store, Query
  Store or Form Trigger actions with their feature flag off 1013 FEATURE_DISABLED. A `restore` of a version that no
  longer validates still restores into the draft (stored with `IsValid` false) and answers 400 with the validation
  errors: only 502, 450 and 1013 mean nothing changed.
- **Measured.** With an active version `GET api/Projects/{id}` answers that version and `?draft=true` the draft;
  `PUT api/Projects` writes the draft; a run with no version runs the active one; `POST .../versions {name,
  description}`, `set-active`, `restore` (onto the draft) and `PATCH` work; deleting the active version is 400, code 473.
- **Read in source.** These reads also answer the active version: `restricted`, `restricted/schedules`, `payload`,
  `POST /run`, schedule create / update / enable, the schedule file routes, `GET api/FormTemplate/processTemplate/{id}`
  and `GET api/FormProcess/{formTemplate}/{processTemplate}`. These still act on the draft: create, `PUT`,
  `validate`, notification, data retention, toggle, delete (deleting a process deletes its versions) and `duplicate`
  without `versionId`. The designer list `GET api/Projects` still answers the row's own flag.
- **Export and import.** `POST api/Transport/export-entities` takes `flowVersionIds` (guid list; the empty guid means
  every version of every exported process; ids that fit no exported process are dropped; without `flowIds` nothing
  is exported). Each process item of a `.procesio` file gains `Versions[]` (Id, Number, Name, Description, Variables,
  Actions, Ports, CustomResponse, CanvasData as JSON strings, Timeout); the file carries the draft plus versions, not
  the active flag. Import keeps version ids, may renumber, never sets one active, never validates, never deletes;
  an overwritten process keeps its `ActiveVersionId`. A file without `Versions` still imports.
- **Instances.** An instance keeps the number and name it ran with (copied at publish into the runtime, history and
  archive rows). `POST api/ProjectInstance/{id}/publish` of Process-Execution and Process-Monitor takes an optional
  header `versionId`; a Call Subprocess child always runs the active version of the called process.
- **Before an upgrade (self-hosted).** Three database scripts must run first, under `Process_Versioning`: the
  Web-Api table `flows.flow_versions` and column `flows.ActiveVersionId` (the routes fail without it), and the
  Version columns on `flows_history.flows` and `flows_runtime.flows` (marked run-before-release: until they have run,
  every publish and every history move fails). The version routes fail until the Web-Api script has run. An
  installation on an older Web-Api is expected to ignore `?draft=true` and to answer 404 on the version routes (an
  assumption, not measured), so a client must handle both.

### Entity Audit Log, Execute Query to File

The audit log (15 read routes, CSV export, `Mcp` as an auth method since v3.5.0) is in
PROCESIO-AUDIT-LOG-NOTES.md. `Execute Query to File` (class `DbExecuteQueryToFileAction`, template Gid
`9e9e9e9e-0000-0000-0000-aaaaaaaaaaaa`, in the "SQL Server" designer folder) is in PROCESIO-SQL-ACTIONS-NOTES.md;
Export To XLSX / CSV now stream, see PROCESIO-FILE-ACTIONS-NOTES.md, and the output file cap is in
PROCESIO-CUSTOM-ACTION-NOTES.md. A process that uses the new action cannot be imported into an environment whose
`actions_template` lacks that Gid (the script was still pending for one hosted installation).

### Time Out ranges

- **Execute Query (V2, V3), Execute Command, Query Store:** the template property declares `Limits {"Max":1800,"Min":60}`.
  A value outside it is refused at save by the designer (`LIMIT_RANGE "Please make sure that the value is between 60
  and 1800."`) and by the back end (statusCode 151, `Value of Timeout: <n>, is not within the allowed limits: [60,
  1800]`; an earlier contributor measurement, the Web-Api validator itself was not read). The engine does not enforce
  the top: Execute Query V3 runs `Timeout ?? 1800`, `0` means no timeout, below 60 becomes 60, nothing caps it
  (read in source). So 30 minutes is a save rule, not a guarantee of the engine.
- **Execute Query to File:** no `Limits` in its registration script, so 60..1800 does not apply. Run time: no value
  1800, `0` no timeout, below 60 becomes 60, no upper clamp (read in source).
- **Node:** 10..180, default 60 (see above). Python V2 and Ruby: 10..180.

### `stop-instance` needs the process id

`POST api/ProjectInstance/{id}/stop` needs the headers `flowTemplateId`, `userId` and `workspaceId`; the engine throws
"User is not authorized to stop the flow instance." when `flowTemplateId` is not the instance's process id (the
PROCESS id, not a version id) or the workspace differs (read in source). Through Web-Api, `stop-instance` with the
instance id alone answers 400 `{"body":"Stopping process failed."}` (a contributor measurement; the wrapper text is
not in the engine repositories). Pass `--flow-template-id <process>` as well: success sets status 6
(STOP_BY_USER). Stopping an instance that does not exist logs and answers success, so a wrong instance id is not
reported. The flag looks optional in `--help` and is mandatory in practice.

### Holding a pod for a test

To keep a process-execution pod busy for an operator-chosen time (testing a graceful restart, a handover or a pod
delete), build a loop that never ends and stop it with `stop-instance`: a `Join` (the loop-back target, since a plain
action accepts only one incoming port) then an always-true Decisional (`when:[{left:"1",op:"equals",right:"1"}]`) then
a `Delay` of 30 seconds or less, with the back edge `["delay","join"]`. A Decisional routes only through its
`branches`, never through an `edges` entry. A short Delay is held on the pod, which keeps the instance pod-owned (a
longer one is parked in the database and frees the pod) and also stops the loop from spinning the CPU; both are a
contributor measurement on a development environment, not re-measured. The loop has no Time Out ceiling, and any number
of restarts can happen before the stop. The topology passes the front-end and back-end save checks.

### The crash guard (PRC-6092, Process-Execution v3.3.0)

Read in source (`CrashRedeliveryGuard.cs`, `InstanceCrashGuardConfig.cs`, AGENTS.md of the service); the stop and the
message are also a contributor measurement at one replica.

- **What it counts.** A redelivery of the launch message of an instance in status RUNNING that has no handover marker
  and did not wait on the failure-state flag. The counter (Redis hash `ILR:{rootInstanceId}`) increments when the
  current action is the same as the stored one and restarts at 1 when the action differs. So the rule is "the same
  action was the current action at N consecutive pod losses", on any pod, not "N crashes on the same pod". For a
  Call Subprocess action the guard follows the deepest running child and counts that child's action.
- **Limit.** `InstanceCrashGuard:MaxCrashRedeliveries`, default 3 (a value below 1 falls back to 3); the hash lives
  `RedisCache:FlowInstanceCrashRedeliveryTtl` seconds, default 21600 (6 h). The count is cleared when the launch message is
  acknowledged (progress was made) and on stop.
- **At the limit.** The action is set to error (90) with the fixed message "This action stopped the process engine {N}
  times, most likely because it ran out of memory while handling too much data. The process was stopped so that it does
  not interrupt other processes. Reduce the amount of data this action loads, for example by filtering or paging it, and
  run the process again." The action's error variable, if bound, gets `{Message, Code 500, ActionName}`. The instance
  ends with status 40 (finished with errors, terminal; it is not resumed). It deliberately bypasses the action's error
  port, because an error branch that retried would rerun the action and kill the next pod. The normal end-of-run effects
  run once: the OnFail error mail, the notification, the webhook and the slot release. A subprocess child's error reaches
  the parent's Call Subprocess action.
- **Not counted.** A graceful shutdown: on stop the pod writes a handover marker for every launch message it holds, so
  the next redelivery is not counted (an out-of-memory kill writes none, so it counts). A pod that waits on the flag is
  never counted. A Redis failure while counting lets the launch proceed as before (fail open).
- **Bystanders.** The guard counts redeliveries, not who used the memory: every instance co-located on the lost pod gets
  one crash counted on its current action. An innocent instance is stopped only if it stays on the same action across
  `MaxCrashRedeliveries` pod losses within 6 hours (for example a long Delay or a slow call on pods that one heavy
  process keeps killing). At one replica every redelivery returns to the crashing pod, the worst case; with two or more
  pods a bystander may land on a healthy pod and survive, so the false positive is not shown to be routine.
- **Companion.** While an old pod still runs its current action after losing its consumer, a flag `FRB:{root}` (TTL 60 s,
  refreshed every 20 s, at most 6 h) stops the redelivered launch from running the same action twice in parallel, so the
  redelivered launch starts about 61 seconds later with the defaults. An instance already in status 40 that is redelivered
  is closed out without resending the mail, the notification or the webhook.
- **Test advice.** Keep a retry counter or an error branch out of any action you expect to crash: the guard ends the run
  without it. For data volume, filter or page the query; the file actions stream (see the file notes).

### Front ends and the form runtime (form-runtime v1.35.0, on production)

Read in source. Condition groups are evaluated again (PRC-6000, a group row counts as configured when any nested row
is); old forms with a group-only guard now fire only when the group is true. Embedded forms answer page requests
(`run-trigger`, `set-values`, `validate`, `focus`, `submit`; see FORM-DEV-GUIDE/12-EMBEDDING.md). A hash prefill value
keeps `%26` as `&` and `%2B` as `+` (before, it was cut at `&` and `+` became a space). The public host pins ui-builder
1.52.0, the designer's form preview pins 0.203.0 (user-playground v1.119.0).

### Coming (release candidates seen on 2026-12-15)

- form-runtime v1.36.0-rc.2 and ui-builder 1.53.0: after-submit events run before the success message and before the
  embed `submit` message (PRC-6250). Public forms still pin ui-builder 1.52.0, so this is not live; the designer
  preview (ui-builder 0.203.0) does not have it.
- Web-Api v3.6.0-rc.1, Process-History v3.6.0-rc.1, Process-Monitor v3.4.0-rc.1 (PRC-6249): a run moved through history
  keeps `variableErrorId` and the Data Store binding of a parameter (`type`, `dataStoreId`, `columnId`); until they are
  stable a history read of a moved run can show them degraded.
- Credential type `AI_PROVIDER` (11) is not in any released enum yet; the AI assistant's database scripts are not on the
  main branch of the database repository (read in source).

## A private form closes the anonymous FormProcess route; reading a caller from a run (measured 2026-12-17)

- **A PRIVATE form refuses an anonymous publish.** `POST /api/FormProcess/{form}/{process}/publish` with no
  session (no cookie, no `workspaceid`, only `formTemplateWorkspaceId`) answers 400, statusCode 501 "User is not
  authorized for the requested resource.", target `form template`, both for a process a button of the form runs and
  for one the form never mentions. The same call from a signed-in workspace member runs and its Data Store row
  lands. Because the route resolves ANY process of the form's workspace whether or not the form binds it (section
  "The FormProcess anonymous route resolves the process WITHIN the form's workspace"), one PUBLIC form in a
  workspace opens every process of that workspace to anonymous callers: keep a workspace whose processes must not
  run anonymously free of public forms. `procesio formprocess-bench --anonymous` repeats the check.
- **A Query Store result list passed into an Execute Query parameter arrives as JSON text.** Bind the Query
  Store's `Result Rows` variable (list of Json) to an Execute Query parameter and read it in T-SQL with
  `JSON_VALUE(@p, '$[0].Column')` (database compatibility level 130 or higher). One process can then resolve
  something in a Data Store and hand it to SQL Server without a mapping action in between.
- **A `THROW` in an Execute Query batch ends the run with status 40 and the THROW text in
  `error[0].errorMessage`, while the synchronous launch still answers HTTP 200.** A page that starts processes
  must read the instance status and `error`, never the HTTP code.
- **Synchronous launch time comes in steps.** 50 runs of a one-action Execute Query process through the form
  routes: launch p50 559 ms with a minimum of 141 ms; a two-action process (Query Store, then Execute Query)
  launch p50 254 ms. The distributions cluster around about 250 ms and about 550 ms, which reads as the completion
  being checked at intervals rather than returned the moment the run ends; compare p50 and p90, not single runs.
  Publish took about 50-70 ms. Five runs in parallel did not slow the two-action process (p50 321 ms total).
- **Workspace user types (read from `get-userpermissions-usertypes`).** Permissions are per entity type and per
  workspace, levels None, Read, Update, Write, Admin. "Basic" has Workspace = Read and None on everything else.
  "Member" has Write on every entity (Process Designer, Process Instance, Credentials, Form Template, Form Instance,
  Data Store Schema, Data Store Rows, Custom Actions, ...), so a Member can open the designer, the credentials and
  every data store. A design that must keep members out of those needs a narrower custom set; which set still
  opens a private form and runs its processes is not measured yet.
