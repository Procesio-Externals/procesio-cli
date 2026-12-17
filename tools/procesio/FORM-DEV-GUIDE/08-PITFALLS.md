# 08 - Pitfalls: symptom → cause → rule

Every one of these was found by breaking something real. Scan the **symptom**
column first; that is how you will meet them.

---

## Runtime / JavaScript

<!-- hosted:strip -->
### A trigger guarded by a condition group runs every time (form-runtime v1.34.0 only)
**Cause.** form-runtime v1.34.0 (prod from 2026-11-16 to 2026-12-10) kept only the plain rows of an
event's `conditions` (a left operand and an operator) and dropped every GROUP (a row whose `value`
is a list of rows), so a trigger whose only guard is a group always ran (PRC-6000, read in the
source). The designer preview evaluated groups. **Fixed in form-runtime v1.35.0 (prod since
2026-12-10):** a group row now counts as configured when any nested row is, recursively, so the
guard is evaluated. A form built against v1.34.0 whose group guard "always fired" now fires only
when the group is true: re-check such forms.
**Rule.** On v1.35.0 and later a group guard works as the designer shows it. Where a form may still
be served by an older runtime (an on-prem installation behind prod), write the guard as plain rows
or check the condition inside the event's JavaScript. The `form-replica` engine models the fixed
behaviour, which now agrees with prod.
<!-- /hosted:strip -->
<!-- hosted:add
### A trigger guarded by a condition group runs every time (older runtimes)
**Cause.** An older public runtime dropped every condition GROUP (a row whose `value` is a list of rows), so a trigger whose only guard is a group always ran. Current runtimes evaluate groups as the designer shows them.
**Rule.** Where a form may be served by an older runtime, write the guard as plain rows or check the condition inside the event's JavaScript.
-->

### A screenshot or wait on the forms host sees a blank page for seconds
**Cause.** <!-- hosted:strip -->Since form-runtime v1.34.0 the shell<!-- /hosted:strip --><!-- hosted:add The shell --> shows a full-page `#procesio-splash` overlay
(fixed, above everything) until the form reports ready or an error and its stylesheet has loaded,
15 s at most; past that it reports `error {code: "form-timeout"}` to an embedding page.
**Rule.** A browser check waits for `#procesio-splash` to be gone (or hidden) before it reads or
screenshots the form; never on a timer.

### A large integer read into a form changes its last digits
**Cause.** <!-- hosted:strip -->The designer preview keeps integers above 2^53 exact, but no such handling was found in
form-runtime's source, so a big Integer that a Data Store read or a saved query returns may be
rounded on the public host (source reading, not measured).<!-- /hosted:strip --><!-- hosted:add The designer preview keeps integers above 2^53 exact; the public host may round a big Integer that a Data Store read or a saved query returns. -->
**Rule.** Carry ids and other big numbers to a form as text (a String column, or `CAST(... AS
CHAR)` in the query).

### The code works on first load, then stops
**Cause.** Listeners and observers were declared in the form-level JS scope. That
scope is a throwaway sandbox iframe, destroyed and rebuilt on every re-trigger.
**Rule.** Anything that must outlive one run is injected once into
`window.parent.document`. Installer + runtime, two layers, two guards
([02](02-CODE-INJECTION.md) §4).

### A write is saved on the server, but its answer never reaches the page
**Cause.** Seen once with a full-page runtime that calls processes through a bridge: the start of an approval
was written (the next person got the task), yet the page stayed on the form with the button idle and no
message, so the person would have pressed again. Two exact reruns of the same steps answered in 2-3 s, and the
instance no longer appeared in the listing, so the cause was not found.
**Rule.** Treat a lost answer as "maybe saved". Give the client wait a generous ceiling (90 s rather than
60 s), and when a WRITE times out say so: "reload to check whether it was saved before sending again",
not "try again". Make every write safe to repeat on the server (a filtered unique index or a state guard that
answers a conflict, not a duplicate). When diagnosing, log the page state every 100 ms after the click (view,
busy flag, toasts, alerts) instead of one screenshot after a long wait: a toast lives a few seconds and the
alert may sit outside the captured area.

### The diagnostics of a public form always show one 401 on `/api/users/me`
**Cause.** Not the form's own call. A public form opened by an anonymous visitor makes the forms host ask
`GET https://webapi.<host>/api/users/me` whether someone is signed in to PROCESIO; with nobody signed in it
answers 401, and the browser logs "Failed to load resource … 401". Measured 2026-11-19 on two public forms,
on every anonymous load, before any form script ran and while every process call of the page succeeded.
**Rule.** When the playbook's "no 4xx/5xx on the form's own calls" check runs on a public form, leave out
this one request by its URL and judge the rest. Any OTHER 4xx (a `formProcess/.../publish` or `launch`, a
data-store read) is still a failure.

### Typing in a field, then clicking a button does nothing (the first time)
**Cause.** A runtime that redraws the page from state (`innerHTML`) and redraws on a text field's `change`
event. `change` fires on blur, and the blur comes from the `mousedown` on the button the person is clicking:
the redraw replaces the button before `mouseup`, so the browser sends the click to a common ancestor and the
delegated handler finds no action. Measured on a cancel panel: the reason was typed, the confirm button was
pressed and nothing happened; the same click worked when the field had not been edited just before. The same
shape hides wherever a quantity, comment or error-clearing handler redraws on `change`.
**Rule.** Never redraw synchronously from a text field's `change`. Store the value on `input` and defer any
`change`-driven redraw by ~250 ms (one shared timer), so the click lands first and the redraw follows. Selects
and checkboxes are safe: their `change` fires on selection, not on blur. Test it the way a person does: type,
then click the button directly, without blurring first.

### Doubled toasts / doubled ripples / the process launches twice
**Cause.** The file re-ran and installed a second copy of everything.
**Rule.** Guard the installer on a DOM id **and** the payload on a `window` flag.
Every DOM-touching function marks its work with a `data-*` attribute or an injected
child, and returns early if the mark is there.

### `querySelector` finds nothing, but the element is clearly on screen
**Cause.** You are querying the sandbox iframe's `document`, not the page's.
**Rule.** The runtime lives in the parent document; inside it, `document` is
correct. From the installer scope it is not.

### Something is processed on first render and never again
**Cause.** Processed nodes were remembered in a `Set`. The renderer destroyed them
and made new ones; the set is full of corpses.
**Rule.** Never track nodes across a rebuild. Mark the node itself, and recompute
everything from the current DOM on every pass.

### `refresh()` runs dozens of times per frame during a step change
**Cause.** The MutationObserver fires per mutation; a step change makes dozens.
**Rule.** Coalesce with a `pending` flag + `requestAnimationFrame`.

### An attribute rewrite feeds your own MutationObserver in a loop
**Cause.** Writing the attribute unconditionally on every pass.
**Rule.** Compare before writing: `if (next !== current) { set(next); }`.

---

## Visibility and state

### An entire step renders completely blank
**Cause.** A class that sets `opacity: 0` was removed only in response to an
observed DOM mutation - and that mutation did not arrive (or the observer's target
had been replaced). Measured: `at200 opacity=0.002 → at1500 opacity=0`, never
lifting.
**Rule.** **A visual state must never depend on an event that may not come.** Lift
it on a timer. Clear it by sweeping `all('.leaving')` rather than a held node
reference, because the renderer may have swapped the container.

### The loader veil never lifts and the form is unusable
**Cause.** Dismissal was tied to a network call that failed or a quiet-timer that
never settled.
**Rule.** Every veil has a **hard ceiling** in both modes, and when the ceiling
fires the user is told what to do instead ([05](05-STEPPER-AND-MOTION.md) §5).

### The next button can never be reached
**Cause.** Readiness counted hidden fields. A field that is gated can never be
filled, so the gate never opens.
**Rule.** Only `el.offsetParent !== null` fields count toward readiness.

### The runtime cannot see what the form-load process was sent
**Cause.** The form-load RUN_PROCESS publishes before the `Data.code` runtime has installed
its XHR / fetch hook, so the request body (the inputs, for example the signed-in user's name
and e-mail from `instance.currentUser`) is never captured. The browser's resource-timing
buffer lets the runtime see that the call happened, never what it carried. Seen on a live
form: the greeting stayed without a name while the same code worked on a replica, where the
hook was in place first.
**Rule.** Read anything the runtime needs from a call the runtime itself triggers (a hidden
RUN_PROCESS button it clicks after installing), or have the process return it as an output.
Never depend on the body of a request that leaves before the runtime exists.

