/* =====================================================================================
   PROCESIO form replica - the engine. Draws a form from its own DTO and runs its REAL event
   chains offline, against the local server of `procesio form-replica`. Each rule below was read
   in the platform's own source (ui-builder + form-runtime) or measured on a live form; where the
   replica cannot know, it says so in the log instead of guessing.

   Markup form code reads (FORM-DEV-GUIDE/03, 07 §4, 08): .form-builder--element[data-element-id]
   wrappers, the component root carrying the element's `id` config, .pds-c-input-group labels and
   wrappers, radios with a `modelvalue` attribute and no `value` (`.value` is "on"), the select's
   `value` attribute, the stepper's nav items / container / buttons, a file chip with its delete
   control, a dynamic table nested as live (createElement: not parseable HTML), and
   `_vnode.component.props.modelValue` on each control root.

   Triggers: every element trigger fires through its own `debounce` (the `{debounce, events}`
   config), separately from whatever chain wrote the value; a typed value reaches the model 500 ms
   after the last keystroke, then the input trigger fires with the raw value as `$event`; a click
   first commits the field still being typed in and passes `$event` null; a value written by a MAP,
   a process or a script fires the target's input trigger the same way. A running chain disables
   every control IN PLACE except the stepper's Previous / Next, controls drawn meanwhile included.
   An event that throws ends its chain, as handleTriggerEvents does.

   Stepper (ui-builder Stepper.component.vue): only steps that are shown AND have a shown child
   count; Next / Previous move first and then fire onNextStepEvents / onPreviousStepEvents and
   onStepChangeEvents with the new index as `$event`. There is no required-field check on Next.

   Events: RUN_JAVASCRIPT as form-runtime's Sandbox builds it (one `<script type="module">` in a
   srcdoc iframe: `ProcesioForm` is a module-scope binding, writes are messages to the page, a
   run ends after a quiet 100 ms past its completion message, and a run that never completes holds
   the form for the idle timeout, 60 s by default); MAP_FORM_DATA with the target cast to its type
   (a Boolean config takes "no" / "0" as false); RUN_PROCESS as publish / upload / launch /
   variables, outputs mapped only from a finished run (status 50; a sync launch also with no
   error) and only output variables. Conditions on every event type: OR-separated groups of ANDs,
   a logicOperator joining a condition to the NEXT, nested groups, unconfigured ones skipped,
   values compared as they are (text compares as text).

   Not reproduced: the design system's CSS and component internals (vue-multiselect is a native
   select here), data store events (logged and skipped) and ProcesioDataStore beyond the rows the
   mocks give it, TRIGGER_FORM, signing, chat and approval elements.
   ===================================================================================== */
