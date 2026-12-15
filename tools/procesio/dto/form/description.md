# Form Template sub-tool

Create/edit/publish a PROCESIO **form**. The layout is a tree of controls in
`Data.elements`. **Proven live (2026-06-24):** the runtime renders from `elements`
 - the encrypted `Data.code` blob is NOT needed (a form with `code:""` rendered
fine), so forms are fully buildable server-side.

## Config

```json
{
  "name": "Registration",
  "type": "general",
  "browserTitle": "Register",
  "elements": [
    {"type": "heading",  "label": "Registration Form"},
    {"type": "paragraph","label": "<p>Please fill in your details.</p>"},
    {"type": "input",    "label": "Full Name", "name": "fullName", "required": true, "placeholder": "John Doe"},
    {"type": "number-input", "label": "Age", "name": "age"},
    {"type": "select",   "label": "Country", "name": "country", "options": ["Romania", "USA"]},
    {"type": "radiobox", "label": "Plan", "name": "plan", "options": ["Free", "Pro"]},
    {"type": "checkbox", "label": "Subscribe", "name": "subscribe"},
    {"type": "textarea", "label": "Comments", "name": "comments"},
    {"type": "section",  "label": "Group", "children": [ {"type": "input", "label": "Nested"} ]},
    {"type": "button",   "label": "Submit", "submit": true}
  ]
}
```

- **elements** - each control: `type` + common props (`label`, `name`, `required`,
  `placeholder`, `tooltip`, `readonly`, `visible`, `default`). `options` for
  select/radiobox/dropdown (strings or `{name,value}`). `children` for containers
  (section/columns/column/tabs/tab). `configs` (object) sets any raw config key.
- **control types** (from harvested goldens): heading, paragraph, input, textarea,
  number-input, datetime-input, select, dropdown, radiobox, checkbox, button,
  divider, section, columns, column, tabs, tab, table, image, file-upload,
  file-viewer, icon, list, approval, … (see `dto/form/elements/`).
- **type** - `general` (1) or `usertask` (0). When omitted, a form whose controls carry an
  assignee or approver (or that has an `assignee` control) is built as `usertask`, like the
  designer saves it; otherwise `general`. **publish** - Status PUBLISHED(1)/DRAFT(0).
- **data model** - the builder writes the same form data model the designer writes for a NEW
  form: top-level `instance, flow, fields, preventFormSubmit, browserTitle` and
  `dataModelAttributeFormatVersion: "1"` (field attributes named exactly as the element name).
  Captured from a designer save on QA, 2026-09-25.

## Events, triggers, tasks, themes (Phase 2)

