# 04 - Interaction recipes

Working patterns for the things a professional form actually needs: reading and
writing values, hiding controls, gating navigation, turning static markup into a
control, per-field validation, localized messages, feedback. Every snippet here
runs **inside the runtime payload** described in
[02-CODE-INJECTION.md](02-CODE-INJECTION.md) and assumes its helpers:

```js
var D = document;
function q(s, r) { return (r || D).querySelector(s); }
function all(s, r) { return Array.prototype.slice.call((r || D).querySelectorAll(s)); }
```

---

## 1. Read a field's value

```js
function isFilled(el) {
  if (q('input[type=checkbox], input[type=radio]', el)) {
    return !!q('input:checked', el);
  }
  var f = q('input, textarea, select', el);
  return !!(f && String(f.value || '').trim());
}
```

Checkboxes and radios are checked-state, everything else is `.value`. Always
`.trim()` - a space is not a value.

## 2. Write a value: **click the control, never set the property**

The renderer is Vue-bound. Setting `input.checked = true` or `input.value = 'x'`
behind Vue's back changes what the user sees and **does not update the form's
value** - the field looks filled and submits empty. Click the real control:

```js
function radioFor(kind) {
  var hit = null;
  all('.form-builder--radiobox label').forEach(function (l) {
    if (hit) { return; }
    if (norm(l.textContent).trim() === kind) { hit = l; }
  });
  return hit;
}

var label = radioFor('individual');
if (label) { label.click(); }         // Vue sees this and updates the model
```

For text inputs, if you genuinely must write programmatically, set the value **and**
dispatch the events Vue listens for:

```js
function setText(el, value) {
  var f = q('input, textarea', el);
  if (!f) { return; }
  f.value = value;
  f.dispatchEvent(new Event('input',  { bubbles: true }));
  f.dispatchEvent(new Event('change', { bubbles: true }));
}
```

Prefer to avoid this entirely. If values come from a process, let the event's
`outputMap` write them natively - see [06](06-PROCESS-INTEGRATION.md).

### Clearing a radio group

A radio cannot be un-clicked. Clear the model where it is reachable, then the DOM:

```js
function clearChoice() {
  // the model is reachable only in event JS, as a bare name (02 §7); in a parent-page runtime
  // this branch is skipped and only the DOM part below runs
  var PF = typeof ProcesioForm !== 'undefined' ? ProcesioForm : null;
  if (PF && PF.data && PF.data.fields) {
    var f = PF.data.fields;
    for (var k in f) {
      if (norm(k).indexOf('clienttype') > -1 && f[k]) { f[k].value = ''; }
    }
  }
  CHOICES.forEach(function (c) {
    var l = radioFor(c), i = l && q('input', l);
    if (i && i.checked) { i.checked = false; }
    var dot = l && q('.pds-c-radiobox', l);
    if (dot) { dot.classList.remove('pds-c-radiobox--is-checked'); }
  });
}
```

**Do not re-dispatch `change` here.** On a Vue-bound group that handler reads the
option's value and would simply re-select what you just cleared.

## 3. Hide a control - one class, `display: none`

```css
.ux-gated { display: none !important; }
```

```js
el.classList.toggle('ux-gated', shouldHide);
```

**`display: none`, not `visibility` or `opacity`.** A control you can still reach
with Tab but cannot see is a worse bug than a visible one - it traps keyboard users
in an invisible field. Hide the **whole element wrapper**
(`b.closest('.form-builder--element')`), not just the inner button, so no empty row
is left behind.

## 4. Gate a navigation button on a condition

Hide the button's host rather than disabling it - a disabled control invites
clicking; an absent one reads as "not yet".

```js
function gateNext(ready) {
  var next = q('.ux-nav--next');
  if (!next) { return; }
  var host = next.closest('.form-builder--stepper--buttons--next') || next;
  host.classList.toggle('ux-gated', !ready);
}
```

The `|| next` fallback matters: the host wrapper is not guaranteed to exist in
every renderer version, and falling back to the button itself keeps the behaviour
correct rather than silently doing nothing.

### Gate the form's own tail buttons on the phase

Buttons that belong to a later view (a generated contract, a confirmation screen)
are often visible on a fresh load because the form's own logic only hides them
inside a click handler that has never run. Gate them on an observable phase:

```js
function gateTail() {
  var filling = !!q('.form-builder--stepper');   // stepper on screen = still filling in
  tailButtons().forEach(function (b) {
    var host = b.closest('.form-builder--element') || b;
    host.classList.toggle('ux-gated', filling);
  });
}
```

## 5. Turn static markup into a control (description cards as a selector)

The pattern: the radio group is the *real* control but carries no explanation; the
descriptive cards carry everything and are what people aim at. Make the cards
clickable, hide the radio group, keep the radio as the source of truth.