(function () {
  'use strict';
  var FIELDS = '11223344-5566-7788-99aa-aabbccddeeff';
  var TYPE_DEBOUNCE = 500;
  var VALUE_KEY = { 'file-viewer': 'src' };
  var CONTAINERS = { section: 1, columns: 1, column: 1, tabs: 1, tab: 1, 'side-panel': 1, carousel: 1,
    'carousel-slide': 1, list: 1 };
  var TEXTLIKE = { input: 1, textarea: 1, 'number-input': 1, 'datetime-input': 1 };
  var BOOLEAN_KEYS = { visible: 1, required: 1, readonly: 1, disabled: 1 };
  var OUTPUT = 30;
  var D = document;
  var R = window.__replica = { log: [], ready: false, errors: [] };
  var M, S;

  function log(kind, detail) { R.log.push({ t: Math.round(performance.now()), kind: kind, detail: detail }); }
  function side(x) { return x && typeof x === 'object' && !Array.isArray(x) && 'value' in x ? x.value : x; }
  function lower(x) { return String(x == null ? '' : x).toLowerCase(); }
  function str(x) { return typeof x === 'string' ? x : JSON.stringify(x || ''); }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
  function h(tag, cls, attrs) {
    var n = D.createElement(tag);
    if (cls) { n.className = cls; }
    Object.keys(attrs || {}).forEach(function (k) { if (attrs[k] != null) { n.setAttribute(k, attrs[k]); } });
    return n;
  }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function castBoolean(v) {
    if (typeof v !== 'string') { return !!v; }
    var t = v.toLowerCase().trim();
    if (t === 'true' || t === 'yes' || t === '1') { return true; }
    if (t === 'false' || t === 'no' || t === '0' || t === '') { return false; }
    return !!v;
  }
  // lodash-style camelCase of a config's designer label: the attribute name ProcesioForm uses
  function camel(text) {
    var words = String(text || '').replace(/([a-z0-9])([A-Z])/g, '$1 $2').split(/[^A-Za-z0-9]+/).filter(Boolean);
    return words.map(function (w, i) { w = w.toLowerCase(); return i ? w.charAt(0).toUpperCase() + w.slice(1) : w; }).join('');
  }

  /* ---------------------------------------------------------------- model */
  function cfg(el, key) { return (el.configs || []).filter(function (x) { return x.key === key; })[0] || null; }
  function cval(el, key) { var c = cfg(el, key); return c ? c.value : undefined; }
  function valueKey(el) { return VALUE_KEY[el.type] || 'value'; }
  function visible(el) { var v = cval(el, 'visible'); return !(v === false || v === 'false'); }
  function kids(id) { return S.kids[id || ''] || []; }
  function name(el) { return cval(el, 'name') || cval(el, 'label') || el.id; }

  function parsePath(p) {
    p = side(p);
    if (typeof p !== 'string' || !p) { return null; }
    var s = p.split('.');
    if (s.length === 4 && lower(s[1]) === FIELDS) {
      var el = S.byId[s[2]];
      if (!el) { return { missing: p }; }
      var c = (el.configs || []).filter(function (x) { return lower(x.id) === lower(s[3]); })[0];
      return c ? { el: el, cfg: c } : { missing: p };
    }
    if (S.vars[lower(p)]) { return { variable: S.vars[lower(p)] }; }
    if (s.length >= 2 && S.vars[lower(s[1])]) { return { variable: S.vars[lower(s[1])], attrs: s.slice(2) }; }
    return null;
  }
  function read(p) {
    var r = parsePath(p);
    if (!r) { return side(p); }
    if (r.missing) { log('path-missing', r.missing); return undefined; }
    if (r.variable) {
      var v = S.varValues[lower(r.variable.id)];
      (r.attrs || []).forEach(function (a) { v = v && typeof v === 'object' ? v[a] : undefined; });
      return v;
    }
    return r.cfg.value;
  }
  // a value cast to what its target holds, as castValueToType does for a Boolean
  function castFor(el, c, value) {
    if (BOOLEAN_KEYS[c.key] || typeof c.value === 'boolean' || (el.type === 'checkbox' && c.key === 'value')) {
      return castBoolean(value);
    }
    return value;
  }
  function write(p, value, origin) {
    var r = parsePath(p);
    if (!r || r.missing) { log('write-missing', side(p)); return false; }
    if (r.variable) { S.varValues[lower(r.variable.id)] = value; log('write-var', { name: r.variable.name, value: value, origin: origin }); return true; }
    value = castFor(r.el, r.cfg, value);
    if (same(r.cfg.value, value)) { return false; }
    r.cfg.value = value;
    log('write', { element: name(r.el), key: r.cfg.key, value: value, origin: origin });
    S.dirty = true;
    if (r.cfg.key === valueKey(r.el)) { fire(r.el, 'onInputEvents', value); }   // its own emission
    return true;
  }

  /* ---------------------------------------------------------------- conditions (form-runtime semantics) */
  function configured(c) {
    if (Array.isArray(c.value)) { return c.value.some(configured); }
    return !!(side(c.leftOperator) && c.operator);
  }
  function conditionsMet(conds) {
    var list = (conds || []).filter(configured), groups = [[]];
    list.forEach(function (c, i) {
      groups[groups.length - 1].push(c);
      if (i < list.length - 1 && c.logicOperator === 2) { groups.push([]); }
    });
    return groups.some(function (g) { return g.every(check); });
  }
  function leftIsBoolean(c) {
    var r = parsePath(side(c.leftOperator));
    return !!(r && r.cfg && (BOOLEAN_KEYS[r.cfg.key] || typeof r.cfg.value === 'boolean'));
  }
  function check(c) {
    if (Array.isArray(c.value)) { return conditionsMet(c.value); }
    var left = read(side(c.leftOperator)), right = read(side(c.rightOperator)), aux = read(side(c.auxOperator));
    if (leftIsBoolean(c) && c.rightOperator) { right = castBoolean(right); }
    var ls = str(left), rs = str(right), op = c.operator;
    switch (op) {
      case 'EQUALS': case 'DOES_NOT_EQUAL': {
        var eq = (typeof left === typeof right && typeof left !== 'object') ? left === right : ls === rs;
        return eq === (op === 'EQUALS');
      }
      case 'GREATER_THAN': return left > right;
      case 'GREATER_THAN_OR_EQUAL_TO': return left >= right;
      case 'LESS_THAN': return left < right;
      case 'LESS_THAN_OR_EQUAL_TO': return left <= right;
      case 'BETWEEN': case 'IS_NOT_BETWEEN': {
        var lo = right, hi = aux;
        if (right > aux) { lo = aux; hi = right; }
        return (left >= lo && left <= hi) === (op === 'BETWEEN');
      }
      case 'CONTAINS': case 'DOES_NOT_CONTAIN': return (ls.indexOf(rs) > -1) === (op === 'CONTAINS');
      case 'BELONGS': case 'DOES_NOT_BELONG':
        if (!Array.isArray(right) || !right.length) { return false; }
        return (right.map(str).indexOf(ls) > -1) === (op === 'BELONGS');
      case 'IS_EMPTY': case 'IS_NOT_EMPTY':
        return (left == null || left.length === 0) === (op === 'IS_EMPTY');
      case 'IS_TRUE': case 'IS_FALSE': return !!left === (op === 'IS_TRUE');
      case 'STARTS_WITH': case 'DOES_NOT_START_WITH': return ls.startsWith(rs) === (op === 'STARTS_WITH');
      case 'ENDS_WITH': case 'DOES_NOT_END_WITH': return ls.endsWith(rs) === (op === 'ENDS_WITH');
      case 'REGEX': return new RegExp(rs).test(ls);       // a bad pattern throws and ends the chain, as live
      default: log('unknown-operator', op); return false;
    }
  }
  R.conditionsMet = function (conds) { return conditionsMet(conds); };

  /* ---------------------------------------------------------------- rendering */
  function options(el) {
    var o = cval(el, 'options');
    if (!Array.isArray(o) || !o.length) { o = cval(el, 'sourceValue'); }
    return (Array.isArray(o) ? o : []).map(function (x) {
      return typeof x === 'object' ? { name: x.name != null ? x.name : (x.label != null ? x.label : x.value), value: x.value } : { name: x, value: x };
    });
  }
  function labelText(el) { return (cval(el, 'label') || '') + (cval(el, 'required') === true ? ' *' : ''); }
  function label(el, root) {
    if (cval(el, 'label') == null) { return; }
    var holder = h('div', 'pds-c-input-group--label--holder');
    var l = h('label', 'pds-c-input-group--label');
    l.textContent = labelText(el);
    holder.appendChild(l);
    root.appendChild(holder);
  }
  function standIn(root, el) { root._vnode = { component: { props: { modelValue: cval(el, valueKey(el)) } } }; }
  // what forces a redraw of the component (its option list, its table rows); values patch in place
  function shape(el) {
    var extra = el.type === 'table' ? kids(el.id).map(function (k) { return str(cval(k, 'sourceValue')) + visible(k); }).join('|') : '';
    return str(cval(el, 'sourceValue')) + str(cval(el, 'options')) + str(cval(el, 'columns')) + extra;
  }

  function renderElement(el) {
    var wrap = h('div', 'form-builder--element', { 'data-element-id': el.id });
    var classes = cval(el, 'class');
    (Array.isArray(classes) ? classes : []).forEach(function (c) { wrap.classList.add(c); });
    (cval(el, 'style') || []).forEach(function (p) { if (p && p.enabled) { wrap.style.setProperty(p.cssVariable, p.value); } });
    var t = el.type, domId = cval(el, 'id') || null, root;
    if (t === 'stepper') { root = renderStepper(el); }
    else if (CONTAINERS[t]) {
      root = h('div', 'form-builder--' + t + (t === 'columns' ? ' form-builder--columns' : ''), { id: domId });
      renderChildren(el.id, root);
    } else if (TEXTLIKE[t]) { root = renderInput(el, domId); }
    else if (t === 'select' || t === 'dropdown') { root = renderSelect(el, domId); }
    else if (t === 'radiobox') { root = renderRadios(el, domId); }
    else if (t === 'checkbox') { root = renderCheckbox(el, domId); }
    else if (t === 'button') { root = renderButton(el, domId); }
    else if (t === 'paragraph' || t === 'heading') {
      root = h(t === 'heading' ? 'h2' : 'p', 'form-builder--' + t, { id: domId });
      root.textContent = cval(el, 'label') || cval(el, 'value') || cval(el, 'text') || '';
    } else if (t === 'file-upload') { root = renderFile(el, domId); }
    else if (t === 'table') { root = renderTable(el, domId); }
    else {
      root = h('div', 'form-builder--' + t, { id: domId, 'data-replica-unsupported': t });
      label(el, root);
      renderChildren(el.id, root);
    }
    standIn(root, el);
    root._replicaShape = shape(el);
    wrap.appendChild(root);
    if (S.running) { lockIn(wrap); }               // drawn while a chain runs: locked like the rest
    S.mounted[el.id] = wrap;
    return wrap;
  }
  function renderChildren(parentId, holder) {
    kids(parentId).forEach(function (k) { if (visible(k) && k.type !== 'step') { holder.appendChild(renderElement(k)); } });
  }

  function renderInput(el, domId) {
    var root = h('div', 'pds-c-input-group form-builder--input' + (el.type === 'datetime-input' ? ' form-builder--date-time-input' : ''), { id: domId });
    label(el, root);
    var box = h('div', 'pds-c-input-group--wrapper');
    var input = el.type === 'textarea' ? h('textarea') : h('input', '', { type: 'text' });
    if (el.type === 'number-input') { input.setAttribute('inputmode', 'decimal'); }
    syncInput(el, input);
    input.addEventListener('input', function () { typed(el, input.value); });
    // focus and blur pass a 500 ms debounce of the element (Element.component.vue) before their own
    input.addEventListener('focus', function () { later(el, 'onFocusEvents', null); });
    input.addEventListener('blur', function () { flushTyped(el); later(el, 'onBlurEvents', null); });
    box.appendChild(input);
    root.appendChild(box);
    return root;
  }
  function syncInput(el, input) {
    var v = cval(el, 'value'), text = v == null ? '' : String(v);
    if (input.value !== text && !S.pending[el.id]) { input.value = text; }
    if (el.type === 'datetime-input') { input.setAttribute('modelvalue', text); }
    if (cval(el, 'placeholder') != null) { input.placeholder = cval(el, 'placeholder') || ''; }
    input.readOnly = cval(el, 'readonly') === true;
  }
  function renderSelect(el, domId) {
    var root = h('div', 'pds-c-input-group form-builder--select', { id: domId });
    label(el, root);
    var holder = h('div', 'pds-c-input-group--selector-holder');
    var ms = h('div', 'multiselect', { tabindex: '0' });
    var tags = h('div', 'multiselect__tags');
    tags.appendChild(h('span'));
    var native = h('select', 'replica-native');
    native.appendChild(h('option', '', { value: '' }));
    options(el).forEach(function (o, i) {
      var opt = h('option', '', { value: String(i) });
      opt.textContent = o.name;
      native.appendChild(opt);
    });
    native.addEventListener('change', function () {
      var o = options(el)[+native.value];
      userWrite(el, o ? o.value : '');
    });
    ms.appendChild(tags); ms.appendChild(native); holder.appendChild(ms); root.appendChild(holder);
    syncSelect(el, root);
    return root;
  }
  function syncSelect(el, root) {
    var v = cval(el, 'value'), opts = options(el);
    var i = opts.findIndex(function (o) { return str(o.value) === str(v); });
    root.setAttribute('value', v == null ? '' : str(v));
    var shown = root.querySelector('.multiselect__tags > span');
    shown.className = i > -1 ? 'multiselect__single' : 'multiselect__placeholder';
    shown.textContent = i > -1 ? opts[i].name : (cval(el, 'placeholder') || 'Select');
    var native = root.querySelector('select.replica-native');
    if (native) { native.value = i > -1 ? String(i) : ''; }
  }
  function renderRadios(el, domId) {
    var root = h('div', 'pds-c-input-group form-builder--radiobox', { id: domId });
    label(el, root);
    options(el).forEach(function (o) {
      var l = h('label', 'pds-c-radiobox');
      var input = h('input', '', { type: 'radio', name: el.id, modelvalue: str(o.value) });   // no `value`: .value is "on"
      input.addEventListener('change', function () { userWrite(el, o.value); });
      var t = h('span', 'pds-c-radiobox--label');
      t.textContent = o.name;
      l.appendChild(input); l.appendChild(t); root.appendChild(l);
    });
    syncRadios(el, root);
    return root;
  }
  function syncRadios(el, root) {
    var v = cval(el, 'value');
    Array.prototype.forEach.call(root.querySelectorAll('label.pds-c-radiobox'), function (l) {
      var input = l.querySelector('input');
      var on = v != null && v !== '' && input.getAttribute('modelvalue') === str(v);
      input.checked = on;
      l.classList.toggle('pds-c-radiobox--is-checked', on);
    });
  }
  function renderCheckbox(el, domId) {
    var root = h('div', 'pds-c-input-group form-builder--checkbox', { id: domId });
    var l = h('label', 'pds-c-input-group--label');
    var input = h('input', '', { type: 'checkbox' });
    input.addEventListener('change', function () { userWrite(el, input.checked); });
    var sq = h('span', 'pds-c-input-group--square');
    var t = h('span', 'replica-checkbox-label');
    l.appendChild(input); l.appendChild(sq); l.appendChild(t); root.appendChild(l);
    syncCheckbox(el, root);
    return root;
  }
  function syncCheckbox(el, root) {
    root.querySelector('input').checked = castBoolean(cval(el, 'value'));
    root.querySelector('.replica-checkbox-label').textContent = cval(el, 'label') || '';
  }
  function renderButton(el, domId) {
    var root = h('div', 'form-builder--button', { id: domId });
    var b = h('button', 'pds-c-button pds-c-button--solid-primary', { type: 'button' });
    b.textContent = cval(el, 'label') || cval(el, 'text') || cval(el, 'value') || 'Button';
    b.addEventListener('click', function () {
      flushAll();                                   // a click hands over the field still being typed in
      fire(el, 'onClickEvents', null);
    });
    root.appendChild(b);
    return root;
  }
  function renderFile(el, domId) {
    var root = h('div', 'form-builder--file-upload', { id: domId });
    var modal = h('div', 'pds-c-modal--upload', { id: domId });
    label(el, modal);
    modal.appendChild(fileContent(el));
    root.appendChild(modal);
    return root;
  }
  function fileContent(el) {
    var files = cval(el, 'value');
    files = Array.isArray(files) ? files : (files ? [files] : []);
    var content = h('div', 'pds-c-modal--dialog--content');
    if (files.length) {
      files.forEach(function (f, i) {
        var chip = h('div', 'pds-c-modal--dialog--content--action');
        var first = h('span', 'pds-c-modal--dialog--content--action--first');
        first.textContent = f.name || 'file';
        var del = h('i', 'pds-c-modal--dialog--content--action--actions--icon', { role: 'button', 'aria-label': 'Delete file' });
        del.textContent = 'delete';
        del.addEventListener('click', function () {
          var rest = files.filter(function (_, j) { return j !== i; });
          userWrite(el, rest.length ? rest : null);   // removing a file empties the value, runs the input chain
        });
        chip.appendChild(first); chip.appendChild(del); content.appendChild(chip);
      });
    } else {
      var icon = h('i', 'pds-c-modal--dialog--upload-icon');
      var txt = h('span', 'pds-c-modal--dialog--content--text');
      txt.textContent = 'Drag and drop your input file here or';
      var btn = h('button', 'pds-c-button pds-c-button--small', { type: 'button' });
      btn.textContent = 'Select file';
      var input = h('input', 'replica-file', { type: 'file', hidden: '' });
      btn.addEventListener('click', function () { input.click(); });
      input.addEventListener('change', function () {
        var list = Array.prototype.slice.call(input.files || []).map(function (f) {
          var id = 'f' + Math.random().toString(16).slice(2);
          S.files[id] = f;
          return { id: id, name: f.name, size: f.size, mimeType: f.type || 'application/octet-stream' };
        });
        userWrite(el, list.length ? list : null);
      });
      content.appendChild(icon); content.appendChild(txt); content.appendChild(btn); content.appendChild(input);
    }
    content._replicaFiles = str(files);
    return content;
  }

  // Table + dynamic row, nested as live (FORM-DEV-GUIDE/03)
  function columnsOf(table) {
    var cols = cval(table, 'columns');
    cols = (Array.isArray(cols) ? cols : []).map(function (c) {
      return typeof c === 'object' ? { key: c.key != null ? c.key : (c.name || ''), label: c.label != null ? c.label : (c.name || '') } : { key: c, label: c };
    });
    if (!cols.length || cols[cols.length - 1].key !== '') { cols.push({ key: '', label: '' }); }
    return cols;
  }
  function helperRow(cls, n) {
    var tr = h('tr', 'pds-c-table--row pds-c-table--row--' + cls);
    tr.appendChild(h('td', '', { colspan: String(n) }));
    return tr;
  }
  function headerTable(cols, hidden) {
    var table = h('table', 'pds-c-table' + (hidden ? ' pds-c-table--no-header' : ''));
    var thead = h('thead', 'pds-c-table--header');
    if (hidden) { thead.style.display = 'none'; }
    var tr = h('tr');
    cols.forEach(function (c) { var th = h('th', '', { id: 'th' + c.key }); th.textContent = c.label; tr.appendChild(th); });
    thead.appendChild(tr); table.appendChild(thead);
    return table;
  }
  function renderTable(el, domId) {
    var root = h('div', 'form-builder--table', { id: domId });
    var cont = h('div', 'pds-c-table--container');
    var cols = columnsOf(el);
    var table = headerTable(cols, false);
    var tbody = h('tbody');
    kids(el.id).forEach(function (row) {
      if (!visible(row) || row.type !== 'dynamic-table-row') { return; }
      tbody.appendChild(helperRow('before', cols.length));
      tbody.appendChild(renderDynamicRow(row, cols));
      tbody.appendChild(helperRow('after', cols.length));
    });
    table.appendChild(tbody); cont.appendChild(table); root.appendChild(cont);
    return root;
  }
  function renderDynamicRow(row, cols) {
    var wrap = h('div', 'form-builder--element', { 'data-element-id': row.id });
    var inner = h('div', 'form-builder--table-dynamic-row');
    var items = cval(row, 'sourceValue');
    items = Array.isArray(items) ? items : [];
    var table = headerTable(cols, true);
    var tbody = h('tbody');
    if (!items.length) {
      var empty = h('div', 'pds-c-table--wrapper--empty');
      empty.textContent = 'Row is empty.';
      inner.appendChild(empty);
    }
    items.forEach(function (item, index) {
      tbody.appendChild(helperRow('before', cols.length));
      var holder = h('div', 'form-builder--table-dynamic-row--container--item', { 'data-row-index': String(index) });
      var td = h('td', 'form-builder--table-static-row');
      var outer = h('tr', 'form-builder--table-static-row--container');
      outer.style.display = 'flex';
      var tr = h('tr', 'pds-c-table--row');
      tr.style.display = 'flex';
      cols.forEach(function (c) {
        var cell = h('td', 'pds-c-table--cell');
        var hosted = kids(row.id).filter(function (k) { return visible(k) && (cval(k, 'columnKey') || '') === c.key; });
        if (hosted.length) {
          hosted.forEach(function (k) { cell.appendChild(renderElement(k)); });   // the same id on every row
        } else if (c.key !== '') {
          var block = h('div', 'form-builder--table-cell');
          var mid = h('div');
          var text = h('div', 'form-builder--table-cell--container--text');
          var v = item && typeof item === 'object' ? item[c.key] : '';
          text.textContent = v == null ? '' : (typeof v === 'object' ? JSON.stringify(v) : String(v));
          mid.appendChild(text); block.appendChild(mid); cell.appendChild(block);
        }
        tr.appendChild(cell);
      });
      outer.appendChild(tr); td.appendChild(outer); holder.appendChild(td); tbody.appendChild(holder);
      tbody.appendChild(helperRow('after', cols.length));
    });
    table.appendChild(tbody); inner.appendChild(table); wrap.appendChild(inner);
    S.mounted[row.id] = wrap;
    return wrap;
  }

  /* ---------------------------------------------------------------- stepper */
  function shownChildren(id) { return kids(id).filter(visible); }
  // a step counts only while it is shown AND holds a shown child (filteredChildren)
  function steps(stepper) {
    return kids(stepper.id).filter(function (k) { return k.type === 'step' && visible(k) && shownChildren(k.id).length; });
  }
  function current(stepper) {
    var list = steps(stepper), cur = S.step[stepper.id] || 0;
    if (cur > list.length - 1) { cur = S.step[stepper.id] = Math.max(0, list.length - 1); }
    return cur;
  }
  function stepsSig(el) { return steps(el).map(function (s) { return s.id; }).join(',') + '@' + current(el); }
  function renderNav(el, list, cur) {
    var nav = h('div', 'form-builder--stepper--nav');
    list.forEach(function (s, i) {
      var item = h('div', 'form-builder--stepper--nav--item', { 'data-element-id': s.id, active: i === cur ? 'true' : 'false' });
      var circle = h('span', 'pds-c-step--header--circle' + (i === cur ? ' pds-c-step--header--circle--active' : ''));
      circle.textContent = String(i + 1);
      var t = h('span');
      t.textContent = cval(s, 'label') || cval(s, 'name') || '';
      item.appendChild(circle); item.appendChild(t); nav.appendChild(item);
    });
    return nav;
  }
  function renderStepButtons(el, list, cur) {
    var buttons = h('div', 'form-builder--stepper--buttons');
    if (list.length > 1 && cur > 0) { buttons.appendChild(stepButton('previous', el, -1)); }
    if (list.length > 1 && cur < list.length - 1) { buttons.appendChild(stepButton('next', el, 1)); }
    return buttons;
  }
  function renderStepper(el) {
    var root = h('div', 'form-builder--stepper', { id: cval(el, 'id') || null });
    var list = steps(el), cur = current(el);
    var container = h('div', 'form-builder--stepper--container');
    if (list[cur]) {
      var stepWrap = h('div', 'form-builder--element', { 'data-element-id': list[cur].id });
      renderChildren(list[cur].id, stepWrap);
      container.appendChild(stepWrap);
      S.mounted[list[cur].id] = stepWrap;
    }
    if (list.length) { root.appendChild(renderNav(el, list, cur)); }
    root.appendChild(container);
    root.appendChild(renderStepButtons(el, list, cur));
    root._stepsSig = stepsSig(el);
    return root;
  }
  function patchStepper(el, root) {
    var list = steps(el), cur = current(el);
    var holder = list[cur] && S.mounted[list[cur].id];
    if (root._stepsSig !== stepsSig(el) || !holder || !holder.isConnected) {
      remount(el);                                  // the step set or the active step changed
      return;
    }
    patch(list[cur].id, holder);
  }
  function stepButton(kind, stepper, dir) {
    var host = h('div', 'form-builder--stepper--buttons--' + kind);
    var b = h('button', 'pds-c-button pds-c-button--solid-primary', { type: 'button' });
    b.textContent = cval(stepper, kind === 'next' ? 'next' : 'previous') || (kind === 'next' ? 'Next' : 'Previous');
    b.addEventListener('click', function () { move(stepper, dir); });
    host.appendChild(b); host.appendChild(h('div', 'pds-c-button--dropdown'));
    return host;
  }
  // stepForward / stepBack: move, then the next / previous trigger and the step-change trigger fire
  // with the new index; nothing checks required fields
  function move(stepper, dir) {
    var list = steps(stepper), cur = current(stepper), next = cur + dir;
    if (next < 0 || next > list.length - 1) { return; }
    S.step[stepper.id] = next;
    log('step', { from: name(list[cur]), to: name(list[next]) });
    var c = cfg(stepper, 'activeStepIndex');
    if (c) { c.value = next; }
    remount(stepper);
    fire(stepper, dir > 0 ? 'onNextStepEvents' : 'onPreviousStepEvents', next);
    fire(stepper, 'onStepChangeEvents', next);
  }

  /* ---------------------------------------------------------------- patching (never a rebuild between events) */
  function remount(el) {
    var old = S.mounted[el.id];
    if (!old || !old.parentNode) { return; }
    old.parentNode.replaceChild(renderElement(el), old);
  }
  function refresh() {
    if (!S.dirty) { return; }
    S.dirty = false;
    patch('', S.body);
  }
  function patch(parentId, holder) {
    var ref = null;
    kids(parentId).slice().reverse().forEach(function (k) {
      if (k.type === 'step') { return; }
      var node = S.mounted[k.id], want = visible(k);
      if (want && (!node || !node.isConnected || node.parentNode !== holder)) {
        node = renderElement(k);                      // shown again: recreated, as v-if does
        holder.insertBefore(node, ref);
      } else if (!want && node && node.parentNode === holder) {
        node.remove(); delete S.mounted[k.id];
        node = null;
      } else if (node) {
        update(k, node);
      }
      if (node && node.parentNode === holder) { ref = node; }
    });
  }
  function update(el, wrap) {
    var root = wrap.firstChild;
    if (!root) { return; }
    if (el.type === 'stepper') { patchStepper(el, root); return; }
    if (CONTAINERS[el.type] || root.hasAttribute('data-replica-unsupported')) { patch(el.id, root); return; }
    if (root._replicaShape !== shape(el)) { remount(el); return; }   // a new option list or rows
    var l = root.querySelector(':scope > .pds-c-input-group--label--holder > .pds-c-input-group--label');
    if (l && l.textContent !== labelText(el)) { l.textContent = labelText(el); }
    if (TEXTLIKE[el.type]) { syncInput(el, root.querySelector('input, textarea')); }
    else if (el.type === 'select' || el.type === 'dropdown') { syncSelect(el, root); }
    else if (el.type === 'radiobox') { syncRadios(el, root); }
    else if (el.type === 'checkbox') { syncCheckbox(el, root); }
    else if (el.type === 'file-upload') {
      var content = root.querySelector('.pds-c-modal--dialog--content');
      var files = cval(el, 'value');
      files = Array.isArray(files) ? files : (files ? [files] : []);
      if (content && content._replicaFiles !== str(files)) { content.parentNode.replaceChild(fileContent(el), content); }
    } else if (el.type === 'button') {
      var b = root.querySelector('button');
      var t = cval(el, 'label') || cval(el, 'text') || cval(el, 'value') || 'Button';
      if (b && b.textContent !== t) { b.textContent = t; }
    } else if (el.type === 'paragraph' || el.type === 'heading') {
      var text = cval(el, 'label') || cval(el, 'value') || cval(el, 'text') || '';
      if (root.textContent !== text) { root.textContent = text; }
    }
    standIn(root, el);
  }

  /* ---------------------------------------------------------------- triggers */
  function eventsOf(el, key) {
    var v = cval(el, key);
    if (v && Array.isArray(v.events)) { return v.events; }
    return Array.isArray(v) ? v : [];
  }
  function debounceOf(el, key) { var v = cval(el, key); return v && !isNaN(+v.debounce) ? +v.debounce : 0; }
  // one trigger fire: debounced by its own setting, then its chain, as a separate emission
  function fire(el, key, $event) {
    var events = eventsOf(el, key);
    if (!events.length) { return; }
    var slot = el.id + ':' + key;
    clearTimeout(S.debounced[slot]);
    S.inflight++;
    var t = setTimeout(function () {
      delete S.debounced[slot];
      runChain(events, { $event: $event }, name(el) + ' ' + key).finally(function () { S.inflight--; });
    }, debounceOf(el, key));
    if (S.debounced[slot]) { S.inflight--; }
    S.debounced[slot] = t;
  }
  function later(el, key, $event) {
    var slot = el.id + ':' + key + ':element';
    if (S.debounced[slot]) { clearTimeout(S.debounced[slot]); S.inflight--; }
    S.inflight++;
    S.debounced[slot] = setTimeout(function () { delete S.debounced[slot]; S.inflight--; fire(el, key, $event); }, TYPE_DEBOUNCE);
  }
  function typed(el, text) {
    clearTimeout(S.pending[el.id]);
    S.pending[el.id] = setTimeout(function () { delete S.pending[el.id]; commit(el, text); }, TYPE_DEBOUNCE);
  }
  function flushTyped(el) {
    if (S.pending[el.id]) {
      clearTimeout(S.pending[el.id]); delete S.pending[el.id];
      var input = S.mounted[el.id] && S.mounted[el.id].querySelector('input, textarea');
      if (input) { commit(el, input.value); }
    }
  }
  function flushAll() { Object.keys(S.pending).forEach(function (id) { flushTyped(S.byId[id]); }); }
  function commit(el, text) {
    var c = cfg(el, valueKey(el));
    if (!c) { return; }
    if (el.type === 'number-input') {
      var t = String(text).trim().replace(',', '.');
      if (t !== '' && !/^-?\d+(\.\d+)?$/.test(t)) { log('number-refused', text); return; }
      text = t;
    }
    if (same(c.value, text)) { return; }
    c.value = text;
    log('write', { element: name(el), key: c.key, value: text, origin: 'user' });
    var root = S.mounted[el.id] && S.mounted[el.id].firstChild;
    if (root) { standIn(root, el); }
    fire(el, 'onInputEvents', text);
  }
  function userWrite(el, value) {
    var c = cfg(el, valueKey(el));
    if (!c) { return; }
    c.value = value;
    log('write', { element: name(el), key: c.key, value: value, origin: 'user' });
    S.dirty = true;
    refresh();
    fire(el, 'onInputEvents', value);
  }
  R.settle = settle;
  async function settle() {
    flushAll();
    var quiet = 0;
    while (quiet < 3) {                             // three quiet rounds: nothing pending, running or queued
      await sleep(30);
      quiet = (S.running || S.inflight || Object.keys(S.pending).length) ? 0 : quiet + 1;
    }
  }

  /* ---------------------------------------------------------------- chains */
  function controls(root) { return root.querySelectorAll('input, textarea, select, button'); }
  function lockIn(root) {
    Array.prototype.forEach.call(controls(root), function (c) {
      if (c.closest('.form-builder--stepper--buttons')) { return; }
      if (!c.hasAttribute('data-replica-locked')) { c.setAttribute('data-replica-locked', c.disabled ? '1' : '0'); }
      c.disabled = true;
    });
  }
  function lock(on) {
    if (on) { lockIn(S.body); return; }
    Array.prototype.forEach.call(S.body.querySelectorAll('[data-replica-locked]'), function (c) {
      c.disabled = c.getAttribute('data-replica-locked') === '1';
      c.removeAttribute('data-replica-locked');
    });
  }
  async function runChain(events, data, label) {
    if (!events || !events.length) { return; }
    S.running++;
    lock(true);
    log('chain', label);
    try {
      for (var i = 0; i < events.length; i++) {
        var ev = events[i], c = ev.config || {};
        if (Array.isArray(c.conditions) && c.conditions.length && !conditionsMet(c.conditions)) {
          log('skip', { chain: label, action: ev.action });
          continue;
        }
        await runEvent(ev, data);
        refresh();
      }
    } catch (e) {
      // an event that fails ends its chain (handleTriggerEvents), the events after it do not run
      R.errors.push(String(e && e.message || e));
      log('chain-failed', { chain: label, error: String(e && e.message || e) });
    } finally {
      refresh();
      S.running--;
      if (!S.running) { lock(false); }
    }
  }
  async function runEvent(ev, data) {
    var c = ev.config || {};
    log('event', ev.action);
    if (ev.action === 'RUN_JAVASCRIPT') { return runJs(c.code || '', data); }
    if (ev.action === 'MAP_FORM_DATA') {
      (c.mapping || []).forEach(function (row) { write(row.left, read(row.right), 'map'); });
      return;
    }
    if (ev.action === 'RUN_PROCESS') { return runProcess(c); }
    log('unsupported-event', { action: ev.action });
    await fetch('/api/replica/unsupported', { method: 'POST', body: JSON.stringify({ action: ev.action, config: c }) });
  }

  /* -- RUN_JAVASCRIPT: form-runtime's Sandbox, one module script in a srcdoc iframe */
  function fieldsModel() {
    var f = {};
    S.elements.forEach(function (el) {
      var n = cval(el, 'name');
      if (!n) { return; }
      var item = { __id: el.id, __type: el.type, __fns: [] };
      (el.configs || []).forEach(function (c) {
        if (!c.exposed) { return; }
        if (c.type === 'function') { item.__fns.push(c.key); return; }   // goToNextStep(), goToNextSlide()...
        var attr = c.key === valueKey(el) ? 'value' : camel(c.label || c.key);
        if (attr) { item[attr] = c.key === 'visible' ? visible(el) : c.value; }
      });
      if (!('value' in item) && cfg(el, valueKey(el))) { item.value = cval(el, valueKey(el)); }
      f[lower(n)] = item;
    });
    return f;
  }
  function variablesModel() {
    var v = {};
    S.variableList.forEach(function (x) { v[x.name] = S.varValues[lower(x.id)]; });
    return v;
  }
  function inline(x) {
    return JSON.stringify(x === undefined ? null : x).replace(/</g, '\\u003c').replace(/>/g, '\\u003e')
      .replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029');
  }
  // deserializeVariables: one pass for `deserialze(<form variable>)` (after start, `;`, spaces or a
  // newline; quotes in the name stripped; anything else left as written) and `$event`
  function deserialize(code, event) {
    return String(code || '').replace(/(^|;?[ ]+|\r?\n)deserialze[(]([^()]*)[)]|\$event/gm, function (m, prefix, n) {
      if (n === undefined) { return inline(event); }
      var v = S.variableList.filter(function (x) { return x.name === n.replace(/"/g, ''); })[0];
      if (!v) { return m; }
      var value = S.varValues[lower(v.id)];
      if (typeof value === 'string') { try { return prefix + inline(JSON.parse(value)); } catch (e) { return prefix + inline(value); } }
      return prefix + inline(value);
    });
  }
  var sandboxSeq = 0;
  function prelude(id) {
    return [
      'const __sid = ' + inline(id) + ';',
      'const __post = (type, args) => window.parent.postMessage({ sandboxId: __sid, type: type, args: args }, "*");',
      'const __field = (name, item) => { const o = {};',
      '  Object.keys(item).forEach((k) => { if (k.startsWith("__")) { return; } let v = item[k];',
      '    Object.defineProperty(o, k, { enumerable: true, get() { return v; },',
      '      set(x) { v = x; __post("SET_VARIABLE_VALUE", { field: name, attr: k, value: x }); } }); });',
      '  (item.__fns || []).forEach((fn) => { o[fn] = (...args) => __post("CALL_ELEMENT_FUNCTION", { field: name, fn: fn, args: args }); });',
      '  return o; };',
      'const __fields = {}; const __f = ' + inline(fieldsModel()) + ';',
      'Object.keys(__f).forEach((n) => { __fields[n] = __field(n, __f[n]); });',
      'const __vars = {}; const __v = ' + inline(variablesModel()) + ';',
      'Object.keys(__v).forEach((n) => { let v = __v[n]; Object.defineProperty(__vars, n, { enumerable: true,',
      '  get() { return v; }, set(x) { v = x; __post("SET_FORM_VARIABLE", { name: n, value: x }); } }); });',
      'const ProcesioForm = { data: { fields: __fields, instance: ' + inline(M.instance || {}) + ' }, variables: __vars };',
      'const __rows = ' + inline(M.datastore || {}) + ';',
      'const __ds = (op, args) => { __post("DATA_STORE", { op: op, args: args });',
      '  if (op === "READ") { return Promise.resolve(__rows[args.name] || []); }',
      '  if (op === "COUNT") { return Promise.resolve((__rows[args.name] || []).length); }',
      '  if (op === "COLUMNS") { const r = (__rows[args.name] || [])[0]; return Promise.resolve(r ? Object.keys(r) : []); }',
      '  return Promise.resolve(true); };',
      'const ProcesioDataStore = { get: (name, options) => __ds("READ", { name, options }), getColumns: (name) => __ds("COLUMNS", { name }),',
      '  getCount: (name, options) => __ds("COUNT", { name, options }), add: (name, row) => __ds("ADD", { name, row }),',
      '  update: (name, keys, values) => __ds("UPDATE", { name, keys, values }), delete: (name, keys) => __ds("DELETE", { name, keys }) };'
    ].join('\n');
  }
  function runJs(code, data) {
    return new Promise(function (resolve) {
      var id = 'replica-' + (++sandboxSeq), done = false, quiet = null, idle = null;
      var idleMs = +M.sandboxIdleMs || 60000;
      var frame = h('iframe', '', { 'data-replica-sandbox': id, 'aria-hidden': 'true', title: 'Form script sandbox' });
      frame.style.display = 'none';
      var text = deserialize(code, (data && data.$event !== undefined) ? data.$event : null);
      function finish() {
        if (done) { return; }
        done = true;
        window.removeEventListener('message', onMessage);
        clearTimeout(idle); clearTimeout(quiet);
        frame.remove();
        resolve();
      }
      function stillAlive() {
        clearTimeout(idle);
        idle = setTimeout(function () {                // no message for the idle time: the run is over
          R.errors.push('the script sent nothing for ' + idleMs + ' ms (a syntax error, a thrown error or a long await)');
          log('js-idle', { ms: idleMs }); finish();
        }, idleMs);
      }
      function onMessage(e) {
        var m = e.data;
        if (!m || m.sandboxId !== id) { return; }
        stillAlive();
        if (m.type === 'SET_VARIABLE_VALUE') { setField(m.args.field, m.args.attr, m.args.value); }
        else if (m.type === 'SET_FORM_VARIABLE') { setVariable(m.args.name, m.args.value); }
        else if (m.type === 'CALL_ELEMENT_FUNCTION') { callFunction(m.args.field, m.args.fn); }
        else if (m.type === 'DATA_STORE') { log('data-store', m.args); }
        else if (m.type === 'SCRIPT_ERROR') { R.errors.push(m.args.message); log('js-error', m.args.message); return; }
        if (m.type === 'SCRIPT_EXECUTED' || quiet) {
          clearTimeout(quiet);
          quiet = setTimeout(finish, 100);             // a quiet 100 ms after completion ends the run
        }
      }
      window.addEventListener('message', onMessage);
      stillAlive();
      frame.setAttribute('srcdoc', '<html><head><script>window.addEventListener("error", function (e) {' +
        ' window.parent.postMessage({ sandboxId: ' + inline(id) + ', type: "SCRIPT_ERROR", args: { message: String(e.message) } }, "*"); });' +
        '<\/script></head><body><script type="module">\n' + prelude(id) + '\n' + text.replace(/<\/script/gi, '<\\/script') +
        '\nsetTimeout(() => __post("SCRIPT_EXECUTED", {}), 0);\n<\/script></body></html>');
      D.body.appendChild(frame);
    });
  }
  function byName(field) { return S.elements.filter(function (e) { return lower(cval(e, 'name')) === lower(field); })[0]; }
  function setField(field, attr, value) {
    var el = byName(field);
    if (!el) { log('write-missing', field); return; }
    var c = attr === 'value' ? cfg(el, valueKey(el))
      : (el.configs || []).filter(function (x) { return x.exposed && camel(x.label || x.key) === attr; })[0];
    if (!c) { log('write-missing', field + '.' + attr); return; }
    write(S.rootId + '.' + FIELDS + '.' + el.id + '.' + c.id, value, 'script');
    refresh();
  }
  function setVariable(n, value) {
    var v = S.variableList.filter(function (x) { return x.name === n; })[0];
    if (v) { S.varValues[lower(v.id)] = value; log('write-var', { name: n, value: value, origin: 'script' }); }
  }
  function callFunction(field, fn) {
    var el = byName(field);
    if (el && el.type === 'stepper' && (fn === 'goToNextStep' || fn === 'goToPreviousStep')) {
      move(el, fn === 'goToNextStep' ? 1 : -1);    // at once, as stepForward does
    } else { log('unknown-function', field + '.' + fn); }
  }

  /* -- RUN_PROCESS: publish -> upload -> launch -> variables, with form-runtime's output rules */
  async function call(method, url, body, headers) {
    var r = await fetch(url, { method: method, headers: Object.assign(body instanceof FormData ? {} : { 'Content-Type': 'application/json' }, headers || {}),
      body: body == null ? null : (body instanceof FormData ? body : JSON.stringify(body)) });
    var content = await r.json().catch(function () { return null; });
    return { ok: r.ok, status: r.status, content: content };
  }
  async function runProcess(c) {
    var pid = c.processId, P = M.processes[lower(pid)] || { variables: [] };
    var input = [], uploads = [];
    (c.inputMap || []).forEach(function (row) {
      var vid = side(row.left);
      if (!vid) { return; }
      var value = read(row.right);
      if (Array.isArray(value) && value.length && value[0] && value[0].mimeType !== undefined) {
        value.forEach(function (f) { uploads.push({ variable: vid, file: f }); });
        value = value.map(function (f) { return { path: '', size: f.size, mimeType: f.mimeType, name: f.name, id: f.id, hash: '' }; });
      }
      input.push({ id: vid, value: value });
    });
    var form = S.form.id;
    var pub = await call('POST', '/api/FormProcess/' + form + '/' + pid + '/publish', input);
    var runId = pub.content && pub.content.id;
    if (!runId) { log('process-not-started', { process: P.title || pid }); return; }   // nothing launched
    var publishVars = (pub.content && pub.content.variables) || [];
    for (var i = 0; i < uploads.length; i++) {
      var u = uploads[i], fd = new FormData(), real = S.files[u.file.id];
      var pv = publishVars.filter(function (v) { return lower(v.id) === lower(u.variable); })[0];
      fd.append('package', real || new Blob([''], { type: u.file.mimeType }), u.file.name);
      await call('POST', '/api/FormProcess/' + form + '/' + runId + '/upload', fd,
        { flowTemplateId: pid, variableName: pv ? pv.name : u.variable, fileId: u.file.id });
    }
    var sync = !!c.syncRun;
    var la = await call('POST', '/api/FormProcess/' + form + '/' + runId + '/launch?runSynchronous=' + sync + '&secondsTimeOut=60',
      { connectionId: null, flowTemplateId: pid });
    if (!la.ok || !la.content) { log('process-no-answer', { process: P.title || pid, status: la.status }); return; }
    var inst = la.content.instanceId || runId, outputs = {};
    var byName = function (n) { return publishVars.filter(function (v) { return v.name === n; })[0]; };
    if (sync && la.content.variable) {
      var published = !(la.content.error || []).length || la.content.status === 50;
      if (published) { Object.keys(la.content.variable).forEach(function (n) { var v = byName(n); if (v) { outputs[lower(v.id)] = la.content.variable[n]; } }); }
      else { log('process-failed', { process: P.title || pid, status: la.content.status }); }
    } else {
      var res, t0 = Date.now();
      do {
        if (!sync) { await sleep(250); }
        res = await call('GET', '/api/FormProcess/' + form + '/' + pid + '/' + inst + '/variables');
      } while (!sync && res.content && res.content.status !== 50 && res.content.status !== 40 && Date.now() - t0 < 60000);
      var content = res.content || {};
      if (content.status !== 50) { log('process-failed', { process: P.title || pid, status: content.status }); return; }
      (content.variables || []).filter(function (v) { return v.type === OUTPUT; })
        .forEach(function (v) { if (byName(v.name)) { outputs[lower(byName(v.name).id)] = v.defaultValue; } });
    }
    (c.outputMap || []).forEach(function (row) {
      var left = String(side(row.left) || '').split('.'), vid = lower(left[0]);
      if (!(vid in outputs)) { return; }
      var value = outputs[vid];
      left.slice(1).forEach(function (a) { value = value && typeof value === 'object' ? value[a] : undefined; });
      write(row.right, value, 'process');
    });
  }

  /* ---------------------------------------------------------------- boot */
  function boot(model) {
    M = model;
    S = { byId: {}, kids: {}, mounted: {}, step: {}, pending: {}, debounced: {}, running: 0, inflight: 0,
          dirty: false, files: {}, vars: {}, varValues: {}, variableList: [], elements: model.elements,
          form: model.form, rootId: model.form.rootId };
    model.elements.forEach(function (el) {
      S.byId[el.id] = el;
      (S.kids[el.parentId || ''] = S.kids[el.parentId || ''] || []).push(el);
      if (el.type === 'stepper') { S.step[el.id] = +cval(el, 'activeStepIndex') || 0; }
    });
    (model.variables || []).forEach(function (v) {
      if (!v.id || v.name === 'form') { return; }
      S.vars[lower(v.id)] = v; S.variableList.push(v); S.varValues[lower(v.id)] = v.defaultValue;
    });
    var card = h('div', 'form-builder--form', { 'data-form-css-scope': 'replica' });
    var body = h('div', 'form-builder--form-body');
    card.appendChild(body);
    D.getElementById('app').appendChild(card);
    S.body = body;
    renderChildren('', body);
    R.model = function () { return { elements: S.elements, variables: variablesModel(), fields: fieldsModel(), step: S.step }; };
    R.value = function (ref) { var el = S.byId[ref] || S.elements.filter(function (e) { return cval(e, 'name') === ref; })[0]; return el ? cval(el, valueKey(el)) : undefined; };
    R.run = function (events, $event, label) { return runChain(events, { $event: $event === undefined ? null : $event }, label || 'test'); };
    (async function () {
      if (model.code && model.code.js) { await runChain([{ action: 'RUN_JAVASCRIPT', config: { code: model.code.js } }], null, 'form code'); }
      await runChain((model.events || []).filter(function (e) { return e.type === 'FORM_LOAD'; }), null, 'FORM_LOAD');
      await settle();
      R.ready = true;
      log('ready');
    })();
  }
  fetch('/model.json').then(function (r) { return r.json(); }).then(boot, function (e) { R.errors.push(String(e)); });
})();
