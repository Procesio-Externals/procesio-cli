# 09 - Navigation between forms, public URLs, and what the host shell always shows

Verified in a live browser against the deployed runtime, 2026-09-03. This is the chapter to
read before designing a multi-form product (a control panel, a wizard, a "app made of forms").

## 1. A form has no SHORT URL until one is minted - and only the server's tiny URL resolves

A form id alone in the path is not a link: `GET <gateway>/<formId>` is a 404. Two addresses
reach a public form: `<forms host>/forms/<formId>#<workspaceId>` (no record needed, all zeros for
a personal workspace), and the short link, which exists only once a CustomUrl record does. What
then resolves is the **server-minted `tinyUrl`**, not the human slug you supplied.

```
POST /api/CustomUrl/FormTemplate
  {"workspaceId": "...", "entityId": "<formId>", "entityType": 1, "type": 3, "url": "my-slug"}
→ {"id": "...", "url": "my-slug", "tinyUrl": "q0aQ3f_zmC"}
```

`form-create` makes this call itself when the config says `publicUrl: true` (a slug from the
form name) or `publicUrl: "<slug>"`, and reports the link under `validation.after_save`
(`link`, `tiny`, `by_id`, `resolves`). The form's own `CustomUrl` field does nothing: the form
POST and PUT ignore it (measured 2026-11-25).

| tried | result |
|---|---|
| `<host>/q0aQ3f_zmC` (server tinyUrl) | **renders the form** |
| `<host>/my-slug` (your slug) | "Form not found" |
| `<host>/<formId>` | "Form not found" |
| `<host>/forms/<formId>#<workspaceId>` | **renders the form**, with or without a CustomUrl record |

**The forms host answers HTTP 200 for every path**, these included: it is a single-page app,
and the "Form not found" page is drawn by script. A status code from the forms host proves
nothing about a link. The Web API's anonymous resolver does: `GET <web api>/<tinyUrl>` answers
200 with the form (check its `id`), 404 when the token resolves to nothing, 400 for a draft or
disabled form, 401 for a private one. A link by id has no resolver to ask: open it and read the
page.

**Two refusals to expect** (measured 2026-11-25):
- **A personal workspace cannot hold a custom URL.** The create answers 400
  `{"statusCode": 1008, "value": "Not working on workspace."}`, and the designer hides the share
  settings there. The form's public link is `<forms host>/forms/<formId>#00000000-0000-0000-0000-000000000000`.
- **A slug is unique in a workspace.** One another form already uses answers 400 `"Duplicate
  Entry. Please provide unique data."`. Since the link people open is the tinyUrl, the slug only
  matters for the vanity address below; `form-create` retries a slug it made from the name once
  with the form id's first block, and leaves a slug you chose as it is.

The SPA route table has exactly two public shapes:

```
/:entityUrl                                        ← the tinyUrl route
/:masterWorkspaceUrl/:subWorkspaceUrl/:entityUrl   ← vanity, needs BOTH other segments minted
```

Your slug is only ever the **third** segment. The readable 3-segment address therefore needs
`CustomUrl/MasterWorkspace` and `CustomUrl/Workspace` records minted first (bare JSON-string
bodies, reserved words rejected) - an installation-wide act, not a per-form one.

**CustomUrl changes a PATH, never a hostname.** The host is fixed per installation.

**A vanity address names a workspace, so it can serve a different copy of the same form id.**
A form imported or duplicated across workspaces keeps its id ([07](07-DEPLOY-WORKFLOW.md) §5). The
master + workspace segments of `/:master/:workspace/:entity` decide which copy answers, while
`/forms/<id>#<workspaceId>` serves the workspace in the hash. After a deploy to a test workspace,
the vanity address still shows the old form, and it looks exactly like a cache that never expires.
Ask the address itself: `GET <webapi>/<master>/<workspace>/<entity>` answers with the form's
`workspaceId` and `updatedOn`. Verify a deploy on the address people actually open, and when one
form links to another, give the link the same workspace as the form that holds it.

## 2. Navigating from one form to another - the proven recipe

A button can navigate. Use an element-event, never form-level code:

```bash
python scripts/run-tool.py procesio form-set-element-event \
  --id <form> --element <buttonName> --on click --action RUN_JAVASCRIPT --config-file nav.json
```

```json
{"code": "var W = (window.parent && window.parent !== window) ? window.parent : window;\nW.location.assign('https://<forms-host>/<tinyUrl>');"}
```