```js
function wireChoiceCards() {
  choiceCards().forEach(function (card) {
    var kind = choiceKind(card.textContent);

    if (!card.getAttribute('data-ux-choice')) {        // idempotent: wire once
      card.setAttribute('data-ux-choice', kind);
      card.setAttribute('role', 'button');             // it is a control now —
      card.setAttribute('tabindex', '0');              // say so, and be reachable
      card.classList.add('ux-choice');

      var pick = function (e) {
        e.preventDefault();
        if (radioChecked(kind)) { clearChoice(); }     // 2nd click deselects
        else { var l = radioFor(kind); if (l) { l.click(); } }
        schedule();
      };
      card.addEventListener('click', pick);
      card.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { pick(e); }
      });
    }

    var on = radioChecked(kind);                       // state read from the RADIO
    card.classList.toggle('ux-choice--on', on);
    card.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
}
```

Then hide the raw group: `radioHost.classList.add('ux-gated')`.

**The state is always read back from the real control**, never remembered on the
card. That is what keeps the two in sync when the renderer rebuilds the step.

Locating the cards without ids - match on content, and require a discriminator that
separates the descriptive card from the radio label itself:

```js
function choiceCards() {
  return all('.form-builder--column .form-builder--element').filter(function (el) {
    if (q('.form-builder--element', el)) { return false; }     // leaves only
    var t = norm(el.textContent);
    return !!choiceKind(t) && t.indexOf('i am requesting a contract') > -1;
  });
}
```

## 6. Replace button text with an icon

```js
var ARROW = {
  next: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M5 12h14"/><path d="M12 5l7 7-7 7"/></svg>'
};

function decorateNav() {
  var box = q('.form-builder--stepper--buttons');
  if (!box) { return; }
  all('.pds-c-button', box).forEach(function (btn) {
    if (btn.getAttribute('data-ux-nav')) { return; }              // already swapped
    var label = norm(btn.textContent);
    var isPrev = label.indexOf('back') > -1 || btn.classList.contains('pds-c-button--small');
    var isNext = label.indexOf('continue') > -1 ||
                 btn.classList.contains('pds-c-button--solid-primary');
    if (!isPrev && !isNext) { return; }
    var kind = isPrev && !isNext ? 'prev' : 'next';
    var name = kind === 'prev' ? 'Back to the previous step' : 'Continue to the next step';
    btn.setAttribute('data-ux-nav', kind);
    btn.classList.add('ux-nav', 'ux-nav--' + kind);
    btn.setAttribute('title', name);
    btn.setAttribute('aria-label', name);       // the glyph alone is not a name
    btn.innerHTML = ARROW[kind];
  });
}
```

**Identify by text AND by variant class.** Text alone breaks when the form is
retitled or translated; the class alone breaks when two buttons share a variant.
Requiring either, and disambiguating when both match, survives both.

**`aria-label` is not optional here.** Replacing the only text with a glyph removes
the button's accessible name; without the label a screen reader announces "button".

## 7. Per-field validation with your own rules

The platform validates required/format at its level. Add rules that read as
*guidance*, in a different colour from the platform's own error so the two never
compete:

```js
var RULES = {
  cnp:     [/^\d{13}$/,        'The personal number has exactly 13 digits.'],
  ciserie: [/^[A-Za-z]{2}$/,   'The series is exactly 2 letters.'],
  cui:     [/^(RO)?\d{2,10}$/i,'The tax code has 2 to 10 digits, with or without RO.'],
};

function validate(el, key) {
  var rule = RULES[key];
  var f = q('input, textarea', el);
  var v = String((f && f.value) || '').trim();
  var bad = !!(rule && v && !rule[0].test(v));    // empty is NOT invalid — that's "required"
  el.classList.toggle('ux-invalid', bad);

  var msg = q('.ux-rule', el);
  if (bad && !msg) {
    msg = D.createElement('small');
    msg.className = 'ux-rule';
    msg.textContent = rule[1];
    el.appendChild(msg);
  } else if (!bad && msg) {
    msg.parentNode.removeChild(msg);
  }
  return !bad && !!v;                              // "ok" = present AND well-formed
}
```

An empty value is a *required* problem, not a *format* problem - flagging it as
malformed while the user is still typing is hostile. Note the create/remove pair:
the function is idempotent, so it can run on every keystroke.

```css
.ux-invalid .pds-c-input-group--wrapper {
  border-color: #C77700 !important;
  box-shadow: inset 3px 0 0 #C77700 !important;    /* amber: present but malformed */
}
```

### A field that accepts only one format: mask it in the capture phase

A field limited to one shape (a phone number, an IBAN) is easier to keep clean than to reject after the
fact. Rewrite the value on `input`, in the capture phase of the document, with the native setter and NO
new event:

```js
D.addEventListener('input', function (e) {
  var f = field('telefon');
  if (f && e.target === f && !e.isComposing) { applyMask(f); }   // keep the caret by counting digits
}, true);
```

Capture on the document runs before the platform's own listener on the element, and that listener reads
`e.target.value` from the same event, so the platform stores the masked value. Dispatching a second event
would only re-enter the handler. Autofill and composing keyboards skip this path, so also compare value and
mask in the refresh loop and write through the normal setter-plus-event when they differ. Checked live
(2026-11) with real keystrokes: the process received the masked value. A mask is convenience and can be
bypassed from the browser, so the process that writes has to refuse any other shape too.