- **events** - per control: `"events":[{"on":"click","do":"js","code":"alert(1)"}]`.
  `on` ∈ click/input/change/focus/blur/hover/ready/open/close/tabchange/rowadded/
  rowdeleted/paginated/stepchange/nextstep/previousstep/beforeapprove/afterapprove/
  beforereject/afterreject/beforeapprovalsubmit/afterapprovalsubmit/messagesfetch/
  messagesent/signed/declined/completed (each fires on a control that has that slot; type/key verified vs
  ui-builder trigger.ts + EventType enum).
  `do` ∈ **map** (`mapping:[{to,value|from}]`), **process** (`processId,syncRun,
  inputs:[{to,from}],outputs`; each side of the saved row is the designer's `{value, isList,
  path}` object, process side `path: {}` + the variable's own `isList`, form side `path: null`
  + `isList: false`; a process side that is not a variable of the process is refused),
  **js** (`code`), **form** → EventAction.TRIGGER_FORM
  (`formId`,`mapping`), **datastore** → RUN_DATA_STORE_OPERATION (`dataStoreId`,
  `operation` READ/ADD/UPDATE/DELETE, `inputs`, `outputs`, `filters`), or with
  `operation: "query"` one of the form's saved queries (next bullet). Prefer it to a
  `process` event whenever the form only reads Data Store rows: no process run, one call. To show a query's rows
  in a table, give the table's name as the `rows` output: it must be `"dynamic": true` with
  column `key`s equal to the returned column names (the Data Store display names).
  An INSERT must name `CreatedById` and `UpdatedById` and bind them to a parameter mapped from
  the signed-in user (`"right": "instance.currentUser.id"`) or from a form field holding a user
  id (a user picker): nothing supplies them to a form query.
  **The form side of a map row** (a process input's `from`, a process output's `to`, a Data
  Store row's `right`, a filter's `field`) is a field name, or a path into the form's data model
  written by attribute names: `instance.currentUser.id` / `.email` / `.name` (the signed-in
  user), `flow.status`, `fields.<name>.value`. Once the data model is built the name path
  becomes the id path the runtime reads (`<root>.<attribute id>...`, the resolver
  `form-set-element-event` uses). A text whose first name is not a top-level attribute
  (`instance`, `flow`, `fields`, `preventFormSubmit`, `browserTitle`) stays as written: a typed
  value on a Data Store row, a fixed text on a process input. A first name that matches and a
  later one that does not (`instance.currentUser.idd`) is refused with the names that exist.
- **form events** - top-level `events`: the form's own triggers, saved in `Data.events`.
  `[{"on":"load","do":"datastore","operation":"read","dataStoreId":"<id>","filters":[{"column":"Category","op":"equals","field":"category"},{"column":"Qty","op":">=","value":90}],"outputs":[{"left":"rows","right":"<dynamic table>"},{"left":"count","right":"<field>"}]}]`.
  `on` = `load` (default) | `beforesubmit` | `aftersubmit`; `do` is the same vocabulary as an
  element event. Listed = replaces them; omitted = form-create saves none and form-edit keeps
  the live ones (a designer-made onLoad survives an API edit). Filters: `column`, `op`
  (equals, doesNotEqual, >, >=, <, <=, contains, startsWith, endsWith, like, between, in,
  notIn, isEmpty, isNotEmpty, isTrue, isFalse), `field` or `value`, `aux`/`auxField` for
  between, `logic` and|or. A READ takes only `page`/`countPerPage` inputs (defaults 1 / 1000).
  `rows` (of a READ, a QUERY or a process) aimed at a `select` or `radiobox` fills its options
  and sets its `sourceType` to JSON; alias the columns `value` and `label`. A query parameter
  takes a typed value with `{"left":"@p","value":"50"}`.
  Writes: `operation` `add` | `update` | `delete` with `inputs` `[{"left":"<column>","right":"<field>"}]`
  (or `"value"` for a typed value) and the single output `success`. `add` takes no filters and
  fills the audit columns itself; `update` needs `filters` and may not set a key column;
  `delete` without filters deletes by every mapped column. The store's columns are read at
  build, so an unknown column is refused.
- **queries** - the form's saved Data Store queries (top-level `Queries` on the DTO):
  `"queries":[{"name":"Find product","sql":"SELECT Product, Qty FROM <%1%> WHERE Product = @product","bindings":[{"id":1,"type":"dataStoreTable","dataStoreId":"<store id>"}]}]`.
  `id` is generated when omitted (give it to keep it stable across edits), `parameters` is
  derived from the `@name`s in the statement outside quotes and comments when omitted,
  `timeoutSeconds` is 1..600 (null = 60). `bindings` is one entry per `<%N%>` tag in the wire
  shape (`dataStoreColumn` also takes `columnId`). The builder refuses, before the save, what
  the save would refuse: a tag without a binding or bound twice, an unknown binding kind, a bad
  or duplicate parameter name, a timeout out of range, empty text, duplicate ids or names. The
  SQL itself is checked by nobody until the query runs.
  Run it from an event: `{"on":"click","do":"datastore","operation":"query","query":"Find product",
  "inputs":[{"left":"@product","right":"productField"}],"outputs":[{"left":"rows","right":"resultField"}]}`
  - `query` is the name or id, `inputs.left` the parameter exactly as declared, `outputs.left`
  one of `rows|columns|count|success`, `right` a form field name.
  **`form-edit` and queries:** a config that lists `queries` replaces them (`[]` removes all); a
  config that does not mention `queries` keeps the live ones, and its events can still name them.
  A query no event runs is dropped by the next designer save, and comes back under `warnings`.
  Everything else: `../../PROCESIO-FORM-QUERIES-NOTES.md`.
- **tasks/assignees** - `assignee`/`assigneeReplacement` on section/tabs/table;
  `approver`/`approverReplacement` on the `approval` control. The form's top-level
  **`Assignees`** list is what the designer shows as the task routing: rows
  `{StepId, OrderId, Type, Users:[{UserId}]}`, `StepId` = the element id (or a dynamic table
  row's approval-step id), `Type 1` = assignee, `Type 2` = approver. It is DERIVED from those
  configs the way the designer's save does (`builder.derive_assignees`): one ASSIGNEE step per
  control with assignee users, then one APPROVER step per approval control and per visible
  dynamic-row approval step, `OrderId` 1, 2, 3… within each list, users as `{userId}` (the
  platform adds the names). `form-create` / `form-edit` write it; `form-add-element`,
  `form-delete-element` and `form-set-element-config` re-derive it when the change touches who
  works or approves a step, and report the before/after. A config-level `assignees` list still
  wins verbatim. Checked against 19 designer-saved forms on QA (2026-10-05): identical lists.
  (Until 2026-10-05 the builder left the list empty and the workaround was to PUT the GET echo
  with `Assignees` added; that is no longer needed.)
- **theme** - `"theme":{"--c-primary":"#0039e3","--p-form":"24px"}` overrides the
  form theme variables (colors, fonts, spacing, per-control styling). ~190 vars in 18
  groups (see `data_shell.json` / `docs_info/form-theme.ts`).
- **form CSS / JavaScript** - the designer's "Switch to code" editor:
  `"css":"...", "javascript":"..."` (or `"code":{"css","javascript"}`). Encrypted into
  `Data.code` (CryptoJS AES; key in Credential Manager, one per environment:
  `procesio/form-code-key@<environment>`). Empty →
  `code:""`. See `code_cipher.py` + `FORM-STYLING-NOTES.md`.
- **per-component style** - on any field/container control:
  `"style":{"--h-input":"50px","--c-input-background":"--c-neutral--50"}`. Only the
  control's CSS-group vars are valid (input/number/datetime/textarea/select → Input group);
  color vars take a theme color variable, not a hex. Stored as enabled CSSProperty[] in the
  element's `style` config.
- **all properties** - any control config is settable via the named convenience
  keys (label, placeholder, required, options, src, width, …) or the raw `configs`
  passthrough; containers nest via `children` (built FLAT with `parentId`, the
  structure PROCESIO renders).
- **table** - `{"type":"table","label":"Items","columns":[{"key":"product","label":"Product","cell":{"type":"input"}},{"key":"qty","label":"Qty","cell":{"type":"number-input"}}]}`
  builds the table + a row + the cell controls (wired via `childrenIdPerColumn`).
  Also `section`/`columns`(+`column`)/`tabs`(+`tab`)/`carousel`(+`carousel-slide`) containers
  with `children`. A carousel lists its slides by name in `slides` (written from the children,
  like `tabs`); configs `showArrows`, `arrowsPosition`, `showIndicators`, `indicatorStyle`,
  `controlsAlignment`, `loop`, `swipe`, `autoplay`, `autoplayInterval` (1..60 s),
  `transitionEffect` (slide | fade), `transitionDuration` (0..3000 ms); event `slidechange`;
  a script moves it with `ProcesioForm.data.fields.<name>.goToNextSlide()` /
  `goToPreviousSlide()`. Needs a front end on ui-builder 1.48 / 0.197 or later (prod since
  2026-11-16/17).

## Submit / status messages (`Data.messages`, verified live 2026-09-30)

The screen shown after submit comes from `Data.messages`, a list of
`{type, title, text, customizable}` seeded from `data_shell.json` in ENGLISH
(`SUBMIT_SUCCESS` = "Your message has been sent. Thank you for filling out our form!").
Types: SUBMIT_SUCCESS, SUBMIT_FOR_APPROVAL_SUCCESS, APPROVE_SUCCESS, REJECT_SUCCESS,
SUBMIT_FAILED, FILES_UPLOAD_FAILED, NOT_FOUND, NOT_ALLOWED, NOT_AUTHORIZED
(`ui-builder-main/src/js/model/index.ts`). For a non-English form, localize at least
SUBMIT_SUCCESS and SUBMIT_FAILED.

**Config key `messages`** (form-create / form-edit, 2026-11-25): `{"SUBMIT_SUCCESS": "text"}` or
`{"SUBMIT_FAILED": {"text": ..., "title": ...}}` (title = the line above the text, an emoji by
default), or a list of `{type, text, title}`. A type is accepted in any spelling
(`submitSuccess`, `submit-success`). The types it names take the given text and every other one
the platform default; a form-edit WITHOUT `messages` keeps the live form's list. NOT_FOUND and
NOT_ALLOWED are refused (the designer does not offer them: `customizable` is unset);
NOT_AUTHORIZED, which the shell predates, is added from the ui-builder default when named.
On a live form without a rebuild: `form-update --data-file` with `{"messages":[...the FULL
list...]}` (send the whole list).

**Readable public URL.** Besides `forms.procesio.app/{tinyUrl}`, a form's CustomUrl slug is
served at `forms.procesio.app/{masterSlug}/{workspaceSlug}/{formSlug}`; read the two parent
slugs with `get-customurl-workspace-master` and `get-customurl-workspace`.

## Form JavaScript: fields are keyed LOWERCASE (critical, 2026-07-27)

> **Cause found (2026-09-25, confirmed 2026-10-05).** The re-key below comes from the data
> model's `dataModelAttributeFormatVersion`. The designer reads a form with no version as the
> legacy format `"0"` (user-playground `Builder.component.vue`), and under `"0"` its save
> renames every field attribute to camelCase-of-lowercase (`Form.model.ts::
> generateFormDataModel`; measured: `RequestText` → `requesttext`, and the 2026-10-01
> measurements below). Under `"1"` it keeps the name as written. Designer-made forms carry
> `"1"`; this builder wrote no version until 2026-10-05, which is why API-built forms were
> re-keyed on their first designer save. **It now writes `"1"`**: measured on QA 2026-10-05,
> `orderList`, `order_id` and `Customer_First_Name` survived a designer re-publish and form JS
> read them as written. So `formlint.lint_field_names` warns only for a form WITHOUT the
> version. Forms already saved as `"0"` keep their re-keyed names, so the case-insensitive
> lookup below is still the safe way to read fields in a script that may run on such a form.

**`ProcesioForm.data.fields` keys are the field name LOWERCASED** (and a UI save re-derives them). JS is case-sensitive, so a camelCase reference like `ProcesioForm.data.fields.locuiesteDetalii` (or `.zonaFormular`, `.actProprietate`) is `undefined` - the event fires but silently does NOTHING (this cost days on a client form: a UI save lowercased the keys and every camelCase visibility/hide/file-wrap toggle broke, while the config still looked perfect). **ALWAYS reference form fields case-insensitively** in any control/FORM_LOAD RUN_JAVASCRIPT. Prelude, then use `fld(name)`:

**Corrected 2026-10-01, measured: a designer save re-keys the fields.** A form built through
the API (`form-create`) keeps its names exactly as written. One save and Publish in the
designer changed them: a camelCase name came back all lowercase, and a snake_case one came
back camelCase (`orderList` to `orderlist`, `order_id` to `orderId`). Both fit one rule: split the name on underscores, lowercase the parts, join
them in camelCase. A name with no separator therefore comes out all lowercase, which is
what the note above saw. (Two names measured; hyphens and spaces were not tested.) So the
trap springs late, the first time anyone saves an API-built form in the designer, and a
lowercase snake_case name is not safe either. Only a single lowercase word survives
unchanged. Read everything else through a lookup that ignores case AND separators, as
below. The same save also adds a select's `sourceType` and `sourceValue` to the data
model. `form-create` left them out until 2026-10-01 and now writes them for a static
option list (`todo/done/procesio-form-create-select-source-in-data-model.md`). When a config gives no `name`, the builder now derives a single lowercase word from the label (`Company Name` becomes `companyname`), so an auto-named field survives a designer save unchanged; an explicit name is kept verbatim, and `form-create` / `form-edit` return a `warnings` entry when a name is not a single lowercase word. (Since 2026-10-05 the builder writes `dataModelAttributeFormatVersion: "1"`, under which a designer save keeps names as written, so that warning now fires only for a form without the version; see the note at the top of this section.)

```js
var F=ProcesioForm.data.fields;var _fl={};for(var _k in F){_fl[_k.toLowerCase().replace(/[_-]/g,'')]=F[_k];}
function fld(n){return _fl[String(n).toLowerCase().replace(/[_-]/g,'')];}
var x=fld("locuiesteDetalii"); if(x){ x.visible=need; x.required=need; }
```

Applies to EVERY field reference: visibility toggles, submit-button hide/show, file-value wrapping, reading another field’s `.value`, etc. (`f.locuieste` only “works” because it has no uppercase letter to lose.)

## Control wiring cookbook (verified live 2026-06-29)

- **image** - `src` must be a LIVE url (a 404 shows the alt text as broken "brand"). Use
  `{"type":"image","src":"https://…","alt":"…","width":200}`.
- **dropdown** - it is an action MENU, not a value field. Populate via
  `configs:{items:[{id:<guid>,icon:"content_copy",label:"Duplicate",type:"BUTTON"},{type:"DIVIDER"}]}`.
- **file-viewer** - `src` is `URL_OR_FILE` → accepts a plain URL. Preview a doc with
  `{"type":"file-viewer","src":"https://…/x.pdf","configs":{"viewerType":"INLINE","allowedFileTypes":["pdf"],"viewerHeadline":"…"}}`.
  Empty src renders "Field source not set".
- **multiple file-upload / array-valued controls** - a `file-upload` (or `select`) with `multiple:true`, plus `list`/`table`/`dynamic-table-row`, are ARRAY-valued: the builder types their `value` config **`isList:true` + default `[]`** (helper `_value_is_list`) AND the DM `value` attribute `isList:true`. REQUIRED - else the runtime emits a SINGLE object for one uploaded file and a `List<File>` process input fails AT LAUNCH: `Error generating fileId … item is not an array: StartObject` (statusCode 373). Confirmed by Liza; locked by `test_form_events.py`.
- **conditional field visibility (show/hide one field based on another's value)** - verified live
  2026-07-24 (confirmed by Liza). A `RUN_JAVASCRIPT` **INPUT** event on the trigger control that
  toggles the target field's `.visible` AND `.required` together. TWO things that MUST be right,
  or it silently fails:
  1. **The target field must start REGISTERED.** Set the field `visible:true` in the config so
     PROCESIO instantiates it, then hide it on load with a **form-level `FORM_LOAD`
     `RUN_JAVASCRIPT`** (`ProcesioForm.data.fields.<field>.visible=false; …required=false;`). A
     field that starts `visible:false` is NEVER instantiated → `ProcesioForm.data.fields.<field>`
     is `undefined` → the toggle throws `Cannot set properties of undefined (setting 'visible')`
     and the field can never appear. (This is the whole bug - NOT that hiding "destroys" the
     element; a registered field toggles both ways fine.)
  2. **A radio/select `.value` is a plain STRING** (the selected option's text, e.g.
     `"Nu, e închiriat…"`), NOT an object - compare it directly, no `typeof v==='object'` /
     `v.value` / `v.label` handling.
  Event code: `var f=ProcesioForm.data.fields; var v=(f.locuieste.value||''); var need=(v.indexOf('Nu')===0); var x=f.locuiesteDetalii; if(x){x.visible=need; x.required=need;}`.
  Guard the read (`var x=…; if(x){…}`). Toggling `.required` with `.visible` keeps a hidden field
  from blocking submit. NOTE: PROCESIO's `rules-visibility` config ("Visibility:" panel) is NOT a
  field-condition rule - it's only user-access (`all`/`task-assignees`/`custom`); use the JS event
  above for value-driven visibility.
- **chart** - types `bar`/`line`/`combo`/`pie` (+ flags `donut`/`stacked`/`horizontal`/`smooth`).
  Data via `configs`: `categoriesSourceType:"JSON"` + `categoriesSourceValue` = a JSON STRING of
  labels; `seriesSourceType:"JSON"` + `seriesSourceValue` = a JSON STRING. Cartesian series =
  `[{name,data:[..],type?,smooth?,yAxisIndex?}]` (combo sets per-series `type`+`yAxisIndex` for
  dual-axis); pie/donut series = flat `[{name,value}]`. `colors` is a JSON-string array. Canonical
  examples: `docs_info/Exports/charts.procesio`.
- **side-panel** - set `configs:{buttonText:"…",sidePanelTitle:"…"}`; its `children` render a
  full mini-form inside the slide-over. AVOID `select`/`dropdown` inside a side-panel: their
  pop-up overlay mis-positions and offsets the panel layout (the panel is a fixed/transformed
  container). Use `radiobox`/`checkbox`/`input` (inline) for choices in a side panel.
- **chat (reply via a process)** - verified live 2026-06-29. The chat renders from its `value`
  array (`Chat.component.vue`: `messages = JSON.stringify(attrs.value)`); a static mount `value`
  does NOT render, but a reactive value-write does. Wire the reply on **`messagesent`**:
  `events:[{"on":"messagesent","do":"process","processId":…,"syncRun":true,"inputs":[{"to":"history","from":"<chatName>"}],"outputs":[{"to":"<chatName>","from":"<msgsVar>"}]}]`.
  On send the chat appends the user message to `value` then fires the event, so `history`
  (<- chat value) already includes it; the process returns the FULL updated array -> written back
  to chat value -> re-renders. The chat value attr is auto-typed json+isList (builder `_VALUE_LIST`).
  Produce the array with a **Node** action (`return msgs;` -> bind `List Result` = a clean array;
  JS `setOutput` wraps `{result}` and won't map cleanly - see process `description.md` Scripting).
  Message schema (team-confirmed): required `_id, content, senderId, roomId, timestamp`(string).
  A bot reply's **`senderId` = `"procesio"`** (baked-in bot user → renders on the other side; user
  messages use the live currentUserId); **`roomId` MUST equal `rooms[0].roomId`** or it's filtered
  out → "No messages"; **do NOT set a `date` field** (it created empty date-separator badges - use
  `timestamp`). The component creates USER messages with `timestamp:""` (empty), so user bubbles
  show no time - since the process returns the whole list, **backfill any empty `timestamp`** (e.g.
  `for (m of msgs) if(!m.timestamp) m.timestamp="HH:MM"`) before returning. **Local time:** the Node
  action runs server-side in UTC, so a raw `new Date()` shows SERVER time, not the user's. Pass the
  browser UTC offset into the process and compute local time: a hidden `input` field set by form JS
  (`-new Date().getTimezoneOffset()` minutes), added to the chat's RUN_PROCESS `inputs` (e.g.
  `{to:"tzOffset", from:"tzoffset"}`), then in Node `const d=new Date(Date.now()+off*60000)` and read
  `d.getUTCHours()/getUTCMinutes()` (correct regardless of server TZ). Optional: `username,
  date, system, avatar, seen`. `onMessagesFetch` fires ONCE on
  mount to load history; `onMessageSent` → process returns the ENTIRE list. Wire the reply on
  `messagesent` only (reusing the reply process on `messagesfetch` stuck the chat on "loading" in
  testing). Set `configs:{userId, rooms:[{roomId,roomName,users}]}`.
- **CSS stacking gotcha:** never put `animation`/`transform`/`opacity<1`/`filter` on the
  control wrapper `.form-builder--element` - each becomes its own stacking context that traps
  a select/dropdown overlay (the `.multiselect__content-wrapper`, z-index 50) UNDER the later
  sibling controls (it renders transparent / behind, e.g. behind a button). Verify overlay
  stacking with `document.elementFromPoint` (web tool `eval` step).
- **interactive widgets (5-star rating, char counter, live greeting)** - done in form-level
  JavaScript, NOT a control. The JS runs inside `iframe.trigger-sandbox`, so the form doc is
  `window.parent.document`; build into a control wrapper by id (e.g. `#starIcon`) and keep it
  alive with a small `setInterval` (tabs render lazily). DON'T force a font on `#app *` - it
  turns Material-Icons ligatures (info/close) into literal text; scope fonts to text elements.