**Why it is allowed:** the trigger sandbox is a same-origin `srcdoc` iframe carrying **no
`sandbox` attribute**, so assigning `window.parent.location` is permitted.

**The event config is PLAINTEXT** - verified by reading it back from a fresh GET, and again in
the anonymous payload served to any browser. This is a different surface from `Data.code`
(which is AES-encrypted); element-event JS does not depend on the form-code key.

### Adding an event without destroying the one already there

| flag | effect |
|---|---|
| none (append) | adds; existing events survive (`event_count` 1 → 2) |
| `--replace` | **discards ALL events on that trigger**, with a warning that does not block |
| `--replace-action <ACTION>` | swaps that one action in place; others untouched; slot order kept, event id is new |

Never use bare `--replace` on a trigger you did not just create.

`TRIGGER_FORM` is a different mechanism - the assignee / task-dispatch path, executed by the
host app - and is **not** established as browser navigation. Use `RUN_JAVASCRIPT`.

## 3. What the host shell shows no matter what you configure

`hideBranding: true` removes **exactly one thing**: the bottom "Built with PROCESIO" banner
and its click-through. Confirmed against the renderer source and side by side in a browser.

Everything else in the topbar is unconditional: the platform logo linking to the main app, the
form's **name** (not `browserTitle`), a theme toggle, and a hard-coded ` - PROCESIO` suffix on
the tab title. For a **signed-in** visitor it additionally renders `Workspace: <name>` and a
user-avatar menu - platform chrome inside what you may have promised as a plain app.

There is also an anti-hiding guard in the deployed bundle: form-level CSS is scrubbed of the
branding class name before injection. (It uses a string `replace`, so it removes only the
first occurrence - but do not build on that.)

**Consequence for product promises:** "the user never sees the platform" is not achievable
through form configuration on a shared host. It is a property of the installation, not of the
form DTO. Establish which host a customer will be on before promising a white-labelled app.

### Form CSS CAN hide the topbar (measured 2026-10-17)

"Unconditional" above is about configuration: no DTO flag removes the topbar. Form-level CSS
does. On a public form opened anonymously, `.pds-c-topbar { display: none !important; }`
removed it completely (computed `display: none`, nothing left on screen). Only the branding
class is scrubbed from form CSS, and the topbar does not carry it, so the bottom
"Built with PROCESIO" banner is the one piece of host chrome that stays.

Since the form CSS became scoped (v3.0.0, 2026-10), a plain `.pds-c-topbar` rule no longer
reaches the topbar. Put it in an `@import` of a `data:` stylesheet, which is not scoped and
hides the topbar from the first frame ([02](02-CODE-INJECTION.md) §2).

### Drawing a whole web page over a form (measured 2026-10-17)

A form can serve as a website: keep the native controls as an off-screen bridge and draw the
visible page yourself from the form-JS runtime ([02](02-CODE-INJECTION.md) §4).
- Move the form off screen, do not remove it: `.form-builder--form { position: absolute;
  left: -10000px; }`. Its controls must stay registered to carry values to a process.
- **The host page scrolls inside its own container, not the body.** A node appended to
  `document.body` renders below the fold and the screen looks empty. Pin the page over the
  viewport (`position: fixed; top: 0; left: 0; right: 0; bottom: 32px; overflow-y: auto`)
  so it scrolls itself; the 32px leaves the branding banner visible.
- Inter-page links work with context in the query string (`?visitor=…&unit=…`): the target
  form pre-fills the matching controls and its runtime reads them.
- Measured on the public host: the drawn page appeared about 2.2 s after navigation and the
  first process-backed results about 3.1 s after. Show a skeleton, not a blank screen.

## 4. Private forms and anonymous visitors

A private form opened without a session returns 401 and renders a dead end - *"Form not
found - the link may be outdated, the form may have been removed, or you may not have
access."* **There is no sign-in prompt and no redirect to a login.** A runner handed a link
who is not already signed in simply cannot get in from there.

A public form renders immediately with no login, as a bare form card.

Also: opening a **private** form over a tinyUrl calls `setActiveWorkspace(form.workspaceId)` - 
it **switches the signed-in user's active workspace**. Worth knowing before a control panel
links across workspaces.

## 5. Reading and writing field values from event JS

`ProcesioForm.data.fields.<elementName>.value` works for read and write (also `.visible`,
`.required`, `.readonly`); `ProcesioForm.variables.<name>` for form variables. The field key is
the element **name**, lowercased by the runtime.

