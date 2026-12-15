# Process (Flow) sub-tool

Build a runnable PROCESIO **process** from a compact config. The builder is
data-driven: every action is resolved against the live action catalog (231+
templates incl. custom/connector actions), so it covers **all** actions without
per-action code.

## Config

```json
{
  "title": "Greet",
  "description": "Builds the greeting the welcome form shows after sign-up.",
  "variables": [
    {"name": "name", "type": "string", "direction": "input", "required": true},
    {"name": "greeting", "type": "string", "direction": "output"}
  ],
  "actions": [
    {"id": "concat", "action": "Concatenate", "description": "Puts the visitor's name into the greeting.", "params": {
        "List of strings to concatenate": {"template": "Hello <%0%>", "vars": ["name"]},
        "Result": {"var": "greeting"}
    }}
  ],
  "edges": [["start", "concat"], ["concat", "stop"]]
}
```

- **variables** - `VariableDto`. `type` (primitive) or `model` (data-model name/id);
  `direction` input(10)/process(20)/output(30); `isList`, `required`, `default`.
  Input variables are the run payload; output variables come back in the run result.
- **actions** - each `{id, action, name?, params}`. `action` is a catalog template
  **name** (or id). `params` maps a property **label** (or id) to a binding. Omit
  `name` and the builder auto-labels the node from what it does - `GET /users` (Call
  API), `For each items`, a `Node`'s leading `//` comment, `SELECT clients` (Execute
  Query), `Generate <file>` - falling back to the template name; duplicates get a
  ` 2`/` 3` suffix. The label is cosmetic (every reference is by id) and is
  re-evaluated on every build/edit, so an explicit `name` is the way to pin one.