- **The `trigger-sandbox` iframe is TRANSIENT - never leave a listener or timer inside it
  (proven live 2026-08-05).** Form-level JS is executed by injecting it into an
  `iframe.trigger-sandbox` whose `srcdoc` the platform rewrites per run, and the iframe is
  REMOVED from the DOM afterwards. Removing an iframe destroys its JS realm, so every
  `addEventListener` and `setInterval` registered from that code dies with it - while any DOM
  node the code created in the parent document REMAINS. The failure is therefore silent and
  deeply misleading: the widget renders correctly at form load, then freezes at whatever value it
  last showed, with no console error and the node still on screen. It looks like "the widget
  broke on <some user action>" when in truth the action merely coincided with the teardown.
  Confirmed by a controlled A/B: an interval registered inside a transient iframe advanced 0
  ticks after removal, while one injected into the parent kept ticking.
  **The fix - hoist the code into the parent realm.** From the sandbox, append a `<script>` to
  `window.parent.document` whose body is the widget, so the closure, its listeners and its timer
  all belong to the parent window, which outlives the sandbox:
  ```js
  var D = window.parent.document;
  if (D.getElementById("my-widget")) return;      // idempotent: the sandbox may re-run
  function widget() { /* runs in the parent; `document` IS the form document */ }
  var s = D.createElement("script");
  s.id = "my-widget";
  s.textContent = "(" + widget.toString() + ")();";
  D.body.appendChild(s);
  ```
  Use `Function.prototype.toString()` rather than a hand-escaped string literal - the widget stays
  readable and there is no quote-escaping to get wrong. Give the injected `<script>` a stable `id`
  and bail out when it already exists, or a sandbox re-run installs a second copy with a second
  interval. Anything that must merely RUN ONCE at load (seeding a value, a one-shot toggle) is
  fine directly in the sandbox; only continuous behaviour needs hoisting.
  The installer pattern itself - parent realm, stable id guard, `fn.toString()` - is
  documented in full in [`../../FORM-DEV-GUIDE/02-CODE-INJECTION.md`](../../FORM-DEV-GUIDE/02-CODE-INJECTION.md)
  sections 3 and 4. What this entry adds is the controlled A/B that MEASURES the
  teardown: 0 ticks after removal inside the sandbox, versus an interval injected into
  the parent that kept running.