### A field is invisible but Tab still lands in it
**Cause.** Hidden with `visibility: hidden` or `opacity: 0`.
**Rule.** `display: none !important`. A control you can reach but cannot see is a
worse bug than a visible one.

### Hiding a button leaves an empty row
**Cause.** The button was hidden, not its element wrapper.
**Rule.** Hide `b.closest('.form-builder--element')`.

### Buttons belonging to a later view are visible on a fresh load
**Cause.** The form's own logic hides them inside a click handler that has never run.
**Rule.** Gate on an observable phase, e.g. "the stepper is on screen".

### The native form shows for about a second before any script runs
**Cause.** The renderer draws the form first and runs the form-load event about a
second later (measured: 1.0 s on a live form). Every script sits behind an event,
including the `Data.code` JavaScript, which the front end injects as a form event. So
no script, however small or early in the list, can hide anything from the first frame.
Setting `visible = false` from a load script is no faster, and it removes the node from
the page within milliseconds ([01](01-ANATOMY.md) §4), which breaks any field a script
reads or clicks in the DOM.
**Rule.** Make the form presentable without its scripts. The first element is a plain
line that says what is loading; hidden helper fields come after it. If something must be
invisible from the first frame, the form-level CSS in `Data.code` is the only surface
applied at render that can hide it. Per-element `style` takes only theme variables
([01](01-ANATOMY.md) §4)<!-- hosted:strip -->, and writing `Data.code` needs the right key
([07](07-DEPLOY-WORKFLOW.md) §2)<!-- /hosted:strip -->.
When every section stays hidden until a load process answers (an account check that shows one
of several sections), the card is empty for those seconds. Give every state paragraph a shared
class and draw a skeleton from CSS alone:
`.form-builder--form-body:not(:has(.state-a)):not(:has(.state-b))::before { … }`. It shows from
the first frame and leaves by itself when any section renders, with or without the JS. The
scoper keeps `:has()` written this way, one simple selector per `:has()` (verified on a live
form, 2026-10-26).

---

## Values and Vue

### Writing `info-text` from the field model does nothing at all
**Cause.** The runtime renders `info-text` from the element's STATIC config array, not
from the reactive field object, so assigning `infoText` on
`ProcesioForm.data.fields.<name>` changes nothing on screen, and no
`setConfigValue`-style API is exposed to form JS. (The field object itself is wider
than `value`, `visible`, `required` and `readonly`: on a select built through the API it
carried 15 properties, `label` and `placeholder` among them. What it carries follows the
form's data model; see *A script reads a select's options and gets nothing*.)
**Rule.** Drive live text - counters, running totals, quota hints - by writing the DOM
node. Note that when `info-text` is empty the message component is never rendered at all
(`v-if` on a truthy value), so there is no node to write into: either set a non-empty
`info-text` in the designer, or create the node <!-- hosted:strip -->yourself.
See [`../dto/form/description.md`](../dto/form/description.md) for the selector details -<!-- /hosted:strip --><!-- hosted:add yourself. Selector details: --> 
the control's DOM `id` equals its `name` config and sits on the `.pds-c-input-group`
wrapper, not on the `<input>`.

### A field looks filled and submits empty
**Cause.** `input.value` / `input.checked` was set directly. The renderer is
Vue-bound and never saw it.
**Rule.** Click the real control. If you must write, dispatch `input` **and**
`change` with `bubbles: true`.

### Clearing a radio group immediately re-selects the same option
**Cause.** A `change` event was re-dispatched after clearing. The Vue handler reads
the option's value and re-selects it.
**Rule.** Clear the model (`ProcesioForm.data.fields`, a bare name guarded with `typeof`, in
event JS: 02 §7) and the DOM state, and dispatch nothing.

### Every field-matching function silently returns null, on every field
**Cause.** The form's inputs carry an **empty `label` config** - their visible label
is a separate `paragraph` element sitting above each one, which is a common way to
build a form whose labels need styling the control does not offer. The label-matching
handle then has nothing to match on: `.pds-c-input-group--label` is absent and the
control's own `textContent` is empty (a placeholder is an attribute, not text). Found
on a live form where an entire step's gating had never once executed, with no error
anywhere and no visible symptom other than the feature simply not happening.
**Rule.** Before building anything on label matching, **check that the labels exist**
 - one `querySelectorAll('.pds-c-input-group--label')` on the rendered form answers it.
When they do not, fall back to an **element-id → field-name map generated from the
DTO**, say in a comment where it came from and how to regenerate it, and keep the rest
of the code speaking names. Ids are the weaker handle, but a weak handle that resolves
beats a strong one that returns null.

### A feature "does nothing" and no error is ever logged
**Cause.** A lookup returned null and every caller guarded it with `if (!key) return;`.
Defensive early-returns turn a wiring failure into silence.
**Rule.** When a mapping function can legitimately return null for SOME nodes, assert
that it resolves for **at least one** - a `console.warn` when a whole pass resolves
zero fields would have caught the above on first load.

### The wrong field gets a value / a label match hits the wrong control
**Cause.** A substring label match, ordered shortest-first. `'id - series'` matches
inside `'id representative - series'`.
**Rule.** Order the label table **most specific first**, and normalize diacritics
and case on both sides of every comparison.

---

### A button has to be clicked twice before its MAP_FORM_DATA reacts
**Cause.** A JS block wrote a value (for example a validation flag) and a MAP
condition later in the SAME chain reads it. `input`/`number-input` values reach the
form model 500 ms after the DOM write<!-- hosted:strip --> (`onInputDebounced`)<!-- /hosted:strip -->, so the MAP sees the
value from before the click. The second click works only because the first one's
value has landed by then. Verified live, with a MAP that never saw the value its
own chain had written.
**Rule.** Never branch a MAP on a value the same chain's JS just wrote. Hand off
through a field's own `onInput` chain instead: [04](04-INTERACTION-RECIPES.md) <!-- hosted:strip -->§16.
**What changed (ui-builder 1.45, read in the source).**<!-- /hosted:strip --><!-- hosted:add §16. **What the runtime does now.** --> Before a trigger chain, a submit
or a validation starts, the runtime now writes every pending typed value and waits for <!-- hosted:strip -->it
(`flushPendingInputs`; a<!-- /hosted:strip --><!-- hosted:add it (a --> click also writes the focused field). So what the user typed
before clicking is in the model when the chain starts. It flushes once, before the
chain, not between its steps: a value the chain's own JS writes still lands after the
MAP that reads it, so the rule above stands.

### A number field rejects what was typed, or a script cannot find it
**Cause.** <!-- hosted:strip -->Since ui-builder 0.184 / 1.41 the number field<!-- /hosted:strip --><!-- hosted:add The number field --> is `<input type="text"
inputmode="decimal">`. Thousands separators are refused, text that is not a number blocks
submit ("Enter a number, for example 1234.5."), `min`/`max` do nothing, and a
`type=number` selector matches nothing.
**Rule.** Validate ranges yourself, select the field by its class, and never format a
number field's value with separators. [03](03-DOM-CONTRACT.md) §5 has the contract.

### An element can block submit, with the reason in the button's tooltip
**Cause.** A control can veto the submit<!-- hosted:strip --> (ui-builder 1.41+)<!-- /hosted:strip -->: a number field holding
text that is not a number, or a document-signing setup that is not saved. The submit
button is disabled and its tooltip names the reason; nothing else on the page says so.
**Rule.** When a submit looks dead, hover it before debugging the chain.

### A programmatic click on another form button, from inside a chain, does nothing
**Cause.** While a button's chain runs the form is locked: every element is
`disabled`, and a disabled button ignores the click. The stepper's Next/Previous
are not form elements and still respond.
**Rule.** Do not chain one button into another. Trigger the follow-up through a
field's `onInput` chain ([04](04-INTERACTION-RECIPES.md) §16), or click the stepper.

### A MAP guarded by `<variable> IS_TRUE` runs although the variable is "false"
**Cause.** The designer stores a Boolean form variable's default as TEXT (`"False"`
or `"false"`), and a condition treats any non-empty text as true. Measured live:
text `"false"` → `IS_TRUE` passes and `IS_FALSE` fails; `null` → the opposite. Two
mutually exclusive branches both run, and a load gated on `isConfirmed IS_TRUE`
runs for every visitor. A render process that later writes a real boolean does not
help a condition evaluated before its result lands.
**Rule.** Do not branch or gate on a Boolean form variable with `IS_TRUE`/`IS_FALSE`.
Branch on a value that really is text (`EQUALS` on a select's value, or on a field
your own flow writes), or give the variable a `null` default. And a condition in
the browser is never access control: re-check the user inside the <!-- hosted:strip -->process.
`formlint` flags the pattern.<!-- /hosted:strip --><!-- hosted:add process. The form lint flags the pattern. -->