## 8. Localize the platform's validation copy

The control library emits English. Rewrite the messages in place:

```js
var MSG = [
  [/^\s*this field is required\.?\s*$/i, 'Acest câmp este obligatoriu.'],
  [/^\s*invalid email\.?\s*$/i,          'Adresă de e-mail invalidă.'],
  [/^\s*this field is invalid\.?\s*$/i,  'Valoare invalidă.'],
];

function localize() {
  all('.pds-c-input-group--message--is-error, [class*="message"][class*="error"]')
    .forEach(function (n) {
      var t = n.textContent;
      for (var i = 0; i < MSG.length; i++) {
        if (MSG[i][0].test(t)) { n.textContent = MSG[i][1]; return; }
      }
    });
}
```

**Anchored regexes** (`^…$`), so a message that merely *contains* the English
phrase is not mangled. Rewriting `textContent` (not `innerHTML`) keeps it safe.
This runs inside `refresh()`, so a message re-rendered by the platform is
re-localized on the next pass.

## 9. Per-field helper text

```js
var HINTS = [
  ['personal number', 'Exactly <b>13 digits</b>, as printed on the ID document.'],
  ['e-mail',          'You will receive the <b>confirmation</b> here.'],
];

function addHint(el) {
  if (q('.ux-hint', el)) { return; }              // idempotent
  var lbl = q('.pds-c-input-group--label', el);
  var text = hintFor(lbl ? lbl.textContent : el.textContent);
  if (!text) { return; }
  var s = D.createElement('small');
  s.className = 'ux-hint';
  s.innerHTML = text;                              // your own literals — safe
  el.appendChild(s);
}
```

`innerHTML` is acceptable **only** because the string is your own literal. Never
build one from a field value or a process result.

## 10. Completion feedback

```js
fields().forEach(function (el) { el.classList.toggle('ux-filled', isFilled(el)); });
```

```css
.form-builder--element.ux-filled
  .pds-c-input-group--wrapper:not(.pds-c-input-group--wrapper--is-error) {
  border-color: rgba(64, 153, 32, .45);
  box-shadow: inset 3px 0 0 rgba(64, 153, 32, .5);   /* INSET: cannot overhang a column */
}
```

Use an **inset** shadow. An outer glow overhangs the column boundary and collides
with the neighbouring field on a two-column layout.

## 11. A toast the rest of the form can call

```js
window.UXToast = function (message, kind) {
  var t = D.createElement('div');
  t.className = 'ux-toast' + (kind ? ' ux-toast--' + kind : '');
  t.textContent = message;
  D.body.appendChild(t);
  raf(function () { t.classList.add('ux-toast--in'); });     // next frame: transition runs
  setTimeout(function () {
    t.classList.remove('ux-toast--in');
    setTimeout(function () { if (t.parentNode) { t.parentNode.removeChild(t); } }, 400);
  }, 4200);
};
```

The `raf` before adding the class is what makes the entrance animate: a class set
in the same frame as the insertion produces no transition. Exposing it on `window`
lets per-element event JS ([01](01-ANATOMY.md) §6) call it too.

## 12. Ripple on any button

```js
D.addEventListener('pointerdown', function (e) {
  var btn = e.target && e.target.closest && e.target.closest('.pds-c-button');
  if (!btn) { return; }
  var r = btn.getBoundingClientRect();
  var size = Math.max(r.width, r.height);
  var ink = D.createElement('span');
  ink.className = 'ux-ripple';
  ink.style.width = ink.style.height = size + 'px';
  ink.style.left = (e.clientX - r.left - size / 2) + 'px';
  ink.style.top  = (e.clientY - r.top  - size / 2) + 'px';
  btn.appendChild(ink);
  setTimeout(function () { if (ink.parentNode) { ink.parentNode.removeChild(ink); } }, 620);
}, true);
```

One delegated listener covers every button that will ever exist, including ones the
renderer has not created yet. The button needs `position: relative; overflow: hidden`.

## 13. Drag state on a file dropzone

```js
['dragenter', 'dragover'].forEach(function (t) {
  D.addEventListener(t, function (e) {
    var z = e.target && e.target.closest && e.target.closest('.form-builder--file-upload');
    if (z) { z.classList.add('ux-drag'); }
  }, true);
});

['dragleave', 'drop'].forEach(function (t) {
  D.addEventListener(t, function () {
    all('.form-builder--file-upload.ux-drag').forEach(function (z) {
      z.classList.remove('ux-drag');
    });
  }, true);
});
```

The clear pass sweeps **all** zones rather than the event's target: `dragleave`
fires on children too, and targeted removal leaves zones stuck in the drag state.

## 14. Scroll to the top of the card on a step change

```js
if (active > -1 && active !== lastStep) {
  if (lastStep > -1) {                       // not on first paint
    var card = q('.form-builder--form');
    if (card && card.scrollIntoView) {
      card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }
  lastStep = active;
}
```