- **The form UI is styled with Vue SCOPED CSS - a hand-built node renders UNSTYLED (2026-08-05).**
  Every platform-rendered element carries a `data-v-<hash>` attribute and the stylesheet is written
  as `.pds-c-message[data-v-<hash>] { display:flex; … }`. A node built with `createElement` has no
  such attribute, so the scoped rules never match it: copying the platform's class list alone is
  NOT enough. The symptom is a widget that works but looks wrong - in the observed case the message
  container fell back to `display:block`, stacking the icon above the text instead of beside it,
  while the identical-looking native node next to it was `flex`. **Never hardcode the hash** (it
  changes on every frontend rebuild). Instead **clone an existing native node of the same kind**
  and overwrite its text - `cloneNode(true)` carries the scope attributes, the exact inner markup
  and the theme, for free:
  ```js
  var D = window.parent.document;   // the page; the sandbox's own `document` holds no form node
  var tpl = D.querySelector(".pds-c-message-info:not(.my-widget)");
  var node = tpl ? tpl.cloneNode(true) : buildFallback();   // fallback: also set inline display:flex
  node.classList.add("my-widget");
  ```
  Exclude your own node from the template query or the second render clones the clone. Also mirror
  the native inner structure when hand-building: the icon is a `<div class="pds-c-message--icon">`
  WRAPPING an `<i class="material-icons …">`, and the text is a `<div class="pds-c-message--text">`
 - not `<i>`/`<span>` carrying those classes directly.
  **Prefer avoiding the whole problem:** when a control has a config that renders the node natively
  (e.g. a non-empty `info-text`), set it in the designer and have the widget merely rewrite that
  node's text. Two forms that differ only by such a config will otherwise diverge visually while
  running byte-identical JS - which reads as "the same script broke on the other form".