### A MAP that writes a field also runs that field's handlers, at once
**Cause.** A value set by MAP_FORM_DATA (or by a process outputMap) reaches the
element with no debounce and fires its `onInputEvents` chain immediately, in
parallel with the chain that wrote it. JS blocks of concurrent chains share one
sandbox iframe, so they can cancel each other.
**Rule.** A field that must trigger logic is written by exactly one party. Keep
flags that MAPs reset apart from the field that triggers work.

### A script reads a select's options and gets nothing
**Cause.** Two gaps, both silent. On a form built through the API before 2026-10-01, the
select's field object has no `sourceType` and no `sourceValue`: `form-create` wrote them
as element configs but left them out of the form's data model, and only data-model
attributes reach `ProcesioForm`. A save in the designer adds them, and `form-create` and
`form-add-element` now write them too, for a static option list. The page is no fallback either:
the option nodes are not drawn until the list is opened once (none before, the
options after). A local replica that draws its own select hides both gaps, so the list is fine
in every test and empty on the live form.
**Rule.** On a form built or rebuilt since then, read a static list from the field's
`sourceValue`, through a lookup that ignores case and separators. For an older form, a
JSON or URL source (whose shape was never captured, so the builder leaves it out), or a
list the page has to supply, hand the script the list directly: write it in at build
time, or return it from a process call the form already makes. Opening the select from
code so that it draws works, but it leans on markup and timing. A designer Save and Publish
keep both attributes on a form the builder made (measured 2026-11-30: after
`form-designer-save --confirm --publish` a script still read the options through the lookup,
with none drawn on the page).<!-- hosted:strip --> Spec: `todo/done/procesio-form-create-select-source-in-data-model.md`.<!-- /hosted:strip -->

### Field reads that worked stop working after a designer save
**Cause.** A form built through the API keeps its field names exactly as written, and
`ProcesioForm.data.fields` is keyed by them. A save in the designer re-keys them: it
splits each name on underscores, lowercases the parts and joins them in camelCase, so
`orderList` becomes `orderlist` and `order_id` becomes `orderId`. A read that
worked for weeks returns `undefined` the first time anyone saves the form in the
designer, and a lowercase snake_case name is not safe either.
**Rule.** Read fields through a lookup that ignores case and separators<!-- hosted:strip -->
([`../dto/form/description.md`](../dto/form/description.md))<!-- /hosted:strip -->. Only a name that is a single
lowercase word survives a designer save unchanged. `form-create`, `form-edit` and
`form-update` return a warning naming every field a designer save would re-key, and
what it would become. They never rename: scripts in use read the names as built. When no name is given, the builder generates a single lowercase word from the label, so auto-named fields are safe by default; only a name you set yourself can trip the <!-- hosted:strip -->warning.
**Why it happens, and the 2026-10-05 fix.**<!-- /hosted:strip --><!-- hosted:add warning. **Why it happens.** --> The re-key is the designer's legacy format
`"0"`, which it applies to a form with no `dataModelAttributeFormatVersion`; under `"1"` (what
the designer writes for its own new forms) it keeps every name as written. The builder wrote
no version until 2026-10-05 and now writes `"1"`, so a form built since then keeps
`orderList`, `order_id` and `Customer_First_Name` through a designer save<!-- hosted:strip --> (measured on QA,
read back by form JS)<!-- /hosted:strip --> and draws no warning. The lookup above is still right for a script that
may run on an older form.

### A designer save changes far more than the edit you made
**Cause.** Saving in the designer rewrites the whole definition. On an API-built form, one
save with no edit at all re-keyed the field names (above), added an encrypted `Data.code`
blob, gave every element a `class` config, replaced the theme layout, swapped `type` for
`rows` on text fields and removed `disabledIfFormIsInvalid` from buttons. The form-load
scripts survived it.
On a form the builder made with format version `"1"`, one save with no edit (measured
2026-11-30) left `elements`, `events`, `theme` and `variables` as they were, re-read `dataModel`
from the form's data type, re-encrypted `code`, rewrote `messages` and added `chainConfig`,
`notification` and `valueMap`.
**Rule.** Treat a designer save of an API-built form as a migration: export the definition
before and after and diff them, rerun the form's live checks, and Publish. Better still,
change API-built forms only through the builder.<!-- hosted:strip --> To find out what a person's first save will
do to a form, make that save headless: `procesio form-designer-save --id <form> --confirm
--publish` presses the designer's own buttons and reports which `Data` keys changed (on a
test copy: it really saves).<!-- /hosted:strip -->

### A validator reports filled fields as empty, but only after an earlier step ran
**Cause.** Two element scripts install the same shared runtime (a field collector, a validator)
behind the same version guard (`if (!W.__x || W.__x.v !== 14)`) but with different payloads, for
example a short field list on step 1 and the full list on step 2. Whichever runs first wins; the
second sees "v14 already there" and never installs, so its fields are never collected and every
one of them reads as empty. Each script is correct alone, so testing a step on its own passes.
**Rule.** One payload per version number, identical wherever it is pasted. A script with a
different payload gets its own version (or its own global). When auditing, list every copy of a
runtime with its guard and a hash of its payload: same guard + different hash = this bug.

### A "checked" rule on a table's checkbox passes only when the FIRST row is ticked
**Cause.** A control placed in a dynamic table row renders once per row with the same `id`. A
collector that reads `[id="checkboxN"]` takes the first rendered match, so a validator rule
"checkboxN must be checked" really means "row 1 must be checked". Any valid selection that leaves
row 1 out (a line in another currency, the other half of a 50/50 pair) fails, with the error
anchored under row 1. It hides well: the first test usually ticks row 1.
**Rule.** A rule about a table's selection is a rule about ALL its rows: call the selection
guard's own `check()` (the one the submit button already runs) instead of reading one id.

### Buttons drawn over a radio group never show the selection
**Cause.** The design system's radio renders the option value as a `modelvalue` ATTRIBUTE on the
`<input type="radio">` and gives it no `value` attribute, so `input.value` is the browser default
`"on"` for every option. Code that matches options by `input.value` never finds one, and code that
reads the checked input's `.value` reads `"on"`. The click still lands (the model changes), so the
form looks unclickable while the data is right. A local replica that draws its own radios with a
`value` attribute passes every test.<!-- hosted:strip --> Measured in the forms bundle (Radiobox.component), 2026-10-26.<!-- /hosted:strip -->
**Rule.** Read a radio's value with `input.getAttribute('modelvalue')`, falling back to `.value` only
when the attribute is absent. Each option is `label.pds-c-radiobox--group > input.pds-c-radiobox--field
+ span[role=radio][aria-checked] + span.pds-c-radiobox--label`. Draw it the same way in a replica.

### Every row of a dynamic table comes with two empty padded strips and a frame inside the frame
**Cause.** The design system's table puts each item between two helper rows
(`tr.pds-c-table--row--before` / `--after`, one `td[colspan]` each) and a dynamic row nests its own
`table.pds-c-table` inside the Table's `tbody` ([03](03-DOM-CONTRACT.md)). A stylesheet rule that gives
every `td` a padding and a bottom border, and every `.pds-c-table--container` a frame, turns each data
row into three bands and draws a second frame inside the first. A column defined with no key and no
label still draws an empty `th#th` and an empty cell in every row.
**Rule.** Hide the helper rows, take the frame and padding off the inner container and its wrapper
cells, and style only the data rows (`tr.pds-c-table--row:not(.pds-c-table--row--before):not(.pds-c-table--row--after)`)
as flex rows sharing the header's columns. Hide `th#th` and a cell holding neither an element nor
text. Measure on the live structure: a replica that builds tables with one `innerHTML` cannot nest a
`div` in a `tbody` or a `tr` in a `tr` (the parser moves them), so build that structure with
`createElement`.