Guarding on `lastStep > -1` stops the page from scrolling itself on the initial
render, which reads as the page fighting the user.

## 15. Gate a button whose click runs a chain of events

A button's `onClickEvents` is an ordered chain (e.g. `RUN_JAVASCRIPT` →
`RUN_PROCESS` → `MAP_FORM_DATA` → `RUN_JAVASCRIPT`). A validation placed in the
first `RUN_JAVASCRIPT` **cannot stop the rest of the chain** - a throw or `return`
there ends only that block; the process still launches. Two layers:

1. **Capture-phase guard in the runtime** (form-level JS, injected per §4 of
   `02-CODE-INJECTION.md`): `document.addEventListener('click', fn, true)`, match
   the button by `closest('[id="<button-id>"]')`, and on invalid state call
   `preventDefault()` + `stopImmediatePropagation()` + `stopPropagation()`.
   Document capture runs before the Vue handler on the button, so **no** event of
   the chain fires. Expose the rules as one `check()` on `window`.
2. **Gate inside the chain's last block** (the one that navigates): re-run the same
   `check()` and `throw` before `nextButton.click()`. This is the fallback when the
   runtime did not load; the rules still live in one place.

Same trick for a checkbox that must not be ticked: intercept its click in capture
phase and `preventDefault()`. Do not rely on `input.disabled` alone - a Vue
re-render of the row can reset it. To untick a checkbox programmatically, `click()`
it (setting `.checked = false` does not reach the Vue model).

Checkboxes inside a `dynamic-table-row` repeat the same DOM `id` on every row - 
select them with `querySelectorAll('[id="<id>"]')` and read the row's other
columns from the enclosing row's cells, in `tableColumnsSourceValue` order
(the cell markup is not yet confirmed on a live render - check it before relying
on the column index).

## 16. One click from a JS decision to a no-code reaction: the trigger field

The common wish: a JS validator decides, and on success the no-code layer locks the
step's fields, swaps Validate for Modify, reveals the next step and moves to it, all
from **one** click. The obvious chain (`JS validator` → `MAP_FORM_DATA when
<flag> EQUALS 1`) does not do that. Verified on a live form, three renderer facts
decide the design:

1. **An `input`/`number-input` value reaches the form model 500 ms after the DOM
   write**<!-- hosted:strip --> (`Element.component.vue`, `onInputDebounced`)<!-- /hosted:strip -->. A MAP condition later in
   the same chain reads the value from before the JS ran, so the first click never
   passes. That is why these forms end up with "validate twice, then <!-- hosted:strip -->confirm".
   Since ui-builder 1.45 the runtime<!-- /hosted:strip --><!-- hosted:add confirm". The runtime --> writes pending TYPED values before a chain
   starts, but not between its steps, so a value the chain's own JS writes is still
   late ([08](08-PITFALLS.md), "clicked twice").
2. **A field's own `onInputEvents` chain fires when that value lands**, including
   a value written by JS through the native setter, and its conditions see the
   new value. This is the hand-off point.
3. **While a button's chain runs, the whole form is locked** (every element is
   `disabled`), so JS cannot click another form button mid-chain. The stepper's
   own Next/Previous are not form elements and still work.

The pattern that follows, measured at about 0.8 s from click to the next step:

```
Validate click:  loader.show → validator (writes flag "1"/"0") → request(flag, branch)
request(...):    if flag is "1": remember a pending request, write the clicked
                 button's branch ("person", "company"…) into a hidden text
                 input `step-flow-branch`, then increment a hidden number-input
                 `step-flow-trigger` (native setter + input/change/blur, branch first)
trigger onInput: MAP when <flag step N> EQUALS 1 AND step-flow-branch EQUALS <branch>
                     → lock step N, Validate hidden, Modify shown, step N+1 visible
                 (one MAP per step and branch; only the clicked one matches)
                 → JS advance(): only with a pending request: click Next, reset
                   scroll, hide the loader
Modify click:    MAP (unconditional): unlock step N, flag N = 0, swap the buttons,
                 hide steps N+1…, and reset them (unlock, flags 0, Validate shown)
```

Rules that keep it safe:

- **Only `request()` writes the trigger field.** Do not use the flag fields as
  triggers. A MAP that writes a field fires that field's `onInput` chain
  immediately, with no debounce. The Modify MAP and any reset would then start a
  second chain in parallel, and the two chains' JS blocks share one sandbox iframe.
- **The trigger always changes** (increment it): a flag still at `1` from an
  earlier pass would not change and would not fire anything.
- **`advance()` moves on only with a pending request**, and a watchdog (a few
  seconds) hides the loader if the trigger chain never comes.