- **`info-text` is NOT writable from `ProcesioForm.data.fields` (verified live 2026-08-05).**
  The runtime renders it from the element's STATIC config array
  (`Element.component.vue`: `v-if="getConfigValueByKey(element.configs,'info-text')"`), not from
  the reactive field-value object. The field object exposes only `value`, `visible`, `required`,
  `readonly` - so `…fields.<name>.infoText = …` is a silent no-op, and there is no
  `setConfigValue`-style API exposed to form JS. Two consequences: (a) drive any live text
  (character counters, running totals, remaining-quota hints) by writing the **DOM node**, not a
  config; (b) when `info-text` is EMPTY the message component is never rendered at all (`v-if` on
  a truthy value), so there is no node to write into - either set a non-empty `info-text` in the
  designer so the platform renders `.pds-c-message-info`, or create that node yourself. A robust
  widget does both: reuse `host.querySelector('.pds-c-message-info')` if present, else append a
  node carrying the platform's own classes
  (`pds-c-message pds-c-message-info pds-c-message-small pds-c-message-ghost pds-u-m--t--8`)
  so it inherits the theme. **The control's DOM `id` equals its `name` config** and sits on the
  `.pds-c-input-group` wrapper, not on the `<input>`/`<textarea>` - so `getElementById(<name>)`
  then `.querySelector('textarea')` is the reliable way in, and renaming the field breaks the
  selector. Bind updates with a capturing `input` listener filtered to that element (cheap: it
  only acts on the one field) plus a small `setInterval` for lazy/re-rendered containers; guard
  the write with an `if (node.textContent !== next)` so the interval costs nothing when idle.
  A DOM-injected node survives the element's normal re-renders (validation state changes), but it
  is invisible to the designer - it lives only in the form JS.