### Changing anything on an earlier step throws the user forward to the step they left
**Cause.** A copy of the "go to the next step" script (click the stepper's Next, scroll to the top)
was left at the end of input chains (a select, an upload) where a loader-hide belongs. While the later
steps are hidden, Next has nowhere to go and nothing shows. Once they are open, every change on the
earlier step (a new choice, a re-uploaded document) jumps forward without the change being confirmed.
**Rule.** An input chain ends by hiding the loader, nothing else; only a confirm or validate button
moves the stepper. When auditing a form, hash the last script of every chain and look at where each
copy of a navigation script sits.

### Re-confirming an earlier step leaves the later steps built for the old choice
**Cause.** A step's confirm chain renders the next step for the current choice (which branch shows,
which Validate button, the lists), but nothing resets what the later steps already did: their
Validate / Modify buttons, their validation flags, their visibility. After switching a choice and
confirming again, a later step can show the old branch, or a Modify next to a Validate, until every
step is passed again.
**Rule.** Lock an earlier step once it is confirmed, the way validated steps are locked, and give it
its own Modify. Make its confirm chain reset the later steps with the same MAP rows their Modify
buttons write (fields unlocked, flags 0, later steps hidden), generated from those buttons rather
than typed again. Keep the forward navigation closed while the earlier step is open for changes.

### Injecting an icon next to process-drawn content breaks the code that reads that content
**Cause.** Code located the chart a process drew with the first `svg[viewBox]` in the element's
wrapper. A header added at the top of that wrapper carried icons, which are `svg[viewBox]` too, so the
next pass read an icon as the chart, found no data, turned the feature off and removed the header, and
the pass after found the chart again: an on/off loop every refresh, a DOM that never went quiet and a
loader that waited for quiet and never closed.
**Rule.** Query process-drawn content inside its own container (`.form-builder--paragraph svg`), never
by tag in a wrapper you also decorate. A loader or "settled" check that waits for a quiet DOM turns
any such loop into a frozen form, so when one hangs, count mutations per target for two seconds first.

### A choice drawn over a select falls back to the native list for good
**Cause.** Buttons that pick through the real vue-multiselect (open it, click the option, check the
shown label) verified the pick on the nodes the pick started on. The option's own chain often
re-renders that select (a MAP showing the fields of the chosen document type), so the check read a
detached node, counted the pick as failed and switched that field to the native dropdown for the rest
of the session, while the value had in fact been set.
**Rule.** Verify on the field as it is now: query it again by id, and after a failed check wait for the
chain to finish and compare the value attribute before calling it a failure. A fallback to the native
control lasts until the field has a value, then the buttons come back showing it.

### One control that changes form with the data reads as two controls
**Cause.** A picker laid over a chart a process had drawn (each chart row matched to its table row)
gave the table back whenever one row could not be matched. Depending on the document, the user met
either the chart as a selector or the table as a selector, and reported it as a bug.
**Rule.** One selector, always in the same form. A chart drawn by a process stays a picture; the choice
is made in a control of its own, preferably the one the form's own checks already measure.

### A field shows a required mark that nothing enforces
**Cause.** The step validators were scripts that each carried the WHOLE form's rules but checked only
the fields rendered on their own step. Required marks taken from "whichever validator has a rule for
this field" marked fields that the validator of their own step had dropped on purpose (a legal
representative's personal-ID number on a company client), so the page claimed a requirement that no
validation ever applied.
**Rule.** Take a field's required flag only from a validator of its own step or branch; a rule found
only in another step's validator may still lend its format hint, never the mark. Apply the same test
before trusting the platform's own `required` flag on a field: when no validator of its step checks it,
say so to whoever owns the form instead of guessing which one is wrong.

### A process warning outlives the file it was about, or shows in two looks
**Cause.** An upload's process wrote its warning into a paragraph (visible + label from the outputs),
and the page also showed its own message under the dropzone. The paragraph was hidden only while the
page's message was up: when the message cleared (the file was removed) the paragraph, still holding
the old warning, came back, and on the paths where the page's message did not fire the paragraph
showed alone in its own design.
**Rule.** When the page reports an upload's outcome, it owns that warning paragraph completely: the
paragraph never shows, its text appears in the page's message, and only while the file is there.

### The page runs hot with nothing happening
**Cause.** A decorative full-screen canvas (gradients, particles) redrawn on every animation frame at
the device pixel ratio. On a 2x screen that is four times the pixels of the CSS size, sixty times a
second. The script time per frame is small (about 0.25 ms measured), so a JS profile hides it: the
cost is the painting, which a headless measurement on a 1x screen does not show either.
**Rule.** Draw a soft background at 1 pixel per CSS pixel and cap it at about 30 frames a second; stop
it when the page is hidden. Keep the refresh pass that styles the form cheap and measured (a counter of
passes and milliseconds per pass), and keep a network log's response bodies to the newest per address:
a polled answer otherwise stays in memory once per poll.
Measured at 4x CPU throttling<!-- hosted:strip --> (`web perf-probe`)<!-- /hosted:strip -->, the 1x / 30 fps canvas still held the main thread at
about 100% (16 fps, every frame a long task) while its script took under 1 ms a frame: the four
full-screen gradient fills were the cost. Draw the soft gradients on a second canvas at an eighth of
the pixels, let the compositor scale it up (identical to the eye), redraw it a few times a second, and
keep only the small shapes on a transparent full-size canvas, links batched into a few strokes. On a
machine that is still too slow, freeze one frame instead of animating
([05](05-STEPPER-AND-MOTION.md) §7).

### The whole page jumps when the runtime arrives (layout shift above 1)
**Cause.** The runtime mounted its body-level UI (a background canvas, a header, a loader) before it
copied the form's CSS scope onto `<html>` ([02](02-CODE-INJECTION.md) §2). Until then the scoped
sheet does not reach those nodes: the canvas is an inline element sized by its `width` / `height`
attributes, a full screen tall, and pushes the whole app below the fold; the header shows its logo
SVG at natural size. One refresh pass later the scope arrives and everything jumps back. Two shifts of
about 0.57 each, invisible on a fast machine, a visible flash on a slow one.
**Rule.** Propagate the scope before the first mount, not inside the first refresh. As a backstop, put
one rule in the critical (unscoped) import: `html:not([data-form-css-scope]) body > .<runtime-root>
{ position: fixed !important; visibility: hidden !important; }`.

### A thin moving strip on the card repaints the whole form every frame
**Cause.** The strip was the card's own background, animated with `background-position`. A background
change repaints the element, so the card, its content and its large shadow were painted again on
every frame, forever.
**Rule.** Move whatever moves into a pseudo-element no bigger than the moving part. A strip along the
top edge: `::before`, absolutely positioned, as tall as the corner radius, `border-radius: inherit`
with the bottom corners at 0, so the same corners clip it. The look is the same; the repaint is a band.

### With the canvas gone, the repeating CSS animations still take half the main thread
**Cause.** Two dozen `infinite` animations on paint properties (`box-shadow` pulses, `background-position`
sheens, `fill` waves on SVG dots, `left` sweeps), each repainted and restyled every frame. Measured at
4x: about 50% of the main thread, against 3-6% with them stopped.
**Rule.** Keep them for devices that can afford them and stop them on the others behind an attribute
on `<html>`. Generate the stop rules from the CSS at build time (every rule with a repeating
animation gets a twin under the attribute that keeps only its finite parts), so a new animation is
covered the day it is written; exempt the loops that report progress (spinners, skeletons, a loader).

### A heading (or paragraph) holding a banner shrinks to its text
**Cause.** The element wrapper is a flex item in the step's layout; `width: 100%` on the inner
heading is 100% of a wrapper that has already shrunk to its content.
**Rule.** Widen the innermost wrapper that holds the banner and everything below it:
`.form-builder--element:has(.banner):not(:has(.form-builder--element .banner))` and its
`:has(.banner)` descendants. Never `.form-builder--element:has(.banner)` alone: the step and
stepper wrappers contain the banner too, and a `display` rule there shows the hidden steps.

### Columns stacked on top of each other leave a tall empty band under short ones
**Cause.** The theme sizes every column wrapper with `.form-builder--columns > .form-builder--element
{ flex: 1 0 var(--min-w-column) }` (150px by default) and every column with `height: 100%`. Turn the
block into a vertical stack (`flex-direction: column`) and that flex-basis becomes a 150px minimum
HEIGHT: a two-line question in the first column gets ~80px of nothing under it. The theme's column
defaults add more: 16px paddings, `--min-h-column: 84px`, a grey column background, and a block
frame whenever a `Border color` is enabled in the element's style config (the width defaults to 1px).
**Rule.** When you stack columns, set the wrappers to `flex: 0 0 auto` and the column and its
`--content` to `height: auto`, and zero the theme variables (`--pv-column`, `--ph-column`,
`--min-h-column`, `--bw-columns`) on the block. Measure in a browser that loads the platform's own
stylesheet; a replica without it shows none of this.