- **params binding** - one of:
  - literal: `"hi"` / `{"value": 5}` → `Value=literal, Variable=[]`
  - variable: `{"var": "name"}` → `Value="<%0%>"`, `Variable=[{0, <id>, attr}]`
    (works for both input properties and **output capture** - bind a var to an
    output-direction property to receive the action's result)
  - variable + attribute path: `{"var": "obj", "path": ["field", "sub"]}`
  - multi-var template: `{"template": "Hi <%0%> <%1%>", "vars": ["a", "b"]}`
- **edges** - `["fromId", "toId"]` (or `{from, to, Type, Config}` for branch ports).
  `start`/`stop` are reserved ids (auto-injected). Omit `edges` for a linear chain.

## Self-documentation (enforced on create and edit)

A process says what it is for, in the process itself:

- **`description`** - the process purpose (what it is for, what starts it, what it
  produces). Stored as the flow's `description`.
- **`actions[].description`** - each action's purpose in THIS process, stored as
  `customData.description` (the designer's Properties panel "Description", shown as the
  node's tooltip). The designer pre-fills that field with the action type's stock caption
  (`dto/data/action_captions.json`, from the live catalog's `description`); a stock
  caption, an empty text or the action's own name counts as undocumented.
- **`groups`** - `[{"title", "text", "actions": [ids]}]`, required when the process has
  more than 3 actions besides Start and Stop. Each becomes a rectangle in
  `canvasData.shapes` (`kind` 0, `zIndex` in the shape band below connectors and nodes,
  a soft per-group fill), fitted around its members after layout; a group whose members
  are not side by side gets extra "(cont.)" rectangles so no rectangle covers another
  group's action. Every top-level action belongs to one group; For Each children go with
  their loop. Membership is geometric (layout/areas.py), because the designer rebuilds
  `canvasData` and `customData` from fixed keys on every save and keeps nothing else.

Create refuses an undocumented config with `documentation_missing` (exit 2, the gaps in
`details.findings`); `--dry-run` reports them under `documentation`; `--allow-undocumented`
saves anyway. Edit resolves what the config omits against the live flow:

| config omits... | the edit... |
|---|---|
| `description`, process unchanged | keeps the live process purpose |
| `description`, process CHANGED (an action added, removed or changed, or the input/output variables changed) | refuses: `PROCESS_DESCRIPTION_REVIEW` - restate it, word for word if it still holds |
| an action's `description`, action unchanged | keeps the live text |
| an action's `description`, action CHANGED (type or parameters, compared GUID-free, timestamps and number formatting normalised) | refuses: `ACTION_DESCRIPTION_STALE` - restate it, word for word if the purpose is the same |
| a NEW action's `description` | refuses: `ACTION_DESCRIPTION_MISSING` |
| `groups` (or the area concerned) | reads the areas off the live shapes and re-fits them; refuses `ACTION_UNGROUPED` for a new action outside every area, `AREA_MEMBERS_CHANGED` when an area lost an action, and `AREA_TEXT_REVIEW` when an area holds an action that changed |

**`groups` on an edit works per area, by title.** Each entry restates one area and the areas it
does not name stay as they are, so a change that touches one area restates only that one:
`{"title": "Read the order", "text": "..."}` (members kept), `{"title": ..., "actions": [...]}`
(text kept), both, or `{"title": ..., "remove": true}`. Listing an action under another area
moves it there (and asks to restate the area it left).

### The same contract for every other writer

The surgical writers change a live process in place and take the same documentation through
one argument (`dto/process/docwrite.py`):

    --doc '{"action": "<purpose>" | true, "area": {"title": ..., "text": ...} | true,
            "process": "<purpose>" | true}'

A text replaces, `true` confirms the current one is still right. Each asks only what its change
can make untrue: `node-set-param`, `node-set-query`, `node-replace-text`, `node-add-binding`,
`node-bind-var` and `sql-convert` (the action now does something else) ask for the action, its
area and the process; `node-insert` for the new action's purpose, its area (an existing title to
join, or a new title + text) and the process; `node-delete` for the area it leaves (an area left
empty is removed) and the process; `node-set-error-port` for the process; `variable-*` for the
process when the variable is an input or an output. Behaviour-preserving writers
(`sql-parameterize`, `rename-actions`, `node-repair-designer`, `process-rename`,
`relayout-process`) ask nothing. Missing documentation stops the save with
`documentation_missing`; a dry run reports it; `--allow-undocumented` saves anyway. The area
shapes are re-fitted after every such change, and `node-insert` re-tidies the new action into
free canvas first. `put-projects` (a raw PUT) enforces nothing but reports the documentation of
what it sends.

### The validation gate, for create, edit and the surgical writers

`process-create` and `process-edit` run the FE (designer) + BE validation gate before they write
and refuse a blocking error with `validation_failed` (exit 2) unless `--force`. Both return the
gate's report as `validation` (`fe`, `be`, `blocked`, `forced`), and so does `--dry-run`, which
reports instead of refusing: `forced` says whether `--force` was passed and `would_save` whether
the real call would write.

The surgical writers in `handlers/nodeparams.py` (`node-*`, `variable-*`, `process-rename`) hold
the same bar for what they CHANGE: a save that adds a blocking finding (the runtime validator
rejects the process, a new designer error such as `CODE_ERROR_SCOPE`, a new leftover customData
placeholder) is refused with `validation_failed`, exit 2, nothing written, the full report in
`details`. `--force` saves it anyway, stamped invalid. Designer findings and placeholders the
stored process already had do not block, so a process saved half-built stays editable; the
result counts them under `fe_preexisting`. A dry run reports `blocked`, `blocked_reasons` and
`would_save` instead of refusing.

### Changes made by hand in the designer

The designer keeps nothing extra in a process, so every save the tool makes records, in this
machine's user data, what each action did and what it said (`dto/process/baseline.py`).
`process-docs`, `workspace-docs`, `flow-lint`, `audit` and `verify` then report
`ACTION_CHANGED_SINCE_DOCUMENTED` for an action that does something else since, while its
description stayed the same. It sees only changes after a save by the tool on the same machine.

Every result carries a `documentation` block (`documented`, per-action `status`
set/kept/stale/missing/generic, `areas`, `findings`). Read it back with `process-docs`,
`workspace-docs`, `flow-digest`, `flow-lint` (`documentation`) and the agent's `audit` /
`verify`.

## API contract (verified live 2026-06-24)

- **Validate@source:** `POST /api/Projects/validate` - empty body = valid (the oracle).
- **Create:** `POST /api/Projects` with the `FlowRequestDto`. Returns **empty**; the
  flow persists with the **client-supplied `Id`** (unlike DataTypes, the server does
  not assign it). `--dry-run` returns the DTO + the validate result.
- **Get:** `GET /api/Projects/{id}` → `{ "flow": ... }`.
- **Edit:** `PUT /api/Projects` (desired-state: the whole flow is rebuilt and replaced).
- **Run:** `POST /api/Projects/{id}/run?runSynchronous=true` body `{payload, connectionId:null}`
  → `{instanceId, status, variable, error}`. `status==50` = STATUS_FINISH.

## Advanced (Phase 2)

- **onError** - `{"id":"call","action":"Call API","params":{…},"onError":"handler"}`
  routes the action's error port to `handler` and captures the error in an
  ErrorDataModel variable named `<id>_error` (here `call_error`). (Start/Stop/Join/ForEach
  have no error port.) Other actions of the SAME config bind it by that name, whole or by
  attribute: `{"var": "call_error", "path": ["message"]}` (attributes `message`, `code`,
  `actionName`); the builder registers it before any binding is resolved. A declared
  variable of the same name is refused. Not into a `Node`'s `Code`: the designer refuses an
  error variable there (`CODE_ERROR_SCOPE`). Copy what you need into a plain variable with
  Map Data first, `{"action": "Map Data", "mapData": {"errText": {"var": "call_error",
  "path": ["message"]}}}`, then bind that (verified live 2026-11-25: the handler's string
  output carried the failed call's message).
- **Map Data** (`{"id": "set", "action": "Map Data", "mapData": {...}}`) - assign values to
  process variables, the designer's "Map Process Variables". Two forms:
  `{"<destVarName>": source}`, or `[{"to": "<destVarName>" | {"var": "obj", "path":
  ["attr"]}, "from": source}]` when the destination is an attribute. A source is a LITERAL
  (bare string/number/boolean, or `{"value": x}`) or `{"var": name[, "path": [...]]}` to copy
  a variable or one of its attributes. Destinations resolve BY NAME at build time, so a typo is
  refused instead of assigning nothing. Literals are stored as text, as the designer stores
  them (`7` -> `"7"`, `true` -> `"true"`, an object or list -> its JSON text), and the runtime
  converts them to the destination's type: verified live 2026-11-25 into an Integer (7), a
  String, a Json (`{"a": 1}`) and a list of Json (`[1, 2, 3]`), and a variable copied into
  another. Use it instead of a script or a string action used as a setter. Unnamed, the node is
  labelled `Set <variables>`. Runtime row: `{id, source: {value, variable}, destination: {id,
  variableId, attribute}}`, the bindings inline (the parameter-level `Variable` stays empty);
  designer row `{id, destination: <varId[.attrId]>, source: <varId[.attrId] | literal>}`. The same
  map is accepted under the property's label, `"params": {"Map Process Variables": {"map": {...}}}`.
  An EMPTY-string literal fails the designer's check (`REQUIRED`, "Please make sure that the action
  is defined/configured properly"), so assign a non-empty value instead, for example `'{}'` for a
  JSON text output (measured 2026-11-19).
- **Join** - `{"id":"j","action":"Join"}` converges branches (accepts many inputs);
  wire each branch into it, then `j`→stop. Pinned to the flow-control Join template.
- **An action's error port and its success edge cannot reach the same node.** That is two connections
  between one pair of nodes, and the BE refuses the save with `Duplicate connection port!`; the builder
  refuses it first. Route `onError` to its own action (a Node that records the failure) and connect
  that action to the Join.
- **Scripting** (verified live 2026-06-29) - inputs inject by index `<%0%>`
  (an array/object injects as a JSON literal, so `const h = <%0%>;` is valid). **A STRING
  injects as a BARE token, not a quoted literal - wrap it yourself: `const s='<%0%>';`.
  Without quotes you get `const s=SDSDX0GM6L;` → ReferenceError → the Node returns null
  silently (verified 2026-07-22 on a client process).**
  **For text you generate yourself (quotes, apostrophes, newlines, JSON, HTML) read it as a raw
  template literal: `` const s = String.raw`<%0%>`; ``.** Single quotes break on the first
  apostrophe and on any newline; `String.raw` keeps everything verbatim and only breaks on a
  backtick, a trailing backslash or `${` in the value, so keep those out of what you generate.
  **Never use it for text from outside (a form field, a mail, a file, a webhook):** a backtick
  or trailing backslash ends the script with a syntax error, `${...}` runs as code, and a failed
  script does not fail the run, so the flow carries on with an empty result. Encode the value with
  `String To Base64` first and decode it in the script:
  `` Buffer.from('<%0%>', 'base64').toString('utf8') ``. Recipes for several fields and the
  `<%N%>` injection path are in `PROCESIO-PYTHON-ACTION-NOTES.md`. A string variable that holds
  JSON text can be injected bare (`const o = <%0%>;`) and lands as an object literal (measured
  2026-10-17 building a multi-process demo: event batches, AI responses and email HTML).
  **ALWAYS bind the scripting action's `Error` OUTPUT property to a (string) variable**
  (`"Error": {"var": "myErr"}`, alongside `Single Result`/`List Result`) - a script failure
  is captured there so it can be debugged. This is a STANDING directive for every Node /
  Javascript / Python action. It is the Error OUTPUT, NOT the error PORT / `onError` branch
  (that's a different, heavier convergence mechanism - do not use it just to capture an error).
  Output conventions differ **per language**:
  - **Javascript** - `setOutput(v)`; the single `Output` port wraps as `{"result": v}`.
    `v` can be anything (incl. an array/object) but the consumer **must unwrap `.result`**.
    `{"action":"Javascript","params":{"Code":{"template":"setOutput(<%0%>*2)","vars":["n"]},"Output":{"var":"out"}}}` (`out` typed `json`).
  - **Node** - top-level **`return v;`** (NOT `setOutput`). Two clean (un-wrapped) output
    ports: bind **`List Result`** for an array (`out` typed `json`+`isList:true`) or
    **`Single Result`** for a scalar/object. **`Timeout` is required** (number, 60–300; a
    missing/zero Timeout fails the run with `value ('00:00:00') must be greater than '00:00:00'`).
    `{"action":"Node","params":{"Code":{"template":"return <%0%>.map(x=>x*2);","vars":["arr"]},"Timeout":60,"List Result":{"var":"out"}}}`.
    → **Node is the way to emit a clean typed list/object** (e.g. a chat message array);
    Javascript cannot (it always wraps). Python: `print(v)` → `Output` = `{"result":"<stdout>"}`.
- **Execute Query to File** - runs a SELECT and streams the first result set into an XLSX or CSV file, with no process variable in between (use it for exports too big for `Execute Query` + `Export To XLSX`). `{"id":"x","action":"Execute Query to File","params":{"Select Database Server":{"credential":"<gid>"},"Query":"SELECT a, b FROM t WHERE c = @customer","Parameters config tab":{"map":{"customer":{"var":"customer"}}},"File format":"CSV","File name":"report","Time Out":0,"Output file":{"var":"report"},"Row count":{"var":"rows"}}}` (`report` is `{"type":"object","model":"File"}`, `rows` an integer). `File format` is `XLSX` or `CSV` (any case, stored upper-case); `Export header`, `Column delimiter` (the text `\t` = tab) and `Compress (zip)` (CSV only) are optional. Bind values with `@name` plus the map, never inline. `Time Out` has no 60..1800 range here: 0 is no limit.
- **docMap** (Generate Document) - `{"id":"gd","action":"Generate Document","params":{"Select Document Template":"<docId>","Save document as":"2","File Name":"out","HTML string":{"var":"html"}},"docMap":{"<docVarName>":"<procVarName>"}}`
  maps document variables to process variables; run and read `html`/the file output.
- **Data Store node** (`{"action":"Data Store","params":{"Select Data Store":"<storeId>","Operation":"<op>", …}, "dsMap":{…}, "dsWhere":[…]}`) - row-level ops on a native Data Store. `Operation` is the option **value** (`SelectRows`/`InsertRows`/`UpdateRows`/`DeleteRows`), never the label. Verified live end-to-end (SELECT filters, INSERT writes):
  - ⚠ **`Select Data Store` must be the store's GUID, never its name.** Unlike Query Store's
    `{{ds:Name}}` token, the builder passes this value through unresolved. A NAME saves, passes the
    FE gate, `POST /api/Projects/validate` and the `verify` parity audit, then every run fails at that
    node with `Error while building input model: Invalid Data Store identifier: '<name>'` (measured
    2026-10). Read the id from `datastore-list` first.
  - **`dsMap`** (Set Values, Insert/Update) - `{"<columnName>": binding}` per column. A bare string/number is a **LITERAL**; use `{var}` / `{var,path}` / `{value}` otherwise. The row targets its column **by NAME**. Supply EVERY required column (a missing required column fails at run: `required column '<c>' cannot be null`); system columns (`CreatedOn`/`UpdatedById`/…) are auto-filled. `InsertRows` writes **element 0 of a list only** - there is no native batch, so loop a `For Each` to write many rows.
  - **`dsWhere`** (Where, Select/Update/Delete) - `[{"column","op","value"}]` ANDed, or `{"logic":"and|or","conditions":[…]}`. `op` is a decisional operator name (`equals`, `notEquals`, `contains`, `greaterThan`, …). The runtime value is an ARRAY of `InputDataStoreDecisional` (the SAME condition tree a rule `Decisional` uses - left operand is the column literal, right is the value/variable), **not** the REST filter group. A SELECT with no `dsWhere` returns ALL rows.
  - **Outputs:** bind `Result Rows` to a **list of Json** variable (`json` + `isList: true`). An older platform build refused a list variable there with HTTP 500 `Nullable object must have a value.` and took only a non-list one; since 2026-10-29 the list binding saves, validates and runs, and it is the better one: the non-list binding still runs, but the designer shows a red "data type mismatch" under `Result Rows` (it expects `list<Json>`). `Total Count` takes an **Integer** (a `number` variable fails back-end validation), and `Affected Rows` (Integer) reads an insert/update/delete count. The stores themselves are managed with the `datastore-*` tool actions (create store, add/get/delete rows).
- **Query Store node** (`{"action":"Query Store","queryStore":{"sql":…,"params":{…},"timeout":…,"resultRows":…,"totalCount":…}}`) - a MySQL script over the workspace's Data Stores: one statement, or several separated by `;` that run as one batch with no transaction (since v3.0.0, 2026-10). At most one statement may return rows and a misspelled `@param` silently reads as NULL. User variables (`SET @v = …`) work. A text variable compares directly with a text column in `utf8mb4_0900_ai_ci` (stores since Data-Store v3.1.0, and older ones once the installation ran its conversion script; prod did on 2026-11-03), which is NO PAD (trailing spaces count). Where `SELECT COLLATION(col)` still answers `utf8mb4_general_ci`, that comparison fails unless it adds `COLLATE utf8mb4_0900_ai_ci`. Measured 2026-10-22 and 2026-11-03. Supported statements: SELECT/WITH/JOIN/GROUP BY plus INSERT/UPDATE/DELETE/REPLACE (reads AND writes). In `sql`, write a table as `{{ds:StoreNameOrId}}` and a column as `{{col:StoreNameOrId.ColNameOrId}}` (each becomes an id-bound chip resolved live from Data Store metadata, or pass a GUID), a parameter as `@name` (bound via `params`, injection-safe), and system columns (`CreatedOn`/`CreatedById`/…) by plain name. `params` maps each `@name` -> a binding (bare = LITERAL; `{var[,path]}`/`{value}` otherwise). `timeout` 60-1800 (default 1800). `resultRows` -> a **list-of-Json** variable, `totalCount` -> an **Integer** (rows returned, or rows affected for a write). INSERT/REPLACE must set `CreatedById`+`UpdatedById` (a user GUID param); a LIST param uses `JSON_CONTAINS(@l, JSON_QUOTE(col))` / `col MEMBER OF (CAST(@l AS JSON))`, never `IN (@l)`. Verified live end-to-end. Full contract: `PROCESIO-QUERY-STORE-NOTES.md`.
- **For Each (loop body)** - give a `For Each` action an `id`, then mark each body
  action with `parent:"<forEachId>"`. The body actions are parented to the loop frame
  (`ParentId` = the For-Each node) and the For-Each renders as an `area`. A `For Each`
  **cannot be nested directly inside another `For Each`** - put a `Call Subprocess` (or
  `Trigger Subprocess`) inside the loop and place the inner `For Each` in that subprocess.
  `{"id":"loop","action":"For Each","params":{"For Each Item":{"var":"items"}}}` +
  `{"id":"step","action":"Map Data","parent":"loop"}`.
- **Rule-based `Decisional`** (diamond, NOT the AI one) - `branches:[{name, to, when:[{left,
  op, right?, logic?}]}, {to, default:true}]`. `op` is a STRING operator: `IS_NOT_EMPTY` /
  `IS_EMPTY` (left only), `EQUALS` / `DOES_NOT_EQUAL`, `CONTAINS` / `DOES_NOT_CONTAIN`,
  `GREATER_THAN[_OR_EQUAL_TO]`, `LESS_THAN[_OR_EQUAL_TO]`, `IS_TRUE` / `IS_FALSE`,
  `BELONGS` / `DOES_NOT_BELONG`. The numeric ones compare numbers when the operand is a
  number variable: `LESS_THAN` and `GREATER_THAN_OR_EQUAL_TO` on an Integer validated and
  routed correctly (live, 2026-11-25). Write the full name: `GREATER_THAN_OR_EQUAL_TO`, not
  `GREATER_THAN_OR_EQUAL`. Each case AND the default get a branch port; a case that
  skips work should route to a `Join` that the happy path also reaches (Stop takes one input).
  Example "do nothing unless cod arrives": `{"action":"Decisional","branches":[{"name":"Are
  cod","to":"work","when":[{"left":{"var":"cod"},"op":"IS_NOT_EMPTY"}]},{"to":"join","default":true}]}`.
  A non-default case with no `name` is auto-labelled from its condition (`amount > 1000`,
  `cod present`); the AI variant is labelled from its natural-language `condition`. An
  explicit `name` always wins, and the label is re-evaluated on every build/edit.
- **`Trigger Subprocess` = fire-and-forget** (vs `Call Subprocess` which waits). Same
  `subprocess:{target,inputs,outputs}` shape; use it when the parent needn't wait for the
  child (e.g. Drive upload / email / sheet-append side effects while the form already has
  its generated file outputs). Outputs generally aren't captured (it doesn't await).
  **Fire-and-forget hides failures: a broken/failing child never fails the parent run**, so
  a headless `status==50` is NOT proof the child worked - verify a subprocess side effect
  with `Call` (awaited) or by checking the effect directly.
- **Subprocess input mappings require the PARENT side to be a plain VARIABLE.** A subprocess
  input row maps a parent variable id -> a subprocess input var. A raw **literal**
  (`{"value": x}` or a bare scalar) or an **attribute-path** (`{"var": x, "path": [...]}`)
  lands a non-variable token in the mapping's `process` field. PROCESIO tolerates that for
  `Call` at runtime, but the live designer marks a **`Trigger Subprocess`** INVALID
  ("Mapping of required subprocess variable (X) is missing"), which **blocks the launch**
  (`statusCode 373`). The builder auto-fixes **literals**: each literal subprocess input is
  hoisted into a synthetic `_sublitN` process variable (its DefaultValue = the literal, which
  IS delivered at runtime) and the binding rewritten to that variable - so literal inputs are
  safe for Trigger. **Attribute-paths are NOT auto-hoisted** (that needs a computed value, not
  a default): to pass `someObj.attr` to a subprocess input, first compute it into a plain
  variable (a `Node`) and map that variable - otherwise keep that call a `Call Subprocess`.
  (Our static validators - `process-fe-validate`, `flow-lint`, `POST /api/Projects/validate`
 - all MISS the literal/path Trigger defect; only the live Angular designer catches it.)
- **Call/Trigger Subprocess** - `subprocess:{target,inputs,outputs}` on a `Call
  Subprocess` / `Trigger Subprocess` action. `target` = the subprocess flow GUID;
  `inputs` maps `subInputVarId -> parentBinding` (sub-process variable ids are GUIDs,
  e.g. from `read-flow-graph` on the target flow; the parent side resolves by name);
  `outputs` maps `parentVarName -> subOutputVarId`.
  `{"id":"call","action":"Call Subprocess","subprocess":{"target":"<flowGuid>",
  "inputs":{"<subInVarGuid>":{"var":"x"}},"outputs":{"y":"<subOutVarGuid>"}}}`.
- **Canvas** is auto-laid-out left-to-right by the deterministic layout engine
  (`tools/procesio/layout/`) as the final build step - happy path straight, branches
  fanned, error handlers on a low lane, For-Each frames sized to their body.
- **Every save is arranged.** A create AND an edit lay the whole canvas out with the
  default arrangement: the classic engine with clustering (long chains fold into shelves,
  error/default branches drop perpendicular). `sql-parameterize`, `rename-actions` and the FE
  fix arrange through the same save path. The surgical `node-*` / `variable-*` writers do NOT:
  they answer only for what they change, so the canvas stays as it is (`node-insert` places
  only the new action).
  Opt out to protect a hand-arranged canvas: `process-edit --keep-layout` (= `relayout:
  "new"`: existing actions keep their positions, only new ones are placed), or
  `PROCESIO_KEEP_LAYOUT=1` for every save. `relayout`: `"all"` | `"none"` | `"new"` |
  `[actionId,…]` | `{new:bool, actions:[…], edited:[…]}`.
- **Actions are named by what they do.** An explicit `name` wins; otherwise the builder
  derives one: Query Store "Read OMN Units" / "Save to Leads" / "Update Settings" (from the
  `{{ds:...}}` stores in its SQL), Node from its leading comment or else "Compute <output
  variable>", Call API "GET /path", For Each "For each <list>", Execute Query "SELECT table". (For a one-off tidy of a specific action on an existing process, the
  `layout-flow --only <id>` tool is the zero-ambiguity path - it uses real action ids.)

## Invariants

- **Node shape is dictated by the action** (`CustomData.type` ← the catalog `shape`);
  the builder never sets a shape per action. **Decisional fan-out is unlimited** (N cases
  + an optional default). Both are locked by `tests/test_process_invariants.py`.

## Gotchas

- Ports live on the **source** action's `Ports[]`; a `00000000…`→Start entry edge is required.
- `CustomData` is designer metadata (position/icon/config) - not load-bearing for
  execution, but included so the flow opens cleanly in the UI.
- The bundled catalog (`dto/data/action_catalog.json`) is the offline default;
  `prepare_ctx` fetches the live workspace catalog at build time for custom actions.
- **Call API version - use the unversioned `"Call API"` (the LATEST/live one).**
  `/api/Actions` exposes `Call API` (`cd8bd0bc-…804de`), `Call API v1/v2/v3`; there is
  **no `v4` action** - "Call API - v4" is only a palette FOLDER (the current generation),
  and `v1/v2/v3` are frozen pins (base + v1 sit under a "To be decommissioned" folder).
  Real production flows use the unversioned `Call API`; it has the richest outputs
  (`Response Status` / `Response Body` / `Response Headers` / `Response File`, plus
  `Verb`, `Endpoint`, `Request Parameters`, `Time Out`). Bind the credential to
  `Select REST API credentials` (`{"credential":<gid>}`); the API-key credential
  auto-injects its key. **Do NOT pin `Call API v3`** - its output props are named
  `Status Output` / `Body Output` and it is an older generation. (Verified live 2026-07-14
  building the google-search migration - see `[[aat-to-procesio-migration]]`.)

## AI Decisional

Routes on natural-language conditions evaluated by an LLM. An action with `params` (the AI
config) + `branches` (each case's plain-English `condition` + target, plus one `default`).
Needs an **"AI OpenAI Compatible"** credential (create with `credential-create`).

```jsonc
{"id": "ai", "action": "AI Decisional",
 "params": {
    "Select AI Configuration": "<credential id>",
    "Model": "gpt-4o-mini",
    "Endpoint": "1",                        // 1 = Chat Completions, 2 = Responses
    "User Prompt": {"template": "Classify: <%0%>", "vars": ["ticket"]},
    "Timeout (seconds)": 60,
    "LLM Response": {"var": "aiResult"},    // OUTPUT — the structured decision
    "Temperature": 0, "Top P": 1, "Max Output Tokens": 1024,
    "Presence Penalty": 0, "Frequency Penalty": 0, "Seed": "", "Store": false},
 "branches": [
    {"name": "Refund", "to": "n1", "condition": "Is the customer asking for a refund?"},
    {"name": "Bug",    "to": "n2", "condition": "Does this describe a software bug?"},
    {"to": "n3", "default": true}]}
```

Each case `condition` is a plain-English sentence; the model picks the first true case.
`name` is the optional designer label (default `Case N`). Every case AND the default get their
own branch edge (the default carries the `isDefault` marker), so route each target to its own
successor - a `Stop` takes only ONE input; converge branches with a `Join` if they must merge.