- **form JS that handles dropdown/menu item clicks** - use ONE document click listener (clicks
  aren't continuous → no layout thrash/flicker; never a document-wide `input` listener or
  `setInterval` poll). **CRITICAL gotcha (verified 2026-06-29):** to detect WHICH menu item was
  clicked, do NOT substring-match `textContent` up the ancestor chain - an ancestor holds the
  WHOLE menu, so every label (incl. "Clear form") is present and a click ANYWHERE outside the open
  dropdown fires the first-matched action (this CLEARED the form on outside-click). Match only an
  element whose own text contains **exactly one** known label (a single item); ignore any node
  holding >1 (the menu container / page wrapper). Framework inputs are controlled - clear/set via
  the native value setter + `input`+`change` events (`HTMLInputElement.prototype` value setter),
  not `el.value=`. Verify by reproducing: set fields, open the menu, click OUTSIDE → fields must be
  UNCHANGED; then click the real item → it acts.
- **responsive table (no horizontal scroll)** - default cell inputs are ~fixed-width and the table
  is `table-layout:auto`, so >3 columns overflow. Force fluid equal columns:
  `#app .pds-c-table{width:100%!important;table-layout:fixed}`, `th,td{min-width:0!important;overflow:hidden}`,
  `.pds-c-input-group--field/--wrapper{width:100%!important;min-width:0!important}`,
  `[class*=table][class*=scroll], .form-builder--table{overflow-x:visible!important}`.