### A dialog's content jumps up when someone ticks a box in it
**Cause.** A visually hidden checkbox (1px, absolutely positioned) got focus on the click and the
browser scrolled it into view. The nearest scrollable ancestor was the dialog card itself:
`overflow: hidden` still lets the browser scroll an element from code, so the header, body and
footer slid up inside the card and left an empty block below.
**Rule.** Give dialog cards `overflow: clip` (it cannot be scrolled at all), lay the real input over
its own label (`position: absolute; inset: 0; opacity: 0`) so focusing it needs no scrolling, and
reset `scrollTop` on the card's `scroll` event as a fallback.

### A rule that hides an element loses to an older `display: flex !important`
**Cause.** Two `!important` declarations: the one with higher specificity wins, wherever it sits.
`.element--inline:has(> .button)` (two classes) beats a single-class `.is-hidden`.
**Rule.** A state class that hides an element needs at least the specificity of every rule that
displays it (`.form .element.is-hidden`), and a check in the browser that it is really hidden
(`getClientRects().length === 0`), not just a class on the node.

### Icons injected into a paragraph come out huge
**Cause.** A rule written for the paragraph's own content (`.paragraph svg { width: 100%
!important }`, to scale a chart) also hits every icon a runtime appends there later.
**Rule.** Scope content rules to what the content is (`svg[role="img"]` for a chart the process
draws), never to the tag alone.

### A long AI extraction is reported as failed while it is still running
**Cause.** One fixed ceiling was used both to close the loader and to declare failure; a
multi-page PDF read by a language model can take longer, and the result then lands on a screen
that already said "nothing found".
**Rule.** Separate a soft ceiling (the message changes to "taking longer than usual", the wait
goes on) from a hard cap. Count what the run produced from the page when it lands (tables and
charts arrive only after the MAP that follows the process), not at the moment the run ends. In
the `/variables` answer, instance status 6 (stopped) and 40 (finished with errors) end the wait
as failures.

### A value written to `<element>.<config>` lands on a different element
**Cause.** Config ids are NOT unique across a form: elements built from the same template share
config ids (several steps carried the same id for `visible`). A lookup keyed by config id alone
resolves the value path `{root}.{FIELDS_NS}.{elementId}.{configId}` to whichever element was
indexed last.
**Rule.** Resolve by the pair (element id, config id), always. The tool's handlers do; a script
or a replica that builds its own index must too.

## Mapping and processes

### `[object Object]` lands in every field
**Cause.** A structured variable was mapped as a whole, or the row's `path`
attribute chain was dropped during a rewrite. The form side's path shape is typed
`any` in the renderer - it is **not derivable** and cannot be guessed correctly.
**Rule.** Eliminate paths: one process output variable per field, all primitives,
split by small Node actions ([06](06-PROCESS-INTEGRATION.md) §4).

### The designer shows raw guids and the launch 400s
**Cause.** A variable **name** on the left of a map row. The API accepts it.
**Rule.** The process-variable GUID goes on the left, always. Let
`form-set-element-event` resolve names - it fails before writing if one is unknown.

### The designer cannot render a mapping row you wrote via the API
**Cause.** The sides were written as bare strings. `form-create` and `form-edit` wrote them so
for a `do: process` event until 2026-11-25.
**Rule.** Each side is an object: `{value, isList, path}`, with `path: {}` on the
process side and `path: null` on the form side; the process side's `isList` is the
variable's own, the form side of a value path says `false` ([06](06-PROCESS-INTEGRATION.md)
§2). Both builders now write it; a form built earlier keeps its bare rows until it is rebuilt
or rewired with `form-set-element-event`.

### The process runs but the outputMap populates nothing
**Cause.** Not `syncRun: false` on today's runtime (re-measured 2026-11-30: an async run's
outputs populate and the chain waits for them). Look at the run and the map instead: a run that
ended at status 40 (a `Throw`: the form drops its outputs), an output variable the process never
sets, the map's orientation (process variable id on the left, field value path on the right), or
the field's value path.
**Rule.** `syncRun: true` stays the clear choice when a later event reads the result; it was
verified to hold the line open across a multi-second external call.
**Observed timing with `syncRun: false` (2026-10-22, FORM_LOAD and click chains):** the
renderer still launched with `runSynchronous=false`, waited for the completion notice, then
read <!-- hosted:strip -->`GET /api/formProcess/{form}/{process}/{instance}/variables`<!-- /hosted:strip --><!-- hosted:add the run's variables -->, and only then ran the next
event of the same chain. So a "hide the loader" script placed after the RUN_PROCESS runs once
the result is in, not right after the launch.

### A signature-pad value mapped to a File input fails at launch
**Symptom.** The click chain runs (publish, upload and launch all return 200), the form
unlocks, and nothing else happens. The instance shows 0 actions consumed and
`Error while building input model: Invalid variable value for the mandatory input file property.`
**Seen** once, on a duplicated form whose signature pad fed a `File` process input (the
upload itself succeeded; the stored value was `{id, elementId, name, file: {}, path, …}`).
Not yet checked on an original, non-duplicated form.
**Rule.** Before relying on a signature pad → File mapping, run the real chain once and check
the instance's actions. Give the form a visible failure path: a UI that only reacts to the
success output leaves the signer looking at a button that did nothing.

### The process launches twice per interaction
**Cause.** Two `RUN_PROCESS` events on the same trigger.
**Rule.** One event per trigger; rewire with `--replace`. Read their conditions first: two events
whose conditions exclude each other are one run per interaction, and they are a valid way to route
one trigger to two inputs.

### A Node action is rejected at save time
**Cause.** `Timeout` outside 60–300, or a superseded action (`Call API v3`).
**Rule.** `Timeout` 60–300; use `Call API` with `Response Status` / `Response Body`
/ `Time Out`. Remember `Node` returns raw while `Javascript` wraps as `{result: v}`.

### Fields come back empty but the call succeeded (status 200, valid body)
**Cause.** Extraction quality - the model returned mostly nulls for a partially
legible document. Not a wiring failure.
**Rule.** Carry a `warning_status` / `warning_message` pair out of the process so
the form can tell the two apart, and never throw inside a parse Node - return a
diagnosable object.

### A file variable is rejected
**Cause.** `file` is not a type.
**Rule.** Use the `FileDataModel` model.

### Removing an uploaded file starts the extraction again, on nothing
**Cause.** An upload's input chain also runs when the file is removed (the value becomes empty). A
`RUN_PROCESS` event in it without a condition then calls the extraction with no file: a paid call, a
loader for nothing, and outputs that may or may not clear what the last file produced.
**Rule.** Give every process call on an upload chain the condition `IS_NOT_EMPTY` on the upload's own
value (the same path an `IS_EMPTY` MAP of that chain already tests), as a sibling upload's chain
usually does already. Hide or clear what the old file produced (tables, a chart) in the `IS_EMPTY`
branch or from the page, so nothing chosen from a removed file stays on screen.

---

## CSS

### A design system drawn by the runtime breaks on the live form but not in the replica
**Cause.** The forms host loads Bootstrap 5 (`/assets/index-*.css`) on the same page, and a design system
with generic class names collides with it. Measured on forms.procesio.app with a full-page UI drawn over a
public form: `.row > *` gave every child of a `.row` `width: 100%` (chips and buttons stretched, label and
value split onto two lines), `.row` added `flex-wrap` and negative margins, `.col` added side padding and
`flex-grow`, `.modal` and `.toast:not(.show)` are `display: none` (dialogs and toasts existed in the DOM
with a 0×0 box), and `.card`, `.alert`, `.h1`-`.h3`, `.mark` picked up display, margins and padding. A
replica without the host stylesheet showed none of it.
**Rule.** Prefixing every class is the clean fix for new work. For an existing design, put a reset layer
BEFORE the design CSS with the same specificity as Bootstrap (one class): it is later in the document than
Bootstrap, so it wins, and the design's own rules come after it, so they win over the reset. `.toast` needs
two classes (`.app .toast`), because `.toast:not(.show)` is (0,2,0). Bootstrap's `.card` is also
`display: flex; flex-direction: column`, so an inline `display:flex; align-items:center` on a design card
stacks its children and centers them horizontally instead of laying them out in a row: set
`flex-direction: row` explicitly on any card meant as a row. Load the host stylesheets in the
replica (the `link rel=stylesheet` hrefs of the live page, saved locally) so it shows what the live form
shows, and check sizes in the live run (`getBoundingClientRect`), since a 0×0 element still "exists".

### After "Sign out", the next account sees the previous account's data for a moment
**Cause.** A runtime that draws a whole app keeps each screen's last answer in memory so it can redraw without
a new call. On sign-out it cleared the session token and the profile but not those caches, so the next person to
sign in on the same tab saw the previous person's list (an admin's pending requests, measured in a replica) until
their own call answered about two seconds later.
**Rule.** Sign-out resets every per-user cache, not only the token: keep them in one place and reset that place
in the same function that clears the session. Test it: sign in as A, open a data screen, sign out, sign in as B,
and assert right after B's sign-in that nothing of A's is on the page.

### The page will not scroll; the bottom of the form is unreachable
**Cause.** `overflow: hidden` on `.form-builder--form`.
**Rule.** Never. Clip with a **background** instead - backgrounds honour
`border-radius` for free.

### The pinned footer lands on top of the content
**Cause.** A `transform` on `.form-builder--form` made the card the containing block
for `position: fixed` descendants.
**Rule.** Animate the card's `opacity` only. No `transform`, `filter`,
`perspective`, or `will-change: transform` on the card.

### An animated gradient bar vanishes after the first cycle
**Cause.** `background-repeat: no-repeat` while animating `background-position` - 
the gradient simply slid away.
**Rule.** `repeat-x`, gradient starting and ending on the same colour, travel
exactly one tile per cycle.

### A rule's font (or animation) is right in the replica and missing on the live form
**Symptom.** Small labels render at the page's 16px, a big number comes out at body size, an
entrance animation never plays, only on the live form. Other declarations of the same rule
(colour, spacing) do apply.
**Cause.** The renderer scopes the form CSS by re-serializing every rule through the CSSOM
(each selector becomes `sel:where([data-form-css-scope="…"], [data-form-css-scope="…"] *)`).
A shorthand that holds a `var()` is "pending substitution": once a later longhand of the same
property in the same rule overrides part of it, the browser can no longer serialize the
shorthand and drops it. Measured 2026-11-16: `font: 800 24px/1 var(--font); font-variant-numeric:
tabular-nums` arrived as `font-variant-numeric` alone, so the element fell back to the page font.
Same for `animation: … var(--ease) …; animation-delay: …`. A replica that loads the CSS as a
plain stylesheet never shows it.
**Rule.** In one rule, never follow a `var()` shorthand with one of its own longhands. Write
longhands (`font-weight`, `font-size`, `line-height`, `font-family`), or put everything in the
shorthand (the delay goes inside `animation`). A build can expand every `font:` shorthand into
longhands and refuse the other cases; check a live rule with
`[...document.styleSheets].flatMap(s => [...s.cssRules]).find(r => r.selectorText?.startsWith('<sel>')).style.cssText`.
To find the rule that sets a computed value, match every CSSOM rule with `el.matches(r.selectorText)`.

### A CSS rule has no effect on the form's own markup
**Cause.** The form author wrote an inline `style` attribute; an inline declaration
beats a stylesheet one.
**Rule.** `!important`, and target it with `[style*="border-left"]`-style attribute
selectors when the structure is unknown.

### A `<div>` written into a paragraph is not where the CSS expects it
**Cause.** `Paragraph.component.vue` renders `<p v-html="sanitizeHtml(...)">`, and the
HTML parser cannot nest a `<div>` inside a `<p>` - the block is hoisted out and lands
as a SIBLING of an now-empty `<p>`. Selectors written against `p > .my-block` match
nothing, and the wrapper is `display: flex`, so the hoisted block becomes a flex ITEM
sized to its content: a centred block sits off to one side of the column it should fill.
**Rule.** Style the wrapper's children, not the `<p>`:
`.form-builder--paragraph { align-items: stretch } .form-builder--paragraph > * { flex: 1 1 auto; min-width: 0 }`.
DOMPurify's defaults keep `class`, `style` and `data-*`, so authored paragraph HTML can
carry real classes - do that instead of inline styles, which only `!important` can
override later.
**Where the block lands depends on how the HTML was parsed, so write CSS for both.** Measured
on a live form (2026-10-26): `v-html` sets `innerHTML` on the `<p>` itself, and fragment parsing
in that context keeps the `<div>` INSIDE the `<p>` (`block.parentElement.tagName === 'P'`). A
page parsed as a whole document, or a local replica that builds the body with one `innerHTML`
on a container, hoists it out as described above. So never select `p > .block` or
`.form-builder--paragraph > .block`; select the block's own class and give it its own layout.
The sanitizer is `DOMPurify.sanitize(html, { ADD_ATTR: ['target'] })`, so `target="_top"` on a
paragraph link survives. Inside a link keep the content inline (`<span>`s styled as blocks): on
the hoisting path a `<div>` inside an `<a>` inside a `<p>` is split by the parser.

### An `<img>` icon will not take a colour
**Cause.** The colour is baked into the icon service URL; `color` does nothing and
`filter` only approximates.
**Rule.** Rewrite the URL's colour parameter.

### The loader's indicator is invisible on a long form
**Cause.** It was centred inside a card taller than the viewport, so it sits below
the fold.
**Rule.** `position: sticky; top: 40vh` on the inner block.

### A completed-field glow overhangs the next column
**Cause.** An outer `box-shadow`.
**Rule.** `inset`.

### A hover lift does nothing on an element that animated in
**Cause.** The entrance animation used `animation-fill-mode: both`. Its last keyframe
(`transform: none`) stays applied after the animation ends, and animations beat
ordinary declarations, `:hover` included.
**Rule.** Entrances use `backwards`: the "from" state covers the delay, and the element
returns to its own styles at the end.

### Tiles in a grid overlap or overflow it
**Cause.** Authored `<a>` / `<button>` tiles with `width: 100%` and padding render with
`box-sizing: content-box` on this page, so every tile is wider than its grid track.
**Rule.** Set `box-sizing: border-box` on the component and its descendants. Also check
that a narrow-screen media query comes after the wider one in the file: a
`max-width: 480px` rule placed before a `max-width: 760px` rule loses to it on phones.

### The entrance stagger makes a long step take seconds to appear
**Cause.** An uncapped `nth-child` delay ramp.
**Rule.** Cap it: `nth-child(n+4) { animation-delay: 180ms; }`.

### A toast appears instantly with no transition
**Cause.** The class was added in the same frame as the insertion.
**Rule.** Add it inside `requestAnimationFrame`.

### The dropzone stays stuck in the drag state
**Cause.** `dragleave` fires on children; targeted removal missed.
**Rule.** On `dragleave`/`drop`, sweep **all** zones.

### A wide table fits in the replica and overflows on the live form
**Cause.** The live page loads the design's web fonts; a local replica that cannot reach them falls back to
a narrower system font. A line-decision table that measured 0 px of horizontal overflow in the replica
overflowed by about 30 px live, enough to push the last column (the row's action buttons) out of view.
An input inside a table cell widens its whole column to the input's width, so a quantity field that is
wider than the numbers above it adds the difference to the table.
**Rule.** Measure the overflow on the live form, per scroll container: `el.scrollWidth - el.clientWidth`
for each table wrapper, in every state that adds controls (a split row, an error line). Keep row actions
inside an existing cell rather than in an extra column, and size in-cell inputs to the column's content.

<!-- hosted:strip -->
### A scripted test clicks a list of buttons and only the first click counts
**Cause.** A runtime that redraws the page on every state change (`innerHTML` from state) replaces the
DOM on the first click, so the remaining elements of a `querySelectorAll` list taken before it are
detached nodes: clicking them does nothing and throws nothing.
**Rule.** In test scripts, query again before each click
(`for (i...) document.querySelectorAll(sel)[i].click()`), never iterate a list captured before the first
click. The same applies to any handle kept across a click in `web run` steps.

### `wait_for` on the success state passes before the action finishes
**Cause.** The selector chosen for "done" (a success icon class) is also used elsewhere on the same
screen, for example in a status card, so `wait_for` matches at once and the next step runs while the
call is still in flight.
**Rule.** Give each terminal state its own marker class (`.p3-done`, `.start-done`) and wait on that, then
read its text to assert which outcome arrived.
<!-- /hosted:strip -->

---

## Stepper

### A second, native stepper appears next to the custom one
**Cause.** The platform's nav renders as soon as the stepper's `steps` config names
the real step elements - which happens the next time the form is saved.
**Rule.** If you draw your own rail, hide theirs explicitly:
`.form-builder--stepper--nav { display: none !important; }`.

### The step indicator jumps to a wrong position (e.g. straight to 100%)
**Cause.** Step detection failed and the code guessed.
**Rule.** Return `-1` for unknown and **leave the indicator untouched**. Wrong
information is worse than a stale frame.

### Step detection breaks after a redesign
**Cause.** Matching on a design-system wrapper class.
**Rule.** Match on the visible banner text - that text is the form's own content.

### Custom step labels drift from the form's
**Cause.** A second, hand-maintained list.
**Rule.** Copy the labels off the platform's nav items before hiding it, and fall
back to the hard-coded list only if the counts disagree.

### A gated "next" button lets a fast clicker straight through
**Cause.** Two independent leaks, both measured on a replica:
1. the gate was a **class on the button**, and the renderer destroys and recreates the
   nav buttons on every step change - the class is gone by the next click;
2. a step change is **not synchronous**. Until the swap lands, `currentStep()` still
   reports the step you just left, so a burst of clicks each read "this step is fine"
   and each advances one step. Three clicks jumped from step 1 to step 4, past two
   ungated steps.
**Rule.** The class is presentation; **enforce in a capture-phase click listener on
the document**, recomputing the verdict at click time and calling `stopPropagation()`
so the platform's own handler never sees it. Add a short lock keyed on the step you
last advanced FROM, released when `currentStep()` actually changes.

### The gate can never be satisfied because the fields are hidden
**Cause.** A step hides its fields until some prerequisite (a document read, a lookup)
arrives, and readiness counts those hidden required fields. If the prerequisite fails,
the step is unreachable in both directions.
**Rule.** Whenever a step hides what it also requires, ship the **manual way out in the
same change** - an always-visible control that opens the fields - not a timeout. A
toast promising "you can fill these in by hand" over fields that are still hidden is
worse than no promise.

### The recompute loop stops the moment nobody is looking
**Cause.** `requestAnimationFrame` does not fire in a **backgrounded or hidden tab**,
and the recompute loop hangs entirely off it. Harmless for a person (nothing to see),
but it makes the form look frozen to any automated check - the page renders once and
never updates, with no error to find.
**Rule.** Know this before debugging a "form.js stopped working" in a headless or
side-panel browser. Give the local replica a switch (`?raf=timeout`) that swaps rAF for
a timer, and drive tests through that. Note that background tabs also throttle
`setTimeout` heavily, so allow generous waits before concluding anything is broken.

### The page scrolls itself on the very first render
**Cause.** `scrollIntoView` fired on the initial step assignment.
**Rule.** Only scroll when `lastStep > -1`.

---

## Deployment

### The form loses all its elements
**Cause.** `form-edit` (a desired-state editor) was used to change one thing.
**Rule.** Surgical actions only: `form-set-code`, `form-set-element-event`. Watch
the `elements` count in every write result.

### A deploy that stops after `form-edit` leaves the form blank
**Cause.** `form-edit` builds `Data.code` from the config, and a config with no
`css`/`javascript` gives an empty one, so the save drops the form's code. It also gives the
elements new ids. A code-driven form shows nothing until `form-set-code` writes code built
for those ids. If that second step fails<!-- hosted:strip --> (no form-code-key stored for the environment, a
wrong key, a network error)<!-- /hosted:strip -->, the form stays blank.<!-- hosted:strip --> With no code in the config `form-edit`
never resolves the key, so it cannot warn.<!-- /hosted:strip -->
**Rule.** In a two-step deploy, <!-- hosted:strip -->resolve the environment's form-code-key, and decrypt the
live form's code with it, BEFORE `form-edit` runs, also on a dry run.<!-- /hosted:strip --><!-- hosted:add read the live form's code first. --> If the second step
fails anyway, run it again with code built for the ids now on the form.

### `len(None)` / a crash on a form that has never had code
**Cause.** `{"JAVASCRIPT": null, "CSS": null}` is the designer's **initial** state,
not a corrupt blob.
**Rule.** Normalize `null → ""` before any length or concatenation.

<!-- hosted:strip -->
### Decryption fails and it is unclear whether the key or the blob is wrong
**Cause.** Both surface identically as a `UnicodeDecodeError`.
**Rule.** Round-trip `encrypt_code`/`decrypt_code` with a throwaway key. If that
works, the blob is fine and the key is wrong. Also check you are not confusing the
workspace API key with the form-code passphrase - both are short opaque tokens.
<!-- /hosted:strip -->

### A PUT starts failing for no visible reason
**Cause.** An unexpected extra field from the GET was echoed back, or camelCase was
sent where PascalCase is required.
**Rule.** Map the envelope explicitly<!-- hosted:strip --> (`_PUT_KEYS`)<!-- /hosted:strip -->, never spread the GET body.

### A fix on the process side breaks a branch that used to work
**Cause.** It was published straight to the live process.
**Rule.** Duplicate, change the copy, test the copy, promote. And when something
does break: revert fully and immediately, then re-approach.

<!-- hosted:strip -->
### `form-set-code` succeeds and the form goes blank
**Cause.** The key stored for that environment is not the one the installation's
renderer uses. The write encrypts with it anyway; the renderer cannot open the blob, logs
`Malformed UTF-8 data` and never mounts the form. It is easy to read this as "the CLI
cannot write form CSS", which is the wrong conclusion. The tool no longer lends the
default environment's key to another installation, which closes the commonest way in,
but a wrong key stored under the right name still does this.
**Rule.** Before the first write on an installation, decrypt the code of a form whose CSS
was written in the designer there ([07](07-DEPLOY-WORKFLOW.md) §2). If that fails, the
key is wrong; do not write. `form-set-code --clear` repairs a form already blanked.
<!-- /hosted:strip -->

### A form was created and nobody can open it: it has no link
**Symptom.** `form-create` answered `created`, the read-back says `customUrl: null`, and there
is no address to hand out.
**Cause.** The form save does not create the public link. The tiny URL belongs to a separate
custom URL record (`POST /api/CustomUrl/FormTemplate`), and the form's own `CustomUrl` field is
ignored by the POST and the PUT.
**Rule.** Pass `publicUrl: true` (a slug from the form name) or `publicUrl: "<slug>"` in the
`form-create` config. The link comes back under `validation.after_save` (`link`, `tiny`,
`by_id`, `resolves`) and in the read-back's `customUrl`. What the server decides:
- a **personal workspace** cannot hold a custom URL (`"Not working on workspace."`); its link is
  `<forms host>/forms/<form id>#00000000-0000-0000-0000-000000000000`;