**The snapshot lags by one interaction.** A field typed into immediately before the click can
read back empty on that click and correct on the next. Do not assume the keystroke preceding a
click is visible to it - and do not conclude "there are no values" from a single probe.

## 6. Which elements have a value at all

Only value-bearing controls get a `value` config, and therefore a `value` attribute in the data
model. A **button** and a **paragraph** correctly have none. The invariant that holds for every
type is the §5 rule: *every data-model attribute id equals the element's config id for that key*.
Asserting "a new element has a `value`" is the wrong check for a button, and will read as a
failure when authoring is correct.

## 7. `Data.events` - the form-level trigger surface (plaintext, and the ONLY on-load hook)

There is a **third** event surface beside element events and the encrypted `Data.code`: a
flat array at `Data.events`, the designer's *onLoad / onBeforeSubmit / onAfterSubmit*. It is
**plaintext**, so it does not depend on the form-code key that `form-set-code` needs.

```json
[{"id": "<guid>", "type": "FORM_LOAD", "action": "RUN_JAVASCRIPT", "config": {"code": "…"}}]
```

Types: `FORM_LOAD`, `FORM_BEFORE_SUBMIT`, `FORM_AFTER_SUBMIT`. Note the shape: a **flat list of
event objects**, NOT the `{debounce, events:[…]}` wrapper an element config uses.

Write it with `form-update --data-file '{"events": […]}'` - the merge replaces arrays wholesale,
and it touches nothing else (`code`, `theme`, `elements` survive). Read it back from a fresh
`form-get`.

**Why it matters: no ordinary control has a load trigger.** Of every element golden, only `chat`
carries `onReadyEvents`. So anything that must happen *before the first click* - greeting the
viewer, hiding a branch, seeding a label - has exactly one place to live, and it is not the
encrypted code blob.

It runs in the **same sandbox** as an element event, so `ProcesioForm` is available.

It fires about a second after the form is drawn (measured: 1.0 s on a live form), so a
load script cannot keep the native form off the screen. See [08](08-PITFALLS.md), *The
native form shows for about a second before any script runs*.

### The viewer's identity, addressable from any trigger

The renderer generates an `instance` node into the data model and fills it from the signed-in
session, so JS can read who is looking:

```js
ProcesioForm.data.instance.currentUser.id     // user id ("" / null when anonymous)
ProcesioForm.data.instance.currentUser.name   // full name
ProcesioForm.data.instance.currentUser.email
```

`instance.submitter` (id / name) and `instance.ID` (the instance id) sit beside it. The attribute
ids are **constants baked into the renderer**, not per-form guids, so the node works on any form.

**This is orientation, never authorization.** Anything a browser can read, a viewer can edit, and
the event config is served to them in plaintext - so an allow-list held in form JS is a UI hint
wearing a lock's clothing. It also puts a roster of real addresses into a document every viewer
can read. Let the platform's permission profile refuse server-side, and use identity to tell a
viewer *which account they are on* before they choose a route.

### The signed-in user from a public form's page runtime (measured 2026-11-23)

`ProcesioForm` lives only in the trigger sandbox ([02](02-CODE-INJECTION.md) §7), so a runtime
installed in the page cannot read `instance.currentUser`. It can ask the API itself:

```js
fetch(webApiBase + '/api/Users/me', { credentials: 'include' })   // no custom header: no preflight
// 200 -> {userId, username, firstName, lastName, email, ...}; 401 when nobody is signed in
```

- The Web-Api answers the forms host with `access-control-allow-origin: https://<forms-host>` and
  `access-control-allow-credentials: true`. The session cookie is `__Host-procesio.access`
  (host-only on the Web-Api host, `SameSite=Lax`, HttpOnly). The forms host and the Web-Api host are
  the same site, so the cookie goes along with a `credentials: 'include'` fetch.
- The host shell makes the same call on every load, so an anonymous visitor always gets one
  `401 /api/users/me` line in the console. That line comes from the platform, not from your code.
  A test that fails on console errors has to filter it out.
- The installer can also copy `ProcesioForm.data.instance.currentUser` from the sandbox onto the
  page window as a fallback (it is filled only when the visitor was signed in at load).
- **Signing in from a public form:** open the app host in a popup (`window.open('https://<app-host>')`),
  then poll `/api/Users/me` every second or two until it answers 200, and close the popup. You cannot
  send the user back to the form after login (see §8), so the popup and the poll stand in for a redirect.