- **The button states its branch; never infer it from a Boolean form variable.**
  When a step has variants (person / company, electricity / gas), the Validate
  button that was clicked IS the branch, so it writes it. Measured live, a
  condition on a Boolean form variable is not reliable here:

  | variable holds | `IS_TRUE` | `IS_FALSE` |
  |---|---|---|
  | the text `"false"` / `"False"` (the designer's default) | **passes** | fails |
  | `null` | fails | passes |

  Any non-empty text counts as true. Variables that a render process fills later
  still hold that text until the process result lands, and on a form with two
  variants both "IS_TRUE" branches ran: two lock MAPs fought over which Modify
  button to show, and the wrong one then unlocked the other variant's <!-- hosted:strip -->fields.
  `formlint` (every `form-update` / `form-add-element`) and
  `form-set-element-chains` now warn about this condition.<!-- /hosted:strip --><!-- hosted:add fields. The form write tools warn about this condition. -->
- **Previous needs no handler.** A MAP-set `disabled`/`visible` survives the
  renderer destroying and rebuilding the step, so a step you come back to is still
  locked and still shows Modify. The stepper's own Next stays available there,
  because the following step is visible.
- **A hidden step drops out of the stepper**, and Next exists only while a later
  step is visible. Hiding steps N+1… on Modify therefore removes Next until step
  N is validated again.

Wire the chains with `form-set-element-chains` (a plan of ordered events per
element). It keeps the existing validator blocks by id and builds the MAP blocks
and conditions from element and variable names. Prove the mechanism on a small
public copy of the flow before touching a live form. [07](07-DEPLOY-WORKFLOW.md) §4
has the recipe.

## An interactive map (Leaflet) inside a form page

A slippy map works in a form page that is drawn by injected code (the installer
pattern in 02-CODE-INJECTION). Load the library from a CDN at runtime, the same
way as any other viewer: a `<link>` for `leaflet.css` added to the parent
document's head, then the script through the runtime's script loader. Nothing
needs to ship inside the form's own code, which matters because the code budget
per form is finite.

Rules that each cost a debugging round:

- **Measure the container before every camera move.** The form host shows the
  page only after its own bootstrap, so a map created during build reads its
  container as 0 x 0. Leaflet caches that size, and the first `flyTo` /
  `flyToBounds` computes the zoom from it: the map lands at maximum zoom
  somewhere in the ocean. Call `map.invalidateSize(false)` at the start of every
  programmatic move, retry later if the size is still 0, and keep a
  `ResizeObserver` on the container that calls `invalidateSize`.
- **Listen for `moveend` as well as `zoomend`.** An `invalidateSize` that lands
  during a fly animation can stop it without a `zoomend`, so layers that are
  toggled by zoom never appear. Bind the zoom-dependent logic to
  `'zoomend moveend'` and run it once after the map is built.
- **Do not let the page reset size map tiles.** A rule such as
  `img { max-width: 100% }` scoped to the page root breaks tile layout. Exempt the
  map container: `#root .map img { max-width: none; max-height: none; }`.
- **Contain the map's stacking.** Leaflet panes use z-index 400 and up, and any
  card positioned over the map needs more. Without a stacking context on the map
  section those layers rise above the page's own modals. Give the section
  `position: relative; z-index: 0; isolation: isolate`.
- **The page root is the scroller, so keep wheel zoom off until the map is
  clicked** (`scrollWheelZoom: false`, enabled on the first map click), or
  scrolling the page zooms the map instead. On touch devices, disable one-finger
  dragging and drive the map with buttons, or it traps page scrolling.
- **Keep map objects on the map's own state, not on the data object.** When the
  page renders from a cached copy first and then from fresh data, the fresh object
  replaces the cached one. Markers stored on the old objects (for example
  `amenity.marker`) silently stop updating. Copy the list into the map's own
  state when the map is built.
- **Free satellite tiles without a key:** Esri World Imagery
  (`server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}`)
  plus the `Reference/World_Boundaries_and_Places` overlay for place names. The
  attribution ("Imagery © Esri, Maxar, Earthstar Geographics") must stay visible.
- **Page-specific CSS.** When only one page of a multi-page app uses the map,
  ship its stylesheet with that page alone. Concatenate a per-page CSS file at
  build time instead of growing the shared stylesheet that every page carries.

## Buttons over a select (choice cards) - click the real option

Replacing a short select with a row of buttons is safe only if the select stays the source of
truth, so every MAP and RUN_PROCESS on its `onInputEvents` still fires. Verified on the live
renderer (2026-10-22), from a runtime in the parent page:

- **Open it with `focus()`.** The control is vue-multiselect: `ms.focus({ preventScroll: true })`
  on `.multiselect` adds `.multiselect--active` and draws the `.multiselect__option` nodes (they do
  not exist before the first open). If it does not open, dispatch `mousedown` on
  `.multiselect__select` (the arrow toggles it).
- **Click the option whose text matches**, compared without diacritics or case. The value lands
  in the model, the shown label (`.multiselect__single`) updates, the list closes, and the
  select's own input chain runs exactly as for a mouse click. Retry once or twice; a blur left
  over from an earlier pick can stop the next focus from opening it.
- **Read state back from the select, never from your buttons.** The component root
  (`[id="<id config>"]`, class `form-builder--select`) reflects the model in its `value`
  attribute (the option's value, e.g. `PF`, a JSON-sourced option's `value`), so a refresh pass
  paints the buttons from it.
- **Keep the select rendered.** Clip its `.pds-c-input-group--selector-holder` and label holder
  (1 px, `clip-path: inset(50%)`), never `display: none`, which makes `focus()` a no-op. Set the
  `.multiselect`'s `tabindex` to `-1` so Tab skips the invisible control. Its info-text renders
  as a `.pds-c-message.pds-c-message-info` SIBLING of the root inside the element wrapper; hide
  that too, it repeats what the buttons say.
- **A custom validator's error node still lands on the root** (validators usually append it to
  the element that carries `[id=...]`), so put the buttons BEFORE the root in the wrapper and the
  message stays under them.