- a **slug is unique in a workspace**: one another form uses is refused (`"Duplicate Entry.
  Please provide unique data."`). A slug made from the name is retried once with the form id's
  first block; a slug you chose is not changed;
- a **slug is at most 32 characters**: a longer one is refused with the generic `"Invalid
  request. Provided resource is not able to be created or modified."`, which never names the
  length. A slug made from the name is cut at a word boundary to fit; a slug you pass that is
  longer is refused before the form is saved;
- the forms host comes from the environment (`forms_base`), so a DEV form gets a DEV link.

Two rules are the tool's own. A slug made from the name folds diacritics to the base letter
("Înscriere" gives `inscriere`) rather than dropping the letter. <!-- hosted:strip -->And no slug equals `api`,
`internal` or `health`, the words the Web API's anonymous launch routes skip as a first path
segment: a name that gives one gets `-form` appended, and an explicit one is refused (the
server would accept it).<!-- /hosted:strip --><!-- hosted:add And the slugs `api`, `internal` and `health` are reserved: a name that gives one gets `-form` appended, and an explicit one is refused. -->

### A link "works" because it answers 200
**Symptom.** A check of a form link passes, and the page shows nothing or "Form not found".
**Cause.** The forms host is a single-page app: it answers HTTP 200 for ANY path, a mistyped
one included. Its status says nothing about the form.
**Rule.** <!-- hosted:strip -->Prove a tiny URL on the Web API: `GET <web api>/<tinyUrl>` answers 200 with the form
(its `id`) and 404 when the token resolves to nothing; 400 means a draft or disabled form, 401 a
private one. `form-create` with `publicUrl` runs this check and reports it as `resolves`.<!-- /hosted:strip --><!-- hosted:add `form-create` with `publicUrl` checks that the link resolves and reports it as `resolves`. --> A
link by id has no such resolver: open it in a browser and read the page.