## API contract (verified live 2026-06-24)

- **Create:** `POST /api/FormTemplate` (`FormTemplateDto`) - client supplies `Id`, returns it.
- **Get:** `GET /api/FormTemplate/{id}`. **Edit:** `PUT /api/FormTemplate`. **Delete:** `DELETE /api/FormTemplate/{id}`.
- **Publish:** `Status=1` + `State=true` on the body (or `PATCH /api/FormTemplate/{id}?state=true`).
- **Public vs private:** DTO field `IsPrivate` (config key `isPrivate`, default false; designer
  "Make form public" toggle = `!isPrivate`). **`isPrivate:false` is necessary but NOT sufficient:**
  a form that **contains an approval control** - or has assignees/approvers - can ONLY be private;
  the platform disables the toggle and keeps it private regardless of the config value (the
  presence of the approval control, not a configured approver, triggers this). To truly make a form
  public, remove any approval control / assignees / approvers. Verify the actual toggle state in
  the designer, not just the DTO field.
- **A config that does not say `isPrivate`:** it is built open (`IsPrivate: false`), on a create
  and on an edit, so a whole-definition edit OPENS a private form whose config leaves the key
  out. `form-create` / `form-edit --default-private` is the careful default for a caller that
  must not open a form by omission: a new form is private, and an edit keeps what the live form
  has. A config that says `isPrivate` is always obeyed.
- **The link in the answer:** a create and an edit return `form_link`: `url` (the tiny URL when the
  form has one, else the link by id) and `opens_for` (anyone, signed-in workspace members, or
  nobody while the form is a draft or disabled). The host is the forms host of the active
  environment. A profile that names its own Web API host and no forms host gets no `form_link`: the
  environment's forms host would then belong to another installation.
