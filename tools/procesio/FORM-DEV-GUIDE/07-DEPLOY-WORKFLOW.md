# 07 - Shipping it: tooling, testing, recovery

How the CSS and JS get onto a live form without destroying it, how to test before
you publish, and how to get back when you do not.

---

## 1. Never use `form-edit` to restyle an existing form

`form-edit` is a **desired-state** editor: it rebuilds the whole DTO from a config.
Pointing it at a large hand-authored form to change one thing means re-declaring
every element - or losing them. On a form with a hundred-plus hand-built elements,
that is the end of the form.

Use the **surgical** actions. Each does a read-modify-write on the live DTO and
touches exactly one thing:

| Action | Touches | Everything else |
|---|---|---|
| `form-get-code` | nothing (read) | - |
| `form-set-code` | `Data.code` only | elements, theme, data model, events byte-identical |
| `form-get-element-events` | nothing (read) | - |
| `form-set-element-event` | one element's one event config | every sibling byte-identical |
| `form-get-element` | nothing (read) | - |
| `form-set-element-config` | one element's plain configs | every sibling byte-identical |
| `form-set-element-chains` | the ordered event chains of the listed element triggers, in ONE save | every other element byte-identical; kept events verbatim |

Every write path maps the GET's camelCase onto the PUT's PascalCase envelope
explicitly, so an unexpected extra field is never echoed back.

### `form-set-element-config` - content and per-field rules belong in the DTO

`label`, `placeholder`, `required`, `regex`, `visible`, `tooltip`, `defaultValue`.
Rewriting a banner from the form-level JS instead is a trap worth naming: it is
invisible in the designer, it has to be re-applied on every render, and it fights the
runtime's own MutationObserver.

<!-- hosted:strip -->
```bash
# long HTML from a file, so the copy lives under version control
python scripts/run-tool.py procesio form-set-element-config \
  --id <form-id> --element idhead --set-file label=elements/idhead.html --dry-run

# scalars are parsed as JSON when they parse, so this stores a real boolean
python scripts/run-tool.py procesio form-set-element-config \
  --id <form-id> --element intro1 --set visible=false
```
<!-- /hosted:strip -->
<!-- hosted:add A scalar is parsed as JSON when it parses, so `visible=false` stores a real boolean. -->

Two refusals it makes on purpose, both before writing anything:

- **a config the element does not already carry.** Adding one would also need a
  data-model attribute whose id equals the new config's id; without it the designer
  renders raw guids and values never flow ([01](01-ANATOMY.md) §5).
- **an event config.** Those go through `form-set-element-event`, which resolves
  process-variable names to guids and enforces one event per trigger.

Config **ids are preserved** on every rewrite - a fresh id there breaks every value
path pointing at that attribute.

## 2. The loop

<!-- hosted:strip -->
**Check the key on each installation before the first write.** `form-set-code` encrypts
with the key stored for the call's environment (§3), and refuses when there is none
rather than borrow another installation's. A wrong key stored under the right name still
gets through: the write succeeds and the form goes blank ([08](08-PITFALLS.md)). So first
read back the code of a form whose CSS was written in the designer, on the same
installation:

```bash
python scripts/run-tool.py procesio form-get-code --id <designer-edited-form> \
  --css-out check.css
```

If it does not decrypt, stop there: the stored key is wrong for this installation (§3).
<!-- /hosted:strip -->

<!-- hosted:strip -->
```bash
# 1. Pull the current code down to files
python scripts/run-tool.py procesio form-get-code --id <form-id> \
  --css-out form.css --js-out form.js

# 2. Edit form.css / form.js locally, in a real editor, under version control

# 3. Preview the write without performing it
python scripts/run-tool.py procesio form-set-code --id <form-id> \
  --css-file form.css --js-file form.js --dry-run

# 4. Ship
python scripts/run-tool.py procesio form-set-code --id <form-id> \
  --css-file form.css --js-file form.js
```
<!-- /hosted:strip -->
<!-- hosted:add
1. Read the current code with `form-get-code`.
2. Edit the CSS and JS.
3. Preview the write with a dry run.
4. Write with `form-set-code`.
-->

Success looks like:

```json
{"updated": true, "css_bytes": 24157, "javascript_bytes": 28793, "elements": 135}
```

**Check `elements` on every write.** It is the count on the DTO you just PUT back.
If it ever drops, you are not doing what you think you are doing - stop.

### Omitting one side preserves it

Passing only `--css-file` keeps the existing JavaScript untouched, and vice versa.
Restyling never silently drops the behaviour layer.

### Every overwrite is recoverable from the tool output