- **Still a claim.** A saved query or a process cannot see who called it, so whatever the page
  sends after this call is only what the browser says. That is fine for convenience features (sign
  in to a game or a personal list without a password). It is not authorization. To make an
  impersonation harder, key the account on a hash of the user id and the email together, and never
  return that key or the raw user id from any query.

### Writing a config other than `value`

`ProcesioForm.data.fields.<name>.<attr> = …` reaches **any exposed config**, not just `value` - 
`label`, `visible`, `readonly`, `required`. That is how a paragraph or a heading gets rewritten at
runtime. Two rules decide the key:

- only configs marked `exposed: true` get a data-model attribute (`style` has none, so it is
  unreachable from JS);
- the attribute name is the **camelCase of the config's designer label**, not its `key` - the
  config `{key: "info-text", label: "Info text"}` is addressed as `.infoText`.

A write that lands on a readonly attribute is not an error: the sandbox logs *"Readonly property
… can not be set!"* and moves on.

Element **functions** are reached the same way and called. The stepper's are
`goToNextStep()` and `goToPreviousStep()` (renamed from `next` / `previous` in v3.0.0,
2026-10, so a script still calling the old names needs updating):
`ProcesioForm.data.fields.<stepperName>.goToNextStep()`.

### Two rules for any form-load script

1. **Wrap the whole body in `try`/`catch`.** An unhandled top-level throw stops the sandbox
   reporting completion, and the trigger is only released after a **60-second** timeout - the
   console says so, but the form has been sitting there the whole time.
2. **Write the static copy so it is already correct, and let the script only improve it.** The
   script is one cached bundle, one renaming, one absent identity away from not running.
   `"Welcome."` → `"Welcome, <name>."` degrades invisibly; `"Welcome, "` does not.

## 8. A public front door with delegated sign-in (the safe way past §4's dead end)

§4's dead end has exactly one fix that keeps every private form private: **one public
signpost form** whose only job is to name the thing and hand sign-in off to PROCESIO.

**Publishing is per-template, not per-workspace.** Flip one form public with
`form-update --id <form> --is-private false`. Proven on a live workspace: with one form
public, an anonymous `GET /api/FormTemplate/{workspaceId}/{id}` returned **200 for that
form and 401 for every other form in the same workspace**, and the workspace's
form-backed data stores stayed **401** (`GET /api/Form/dataStore/{id}/rows` with the
`formTemplateWorkspaceId` header). So making a signpost public does **not** widen the
anonymous surface to the private forms or their stores beside it - the earlier worry that
"publishing any form exposes every store in the workspace" is wrong. Keep the signpost
safe by construction: **no input fields, no backing flow, no data-store binding** - a form
that collects nothing and launches nothing has nothing to leak, whoever opens it.

**Delegated sign-in - never collect the password.** The signpost's primary button
navigates the top window to the platform's own login (`https://<app-host>`, e.g.
`procesio.app`), which signed-out shows the real email + SSO login. That is the whole
"pass the credentials to PROCESIO encrypted" story: the user types them on PROCESIO's own
origin, TLS-encrypted to its auth service, and PROCESIO sets the HTTP-only session cookie.
Do **not** build a login form that collects the password into its own fields, even to
"encrypt and forward" it: (a) it trains users to type their platform password into a
non-login page - the phishing pattern; and (b) it cannot work anyway - event JS runs in a
sandboxed same-origin `srcdoc` iframe and HTTP-only auth cookies are unreadable/unsettable
from page script, so the form could capture the password but never establish the session.

**Two things the login handoff cannot do - design around them, don't fight them:**
- **No return-to-form.** The login UI drops any `redirect_uri` that points at a form (the
  URL reverts to the bare app host); after sign-in the user lands on the dashboard, not
  back on your form. So the round trip is: signpost → login → dashboard → the user opens
  the form link (bookmark). You cannot auto-forward them onto the form after login.