- **Tell "locked" from "busy".** While any element's chain runs, the renderer disables every
  control, so a select looks locked during a chain triggered elsewhere. A hidden field that only
  your own code writes (a step-flow trigger, a bridge input) is disabled by nothing else: if it
  is disabled, a chain is running; if it is not and the select is, the step was locked on purpose.
- **Radios:** click the `input[type=radio]` whose value matches; state is the checked input.
- **Serialize picks** (one queue): two dropdowns opened at once steal each other's focus.

Options a process fills (a JSON source) appear only after that process answers; read them from
its `/variables` answer (values in `defaultValue`, matched by variable `name`) or by opening the
list once, and fall back to the native select when a label you expect is not in it.

## A process-drawn chart as the selector for a table's rows

When a process returns a chart of the same rows a table holds (a timeline of offer lines, say),
the chart can BE the selector and the table can leave the screen, without touching what the
processes receive. The table stays the data; the chart only clicks it.

- **Match rows by data, never by order.** The chart sorts its own way. Have one node per row
  that you can read: an SVG `<g><title>…</title>` per row survives the paragraph's DOMPurify and
  carries the row's text. Normalize both sides with the chart node's own reductions (strip a
  leading percentage, collapse spaces, the price's numeric part) and match on period first, then
  reference or price. Take over only if EVERY table row maps to exactly one chart row.
- **Click the real checkbox** (`input.click()`). The selection guard's capture listener (locks,
  currency, totals), the Vue model and the row data the processes read all see a normal click.
  Read checked / locked state back from the inputs and the guard's classes, every pass.
- **Hide the table without `display: none`.** Guards and collectors test
  `offsetParent !== null || offsetWidth > 0`; a `display: none` table makes them see no rows, and
  an empty selection passes. Use `position: absolute` at its static position (parent
  `position: relative`), `opacity: 0`, `pointer-events: none`, `aria-hidden`, `tabindex="-1"` on
  its inputs. Keep it where it was rather than off-screen: a dynamic row with
  `hasVirtualization` may only render what is in view.
- **One-way fallback.** If the match breaks after the takeover (rows not rendered, text that no
  longer matches), give the table back for that data and do not take over again; flipping on
  every pass is worse than the old table.
- **The overlay:** one transparent `<button role="checkbox">` per row over the chart, `top` and
  `height` in percent of the SVG viewBox height (the chart scales with the card). Greying a row
  that cannot be picked any more: a light veil with `backdrop-filter: grayscale(1)`. On a phone
  give the chart and the overlay the same `min-width` and let the chart's box scroll sideways;
  a 1,000-unit chart squeezed to 330 px has rows too small to tap.
- **Mirror the messages.** Errors a guard or validator writes under the table now sit in a hidden
  box: copy their text into the summary under the chart.

## A static location map (Google Maps embed, no key) in paragraph content

For "show where we are" with one pin, an embed is enough. No library is needed.
Verified 2026-10-22:

- **Paragraph HTML cannot carry the `<iframe>`.** The renderer passes paragraph HTML
  through DOMPurify, which drops iframes. Author a placeholder in the paragraph
  (`<div class="x-map" data-map="<query>">` with a plain "open in Google Maps" link
  inside as the fallback) and let the runtime insert the iframe.
- **Keyless URL:** `https://www.google.com/maps?q=<query>&z=16&hl=<lang>&output=embed`.
  It redirects to `/maps/embed?...`, which sends no `X-Frame-Options` and no
  `frame-ancestors`, so it frames fine.<!-- hosted:strip --> The forms host itself sends no CSP.<!-- /hosted:strip -->
- **What the query decides.** A bare street address can come back with no pin at all.
  "<Business name>, <street and number>, <city>" pins the business listing, labelled
  with its name. In a frame about 260px tall Google leaves out the place card, which
  would otherwise show the public rating; taller frames show it.
- **Mount it lazily.** Wait until the placeholder is near the screen, and skip it while
  a loader is measuring network progress. Content inside a closed `<details>` still
  reports client rects in Chrome, so check `el.closest('details:not([open])')`, not
  only `getClientRects()`. Re-check on the `toggle` event (listen in the capture phase,
  because it does not bubble).
- **Fade it in on the iframe's `load` event**, and add the loaded class on a timer as
  well, so a blocked request never leaves a shimmer running forever. The pin sits at the
  frame's centre, so an overlay pulse at `50% 50%` lands on the pin tip.