`form-set-code` returns the **previous** decrypted css/js <!-- hosted:strip -->under `previous`. Pipe the
output to a file when you are doing something risky, and a mistaken overwrite is a
copy-paste away from being undone:<!-- /hosted:strip --><!-- hosted:add under `previous`. Keep that output when you are doing something risky. -->

<!-- hosted:strip -->
```bash
python scripts/run-tool.py procesio form-set-code --id <form-id> \
  --js-file form.js > /tmp/last-write.json
```
<!-- /hosted:strip -->

### A 2xx is not a save: `form-set-code` reads the form back

<!-- hosted:strip -->
The platform has answered form writes with 2xx while storing nothing: `PUT /api/FormTemplate`
moved `updatedOn` but left every `Data` field as it was (the code, even `browserTitle`), and
`POST /api/FormTemplate` and `.../duplicate` returned forms with `data: null` (seen on
Main-PROD 2026-10-18, every payload shape, PascalCase and camelCase alike; the designer UI
saves through the same endpoint, so it is not a client bug). The public page then keeps serving
the old code, which looks exactly like a CDN cache that never expires.
<!-- /hosted:strip -->
<!-- hosted:add A form write can answer 2xx without the change being stored. -->

So `form-set-code` re-reads the form after the PUT and returns `verified: true`, or fails with
**`not_persisted`** (details: `sent_bytes`, `stored_bytes`, `kept_previous`). On that error,
create a tiny scratch form (`POST /api/FormTemplate` with `data: {elements: []}`) and read it
back: `data: null` means the platform is not storing form content at all, so stop retrying and
report it; real data means another editor saved the form between your read and your write.

## 3. Credentials

<!-- hosted:strip -->
Two values that look alike - both short opaque tokens - and only one of them is a secret:

| Value | What it does |
|---|---|
| the workspace **API key** (name + value) | gets you **at** the form (auth). A secret. |
| the **form-code passphrase**, one per installation | gets you **into** `Data.code` (AES). Public. |

**The passphrase is public, so the tool ships it.** The web app performs the AES step in
the browser, so the passphrase is a string literal in the JavaScript it serves to anyone,
before sign-in (`<app host>/app.<hash>.js`, the string passed to CryptoJS `encrypt` next
to `PASSWORD_KEY`). It grants nothing: who may open or edit a form is decided by workspace
permissions. PROCESIO's own installations (Main-PROD, Main-QA, Main-DEV) share one value,
read from all three web apps and versioned in `tools/procesio/form_code_keys.py`, so a
fresh machine needs no setup and form deploys work for everyone.

**One key per installation.** The platform team confirmed it is the same on every
workspace of an installation and not guaranteed to match on another. The lookup, first
hit wins:

1. a stored `agents-and-tools:procesio:form-code-key@<environment>`, an explicit override;
2. the bare `form-code-key`, for the default environment only. The web platform hands an
   on-premise installation's key this way, because a turn runs under the default
   environment's name with that installation's URLs;
3. the installation's published value: the versioned one for Main-*, or `form_code_key`
   on a client installation's entry in `environments.json`;
4. an error saying where to read it. Never another installation's value.

For a client installation, read the value from its web app as above and add it to its
environment entry, or store it as an override:

```bash
python scripts/set-credential.py procesio form-code-key@Acme-PROD
```

If PROCESIO changes the passphrase in a release, the versioned value goes stale. Forms
that already carry code are protected, because `form-set-code` decrypts the existing blob
before it writes and stops on failure. A form with no code would be written with the old
value and render blank, so update `form_code_keys.py` from the new bundle. In
Agents-and-Tools every release alignment runs `procesio-release form-code-key`, which reads
the three Main-* web apps, compares, and with `--write` updates the file.
<!-- /hosted:strip -->

<!-- hosted:strip -->
**The form code itself is public too.** The renderer decrypts `Data.code` in the
visitor's browser, so anyone who can open a form can read its CSS and JavaScript. Put no
credentials and no internal names in it, nothing you would not print on the page.
<!-- /hosted:strip -->
<!-- hosted:add **Form code is public.** A form's CSS and JavaScript are delivered to every visitor's browser, so anyone who can open the form can read them. Put no credentials and no internal names in them, nothing you would not print on the page. -->

<!-- hosted:strip -->
### Diagnosing a decrypt failure

A wrong passphrase and a corrupt blob are indistinguishable at the API layer: both
surface as a `UnicodeDecodeError` after AES has run and emitted garbage. To tell
them apart, round-trip `encrypt_code` / `decrypt_code` with a throwaway key. If that
works, the cipher is fine and the **key** is wrong.
<!-- /hosted:strip -->