- **No role from the client.** `GET /api/Users/me` returns only `userId / username /
  firstName / lastName / email` (plus `otpEnabled` since v3.0.0, 2026-10) - **no role, no userType, no per-workspace permissions** - 
  and `ProcesioForm.data.instance.currentUser` exposes only id/name/email (empty when
  anonymous). So a form cannot branch "runner vs admin" client-side. Offer both
  destinations as buttons and let the **permission profile refuse server-side** (a runner
  clicking an admin door hits §4's 401); role-based *auto*-routing would need a backing
  flow that reads the permission catalog with a bound credential, which forfeits the
  export/import-clean, credential-free property that makes a pack marketplace-ready.

**Adding the button (`form-add-element`) takes a MINIMAL spec, not a cloned element.**
Pass `{"type":"button","label":"…","name":"…"}` and the tool synthesises the element and
its data-model sub-model. Passing a full element you read back (with a `configs` list, a
dict `onClickEvents`, a `style: []`) throws `'list' object has no attribute 'items'`. To
give the new button its navigation, add it minimal, then set the click JS separately with
`form-set-element-event --on click --action RUN_JAVASCRIPT` (see §2's recipe).

## 9. App tiles (`FormApplication`) - the only tenant-portable navigation

§2's recipe (a button whose JS assigns `location` to `https://forms.procesio.app/<tinyUrl>`) is
correct **inside one installation and nowhere else**. A tinyUrl is minted per workspace, so every
absolute inter-form URL you bake into a form is a pointer at *your* tenant. Export a pack built that
way and every importer's buttons lead back to the author's forms - a broken app, the author's form
and process ids shipped inside a "clean" bundle, and a live cross-tenant redirect the moment the
author publishes any of those forms. Runtime repair is not available either: from a form's origin,
`GET /api/FormTemplate/{ws}/{id}` on a private sibling returns **401**, so a form cannot look its
neighbours up and self-heal.

**Use `FormApplication` instead.** It registers a form as an **app tile** on the workspace dashboard
(the same mechanism the built-in apps use), and it is bound to the form by **`pid` = the form
template id**, never by URL. Ids survive import, so a tile resolves to whichever tenant it is
installed in. This is what makes a multi-form pack portable, and it removes bookmark-passing: a user
signs in, lands on the dashboard, and the apps are there.

```
POST /api/FormApplication
{ "pid": "<form template id>", "name": "…", "description": "…",
  "image": { "url": "", "name": "icon.png", "value": "data:image/png;base64,…", "source": 2 },
  "type": 2, "enabled": true, "isProcesio": false }
```

- **`image.source` is REQUIRED and is the trap.** Omit it and the create fails with HTTP 500
  `Data truncated for column 'ImageSource'` - an error that reads like a length problem and is not.
  `source: 2` goes with a base64 `value`.
- **Tiles are NOT carried by a `.procesio` export.** Verified: a bundle containing forms, flows and
  a store carries no `FormApplications`. They are created at install - one POST per tile, which is
  far cheaper than minting a URL per form *and* hand-editing navigation JS.
- The tile opens the form in a **new tab**, so a scripted click on the dashboard will not move the
  original page.

**What still belongs in a form.** Two navigation targets are tenant-independent and safe to hardcode:
the platform root (`https://<app-host>`, for sign-in or platform admin), and **going back** - use
`W.history.back()` (with the same top-window `W` as §2), never a hardcoded "back to X" URL. Between
tiles for forward navigation and `history.back()` for return, a portable pack needs no per-tenant
URL anywhere. Before shipping, grep the exported forms for `forms.<host>/` and for any
`admin/process/designer/<guid>` deep-link: both should be zero.

## 10. Analytics on a form (GTM / GA4), conversions, and the `?embed` protocol (measured 2026-11-19)

A customer's marketing team will ask for "our GTM container on the forms host" plus "a distinct
thank-you page to count as a conversion". Both are possible per form; neither is an installation
setting.

**What the host allows.** The forms host answers with **no `Content-Security-Policy` and no
`X-Frame-Options`** header (and no CSP `<meta>` in the shell), so a third-party script loads and
the page can be framed. Re-check with `curl -sI https://<forms-host>/` before you promise it: a
later release can add either header. ⚠ Since form-runtime v1.34.0 the stylesheets load through an
inline `onload` (`rel=preload ... onload="this.rel='stylesheet'"`), so a CSP put in front of the
forms host (a customer proxy, an installation's ingress) needs `'unsafe-inline'` in `script-src`
or every form renders unstyled.

**Where the tag goes.** There is no tracking field on the DTO and nothing per installation. Put
the tag snippet in the **form-level JS runtime** ([02](02-CODE-INJECTION.md) §4: installer +
guarded runtime in `window.parent.document`), so it runs on that one form only. Never ask for a tag
in the shared host's `index.html`: it would run on every customer's forms.

**There is no second URL to count.** Steps and post-submit sections are section/visibility swaps
in one SPA route; the URL never changes. Count a conversion as a **`dataLayer` event** pushed when
the success section becomes visible (the runtime's MutationObserver, fire once per page), plus,
if the marketing side wants a "page", a **virtual `page_view`** with a synthetic `page_path`. A real
thank-you form reached by `location.assign` ([§2](#2-navigating-from-one-form-to-another---the-proven-recipe))
also works, but it throws away whatever the success section shows (a request number, a download),
and anything passed to it in the URL lands in the analytics hit.

**A GTM container is arbitrary JavaScript run by a third party** on a page that may collect ID
documents, national ID numbers, bank details and signatures. Before installing one: push
`gtm.allowlist` / `gtm.blocklist` (for example block `html`, `customScripts`, `nonGoogleScripts`)
into `dataLayer` *before* the container loads, never push field values into `dataLayer`, and
prefer a bare GA4 `gtag` (measurement id only) when that is all they need. Analytics cookies on
an EU form need consent: the customer's cookie banner on their own site does not cover the forms
host (another domain), so the form needs Consent Mode with `denied` defaults and its own banner,
or the container must bring a CMP configured for the forms host.

**GA4 cross-domain** still needs the GA4 tag on the forms host (the linker reads `_gl` on
arrival). The linker adds `_gl` to the **query** (keep the default `url_position`; the hash of a
`/forms/<id>#<workspaceId>` address is the workspace and must not be decorated). Verify in a
browser that the form still opens with an extra `?_gl=…` before relying on it.

**The `?embed` protocol (framing the form on the customer's own site).** Shell params: `embed`,
`embedId`, `embedOrigin`, `embedHeader`, `embedTheme`, `embedAutoHeight`. The form posts
`{source: "procesio-form", version: 1, embedId, type, payload}` to its parent, `type` one of
`init` / `ready` / `resize` / `submit` / `error`; the host page may send `set-theme` / `measure`.
`submit` (payload `formInstanceId`, `formTemplateId`, `success`, `messageType`) fires **only on
the platform's native form submit**, and is not posted at all when no parent origin is known
(neither `embedOrigin` nor a referrer). A form that finishes through RUN_PROCESS buttons never
emits it: the form's own runtime must `postMessage` its conversion to the top window, with an
explicit target origin. Embedding keeps third-party tags off the forms host completely (the
customer's existing tags see their own page), at the cost of iframe layout and storage caveats.

## Custom URL edits, dashboard tiles, deep links, anonymous runs (measured 2026-11-29)

- `PUT /api/CustomUrl/FormTemplate` with the record's unchanged `url` answers 400 code 1006 "Duplicate Entry" (the record conflicts with itself). `tinyUrl` is minted by the server and ignored on PUT, so a chosen short link cannot be set. The readable `<forms host>/<master>/<workspace>/<slug>` address (section 1) needs a workspace slug; an empty `GET /api/CustomUrl/Workspace` means the workspace has none, and creating one is a workspace-wide setting.
- `POST /api/FormApplication` (a dashboard tile) answers a bare string, not the record; read it back with `GET /api/FormApplication/all/{pid}`. The card shows the image at 84 x 84 with `object-fit: contain`, then the name, the description, "Open App" (a new tab on `forms/<id>#<workspace>`) and "Edit". Tiles appear only on the dashboard of the workspace that is active in the procesio.app origin. Opening a form's tiny URL switches the forms host's workspace, not the dashboard's.
- A query string on a form's tiny URL survives the redirect and reaches the page script: `?path=/<route>` on an app form and `?t=<token>` on a public form both arrive. Two checks that seemed to show `?path=` dropped were driven from Git Bash, which rewrote `/<route>` into a Windows path before the browser saw it, so the app fell back to its default route. Prefix such commands with `MSYS_NO_PATHCONV=1`, and still open a deep link once in a browser before it goes into an email or a CRM note.
- A public form's RUN_PROCESS runs for an anonymous visitor, on a form that holds no saved query.
- **Deploy scripts for a form with a readable address (measured 2026-11-30).** The link a form save returns is the tiny URL, also when the form has a readable `<forms host>/<master>/<workspace>/<slug>` address. A script that stores "the form's link" from the save answer therefore replaces the readable address with the tiny one, and so does every setting built from it (a link that goes out in emails). Keep the two in separate keys: refresh the tiny one from the save answer, write the readable one only when it is empty, and never rebuild link settings from a save. A code-only mode (build, then `form-set-code`, no form save) leaves the address, the CustomUrl record and the settings untouched: it is the safe way to ship page changes while someone else manages the URLs. The readable address passes a query string through like the tiny URL does (`?t=<token>` and `?path=%2F<route>` both reached the page).