- **Render:** create a CustomUrl - `POST /api/CustomUrl/FormTemplate {Type:3, EntityType:1, EntityId, Url}`
  → `tinyUrl`; open **`<forms host>/{tinyUrl}`** (the host is the environment's `forms_base`).
  Config `publicUrl: true | "<slug>"` makes form-create (and form-edit) do it after the save and
  report `validation.after_save[].{status, link, tiny, by_id, resolves}`; the form's own
  `CustomUrl` field is only the request, the form POST/PUT ignore it. The other public address is
  **`<forms host>/forms/{id}#{workspaceId}`** (a bare `/forms/{id}` without the hash has no
  workspace and shows "Form not found"). A personal workspace cannot hold a CustomUrl
  ("Not working on workspace."): its link is the one by id with all zeros. A slug is unique in
  a workspace ("Duplicate Entry. Please provide unique data."). **A slug is at most 32
  characters** (measured on production, 2026-11-30): 32 is accepted and 33 is refused, the same
  for letters only and for a mix of `-`, `_`, digits and capitals, so it is the length and not
  the characters. The refusal is HTTP 400 with `statusCode` 502 and the generic words "Invalid
  request. Provided resource is not able to be created or modified.", which never mention the
  length. `publicUrl: true` cuts the name-derived slug at a word boundary to fit, and when the
  server still refuses it (as a duplicate or with those words) tries one shorter slug ending in
  the form id's first block, reported as `slug_taken` / `slug_refused`. A slug passed explicitly
  is never changed; one over 32 characters is refused before the form is saved. The
  name-derived slug folds diacritics to the base letter ("Înscriere" gives `inscriere`, ß gives
  `ss`) instead of dropping the letter, and never equals `api`, `internal` or `health`: those
  get `-form` appended (`api-form`), and an explicit one is refused. The server itself accepts
  them as a form's slug (measured on production, 2026-11-30); the rule is the tool's, because
  the Web API's anonymous launch routes skip exactly those words as a first path segment. The
  forms host answers 200 for any path; `GET <web api>/{tinyUrl}` is what proves a tiny URL (200 + the form, 404 when unknown).
- **Deleting a form does not delete its public link** (measured on production, 2026-11-30).
  `DELETE /api/FormTemplate/{id}` leaves the CustomUrl record in place: it still reads back with
  `GET /api/CustomUrl/FormTemplate/{formId}`, its slug stays taken in the workspace (a later form
  asking for the same `publicUrl` is refused as "Duplicate Entry"), and `GET <web api>/{tinyUrl}`
  answers 400 instead of 404. The record is removed by its OWN id, never the form id:
  `DELETE /api/CustomUrl/FormTemplate/{recordId}`. So read the record before deleting the form
  (afterwards nothing ties it to a live form) and delete it once the form delete succeeds.
  `form-delete` does exactly this and reports `custom_url_deleted`, the removed `custom_url`, and
  `custom_url_reason` when nothing was removed. A form with no link answers that GET with 200 and
  an EMPTY body, not 404, so an empty read is a no-op, while a failed read is reported as such
  (with a `warning` that the slug may stay reserved) rather than taken for "no link". This
  matters most for throwaway forms made by tests and agents: without the cleanup each one keeps
  its slug reserved for good.
- **Query-param pre-fill (VALIDATED live, undocumented by PROCESIO):** the public form
  reads URL query parameters and pre-fills any control whose **binding `name`** equals
  the query key. Open `…/{tinyUrl}?<controlName>=<value>` and the control renders with
  that value. Verified 2026-07-22: a form with controls `name:"cod"` + `name:"apartament"`
  opened at `?cod=TEST123&apartament=27` rendered both inputs pre-filled. The match is on
  the control's config `name` (the field/binding name), NOT the DOM `id`/`name` (which are
  empty on the rendered `<input>`). Use this to seed a form from a link (e.g. a per-record
  token). Unmatched params are ignored.
  **Also works on a PRIVATE form** (one with an approval control) opened by a signed-in user: measured
  2026-10, six `?name=value` params pre-filled their inputs with no console or network errors. Use it
  to hand an approver a link that carries the record's data when the triggering action cannot.
  Two more rules from form-runtime v1.34.0 (source, prod 2026-11-16): a query in the HASH
  (`…/forms/{id}#{workspace}?a=1`) wins over the URL query, and everything after its first `?` is
  kept, so a value may contain `?`; and the URL query never pre-fills a field named after an embed
  parameter (`embed`, `embedId`, `embedOrigin`, `embedHeader`, `embedTheme`, `embedAutoHeight`):
  give such a field another name. (v1.35.0-rc.1 reads the raw hash, so `&` and `+` in a hash value
  also survive there.)

## How it builds (template-merge)

Each control clones a captured golden element (`dto/form/elements/<type>.json`) so
every config field stays valid; the builder assigns fresh ids, pins a clean
`section`/`parentId` (golden elements were harvested from arbitrary containers),
forces `visible:true`, resets `required`/placeholders, and overrides the semantic
configs. theme/messages/dataModel/variables come from `data_shell.json`.

## Document signing and CSS classes (2026-11)

- `document-signing` (category `fields`) shows a PDF and runs a signing ceremony on it. Its design
  is configs: `document` (`{fileId, name}` from `form-signing-upload-document`, or a URL),
  `templateSigners` (`[{id, kind: FILLER|MEMBER, userId?, label?}]`, in order), `templateSpots`
  (`[{spotId, partyId, page, x, y, w, h, type, required, label?, value?}]`, fractions of the
  page from the top-left), `setupEditable`, `fieldsEditable`, `allowDecline`, `required`. Set
  them through `configs` in form-create or with form-set-element-config. The ceremony lives in a
  server-side envelope; the element's value only references it. Recipe and lifecycle:
  FORM-DEV-GUIDE/11-DOCUMENT-SIGNING.md. The design configs (`templateSigners`, `templateSpots`,
  `blockFields`) are not exposed, so they get no data-model attribute.
- Every control carries a `class` config (a list of class names put on the element's wrapper
  div). Pass `classes: ["pill", "wide"]` (or `"pill wide"`) on an element; define the classes in
  the form's CSS with form-set-code.