## 4. Test on a replica, not on the live form

The most expensive mistake available here is publishing straight to a live process
or a live public form. Two levels of testing, and both are cheap:

**A local HTML replica.** Save a rendered copy of the form, inline your CSS and JS,
and open it in a browser. Because the installer falls back to `window` when there is
no parent frame ([02](02-CODE-INJECTION.md) §4), the same file runs unchanged. This
catches the majority of DOM and timing bugs, and it lets you *measure* a transition
instead of guessing:

**Replicate the whole flow, not one screen.** A single-step mock cannot exercise the
two things most likely to break - the step gate and whatever bridges the DOM to the
platform's field model - so those are exactly what nothing tests. A replica worth
building carries: a fake `ProcesioForm.data.fields` (a bare name in the script, 02 §7) with the DTO's own names,
`required` flags and regexes; the form's own element-event visibility logic; the REAL
`data-element-id` values; and a step change that **destroys and rebuilds** the controls
(`box.innerHTML = …`), because that is what makes "state stored on a node" fail here
the same way it fails live. Give it a harness row of buttons for the states that are
otherwise unreachable (pick each branch, simulate the process result landing, fill the
current step) and a `?raf=timeout` switch so it can be driven in a background tab.

```js
// in the page console — prove the class actually lifts
setTimeout(() => console.log('at120',
  box.classList.contains('ux-leaving'), getComputedStyle(box).opacity), 120);
setTimeout(() => console.log('at600',
  box.classList.contains('ux-leaving'), getComputedStyle(box).opacity), 600);
```

Run the same navigation **twice** and confirm nothing accumulates - a second copy of
a listener, a class that never clears, a growing node count.

<!-- hosted:strip -->
**A replica that runs the form's REAL chains** reaches what an anonymous browser cannot (a
step behind a login gate) and is the fastest way to find bugs between scripts. Draw the form from
its own DTO and run its own `onInputEvents` / `onClickEvents` / FORM_LOAD chains in order:
`RUN_JAVASCRIPT` in a sandbox whose `parent` is the page, `MAP_FORM_DATA` (conditions joined by the
`logicOperator` of the PREVIOUS condition: 1 AND, 2 OR), `RUN_PROCESS` as publish / upload / launch
/ variables against a local server answering with each process's real variable definitions.
What it must reproduce or it lies (each one cost a debugging round):
- typed and script-written input values reach the model 500 ms later, then the element's input
  chain runs; a value written by a MAP or a process fires that chain at once;
- a running chain disables every control IN PLACE, but not the stepper's Previous / Next;
- the DOM is rebuilt only when a MAP or a process changed state, never between JS blocks of a chain
  (a rebuild there wipes what a script just wrote before the debounce delivers it), and nodes a
  script appended inside a control (an error message) survive a rebuild;
- scripts that read the Vue model (`el._vnode.component.props.modelValue`) need a stand-in on each
  control root, or they read every select as empty;
- config ids repeat across elements: resolve paths by (element id, config id).
Test data only on the local server. It verifies wiring and UI, not the live API: still finish
with one real run by a person who can log in.