### The thank-you text after a submit is the platform's default
**Symptom.** After a submit the form shows "Your message has been sent. Thank you for filling
out our form!" and nothing a client wrote.
**Cause.** The texts live in `Data.messages` (one entry per type: `SUBMIT_SUCCESS`,
`SUBMIT_FAILED`, ...), which a build from config filled with the defaults.
**Rule.** Set them in the config: `"messages": {"SUBMIT_SUCCESS": "Thank you, we will write
back.", "SUBMIT_FAILED": {"text": "...", "title": "..."}}`. A `form-edit` without `messages`
keeps the live form's texts; one with `messages` starts from the defaults. `NOT_FOUND` and
`NOT_ALLOWED` are not editable (the designer does not offer them), and the build refuses them.<!-- hosted:strip -->
Write messages through the config file, not through a shell argument: a title written through a
shell that re-encodes text arrives as mojibake (`ðŸŽ‰` for the emoji).<!-- /hosted:strip -->

### An auto-named paragraph is called `psendusamessage...`
**Symptom.** A paragraph or heading without a `name` gets a name that starts or ends with stray
letters (`p`, `h2`, `amp`).
**Cause.** The name was derived from a label that is HTML, tags and entities included.
**Rule.** <!-- hosted:strip -->Fixed in the builder (2026-11-25): tags and entities are stripped<!-- /hosted:strip --><!-- hosted:add The builder strips tags and entities --> before the name is
derived, and a label that is all markup falls back to the element type. Give any element you
will reference from a map or a script an explicit `name` anyway.