- **Directions link:** `https://www.google.com/maps/dir/?api=1&destination=<query>`.


## A full canvas app inside a form (game, simulator, visualizer) - verified live 2026-11-19

A self-contained interactive canvas (a real-time loop that reads the keyboard and the mouse) runs
fine on the public forms host from form-level code. The rules that made it work:

- **Mount it in a paragraph, not on `body`.** Author `<div class="x-mount">…</div>` as the
  paragraph's HTML; DOMPurify keeps the class. The runtime finds `.x-mount` and appends its own root
  there, so the app sits inside the form container and the scoped form CSS still reaches it. Fall back
  to a fixed overlay on `body` only if the mount never appears (after a few seconds).
- **Build the DOM once and re-attach the same node.** The renderer can rebuild the paragraph, which
  throws away whatever you put in it. Keep the root element (canvas included) in the parent-page
  runtime and, from a coalesced `MutationObserver`, append that SAME node to the new `.x-mount`.
  The app's state lives in the runtime's closure, so a rebuild costs nothing and resets nothing.
- **Inject the app's own `<style>` into `document.head` from the runtime.** It is not scoped, so it
  styles the root wherever it ends up (including `:fullscreen`). Keep the form CSS for the
  first-frame look (the placeholder and the dark page background via the `data:` `@import`).
- **Take keys from a focusable canvas (`tabIndex = 0`), not from `document`.** Listening on the
  document would swallow keys from every other control on the form. Focus the canvas on click,
  `preventDefault` only the keys the app uses (arrows and Space would otherwise scroll the
  `.form-builder-view--content` scroller), and pause on `blur`. While pointer lock is active,
  read `movementX` from `document` and forward keys from a capture listener.
- **Render at a low fixed internal resolution and let CSS scale it** (`image-rendering:
  pixelated`). Writing pixels into one `ImageData` per frame at a few hundred pixels wide costs a
  few milliseconds; scaling is free on the compositor. Pause the loop when `document.hidden` or when
  the root is detached (`isConnected`), and create the `AudioContext` on the first click (browsers
  refuse it before a user gesture).
- **Size:** a whole React app of 2.1 MB (script plus stylesheet with inlined fonts, carried as
  string literals and injected into the page once) was accepted, served and read back identical
  (2026-11-22); the app drew about 1.15 s after navigation start. Write such a payload
  ASCII-only (JSON escapes): a character outside the Basic Multilingual Plane came back from <!-- hosted:strip -->the
  form-code cipher<!-- /hosted:strip --><!-- hosted:add the stored form code --> as a lone surrogate. About 54 KB of form JavaScript was the earlier proof. Generate
  textures and sprites in code (offscreen canvas, then `getImageData`) instead of embedding images,
  so the whole app stays one file inside `Data.code`.
- **An app that scrolls the document must release `html` and `body` from the host (verified
  2026-11-22).** The forms host pins both to the viewport with
  `html:not([data-procesio-embed]), html:not([data-procesio-embed]) body { position: fixed;
  width: 100vw; height: 100vh; overflow: hidden; background-color: ... }`, a selector that
  outranks the app's plain `body` rule. A page taller than the window then cannot scroll at all,
  and the app's body colour stops at the first screen. Full-page screenshots hide this (they grow
  the window to the content): check `scrollY` after `scrollTo(0, 1e6)` in a normal 900 px window.
  Once the app is mounted, put a class on `<html>` and override with `!important`:
  `position: static; overflow: visible; width: auto; height: 100%` on both, and `background-color:
  transparent` on `html` (so the body background covers the whole canvas again). Give `body` the
  app's own background and text colour WITHOUT `!important`, with a selector just above the host's
  (0,1,2), e.g. `html.<mounted> body:not(div)` (0,1,3): an app theme that paints `body` itself with
  a stronger selector (`:root[data-theme=x] body`, (0,2,1)) must still win. Forcing it with
  `!important` repainted one design's whole page. Do not opt out with `data-procesio-embed`
  instead: that is the host's iframe-embed mode, which brings rules of its own.