**`procesio form-replica` is that replica.** `--in` a form-get file or a live form id, `--mocks`
the answers per process (`{"<process id or title>": {"<variable>": value}, "scenario":
{"<process>": "fail" | "delay:<ms>"}}`), `--code-css` / `--code-js` to test a build before it is
deployed, `--plan` for config values to apply first, `--dry-run` for the chain inventory. It
prints one JSON line with the URL and serves on 127.0.0.1 until stopped; drive it with the `web`
tool or Playwright and read `window.__replica` (`log`, `errors`, `value(name)`, `model()`,
`settle()`) and `GET /__requests`; `"instance"` in the mocks is the signed-in viewer a login gate
reads (`ProcesioForm.data.instance.currentUser`). The engine follows the platform's own source
(ui-builder and form-runtime) for conditions, trigger debounces, the stepper, the chain runner,
the script sandbox and the process answers, and a page CSP keeps every request on 127.0.0.1.
Checked against live forms (2026-11-30): an async run made the next MAP and script wait for its
result while a second button stayed disabled, as measured live, and a script's `goToNextStep()`
moved a real stepper. It does not draw the design system's CSS or run data store events.
- **Load the platform's own stylesheet and the form's theme.** The renderer's CSS is a public
  asset of the forms host (`/assets/index-*.css`, listed by the page's `<link rel=stylesheet>`).
  Link it before the form's CSS, write every `Data.theme` property as a CSS variable on
  `.form-builder--form`, and every enabled entry of an element's `style` config on its wrapper. Only
  then does the replica show the theme's frames, grey surfaces and minimum heights that the live
  form shows.
- **Mock a process's output with the process's own code.** When a process returns rendered
  content (a chart, an HTML summary) from a code node, take that node's script from the process
  definition, substitute its `<%n%>` inputs with test rows and run it in Node: the mock is then
  the exact markup production will paint, which is what a UI layered on top of it must match.

**A login-gated branch cannot be opened for a headless check, on purpose.** Two shortcuts are
refused by the permission guard, and rightly: publishing a copy with the login gate removed (it
exposes a staff-only form anonymously) and answering the gate's own load process with a forged
"signed-in" result inside the test browser (it bypasses the gate on the real renderer). The legal
routes are the replica above, and a real signed-in session the user creates for it
(`web save-session --persistent --wait-seconds N`, the user logs in), driven read-only.
<!-- /hosted:strip -->

**A small public test form on the live renderer**, for runtime mechanics a replica
cannot reproduce (debounce timing, which chain fires when, the lock during a chain).
Build the smallest form that exercises the mechanism (`form-create`, a stepper with
two or three steps, the same `form.js`), give it a CustomUrl + `IsPrivate: false`,
wire it with the same tool calls you will use on the real form<!-- hosted:strip -->, and drive it
headless with the `web` tool. A saved session that is an EMPTY storageState
(`{"cookies": [], "origins": []}`) is an anonymous browser. `eval` steps read live
state (an input's `.value` property, `disabled`, which step is rendered) and can time
a click.<!-- /hosted:strip --><!-- hosted:add . --> Delete the form and its CustomUrl afterwards.<!-- hosted:strip --> This is how a login-gated
production form can still be changed on evidence: the gate blocks the headless run
on the real form, not on the copy of its mechanism.<!-- /hosted:strip -->

**A duplicated form is the quickest test bench for a restyle.** `form-duplicate` keeps every
element id and the data model's root id (the ORIGINAL form id), so every value path and
event mapping still resolves in the copy (verified 2026-10-22). The copy comes back as a
draft named `… (Copy)`: publish it (`form-update --status 1 --state true --is-private false`),
then bend it into each state you need to see. <!-- hosted:strip -->Make the hidden sections visible, put a base64
PDF in a file viewer's `src` (a raw base64 string renders), drop a load process's
`outputMap` so it cannot hide what you made visible, or<!-- /hosted:strip --><!-- hosted:add Put a base64 PDF in a file viewer's `src` (a raw base64 string renders), or --> swap a submit button's RUN_PROCESS
for a MAP_FORM_DATA that shows the success section. A state that real data cannot reach
(no valid token left, a success that writes to a database) gets tested there, on the real
renderer, with the exact build you will ship.

**A duplicated process**, for anything on the process side. `procesio` can duplicate
a process; change the copy, run the copy, and promote the change only once it works.
Editing a live process that a public form is calling means every submission in
flight is your test.

**State plainly what you verified.** "Verified on the local replica" and "verified on
the live form" are different claims. Do not let one stand in for the other.

**Test the code you ship.** If the build minifies or bundles the scripts, point the
replica at the built files. A replica that loads the sources leaves the shipped code with
no browser test at all. Static checks are weaker still on built output: one that read
minified CSS raised a false alarm, and the rendered page, measured with
`getComputedStyle`, settled it.

**Some failures exist only on the live form, signed in.** A replica that draws its own
select hides a list the live form never hands over, and the first-frame flash needs the
real renderer (both in [08](08-PITFALLS.md)). Open the live form and log what the page
does every 50 ms. That is how both were found.

## 5. Keep the source under version control<!-- hosted:strip --> - outside the framework<!-- /hosted:strip -->

The CSS and JS are the form's real source. `Data.code` is a deployment target, not a
repository: it is encrypted, it has no history, and it cannot be diffed.

<!-- hosted:strip -->
Keep the files in the user-data area (`context-state-knowledge/resources/...`), not
in `tools/` - a specific client's form is user data, and the framework/user-data
boundary is hard. What belongs in the framework is the **generalized** knowledge:
this guide.
<!-- /hosted:strip -->

Alongside the CSS and JS, keep the process artifacts that are equally
un-round-trippable - prompts, request bodies, the process definition - so a rebuild
does not start from a screenshot.

**Build each form from source in every workspace. Do not import it in.** An import keeps
the form's id<!-- hosted:strip --> ([PROCESIO-API-NOTES](../PROCESIO-API-NOTES.md), *What an API import
carries*)<!-- /hosted:strip -->, so one id then lives in several workspaces, and the copies do not fail
together.<!-- hosted:strip --> Seen once: after a platform change, two imported copies came back empty and
would not open, while the original kept its content. Rebuilt from source with new ids,
they were back in minutes.<!-- /hosted:strip --> Deleting a form touches only its own workspace, which is what
makes that repair safe; prove it on a throwaway form before you rely on it. Find forms by
name, never by a stored id, and let no save write when the read before it came back
empty. The tool's surgical actions refused in exactly that case.

## 6. Write the reasoning into the file, at the top

Both files should open with a header stating **how the thing runs** and **which rules
must never be broken**, with the symptom attached. This is not decoration: `Data.code`
carries no history and the next person to open it - including you, in three months - 
has no other way to know.

```css
/* Two rules this file must never break, both learned on the live form:
   - NO `overflow: hidden` on `.form-builder--form` — it kills page scrolling.
   - NO `transform` on `.form-builder--form` — it makes the card the containing
     block for `position: fixed` descendants, so the renderer's pinned footer
     lands on top of the content. Entrances animate opacity only. */
```

The test for a good comment here: it names the **symptom** a future reader would
otherwise chase, not just the rule.

## 7. Before you touch a shared form

- Confirm the form id and the workspace, out loud, before the first write.
- `form-get-code` first, always - even when you are sure the form has no code. The
  output *is* your backup.
- One change per write when debugging. Two changes in one write means a regression
  has two suspects.
  <!-- hosted:strip -->
- After any change to a manifest or a contract, update the manifest in the same
  commit (Hard rule 4) and re-run the tool's tests before publishing.
  <!-- /hosted:strip -->

<!-- hosted:strip -->
## App forms with a build step: parallel builders and browser checks (measured 2026-11-29)

Measured while several sessions built and deployed one code-driven app form in parallel.

- **Hold the deploy lock during browser checks.** Between `form-edit` and `form-set-code` the form shows only its host controls (bridge fields and run buttons, no app). A check that lands inside another builder's deploy window reads that as an app failure. Run browser tests under the same lock the deploy script takes.
- **A queued deploy can be redundant (measured 2026-11-30).** With several builders queued on one deploy lock, a waiter can starve. Each deploy builds and publishes every builder's files as they are when it takes the lock, so an edit saved seconds later waits for the next deploy, and your queued deploy adds nothing once a later one has built after your last edit. Look in the live bundle for something only your edit carries (a new label, a class), or measure it on the page, then leave the queue. Do not wrap a deploy that waits for a lock in `timeout`: the cap kills it while it is still queued, before it ever holds the lock. Run it in the background with no cap.
- **A failed check during someone else's deploy is the timing, not the address.** The bare form shows on any route, a deep link with its own query (`?path=/<route>?x=y`) included. Check the lock and the build time of the live bundle, then rerun the step.
- **Keep deploy artifacts out of the bundler's output folder.** With vite's `emptyOutDir`, a parallel build deleted the deploy's generated form config between its writing and `form-edit`. Write deploy files to a folder of their own and read the bundle into memory right after building.
- **Test identities without a PROCESIO login.** When the app keeps its own session token in `sessionStorage` and reuses it while it is valid, a Playwright `add_init_script` that writes a test identity's token opens the app as that identity, whoever the browser is signed in as. The token is the secret, so this works by design.
- **Signed-out noise.** A public form's runtime logs one `GET /api/users/me` 401 for every anonymous visitor, and the procesio.app sign-in page logs two more. Count them as the signed-out signal, not as faults; page errors are the real gate.
- **Fonts.** In a headless run the app's web font may or may not load (aborted font requests), and a fallback font hides overflow that the real font shows. `document.fonts.check('16px X')` returns true when no face of family X exists at all, so it proves nothing. Before measuring layout, wait for `document.fonts.status == 'loaded'` and count the family's entries with `status === 'loaded'` in `[...document.fonts]`.
- **Playwright details.** An `<option>` is never "visible": wait for the `<select>` and use `select_option`. On a drawing canvas (a signature pad), scroll it into view before synthetic strokes, because they land at viewport coordinates. `setPointerCapture` can throw for some pointer sources, so the pad must draw without it.
- **A file the page builds for download.** Wrap `URL.createObjectURL` in the page and read the Blob with `arrayBuffer()`. `Blob.text()` decodes UTF-8 and drops a BOM, so it cannot prove that a CSV meant for Excel starts with one.
<!-- /hosted:strip -->