### A form answers "Form not found" after someone edited it in the designer
**Cause.** A designer **Save** without **Publish** turns a published form into a draft,
and a draft's page answers "Form not found".<!-- hosted:strip --> The draft is not closed, though: its data
stays reachable through the API, anonymous `rows/filter` included.<!-- /hosted:strip -->
**Rule.** Publish after every designer save, and confirm the status through the API
(`status` 1 = published, 0 = draft). To take a form offline, make it private or disable
it.<!-- hosted:strip --> A draft takes the page down and leaves the data up.<!-- /hosted:strip -->

### A form takes seconds to open, and much longer at busy times
**Cause.** The whole definition, scripts included, is sent on every open, uncompressed.
A 499 KB form took 4 s at good times and up to 20 s at bad ones. Minifying cut the
script by about a quarter but the form by only 9-15 %, because most of the weight is
elements and their data model (about 260 KB of them beside 100 KB of script, in one
case).
**Rule.** Few hidden helper fields: one request field and one result field per process,
holding JSON, rather than one field per value. Minify at build time and keep the
readable source in the repository. Check a form's size before it ships, the way you
check its contrast.

### The first open on a fresh browser takes most of a minute
**Cause.** Not the form. On a cold browser the forms site's own stylesheet, about 2 MB,
took 31-62 s to download in one measurement, while the form and its first process call
together took about 11 s.
**Rule.** Before a demo, open each form once on the presenting machine so the platform's
files are cached. Load the opening view with one process call, not several.<!-- hosted:strip --> Report
platform slowness with numbers: in the same measurement a neutral CDN served 1 MB in
about a second.<!-- /hosted:strip -->

### Each process call from a form takes three to four seconds
**Cause.** Every `RUN_PROCESS` from a form went through a platform publish step
(1.8-3.0 s) before the launch itself (1.2-1.4 s). Calls made one after another add up:
a view that read three items with one call each spent 16.5 s on them, about half of its
31.7 s load.
**Rule.** Give each view one call that returns everything it needs.<!-- hosted:strip --> Whether the publish
step can be skipped for a process that has not changed is a question for the platform
team.<!-- /hosted:strip -->

---

## <!-- hosted:strip -->Silent DTO acceptance (the server takes it and says nothing)<!-- /hosted:strip --><!-- hosted:add Silent mistakes (saved without an error) -->

<!-- hosted:strip -->
These are accepted with a 2xx and no error, then cost a debugging session because
nothing points at them. `form-update` now emits non-blocking **lint** warnings for
the first three (see `tools/procesio/formlint.py`); the doctrine is in
`agents/procesio/PROCESIO-API-RELIABILITY-DOCTRINE.md`.
<!-- /hosted:strip -->
<!-- hosted:add These save without an error, then cost a debugging session because nothing points at them. The form write tools emit lint warnings for the first three; see the `reliability` topic. -->

### An element saves fine but renders on NO tab / pane
**Symptom.** The element exists in the DTO and the PUT succeeds, but it appears on
no tab - invisible in the rendered form.
**Cause.** Its `parentId` references no element on the form (a phantom parent). Tab
and container membership is by `parentId` = a container element's id (§01-ANATOMY);
a dangling id is silently placed nowhere.
**Rule.** Point `parentId` at a real container/tab element id, or `null` for a
top-level element. (Lint: "phantom parent - renders on NO pane".)

### A form-update patch changes nothing, silently
**Symptom.** `form-update` returns applied, but the form is unchanged.
**Cause.** The `--data` patch was wrapped as `{"Data": {...}}` (or a top-level key
was mistyped). The deep-merge adds it as a NEW key inside `Data` - inert junk - and
never touches the field you meant. Deep-merge also REPLACES arrays wholesale and
sets `null` rather than deleting.
**Rule.** Pass the INNER fields directly: `--data '{"hideBranding": true}'`, not
`--data '{"Data": {"hideBranding": true}}'`. To change one item of an array, pass
the whole new array. (Lint: "wrapping mistake" / "not an existing Data field".)

### Two elements fight over selectors or process mapping
**Symptom.** CSS/JS targets the wrong element, or a process input maps from the
wrong field.
**Cause.** Two elements share the same `id` or `name` config value.
**Rule.** Keep every element's `id`/`name` config unique. (Lint: "N elements share
the same … config".)

### A multi-select maps a list into a single value
**Symptom.** A `multiple=true` select sends only one value (or a stringified list)
into a process.
**Cause.** Its `value` config / mapped data-model attribute is not marked `isList`.
**Rule.** Set `isList` on the value config / the data-model attribute for any
multiple-select. (Lint: "multiple-select … not marked isList".)

### Wiring one event on an element wipes the others
**Symptom.** After adding a click handler, a previously-working handler on the same
element is gone.
**Cause.** The write replaced ALL events on the trigger. An element commonly carries
`[RUN_PROCESS, RUN_JAVASCRIPT]` on one click trigger; a blanket replace discards
both.
**Rule.** Replace only the action you mean:
`form-set-element-event --replace-action RUN_PROCESS` keeps the sibling event in
order. Bare `--replace` now warns before discarding more than one; append (no flag)
to add alongside.

### The whole stylesheet stops applying after a build step that hoists `@import`

A form build that moves `@import` lines to the top of the CSS (they must precede every other rule) and
matches them with `/@import[^;]+;/` breaks on a Google Fonts `css2` URL, because that URL itself holds
semicolons (`wght@400;500;600`). The match ends inside the URL, the rest of it stays in the body with an
unclosed `"`, and once the CSS is minified onto one line that open string swallows every rule after it.
Nothing errors: the page renders with inline styles only, so it half-works (fonts load, `box-sizing` and
every class rule are gone). Match the whole `url("...")` instead: `/@import\s+url\((['"])[^'"]*\1\)\s*;/g`,
and check a computed style of a class rule (not only that the file loaded) after every build change.

### A drawn page's class collides with a component of the same runtime

When a runtime is assembled from parts (a loader, toasts, the drawn shell), two parts can claim the same
class name for different things, and the later stylesheet rule wins silently: a shell header given the class
a loader used for its fixed, transparent 2 px progress line rendered at full size but with `opacity: 0`.
Prefix each part's classes with its own namespace (`<app>-ld-*` for the loader) and grep the composed CSS
for a class before reusing it.

### A scoped loader disappears halfway through the command it covers

A drawn page that repaints a region from state (innerHTML of a content root) replaces the very node a scoped
loader attached its veil to. Anything that repaints while the command is in flight (a busy flag on a button in
that region, a store update, a toast that marks the app dirty) throws the veil away with the old node, so the
user sees the loader flash and vanish while the process is still running. Give every region a scoped loader may
cover a stable selector (`id`, or a `data-scope` attribute) and have the loader look the region up again by that
selector on each paint and move its veil into the new node; or keep busy state out of the covered region.