- **The host's reboot styles bare elements**, and its stylesheet stays in the page: `li
  { list-style-type: none }` (lists lose their bullets), `ol, ul { padding-left: 2rem }`, `p, h1-h5,
  ul { margin: 0; padding: 0 }`, `ol, ul, dl { margin-top: 0 }`, `blockquote { margin: 0 0 1rem }`,
  plus Bootstrap's reboot for `a`, `button`, `label`, `table`, form fields. Class-based component
  styles win anyway; plain elements (rendered markdown, for one) lose the browser defaults they have
  when the app runs alone, and the page drifts by a few pixels per block. Give them back at a
  specificity just above the host's bare-element rules and below any class:
  `:where(html.<mounted>) li { list-style-type: inherit }` and
  `:where(html.<mounted>) body :is(p, h1, ..., ul, ol, blockquote) { margin: revert; padding: revert }`
  (`revert` = the browser's default).
  <!-- hosted:strip -->
- **Test it in a replica first:** a page with a fake `.form-builder--paragraph`, the installer run
  from a hidden `srcdoc` iframe (the way the renderer runs it), the iframe cloned twice to prove that
  a re-trigger installs nothing twice, and the paragraph's `innerHTML` replaced to prove the
  re-attach. Then open the minted URL headless and check that `.x-mount .<root>` exists.
  <!-- /hosted:strip -->
- **Prefix the app's own selectors with its root id (seen 2026-11-23).** A reset written as
  `#app-root button { background: none }` has specificity (1,0,1). It beats every `.component`
  rule (0,1,0), so styled buttons lose their colours and white-on-white text disappears. Write
  the component rules as `#app-root .component` (a build step can prefix every top-level
  selector that starts with the app's class prefix), or write the reset with `:where()`.

## Drag-and-drop reordering with SortableJS in a React page (measured 2026-11-29)

- Let Sortable move the DOM node, then put the node back in `onEnd` (remove it, then `from.insertBefore(item, from.children[oldIndex])`) and replay the move as a state change. If the node stays where Sortable left it, React and the DOM disagree on the next render.
- Parent rows with children: one Sortable on the `<table>` with `draggable: 'tbody.group'` (each group is a `<tbody>`), and one per `<tbody>` with `draggable: 'tr.child'`. A parent then moves with its children, and a child moves only among its siblings.
- Set `forceFallback: true`. Sortable then works with pointer events instead of HTML5 drag<!-- hosted:strip -->, and a test driver reproduces a drag with stepped mouse moves (`page.mouse.move(x, y, steps=20)` between `down` and `up`). Playwright's `drag_and_drop` did not move a native HTML5 Sortable item<!-- /hosted:strip -->.

## A real-time multiplayer app on saved queries (verified live 2026-11-23)

A two-player turn-based game ran on a public form with no server of its own. The Data Store
held the state, saved form queries<!-- hosted:strip --> ([`../PROCESIO-FORM-QUERIES-NOTES.md`](../PROCESIO-FORM-QUERIES-NOTES.md))<!-- /hosted:strip -->
were the API, and each browser polled. Each query takes about 100 ms. Polling every 350 ms
while waiting for the other side, the opponent saw a move 0.35 to 0.95 s after it was made, and
the player who moved saw it at once (the move is drawn before the write returns). The same shape
fits anything where people take turns: quizzes, votes, approvals done together, board games.

- **Identity is a token, checked in SQL.** <!-- hosted:strip -->A query on a public form runs as the owner and trusts
  nothing it is sent.<!-- /hosted:strip --><!-- hosted:add Any visitor can run a public form's saved query with any values, so the query must check everything itself. --> Keep a sessions table (random token -> user key). Every query starts with
  `SET @me = (SELECT UserKey FROM <sessions> WHERE Token = @token AND ExpiresAt > UTC_TIMESTAMP() LIMIT 1);`
  and every write carries `@me IS NOT NULL AND <@me owns this row>` in its `WHERE`. A user key the
  browser sends is never trusted. Hash passwords in SQL (`SHA2(CONCAT(salt, @pw), 256)`), with the
  browser sending a SHA-256 of the password rather than the password itself.
- **Turn order and races: a version guard in the `WHERE`.** A move is
  `UPDATE ... SET Ply = Ply + 1, ... WHERE Key = @k AND Ply = @ply AND <it is @me's turn>`, followed in
  the same call by the `SELECT` of the row. The browser compares the returned `Ply` with what it
  expected. A stale tab, a double click or a move out of turn changes nothing, and the page redraws
  from the returned row.
- **Side effects that must happen once (scores, ratings): a nonce plus a flag.** The statement that
  ends the game also writes a nonce the browser sent. The scoring statements match on that nonce
  and on `Rated = 0`, and a last statement sets `Rated = 1`. A retry of the same call, or a second
  client ending the game at the same moment, then scores nothing a second time. There are no
  transactions, so each statement has to be safe on its own.
- **Results the server cannot compute: let the other side confirm.** SQL cannot validate a chess
  move. Each client replays the move list with the same rules engine. A result claimed by one side
  becomes final when the other side confirms it, or after a timeout if that side never comes back.
  An illegal move in the list marks the game disputed and unscored.
- **Polling rhythm.** Poll fast only when it is the other side's turn (about 350 ms) and slowly on
  your own turn (1.5 s), in the lobby (2.5 s) and in a hidden tab (4 s or more). Do not poll while a
  write is in flight, or an older snapshot will undo the move just drawn. Redraw only when a
  version column changes.
- **Live updates also need presence.** Update a `LastSeen` column from the poll query at most every
  10 s (`WHERE LastSeen < UTC_TIMESTAMP() - INTERVAL 10 SECOND`) and show anyone seen in the last
  45 s as online.
- **Do not reach for a process here.** A process round trip is about 1 s, and starting one from
  the page needs the hidden-button bridge ([06](06-PROCESS-INTEGRATION.md)). Use a process only for
  what a query cannot do. Mail is the usual case, and there the mail must be built from stored rows
  on the server, never from text the page sends.
