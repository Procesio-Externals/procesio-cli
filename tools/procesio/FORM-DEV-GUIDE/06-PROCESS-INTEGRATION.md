# 06 - Wiring a form control to a process

How a control triggers a PROCESIO process, how data goes in, how results come back
into fields, and the design rule that saves a day of debugging: **one process
output variable per form field.**

---

## 1. The event

A `RUN_PROCESS` event on a control's trigger ([01](01-ANATOMY.md) §6):

```json
{
  "id": "<guid>",
  "type": "INPUT",
  "action": "RUN_PROCESS",
  "config": {
    "processId": "<process guid>",
    "syncRun": true,
    "inputMap":  [ … ],
    "outputMap": [ … ]
  }
}
```

**`syncRun: true` holds the line open** until the process finishes - verified live
across a multi-second external API call.

<!-- hosted:strip -->
**Pinned versions (2026-12-15).** The public form host runs form-runtime v1.35.0, which pins ui-builder
1.52.0; the designer's form preview (user-playground v1.119.0) pins ui-builder 0.203.0. Timing and
ordering therefore follow the host, and the preview can differ from it.
<!-- /hosted:strip -->
<!-- hosted:add Timing and ordering follow the public form host; the designer's preview can differ from it. -->

<!-- hosted:strip -->
**After-submit events and the thank-you message: coming with form-runtime v1.36 (ui-builder 1.53.0), not on
production yet (read in source, release candidate).** Today the form fires its `FORM_AFTER_SUBMIT` events
(and an approval element's after-approve / after-reject events) when it shows the message, without waiting.
In v1.36 the runtime locks the form after the save, runs each after-submit group and waits for it, and only
then shows the message and posts the embed `submit` event. An event chain waits for each event; a
`RUN_PROCESS` that is the last event of a group and runs asynchronously counts as done once launched; a
synchronous process holds the message until it ends. While a submit is under way the page asks before it is
left and a banner asks the visitor to keep the page open. A form that relies on an after-submit event
finishing after the thank-you shows will change order. Re-read this note when v1.36 reaches the public host.
<!-- /hosted:strip -->
<!-- hosted:add A form fires its `FORM_AFTER_SUBMIT` events (and an approval element's after-approve / after-reject events) when it shows the message, without waiting for them. -->

**`syncRun: false` launches without waiting, but the chain still waits for the <!-- hosted:strip -->result**
(measured 2026-11-30 on forms.procesio.app, form-runtime 1.34.0: a click chain of async RUN_PROCESS (a 6 s Node) -> MAP reading its output -> script stamping the time, twice)<!-- /hosted:strip --><!-- hosted:add result** (measured with a 6 s process) -->. The launch answered in about 75 ms; the MAP and the script ran only
at about 6.6 s, right after the runtime's one `GET .../variables` read, and both saw the output;
the `outputMap` populated. A second button clicked 1.5 s into the run was `disabled`: the form
stays locked through an async run exactly as through a sync one. So async changes only how the
result comes back (a push notice and one `/variables` read instead of the launch answer), not
what the rest of the chain or the visitor can do meanwhile. A run that ends at status 40 (a
`Throw`) is different: its outputs are dropped by the form, sync or async (measured the same day:
the API answered the output, the field stayed as it was).

**One event per trigger.** Two `RUN_PROCESS` events on the same trigger launch the
process twice; the second result overwrites the first and the timing is not
deterministic. When rewiring, use `--replace` rather than appending.

**Conditions.** A `RUN_PROCESS` config carries `conditions` (the same rows as a MAP's) with
`areConditionsConfigured: true`; the event runs only when they hold. That is how one trigger can hold
two process events safely, one per mutually exclusive case (one per document type, say). An upload's
chain also fires when the file is REMOVED, so its process calls need `IS_NOT_EMPTY` on the upload's
own value ([08](08-PITFALLS.md), "Removing an uploaded file starts the extraction again").

## 2. The map rows - the shape that took three attempts to get right

```json
{
  "id": 0,
  "left":  {"value": "<PROCESS VARIABLE GUID>", "isList": false, "path": {}},
  "right": {"value": "<form value path>",       "isList": false, "path": null}
}
```

Four rules, each learned the hard way:

1. **The process-variable GUID goes on the LEFT** - in `inputMap` *and* in
   `outputMap`. A variable *name* on the left is accepted by the API, but the
   designer then renders raw guids and the launch 400s.
2. **Each side is an OBJECT, not a bare string.** Bare strings are accepted by the
   API and produce a row the designer cannot render.
3. **The two sides differ**: the process side carries `path: {}`, the form side
   `path: null`. Discovered by reading a mapping the designer itself had written.
4. **`path` carries the attribute chain** when a model-typed variable is mapped one
   attribute at a time. Rebuilding a row without carrying `path` over silently maps
   the whole object into a single text field - the classic `[object Object]`
   in every field.

**`isList`, as the designer writes it**<!-- hosted:strip --> (counted over every designer-written row in the
reference exports, 2026-11)<!-- /hosted:strip -->: on the process side it is the process variable's own `isList`;
on the form side of a value path it is `false`, even when the field holds a list (a multiple
select's value, a dynamic row's source). Only a form VARIABLE on the right (one segment,
`path: {}`) carries `isList: true` when it is a list.

Both builders write this object: `form-create` / `form-edit` (the `inputs` / `outputs` of a
`do: process` event, since 2026-11-25; before that they wrote bare strings) and
`form-set-element-event`. They differ in one detail: `form-set-element-event` gives the form
side the same `isList` as the process side, where the designer and `form-create` write
`false` on a value path. A form built before that date keeps its bare-string rows until it is
rebuilt or rewired. With the process readable, `form-create` also refuses a process side that
is neither a variable name nor a variable id, before anything is saved.

The form side's value is the full field path from [01](01-ANATOMY.md) §5:

```
{dmRootId}.{FIELDS_NS}.{elementId}.{valueConfigId}
```

with `FIELDS_NS = 11223344-5566-7788-99aa-aabbccddeeff` (constant on every form).

## 3. Wire it with the tool, not by hand

`form-set-element-event` does a surgical read-modify-write: it touches **only** that
element's event config, resolves variable names to guids, and fails loudly *before
writing anything* if a name is unknown.

<!-- hosted:strip -->
```bash
python scripts/run-tool.py procesio form-set-element-event \
  --id <form-id> --element <element-name-or-id> \
  --on input --action RUN_PROCESS --replace \
  --config-file event.json --dry-run
```

Drop `--dry-run` to write. Inspect what is currently wired with:

```bash
python scripts/run-tool.py procesio form-get-element-events --id <form-id> --element <name>
```
<!-- /hosted:strip -->
<!-- hosted:add Use `form-set-element-event` with the form, the element, `on: input`, `action: RUN_PROCESS`, replace, and the event config; do a dry run first. Read what is wired with `form-get-element-events`. -->

Because it resolves names, `event.json` can be written readably:

```json
{"processId": "<guid>",
 "inputMap":  [{"left": "input_file", "right": "<form value path>"}],
 "outputMap": [{"left": "o_first_name", "right": "<form value path>"}]}
```

It also defaults `syncRun` to `true`, so you cannot forget it.

## 3b. Driving a RUN_PROCESS from script: wait out the debounce (measured 2026-10-17)

When a custom UI writes a control's value from script (native value setter + `input`
event) and then clicks the control's RUN_PROCESS button with `element.click()`, the
process receives the value the field had BEFORE the write unless the script waits first.
Measured on a public form: a 300 ms wait, with or without a blur, sent the stale value;
600, 800 and 1000 ms sent the new one every time. A finer run put the threshold at the form's
~500 ms debounce: at 100, 250 and 400 ms 18 of 18 launches got the old value, at 500 and 650 ms
11 of 11 got the new one. So write, wait about 560 ms, then click.
Serialise these calls (one queue), or two writes interleave and each click sends the other's
value. The click works on a button that is off screen. A process round trip from click to
the output landing in the field took 0.7 to 1.0 s for a small Node-only flow. It is <!-- hosted:strip -->two
sequential requests: `POST /api/formProcess/{formId}/{processId}/publish` (creates the instance,
~300-470 ms) then `POST /api/formProcess/{formId}/{instanceId}/launch?runSynchronous=true`<!-- /hosted:strip --><!-- hosted:add two sequential requests, a publish (~300-470 ms) then a launch -->
(~670-800 ms for ~260 ms of execution), so roughly 1.1-1.2 s per call whatever the flow does. A
Node action costs ~56-85 ms of execution each (re-measured 2026-11-30: ~45 ms per extra trivial
Node, 1 Node 163 ms vs 6 Nodes ~380 ms per synchronous run<!-- hosted:strip -->; billing counts a Node as a flat ~4 ms
whatever it does, see PROCESIO-API-NOTES "What the meter actually counts"<!-- /hosted:strip -->) and a Query Store
~16 ms: keep form-facing flows to
few Nodes (pass one JSON value into SQL and unpack it with `JSON_EXTRACT` rather than one Node
per column). For a live
"N results" count while the visitor is still choosing, filter a cached copy in the browser
and keep the process for the authoritative search and the logging.

**Measured again<!-- hosted:strip --> on production, 2026-11-22<!-- /hosted:strip -->** (a private form, a two-action process: one Query
Store and one Node): click to the output landing in the field about 375 ms (p90 410 ms), so a
script-driven call including the 560 ms debounce wait takes about 1.0 s. Five signed-in sessions
calling at the same time: p50 1.0 s, p90 1.1 s. The host form may be hidden with
`display:none` (a full-page app drawn over it): the script still writes the hidden fields and
clicks the hidden button.

**A process a page runtime starts on purpose, safely (verified live 2026-11-23).** For a full-page
app that needs one process (sending an invitation mail), keep three hidden inputs and one hidden
RUN_PROCESS button (`syncRun: true`, two inputs, one output mapped back to the third input). The
runtime clears the output field, writes the inputs, waits 650 ms, clicks, and polls the output
field until the process writes its status there (`sent` / `skipped`). A whole round trip with a
Query Store, a Node and Send Email took a few seconds. Do not let the page choose what the process
does: the page first stores the request with a saved query (the recipient on the user's own row,
plus a random one-time ticket), and the process only receives the row key and the ticket. Its
Query Store consumes the ticket and reads the stored row in one call:
`UPDATE ... SET Ticket = CONCAT('sent:', @t) WHERE Key = @k AND Ticket = @t; SET @n = ROW_COUNT(); SELECT ... WHERE Key = @k AND @n = 1`.
`ROW_COUNT()` works in a Query Store script. A replayed ticket returns no row, the mail Node then
returns an empty recipient, and a Decisional skips Send Email. The mail is built from stored data
only, with every stored text HTML-escaped, so the button cannot be used to send arbitrary mail from
your SMTP account.

**Mapping the signed-in user into a process input.** The run button's input row can take the
viewer's id from the instance tree (`instance.currentUser.id`); the renderer fills it from the
session at publish. Write the name path as the row's form side (`{"to": "<process input>",
"from": "instance.currentUser.id"}` in a `form-create` / `form-edit` config, or the row's
`right` in `form-set-element-event`): all three turn it into the id path the renderer reads,
`<data-model root>.<instance id>.<currentUser id>.<id id>`, the same ids on every form. <!-- hosted:strip -->Until
2026-11-22 `form-create` / `form-edit` resolved only field names, the API accepted the words,
and the process received the literal text `instance.currentUser.id` (seen on production). So a
form saved by an older tool may still carry the words<!-- /hosted:strip --><!-- hosted:add A form saved by an older tool may still carry the words, and the process then receives the literal text `instance.currentUser.id` -->: check the row (a resolved one starts with
the form's data-model root id), and a `form-edit` of that form, or a re-wire through
`form-set-element-event`, writes the id path. A misspelled attribute is refused at build with
the names that exist.

<!-- hosted:strip -->
**Test the wiring through the form, not only the process:** `run-form-with-files --form-id <form>
--process-id <process> --payload '{...}' [--file VAR=PATH]` publishes, uploads and launches through
the same FormProcess routes a browser uses, and returns the outputs as `variable`. Every one of
those calls is scoped by the `formTemplateWorkspaceId` header, which must be the FORM's
workspace: the action reads it from the form (all zeros for a personal workspace) unless
`--workspace-id` is given, and says which under `workspace_source`.
<!-- /hosted:strip -->

## 3c. The wire, request by request (measured on the forms host, 2026-10-22)

<!-- hosted:strip -->
What a RUN_PROCESS sends, for a runtime that has to follow one run among several:

| request | carries |
|---|---|
| `POST /api/formProcess/{formId}/{processId}/publish`, body = the input values | answers the process VARIABLE list (inputs echoed as `defaultValue`), **no instance id** |
| `POST /api/formProcess/{formId}/{instanceId}/launch?runSynchronous=true\|false&secondsTimeOut=300`, body `{"flowTemplateId": processId, "connectionId": …}` | the instance id is minted by the CLIENT and sits in the URL; the answer is `{"instanceId"}`, plus `status` + `variable` (outputs) when synchronous |
| `GET /api/formProcess/{formId}/{processId}/{instanceId}/variables` (async only, polled) | `{"id", "status", "variables": [{name, defaultValue = the value, …}]}`, final at status 50 (finished) or 40 (finished with errors) |

So tie a run to its process by the launch request BODY (`flowTemplateId`) and read the instance
id from the launch URL; `/variables` carries both ids. A required process input whose form side
is empty is refused at publish: `HTTP 400 statusCode 373 "Missing required input for variables:
<name>"`, nothing launches.
<!-- /hosted:strip -->
<!-- hosted:add A runtime that follows one run among several ties it to its process by the `flowTemplateId` in the launch request body. A result is final at status 50 (finished) or 40 (finished with errors). A required process input whose form side is empty is refused before anything launches. -->

<!-- hosted:strip -->
**A hand-made launch does not run, even from inside the form page (measured 2026-11-18).** The publish
body is `[{"id": <process variable id>, "value": …}]` and the only header besides the content type is
`formtemplateworkspaceid`; no cookie or token is involved. Replaying that pair with a fresh client-minted
instance id answered `publish 200` and then `launch 500` (`statusCode 100`, "An unexpected error
occurred.") for a process the form IS wired to as well as for one it is not, both from a plain HTTP client
and from `fetch` inside the live public form with the page's own `connectionId`. So the test could not tell
whether a public form can start a process it is not wired to. Do not rely on it either way: a form-facing
process must check identity and rights itself, on the server, as if anyone could call it.
<!-- /hosted:strip -->
<!-- hosted:add A form-facing process must check identity and rights itself, on the server, as if anyone could call it. -->

A File output mapped to a control is fetched ONCE, right after the run<!-- hosted:strip -->, by
`GET /api/formProcess/download` with no query string: the file is named by request HEADERS
(`flowtemplateid`, `formtemplateid`, `instanceid`, `variableid`, `workspaceid`, `uploadfilepath` =
`flow/flow-<processId>/flow-instance-<instanceId>/variable-<variableId>/<fileId>`), cookie auth,
answer = the bytes with `content-disposition: attachment; filename=…`<!-- /hosted:strip -->. A File output that is empty
still triggers the call<!-- hosted:strip --> with `uploadfilepath: undefined`<!-- /hosted:strip --> and gets a 400; harmless, but it shows in
the console.

**A synchronous step keeps the form locked for its whole run.** While a chain runs every button is
`disabled` ([08](08-PITFALLS.md)); with `syncRun: true` that lasts until the process ends (measured:
a hidden RUN_PROCESS button stayed `disabled` for the 33 s a document-generating process took, and
came back the moment it answered). (<!-- hosted:strip -->Corrected 2026-11-30: with<!-- /hosted:strip --><!-- hosted:add With --> `syncRun: false` the chain does NOT end at launch<!-- hosted:strip --> on
form-runtime 1.34;<!-- /hosted:strip --><!-- hosted:add ; --> it waits for the result and the form stays locked, so a hidden poll button
cannot run meanwhile. See §1.) A runtime that clicks a hidden button after
a sync step must wait for `button.disabled === false`, not for a timer. <!-- hosted:strip -->Since form-runtime v1.34.0
a `RUN_DATA_STORE_OPERATION`<!-- /hosted:strip --><!-- hosted:add A `RUN_DATA_STORE_OPERATION` --> event (a read, a write or a saved query) raises the same loading bar
and lock while it runs<!-- hosted:strip --> (source), and a failed one<!-- /hosted:strip --><!-- hosted:add , and a failed one --> shows the toast "Something went wrong! The data
store operation couldn't be completed..." instead of only logging.

<!-- hosted:add **How the public runtime behaves around a run.** --><!-- hosted:strip -->**What the public runtime changed around a run (form-runtime 1.30 to 1.32, 2026-10, read in the
source; the runtime is never announced).**<!-- /hosted:strip -->
- A trigger that fails shows an error toast of the runtime's own; before, nothing on the page said so.
  A form with its own toasts may show two.
- An async run whose push message does not arrive falls back to polling the run's status, so the
  outputs still land, later.
- Leaving the page while a run is still starting asks the visitor to confirm.
- With `mapLatestTriggerOnly`, a fire superseded by a newer one creates no run at all (before, it
  ran and only its outputs were dropped).
- File uploads of one launch go up side by side before the launch.
- A script's data stores load on its first data-store operation; a script on a form that
  references none fails that operation with "Data store operations are not available."

**A list loaded at FORM_LOAD goes stale while the page stays open** (a signer signs, a status
moves on). To refresh it without a page reload, put the same RUN_PROCESS on a hidden button whose
output map writes the dynamic row again; the table re-renders from the new value and the selected
detail stays where it is. Controls set by the chain that OPENED a record (MAPs on its status) do
not follow the new row by themselves: reopen the record, or tell the user it moved on.

<!-- hosted:strip -->
**Testing a form runtime without running anything (measured 2026-10-22).** Route
`**/formProcess/**/launch*` in Playwright, pick the run by the request body's `flowTemplateId`, and
fulfill it with `{"instanceId": "<any guid>", "status": 50, "variable": {<output name>: <value>},
"error": []}`. The form maps that answer exactly like a real synchronous one: outputs land in
their fields and variables, `visible` outputs show their controls, and the chain's MAP conditions
then run on the faked values. Nothing launches on the server (the publish before it only
registers the inputs). This is how to rehearse states the test data no longer has; File outputs
left out simply leave their viewers empty.
<!-- /hosted:strip -->

## 4. Design rule: **one output variable per field, all primitives**

The tempting design is one structured output variable (a data model, or a JSON blob)
mapped attribute-by-attribute into the fields. Do not. The attribute-path shape on
the form side of a map row is typed `left: any` in the renderer, so it is **not
derivable** - you would be guessing, and a wrong guess writes `[object Object]`
into every field with no error anywhere.

The design that works:

```
File → Base64 → Decisional (branch by applicant type)
                 ├── Call API  (branch A)  → Node: parse → structured result
                 └── Call API  (branch B)  → Node: parse → structured result
                            ↓
                          Join
                            ↓
        one small "splitter" Node per field, each returning a plain string
                            ↓
        o_first_name, o_last_name, o_tax_code, …   (string outputs)
```

Each splitter is three lines:

```js
const o = <%0%>;                                  // the structured result
return (o && o.field_name != null) ? String(o.field_name) : '';
```

Then `outputMap` is a flat list of **primitive → field** rows. No paths, nothing to
guess, and every row is independently debuggable. The extra dozen Node actions are
not free (about 45 ms of wall-clock each, measured 2026-11-30, see §3b), so a dozen
add about half a second to a synchronous run; they buy a wiring you can reason about.
Where that half second matters, return the fields from one Node as a flat object and
map its keys instead.

**Do not add a hidden "carrier" field to the form** to receive the blob and then
distribute it in JavaScript. It puts a second copy of the data in the DOM, it needs
its own gating so it never shows, and the outputMap already populates fields
natively - which is also the honest completion signal (§6).

## 5. Notes on the process side

- **Changing a process behind a live form?** Audit, speed, failure handling and rollout are <!-- hosted:strip -->in
  [05-OPTIMIZING-A-WORKSPACE](../../../agents/procesio/IMPLEMENTATION-PATTERNS/05-OPTIMIZING-A-WORKSPACE.md)<!-- /hosted:strip --><!-- hosted:add in the `patterns-optimizing` topic -->.
- **A file input's variable is `FileDataModel`**, not a primitive type. `file` is
  not a type.
- **`Call API v3` is superseded** - use `Call API`, with `Response Status`,
  `Response Body`, and `Time Out`. The framework's `process-create` refuses
  superseded actions outright.
- **A `Node` action's `Timeout` must be 60–300.** `30` is rejected by the validation
  gate. `Node` returns its value raw; a `Javascript` action wraps it as
  `{result: v}` - a difference that silently changes every downstream reference.
- **`Decisional` is a diamond** and fans out any number of branches; they do not
  have to re-converge, but a `Join` is the explicit merge point when they should.
- Parse defensively at the boundary and return a *diagnosable* object rather than
  throwing:

  ```js
  const r = <%0%>;
  try {
    const a = r.choices[0].message.tool_calls[0].function.arguments;
    return (typeof a === 'string') ? JSON.parse(a) : a;
  } catch (e) {
    return ({ warning_status: true,
              warning_message: 'Could not read the extraction service response.',
              _err: String(e && e.message) });
  }
  ```

  A throw inside a Node does NOT stop the flow, and it still tells the form nothing:
  measured 2026-11-30, the run finished at status 50, the next action ran, the Node's result
  came back null and `error[]` was empty. A returned warning object flows on and can be surfaced
  to the user.

- **A process does not know who launched it.** <!-- hosted:strip -->`ProcessInfo` carries the workspace,
  instance, template, name and start time, nothing about the caller, and a form maps
  `instance.currentUser.email` into the publish body from the browser.<!-- /hosted:strip --><!-- hosted:add Identity values a form passes in (the signed-in user's id or e-mail) arrive as ordinary inputs. --> So a form-facing
  process that gates an action on "is this an admin" is checking a claim. Do the check in
  SQL anyway (it stops the honest mistakes and every other caller), make the action
  reversible (a status change rather than a `DELETE`), and log who claimed to do what, so
  misuse is visible and undoable. Refuse the self-harming cases in the same place: deleting
  your own account, removing the last administrator.
- Carry a **`warning_status` / `warning_message` pair** through to the form. When an
  external model returns mostly nulls (a partially legible document), that is an
  *extraction quality* result, not a wiring failure - and the two are indistinguishable
  from the form unless the process says which it was.

## 6. The form side: detect arrival from the fields themselves

```js
/* The extraction is done when the platform has written into the fields — the
   outputMap populates them natively, so there is no carrier to read. Detecting the
   values themselves is also the honest signal: it is true exactly when there is
   something worth showing. */
function extractionArrived() {
  var found = false;
  fields().forEach(function (el) {
    if (found) { return; }
    if (!fieldKey(el)) { return; }
    var f = q('input, textarea', el);
    if (f && String(f.value || '').trim()) { found = true; }
  });
  return found;
}
```

## 7. The full pattern: upload → veil → reveal only what applies

```js
/* 1. The upload starts the work: raise a HELD veil (the network is silent, so the
      quiet-timer heuristic would lift it immediately). */
D.addEventListener('change', function (e) {
  var input = e.target;
  if (!input || input.type !== 'file' || !input.files || !input.files.length) { return; }
  if (!input.closest || !input.closest('.form-builder--file-upload')) { return; }
  if (currentStep() !== IDENTITY_STEP) { return; }     // other steps just collect documents
  window.__uxExtracting = true;
  showVeil('Reading the document…', true);
}, true);

/* 2. Every refresh pass decides what the step shows. */
function identityStep(active) {
  if (active !== IDENTITY_STEP) { return; }
  var arrived = extractionArrived();

  if (arrived && window.__uxExtracting) {              // 3. dismiss the held veil
    window.__uxExtracting = false;
    hideVeil();
  }

  var ready = true;
  fields().forEach(function (el) {
    if (q('input[type=file]', el) || el.querySelector('.form-builder--file-upload')) {
      return;                                          // the upload always stays
    }
    var key = fieldKey(el);
    if (!key) { return; }

    var group = FIELD_GROUP[key];                      // 'a' | 'b' | undefined
    var mine  = !group || group === currentApplicantKind();

    // Hidden until the document has been read, and then only the half that
    // belongs to the chosen applicant type.
    el.classList.toggle('ux-gated', !arrived || !mine);
    if (!arrived) { ready = false; return; }
    if (!mine) { return; }

    var ok = validate(el, key);
    if (el.offsetParent !== null && !ok) { ready = false; }   // only VISIBLE fields gate
  });

  gateNext(ready);                                     // 4. → appears only when complete
}
```

Three details that matter:

- **`el.offsetParent !== null`** is the real "is this visible" test. Counting a
  hidden field against readiness makes the next button unreachable forever, with no
  visible cause.
- **`FIELD_GROUP` decides visibility here as well** as in the form's own logic. The
  form's logic keys off its own state and runs on its own schedule; deciding here
  too means the step never shows the wrong half, not even for the frame between the
  results landing and that logic running.
- **The upload is exempt from every gate.** It is the only thing on the step before
  the results arrive, and it must stay reachable afterwards so a wrong document can
  be replaced.

## 8. Offer a manual escape

Extraction from a photographed document fails sometimes. When the veil's ceiling
fires, say so and let the person continue by hand - a form that can only be
completed when a model cooperates is not a form.

```js
window.UXToast('This is taking longer than usual. You can fill the fields in manually.', 'err');
```

## A public form that writes: visitor text never enters a Node

A string variable spliced into a Node is code injection<!-- hosted:strip --> ([PROCESIO-NODE-CODE-NOTES](../PROCESIO-NODE-CODE-NOTES.md))<!-- /hosted:strip -->,
and on a public form anyone supplies that string. A booking-shaped write does not need a Node for the
visitor's text at all. One Query Store script does the work, with every value bound as a parameter:

1. `SET @x = ...` for what the checks need: a digits-only phone, a list guarded with
   `CAST(IF(JSON_VALID(@l), @l, '[]') AS JSON)`, settings read from their store.
2. `INSERT ... SELECT` from a derived table that aggregates the priced rows (`SUM`, `COUNT`,
   `GROUP_CONCAT`, filtered by `JSON_CONTAINS`), with all the rules in the `WHERE`, including
   `NOT EXISTS` on the target for a taken slot. The total comes from the store, so a tampered browser
   cannot change a price, and a disabled or unknown code simply drops out.
3. A final `SELECT` that reports the outcome: was the new key saved, is anything on that slot.

The Node then sees only that row, as serialized JSON, and turns it into one string output mapped to a
hidden field. Keep the slot check in the same statement as the insert. Verified on a live form
(2026-11): a taken slot, a bad phone, a closed day, a past date, an hour outside the schedule, a disabled
service and a list that was not JSON were all refused, and text holding quotes, `${...}` and HTML was
stored verbatim. Timing for one read of three Query Stores plus a Node: publish 76 ms, launch 271 ms.

A list loaded by the runtime goes stale while the tab stays open, so read it again when the visitor
comes back to the tab and after a "slot taken" answer.

**Whatever a public form's process returns is public, including a settings table.** A process output mapped
to a hidden field is readable in the browser, so a store that mixes display settings with private ones
(a notification address) needs a filter in the read, not a promise. Reserve a key prefix for private rows
and exclude it in the query; a new private setting is then safe by naming alone.

**Send side effects from a child, after the answer is composed.** A write followed by an email in the same
process makes the visitor wait for SMTP, and a failed send fails the run they are waiting on. Compose the
output first, gate on a value only a saved row produces (a Decisional routes the unsaved answer past it, so
a refused attempt starts nothing and a visitor cannot trigger mail without taking a slot), then
`Trigger Subprocess` with the output string as its one input; the child reads what it needs by key. Measured
live (2026-11): with an address the mail action rejects, the child ended in status 40 while the parent ended
in 50 with its output intact, and the visitor saw the normal confirmation. That failure is silent, so it shows
only in the child's run list.

### An OAuth sign-up page: the form never holds the client secret

A public form that sends a company to a provider's OAuth consent page tends to carry the whole authorize
URL as static text, `client_secret` included, so anyone who opens the form can read the application's secret.
The authorize step needs only `client_id`, `response_type`, `redirect_uri` and `state`; the secret belongs in
the code-for-token exchange, which runs in a process, from a credential.

- **A process builds the link.** It draws a random `state`, stores only its SHA-256 hash with an expiry
  (a quarter of an hour is plenty) and returns the URL. The return step checks the hash, accepts it once
  (stamp a used-at column), and only then exchanges the code. Nothing in the form or in its outputs is a
  secret, so the page can stay public.
- **Point `redirect_uri` at the form's own public URL with a view parameter** (`?v=token`). The runtime reads
  `code` and `state` from the address and fills the field itself, so "copy the link from your browser bar"
  becomes a fallback rather than the flow. Verified live (2026-11, provider simulated): opening the form's
  public URL with `code` and `state` in the query filled the field, and the registration completed without a
  paste. A real provider also requires the URL to be registered as an allowed redirect.
- **Rate-limit the start globally.** A page without accounts has nobody to limit per user, so cap starts per
  hour in a setting and answer with a clear "try again later".
- **Send no e-mail from the start step.** Anyone can type any address into a public form, so a start that
  mails the address turns the form into a mail relay. Confirm on screen; let an administrator notify later.
- **Test for leaks in the rendered page, not in the code you meant to ship:** search the live DOM for
  `client_secret`, `access_token`, `refresh_token` and `Bearer` after each step.

### Availability a person can maintain: one table of weekdays, two of dates

When a business opens on some weekdays with exceptions both ways, keep three stores: weekdays with an active tick
and their hours, dates that are closed, and dates that are open anyway with optional hours of their own. A day
ticked off keeps its hours, so an open date on it has something to fall back on. Settle the order once and write
it in both places: a closed date beats everything, then an open date, then the weekday tick.

- **The same rule runs twice.** The process that loads the form sends the three lists and the form draws from them;
  the process that saves decides again from the stores, in the `WHERE` of its write. A date tampered with in the
  browser gets refused by the second one.
- **Read the stores into `SET @...` variables first**, then build one `@program`, so the `WHERE` stays a single
  comparison. `LPAD(..., 5, '0')` on each end of the hours makes `9:00` compare correctly with `09:00` as text.
- **People type dates their own way**, and a date that fails to match closes nothing and says nothing. Accept the
  local form as well: normalise in the load process, and look up every spelling in the save process with
  `TRIM(col) IN (@iso, @local, @local_short)`.
- **Select only what the browser needs.** A reason column is for the owner; anything a public form's process
  returns is public.
- **Do not draw the closed days.** With two open days a week, sixty days of mostly greyed-out chips hide the few
  that matter. Keep a fully booked day visible and disabled, because that one is information.
- **Test with the email switched off.** Every accepted test booking fires the side effect. Blank the recipient
  setting for the run, restore it in a `finally`, and read it back. A real booking can arrive while it is blank:
  list the rows created during the run and start the notification again for each.
- **Several locations** add a location column to each of the three stores, as part of the key, and the same rule
  runs per location. When one person serves every location, a booked hour blocks that hour everywhere: leave the
  location out of the "already booked" check.

### Changing a form people are using

A visitor who opened the page before the change submits after it, so every state in between has to work:

- **Stage on a duplicate.** `form-duplicate`, then `form-update --status 1 --is-private false`, then
  `post-customurl-formtemplate` with `{"Type": 3, "EntityType": 1, "EntityId": "<form>", "Url": ""}`: the answer's
  `tinyUrl` opens at <!-- hosted:strip -->`https://forms.procesio.app/<tinyUrl>`<!-- /hosted:strip --><!-- hosted:add `<forms host>/<tinyUrl>` -->. The copy runs the same processes and writes real rows,
  so switch it off (`--state false`; the link then says "Form not found") whenever you are not testing.
- **Make the shared process accept the old request first.** A new input the old page does not send needs a default
  that reproduces the old behaviour, and the old page should book end to end against it before anything else moves.
- **Narrow the old read before adding rows it would misread.** A read written for one scope returns duplicates, or
  lets the last row win, once rows for a second scope exist; filter it to the old scope first.
- **Add new elements with an empty label, wire the process inputs to them, then switch the code.** The old code
  leaves the new field empty, which the default covers. Rewire what the old code still clicks (a hidden load
  button) last.

## Data store from a form (not an element - an event action)

**Read a data store this way, never through a process.** A process that only reads rows for
the form costs a process run per click: about 266 ms against about 30 ms in a production
measurement, plus a process instance every time. Use a READ for one store with filters, or a
saved query (below) for SQL.

A form talks to a data store through an **event action**, not a dedicated element. On any
element's `field-events`, add an `Event` with `action: "RUN_DATA_STORE_OPERATION"` and a
config:

```json
{ "action": "RUN_DATA_STORE_OPERATION",
  "config": {
    "dataStoreId": "<uuid>",
    "operation": "READ",                       // READ | ADD | UPDATE | DELETE
    "inputMap":  [{ "id": 0, "left": "page", "right": "1" },
                  { "id": 1, "left": "countPerPage", "right": "1000" }],
    "outputMap": [{ "id": 0, "left": "rows", "right": "<target var/element>" }] } }
```

Canonical fields: `page`, `countPerPage`, `rows`, `success`. <!-- hosted:strip -->At runtime the form calls
`api/Form/dataStore/{id}/rows` (scoped to the template's workspace, PRC-5559).<!-- /hosted:strip --><!-- hosted:add At runtime the read is scoped to the form's workspace. --> For reading
a data store from a PROCESS (not a form) use the **Query Store** action<!-- hosted:strip --> (see
`../PROCESIO-CONNECTORS-NOTES.md`)<!-- /hosted:strip -->. The process-designer data-store node adds the control
types `data-store-mapper` / `data-store-decisional`<!-- hosted:strip --> (`FeComponentType` 46 / 47)<!-- /hosted:strip --> with a
richer decisional operator set (BETWEEN, IN/BELONGS, IS_EMPTY→IsNull, IS_NOT_EMPTY→IsNotNull).

### Filters, on load, and a dropdown (captured from the designer, run in the runtime)

A READ saves its filters as conditions, one per row. The column's display name is on the left,
a form field's value path or a literal (as text) on the right, and `logicOperator` joins a
condition to the NEXT one (1 = AND, 2 = OR, 0 on the last):

```json
{ "id": 0, "uid": "<guid>", "operator": "EQUALS",
  "leftOperator":  {"variable": "", "attribute": {"id": "", "nextAttribute": null}, "value": "Category"},
  "rightOperator": {"variable": "", "attribute": {"id": "", "nextAttribute": null}, "value": "<form value path>"},
  "auxOperator":   {"variable": "", "attribute": {"id": "", "nextAttribute": null}, "value": ""},
  "logicOperator": 1, "value": null, "rightOperandAsListRequired": false, "operandsAsListOptional": true }
```

Operators are the runtime's names: `EQUALS`, `DOES_NOT_EQUAL`, `GREATER_THAN(_OR_EQUAL_TO)`,
`LESS_THAN(_OR_EQUAL_TO)`, `CONTAINS`, `DOES_NOT_CONTAIN`, `STARTS_WITH`, `ENDS_WITH`, `LIKE`,
`NOT_LIKE`, `BETWEEN` / `IS_NOT_BETWEEN` (second value in `auxOperator`), `BELONGS` /
`DOES_NOT_BELONG`, `IS_EMPTY`, `IS_NOT_EMPTY`, `IS_TRUE`, `IS_FALSE`. A designer READ always
writes `page` and `countPerPage` inputs and all four outputs. In a config, write conditions as
`{"column": "Category", "op": "equals", "field": "category"}` or `{..., "value": 10}`.

The same event works as the form's own **onLoad** (top-level `events`, `Data.events`), so a
form fills its tables and dropdowns when it opens, with no click and no process. A dropdown
takes `rows` through its `sourceValue` and needs `sourceType` set (`JSON`), or it stays empty<!-- hosted:strip -->;
see `../PROCESIO-FORM-QUERIES-NOTES.md`, "On load, in a dropdown"<!-- /hosted:strip -->.

### Add, Update, Delete

The left of each input row is a column's display name, the right a form value or a typed value,
and the only output is `success`. ADD fills the audit columns itself and takes no filters. An
UPDATE needs filters (without them it changes nothing, and a mapped key column is refused); a
DELETE with no filter deletes every row whose mapped columns all match.<!-- hosted:strip --> Full rules, and
multi-statement saved queries: `../PROCESIO-FORM-QUERIES-NOTES.md`, "Add, Update, Delete".<!-- /hosted:strip -->

### Saved queries: SQL from a form event

The same event action takes a fifth operation, `QUERY`, that runs a **saved query** of the form
instead of addressing one store: SQL stored on the template, bound to Data Store tables and
columns, with `@name` parameters. The config then has `dataStoreId: null`, `filters: []` and a
`queryId`; `inputMap.left` is a declared parameter name and `outputMap.left` is one of
`rows | columns | count | success`.

Three rules decide whether it works:

1. **Every save must carry the queries.** The template PUT replaces everything, so a body
   without `Queries` deletes them. The tool's form actions keep them; a hand-built PUT must too.
2. **A query no event runs does not survive the designer.** A designer save sends only the
   queries some event references, so wire each query to an event.
3. **Parameter names are sent exactly as declared**, and the SQL is first checked when it runs.

<!-- hosted:add The tool actions are `form-get-queries`, --><!-- hosted:strip -->The shapes, the run route, its errors and the tool actions (`form-get-queries`,<!-- /hosted:strip -->
`form-set-saved-statement`, `form-delete-saved-statement`, `form-run-saved-statement`<!-- hosted:strip -->) are in
[`../PROCESIO-FORM-QUERIES-NOTES.md`](../PROCESIO-FORM-QUERIES-NOTES.md)<!-- /hosted:strip -->.
