"""Form template builder — PURE config -> FormTemplateDto.

A form's layout lives in `Data.elements` (plaintext control tree). PROVEN LIVE
(2026-06-24): the runtime renders from `elements` — the encrypted `Data.code`
blob is NOT required (a form with code="" and modified elements rendered the
modified elements). So forms are fully buildable server-side.

Approach (template-merge): for each control in config, clone a captured golden
element of that type (dto/form/elements/<type>.json) so every config field stays
valid, assign fresh ids, and override the semantic configs (label, name, required,
placeholder, options, default, submit, ...). theme/messages/dataModel/variables
come from a captured Data shell.

API (verified live):
  - Create: POST /api/FormTemplate (FormTemplateDto) -> {id} ; client supplies Id
  - Get:    GET  /api/FormTemplate/{id}
  - Edit:   PUT  /api/FormTemplate
  - Publish/state: Status=1 (PUBLISHED) + State=true on the body, or PATCH /api/FormTemplate/{id}?state=
  - Render: create a CustomUrl, open forms.procesio.app/{tinyUrl}
"""
from __future__ import annotations

import copy
import html
import json
import re
import uuid
from functools import lru_cache
from pathlib import Path

from tools.procesio import formlint, processread
from tools.procesio.client import VARIABLES_ONLY
from tools.procesio.dto.form import fieldpath, publicurl, queries as form_queries
from tools.procesio.dto.framework import Component
from tools.procesio.errors import UsageError

DIR = Path(__file__).resolve().parent
_ELEMENTS = DIR / "elements"

_FORM_TYPE = {"usertask": 0, "general": 1}

# config convenience key -> the element config `key` it sets
_OVERRIDE_KEYS = {
    "label", "placeholder", "tooltip", "info-text", "infoText", "defaultValue",
    "required", "readonly", "visible", "rows", "mode", "multiple", "searchable",
    "clearable", "regex", "submit", "disabledIfFormIsInvalid", "variation", "hasNow",
    "description", "src", "url", "alt", "title", "width", "height", "linkUrl",
    "maxFileSize", "canAdd", "canRemove", "addText", "min", "max", "outlined",
    # task / assignment (section, tabs, table, approval controls)
    "assignee", "assigneeReplacement", "approver", "approverReplacement",
}

# control event -> (config key holding the events, the event object `type`).
# VERIFIED 2026-06-25 against ui-builder source: trigger.ts TriggerKey enum (config keys),
# FieldEvents.component.vue (EventType<->key pairing), and the EventType enum in
# model/config/events/index.ts. (Fixed: open/close=SIDE_PANEL_*, step*=STEPPER_*,
# message*=CHAT_*, approvalsubmit=*_APPROVE_OR_REJECT.)
_EVENT_KEY = {
    "click": "onClickEvents", "input": "onInputEvents", "change": "onInputEvents",
    "focus": "onFocusEvents", "blur": "onBlurEvents", "hover": "onHoverEvents",
    "ready": "onReadyEvents",
    "open": "onOpenEvents", "close": "onCloseEvents",
    "tabchange": "onTabChangeEvents", "rowadded": "onTableRowAddedEvents",
    "rowdeleted": "onTableRowDeletedEvents", "paginated": "onPaginationChangedEvents",
    "stepchange": "onStepChangeEvents", "nextstep": "onNextStepEvents",
    "previousstep": "onPreviousStepEvents",
    "beforeapprove": "onBeforeApproveEvents", "afterapprove": "onAfterApproveEvents",
    "beforereject": "onBeforeRejectEvents", "afterreject": "onAfterRejectEvents",
    "beforeapprovalsubmit": "onBeforeApprovalSubmitEvents",
    "afterapprovalsubmit": "onAfterApprovalSubmitEvents",
    "messagesfetch": "onMessagesFetchEvents", "messagesent": "onMessageSentEvents",
    # document-signing element (TriggerKey.ON_SIGNING_*)
    "signed": "onSignedEvents", "declined": "onDeclinedEvents",
    "completed": "onCompletedEvents",
    # carousel (ui-builder 1.48+ / 0.197+, TriggerKey.ON_CAROUSEL_SLIDE_CHANGE)
    "slidechange": "onSlideChangeEvents",
}
_EVENT_TYPE = {
    "click": "CLICK", "input": "INPUT", "change": "INPUT", "focus": "FOCUS",
    "blur": "BLUR", "hover": "HOVER", "ready": "READY",
    "open": "SIDE_PANEL_OPEN", "close": "SIDE_PANEL_CLOSE", "tabchange": "TAB_CHANGE",
    "rowadded": "TABLE_ROW_ADDED", "rowdeleted": "TABLE_ROW_DELETED",
    "paginated": "TABLE_PAGINATED",
    "stepchange": "STEPPER_STEP_CHANGE", "nextstep": "STEPPER_NEXT_STEP",
    "previousstep": "STEPPER_PREVIOUS_STEP",
    "beforeapprove": "BEFORE_APPROVE", "afterapprove": "AFTER_APPROVE",
    "beforereject": "BEFORE_REJECT", "afterreject": "AFTER_REJECT",
    "beforeapprovalsubmit": "BEFORE_APPROVE_OR_REJECT",
    "afterapprovalsubmit": "AFTER_APPROVE_OR_REJECT",
    "messagesfetch": "CHAT_MESSAGES_FETCH", "messagesent": "CHAT_MESSAGE_SENT",
    "signed": "SIGNING_SIGNED", "declined": "SIGNING_DECLINED",
    "completed": "SIGNING_COMPLETED",
    "slidechange": "CAROUSEL_SLIDE_CHANGE",
}
_KEY_ALIASES = {"infoText": "info-text", "default": "defaultValue"}


def _new_id(ctx) -> str:
    return (ctx.get("new_id") or (lambda: str(uuid.uuid4())))()


@lru_cache(maxsize=None)
def _golden(kind: str) -> dict:
    # Checked against the list before a path is built: `kind` comes from the caller's config,
    # and a value such as "../x" would otherwise load a file outside the controls folder.
    if kind not in {p.stem for p in _ELEMENTS.glob("*.json")}:
        avail = sorted(p.stem for p in _ELEMENTS.glob("*.json"))
        raise UsageError(f"unknown form control type {kind!r}; available: {avail}")
    path = _ELEMENTS / f"{kind}.json"
    if not path.exists():
        avail = sorted(p.stem for p in _ELEMENTS.glob("*.json"))
        raise UsageError(f"unknown form control type {kind!r}; available: {avail}")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _shell() -> dict:
    return json.loads((DIR / "data_shell.json").read_text(encoding="utf-8"))


def control_types() -> list[str]:
    return sorted(p.stem for p in _ELEMENTS.glob("*.json"))


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "", (s or "").title().replace(" ", "")) or "field"


_HTML_TAG = re.compile(r"<[^>]*>")


def _field_slug(s: str, fallback: str = "field") -> str:
    """An auto-generated field NAME: a single lowercase word. A designer save lowercases
    and camelCases around underscores, so a single lowercase word survives it unchanged
    and formlint.lint_field_names does not flag it. Human-readable text stays in the
    field's label, not its name (_slug, which keeps case for flowgraph display, is left
    for that).

    A paragraph or heading label is HTML. Its tags and entities are markup, not words:
    without stripping them first, `<p>Send us a message</p>` became `psendusamessagep`
    and `Terms &amp; conditions` became `termsampconditions`. A label that is ALL markup
    (`<hr>`) falls back to `fallback`."""
    text = html.unescape(_HTML_TAG.sub(" ", str(s or "")))
    return re.sub(r"[^a-z0-9]", "", text.lower()) or fallback


def _options(raw):
    """Normalize options to [{name, value}]."""
    out = []
    for o in raw or []:
        if isinstance(o, dict):
            out.append({"name": o.get("name", o.get("label", o.get("value"))),
                        "value": o.get("value", o.get("name"))})
        else:
            out.append({"name": str(o), "value": str(o)})
    return out


def _set_config(configs: list, key: str, value, ctx) -> None:
    for c in configs:
        if c.get("key") == key:
            c["value"] = value
            return


@lru_cache(maxsize=1)
def _style_groups() -> list:
    """Resolved theme groups (label, types, {cssVariable: {label,type}}) from the shell.
    Used for per-element styling: the runtime applies an element's `style` config (a
    CSSProperty[] of ENABLED overrides) on top of the theme."""
    groups = []
    for g in _shell().get("theme") or []:
        props = {p["cssVariable"]: {"label": p.get("label", ""), "type": p.get("type")}
                 for p in _group_props(g) if p.get("cssVariable")}
        groups.append((g.get("label"), set(g.get("types") or []), props))
    return groups


# Element alignment feature: three flex properties on container elements, each keyed by
# an element-scope SUFFIX. The 18 real vars are --fd/--jc/--ai × these 6 suffixes:
#   --fd-<suffix>  flex-direction   ("Inner direction")
#   --jc-<suffix>  justify-content  ("Inner main axis")
#   --ai-<suffix>  align-items      ("Inner cross axis")
# Element type -> its alignment suffix (ui-builder theme.ts registrations).
_ALIGNMENT_SUFFIX = {
    "section": "section", "list": "list-item", "columns": "column",
    "stepper": "step", "tabs": "tab", "side-panel": "side-panel",
}


def _alignment_props(el_type: str) -> dict:
    """The flex-alignment style vars a container element accepts. Additive to the golden
    theme groups so alignment is usable before the golden is refreshed from the launched
    form-theme.ts; when the golden ships them natively the golden's definition wins (it
    carries the proper dropdown type + option list). Values pass through (standard CSS,
    e.g. flex-direction row|column, justify-content flex-start|center|space-between,
    align-items flex-start|center|stretch)."""
    suffix = _ALIGNMENT_SUFFIX.get(el_type)
    if not suffix:
        return {}
    return {
        f"--fd-{suffix}": {"label": "Inner direction", "type": None},
        f"--jc-{suffix}": {"label": "Inner main axis", "type": None},
        f"--ai-{suffix}": {"label": "Inner cross axis", "type": None},
    }


def _style_props_for(el_type: str):
    """cssVariable -> {label,type} stylable on this element type, or None. Mirrors the
    frontend getCssGroupByElementType: the FIRST theme group whose `types` include the
    type (so e.g. select uses the Input group), plus the alignment vars for container
    types. Golden definitions win over the additive alignment fallback."""
    for _label, types, props in _style_groups():
        if el_type in types:
            extra = _alignment_props(el_type)
            return {**extra, **props} if extra else props
    return None


def _apply_element_style(spec: dict, el_type: str, configs: list, ctx) -> None:
    """Set the element's `style` config from spec['style'] = {cssVariable: value} (or a
    list of {cssVariable,value[,enabled]}). Stored as CSSProperty[] with enabled:true; the
    runtime applies only enabled props. Unknown vars fail loud (no silent drop)."""
    raw = spec.get("style")
    if not raw:
        return
    props = _style_props_for(el_type)
    if props is None:
        raise UsageError(f"form control {el_type!r} has no stylable properties")
    pairs = raw.items() if isinstance(raw, dict) else (
        (d.get("cssVariable"), d.get("value")) for d in raw)
    items = []
    for cssvar, value in pairs:
        meta = props.get(cssvar)
        if not meta:
            raise UsageError(f"{el_type}: unknown style variable {cssvar!r}; "
                             f"valid: {sorted(props)}")
        items.append({"label": meta["label"], "value": str(value),
                      "cssVariable": cssvar, "type": meta["type"], "enabled": True})
    _set_config(configs, "style", items, ctx)


def _apply_element_classes(spec: dict, configs: list, ctx) -> None:
    """Set the element's `class` config from spec['classes'] (a list of class names, or one
    space-separated string). The runtime puts them on the element's WRAPPER div, and the
    designer offers every class the form's own CSS defines (Styling > Apply CSS classes)."""
    raw = spec.get("classes")
    if raw in (None, "", []):
        return
    names = raw.split() if isinstance(raw, str) else [str(c).strip() for c in raw]
    bad = [n for n in names if not re.fullmatch(r"-?[_a-zA-Z][_a-zA-Z0-9-]*", n)]
    if bad:
        raise UsageError(f"classes: not a CSS class name: {bad} (no leading dot, no spaces)")
    _set_config(configs, "class", names, ctx)


_FIELDS_NS = fieldpath.FIELDS_NS   # platform "fields" container id (constant across forms)


def _map_rows(rows, ctx) -> list:
    """Normalize an inputMap/outputMap/mapping list to [{id,left,right}]. A side that
    names a form field (registered in ctx['field_paths']) is resolved to its full
    value-path formId.FIELDS.elementId.valueConfigId; process-variable ids and
    literals pass through."""
    paths = ctx.get("field_paths", {})

    def resolve(v):
        if isinstance(v, str) and v in paths:
            return paths[v]
        return v if isinstance(v, str) else str(v)
    out = []
    for i, m in enumerate(rows or []):
        left = m.get("to", m.get("left"))
        right = m.get("from", m.get("value", m.get("right", "")))
        out.append({"id": i, "left": resolve(left), "right": resolve(right)})
    return out


def _plain_side(v):
    """The text of one side of a map row, whichever shape it was given in."""
    return v.get("value") if isinstance(v, dict) and "value" in v else v


def _proc_side(value, *, process_side: bool, is_list: bool) -> dict:
    """One side of a RUN_PROCESS map row, in the shape the DESIGNER writes:
    `{value, isList, path}`, with `path: {}` on the process side and `path: null` on the form
    side. Bare strings are accepted by the API and give a row the designer cannot render
    (FORM-DEV-GUIDE/06 section 2), and form-set-element-event writes this same object.

    `isList` follows the designer, counted over every designer-written row in the reference
    exports (2026-11): on the process side it is the process variable's own `isList`, and on
    the form side of a value path it is always false, even when the field holds a list (a
    multiple select's value, a dynamic row's source). A side given already in this shape is
    kept as it is, so a caller can still state `path` (a model-typed variable mapped one
    attribute at a time) or `isList` itself."""
    if isinstance(value, dict) and "value" in value:
        side = dict(value)
        side.setdefault("isList", bool(is_list) if process_side else False)
        side.setdefault("path", {} if process_side else None)
        return side
    text = value if isinstance(value, str) or value is None else str(value)
    return {"value": text, "isList": bool(is_list) if process_side else False,
            "path": {} if process_side else None}


def _proc_map(rows, ctx, pvars: dict, kind: str, pid=None) -> list:
    """RUN_PROCESS input/output map. One side names a PROCESS VARIABLE (resolved to its
    GUID via pvars — the backend requires the id, not the name; live-confirmed 2026-06-29),
    the other names a FORM FIELD (resolved to its value-path) or a literal/process-var id.
    Real exports show BOTH maps as left=process-variable-GUID, right=form-field-path
    (verified across OMS/Diligentic 2026-06-29) -- the orientation is the SAME for input
    and output; only which spec key names the process var differs:
    kind='in':  {to: procVar, from: formField}  -> left=procVarId(to),   right=fieldPath(from)
    kind='out': {to: formField, from: procVar}  -> left=procVarId(from),  right=fieldPath(to)
    Each side is written as the designer's `{value, isList, path}` object (_proc_side).
    A form side that names a data-model path (instance.currentUser.id) is kept as written here
    and resolved by _resolve_model_paths once the data model is built.

    When the process's variables are known (form-create reads them), a process side that is
    neither a variable name nor a variable id is refused: the API accepts it, the designer
    shows a raw text and the launch fails."""
    paths = ctx.get("field_paths", {})
    known = pid is not None and pid in (ctx.get("process_vars") or {})
    lists = (ctx.get("process_var_lists") or {}).get(pid, {})
    ids = set(pvars.values())

    def field(v):
        text = _plain_side(v)
        text = paths.get(text, text) if isinstance(text, str) else text
        return {**v, "value": text} if isinstance(v, dict) and "value" in v else text

    def pvar(v, where):
        text = _plain_side(v)
        text = text if isinstance(text, str) else str(text)
        vid = pvars.get(text, text)
        if known and vid not in ids:
            raise UsageError(
                f"RUN_PROCESS {where}: {text!r} is neither a variable name nor a variable id "
                f"of process {pid}. Its variables: {', '.join(sorted(pvars)) or '(none)'}"
                + (ctx.get("process_versions") or {}).get(pid, ""))
        return ({**v, "value": vid} if isinstance(v, dict) and "value" in v else vid), \
            bool(lists.get(vid))
    out = []
    side_name = "inputMap" if kind == "in" else "outputMap"
    for i, m in enumerate(rows or []):
        a = m.get("to", m.get("left"))
        b = m.get("from", m.get("value", m.get("right", "")))
        proc, form = (a, b) if kind == "in" else (b, a)   # the process var stays on the LEFT
        left, is_list = pvar(proc, f"{side_name} row {i}")
        out.append({"id": i,
                    "left": _proc_side(left, process_side=True, is_list=is_list),
                    "right": _proc_side(field(form), process_side=False, is_list=is_list)})
    return out


# A Data Store map row given as {"left", "value"} carries a TYPED value (description.md): it is
# sent as written, never read as a field name or a model path, even when the text matches one.
# The builder marks such a row with this key while it resolves names, and removes the mark before
# the DTO leaves the builder (strip_typed_marks); form-add-element hands the row to the live-form
# resolver as {"left", "value"} instead.
TYPED_MARK = "\x00typed"


def _typed_text(value) -> str:
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    return "" if value is None else str(value)


def _ds_map(rows) -> list:
    """A DataStore operation input/output map: a list of DataStoreMapItem
    {id, left, right}. Accepts rows as {left,right} or {to,from} and passes the two
    sides through unchanged (their orientation is DataStore-op specific and confirmed
    live), only assigning the row id. A row with `value` (and no right/from) is a typed
    value: its text goes to `right`, marked TYPED_MARK until the build strips it."""
    out = []
    for i, m in enumerate(rows or []):
        if not isinstance(m, dict):
            continue
        left = m.get("left", m.get("to"))
        if "value" in m and "right" not in m and "from" not in m:
            out.append({"id": m.get("id", i), "left": left, "right": _typed_text(m["value"]),
                        TYPED_MARK: True})
            continue
        right = m.get("right", m.get("from", m.get("value")))
        out.append({"id": m.get("id", i), "left": left, "right": right})
    return out


def strip_typed_marks(elements: list, form_events: list | None = None) -> None:
    """Remove TYPED_MARK from every map row: it never goes on the wire."""
    for ev in _all_events(elements or [], form_events):
        ecfg = ev.get("config") if isinstance(ev, dict) else None
        for key in ("inputMap", "outputMap", "mapping"):
            for row in (ecfg or {}).get(key) or []:
                if isinstance(row, dict):
                    row.pop(TYPED_MARK, None)


# Data Store event filters, as the designer saves them (captured on production 2026-11-19):
# one condition per row, the column's display name on the left, a form field's value path
# or a literal (as text) on the right, and `logicOperator` joining a condition to the NEXT
# one (1 = AND, 2 = OR, 0 on the last). Operator names are the form runtime's
# DataStoreOperator (form-runtime services/dataStore/dataStoreOperators.ts).
_DS_OPERATORS = {
    "EQUALS": "EQUALS", "=": "EQUALS", "==": "EQUALS", "EQ": "EQUALS",
    "DOESNOTEQUAL": "DOES_NOT_EQUAL", "NOTEQUALS": "DOES_NOT_EQUAL", "NOTEQUAL": "DOES_NOT_EQUAL",
    "!=": "DOES_NOT_EQUAL", "<>": "DOES_NOT_EQUAL", "NE": "DOES_NOT_EQUAL",
    "GREATERTHAN": "GREATER_THAN", ">": "GREATER_THAN", "GT": "GREATER_THAN",
    "GREATERTHANOREQUALTO": "GREATER_THAN_OR_EQUAL_TO", "GREATERTHANOREQUAL": "GREATER_THAN_OR_EQUAL_TO",
    ">=": "GREATER_THAN_OR_EQUAL_TO", "GTE": "GREATER_THAN_OR_EQUAL_TO",
    "LESSTHAN": "LESS_THAN", "<": "LESS_THAN", "LT": "LESS_THAN",
    "LESSTHANOREQUALTO": "LESS_THAN_OR_EQUAL_TO", "LESSTHANOREQUAL": "LESS_THAN_OR_EQUAL_TO",
    "<=": "LESS_THAN_OR_EQUAL_TO", "LTE": "LESS_THAN_OR_EQUAL_TO",
    "CONTAINS": "CONTAINS", "DOESNOTCONTAIN": "DOES_NOT_CONTAIN", "NOTCONTAINS": "DOES_NOT_CONTAIN",
    "STARTSWITH": "STARTS_WITH", "ENDSWITH": "ENDS_WITH", "LIKE": "LIKE", "NOTLIKE": "NOT_LIKE",
    "BETWEEN": "BETWEEN", "ISNOTBETWEEN": "IS_NOT_BETWEEN", "NOTBETWEEN": "IS_NOT_BETWEEN",
    "BELONGS": "BELONGS", "IN": "BELONGS", "DOESNOTBELONG": "DOES_NOT_BELONG", "NOTIN": "DOES_NOT_BELONG",
    "ISEMPTY": "IS_EMPTY", "ISNULL": "IS_EMPTY", "ISNOTEMPTY": "IS_NOT_EMPTY", "ISNOTNULL": "IS_NOT_EMPTY",
    "ISTRUE": "IS_TRUE", "ISFALSE": "IS_FALSE",
}
_DS_LOGIC = {"AND": 1, "OR": 2}
# A form field named on the right of a filter, resolved to its value path once every field
# is known (a filter may name a field declared after the element that carries the event).
_FIELD_REF = "\x00field:"


def _ds_operand(value="") -> dict:
    return {"variable": "", "attribute": {"id": "", "nextAttribute": None}, "value": value}


def _ds_filter_side(cond: dict, field_key: str, value_key: str) -> str:
    if cond.get(field_key) not in (None, ""):
        return _FIELD_REF + str(cond[field_key])
    value = cond.get(value_key)
    if value is None:
        return ""
    return json.dumps(value) if isinstance(value, (list, dict)) else (
        str(value).lower() if isinstance(value, bool) else str(value))


def _ds_filters(filters, logic, ctx) -> list:
    """Compact conditions -> the designer's filter list. A condition is {column, op, value |
    field, aux | auxField, logic?}; `logic` (and | or) joins it to the next one and defaults
    to the event's `logic`, then AND. A list already in the designer shape (it has
    `leftOperator`) is sent as it is."""
    if not isinstance(filters, list):
        raise UsageError("`filters` must be a list of conditions")
    if not filters or any(isinstance(f, dict) and "leftOperator" in f for f in filters):
        return filters
    default = str(logic or "and").strip().upper()
    out = []
    for i, cond in enumerate(filters):
        if not isinstance(cond, dict) or not cond.get("column"):
            raise UsageError(f"filter {i} needs a `column` (the Data Store column's display name)")
        raw_op = str(cond.get("op") or cond.get("operator") or "equals")
        op = _DS_OPERATORS.get(raw_op.replace("_", "").replace(" ", "").upper())
        if not op:
            raise UsageError(f"filter {i}: unknown operator {raw_op!r}; use one of "
                             f"{sorted(set(_DS_OPERATORS.values()))}")
        join = str(cond.get("logic") or default).strip().upper()
        if join not in _DS_LOGIC:
            raise UsageError(f"filter {i}: logic must be `and` or `or`, not {join.lower()!r}")
        out.append({
            "id": i, "uid": _new_id(ctx), "operator": op,
            "leftOperator": _ds_operand(str(cond["column"])),
            "rightOperator": _ds_operand(_ds_filter_side(cond, "field", "value")),
            "auxOperator": _ds_operand(_ds_filter_side(cond, "auxField", "aux")),
            "logicOperator": _DS_LOGIC[join] if i < len(filters) - 1 else 0,
            "value": None, "rightOperandAsListRequired": op in ("BELONGS", "DOES_NOT_BELONG"),
            "operandsAsListOptional": True,
        })
    return out


# Row operations of a Data Store event. Verified in the form runtime on production
# (2026-11-19): the inputMap maps a column display name (left) to a form value or a
# literal (right); the only output is `success`. An ADD fills CreatedById / UpdatedById
# itself. With no filter, UPDATE and DELETE target the rows whose EVERY mapped column
# equals the mapped value (form-runtime buildDataStorePkFilter over the whole mapped row).
_DS_WRITES = ("ADD", "UPDATE", "DELETE")


def _ds_write_outputs(operation: str, outputs: list) -> list:
    mapped = {row["left"]: row["right"] for row in outputs}
    unknown = [n for n in mapped if n != "success"]
    if unknown:
        raise UsageError(f"an {operation} has only the `success` output, not {unknown}; "
                         f"read the rows back with a READ or a query in the same trigger")
    return [{"id": 0, "left": "success", "right": mapped.get("success") or ""}]


def _check_ds_write(operation: str, store_id, inputs: list, filters, ctx) -> None:
    """Refuse at build what the runtime or the server always refuses, and say what an
    unfiltered DELETE will remove."""
    columns = [row["left"] for row in inputs if row.get("left")]
    if operation == "ADD" and filters:
        raise UsageError("an ADD takes no filters: it writes one new row from its inputs")
    if operation == "UPDATE" and not filters:
        raise UsageError(
            "an UPDATE needs `filters` to say which rows change. Without them the form "
            "runtime targets the rows whose every mapped column already equals the new "
            "value, so it changes nothing, and if a key column is mapped the server refuses "
            "the call (\"Primary key columns cannot be updated from this endpoint\").")
    known = (ctx.get("ds_columns") or {}).get(store_id)
    if not known:
        return
    unknown = [c for c in columns if c not in known["names"]]
    if unknown:
        raise UsageError(f"Data Store {store_id} has no column {unknown}; its columns are "
                         f"{known['names']} (display names)")
    if operation == "UPDATE":
        keys = [c for c in columns if c in known["pk"]]
        if keys:
            raise UsageError(f"an UPDATE cannot set primary key column {keys}: the server "
                             f"refuses the call. Filter on the key instead and map only the "
                             f"columns that change.")
    if operation == "DELETE" and not filters:
        extra = [c for c in columns if c not in known["pk"]]
        if extra:
            _warn(ctx, f"a DELETE with no filter removes every row whose {', '.join(columns)} "
                       f"all equal the mapped values, not only one row: {extra} is not a key "
                       f"column. Map only the key column(s), or add `filters`.")


def _query_trigger(ev: dict, ctx) -> dict:
    """The RUN_DATA_STORE_OPERATION config that runs one of the form's saved queries, in
    the shape a designer save writes: no Data Store, no filters, the query by id, one
    inputMap row per mapped parameter and all four outputs (unmapped ones with an empty
    right side). `query` names the query by name or id; parameter names are the declared
    spellings, because the run refuses any other."""
    query = form_queries.resolve(ctx.get("queries") or [], ev.get("query") or ev.get("queryId"))
    inputs = _ds_map(ev.get("inputs") or ev.get("inputMap"))
    form_queries.check_parameter_names(query, [row["left"] for row in inputs])
    mapped = {row["left"]: row["right"] for row in _ds_map(ev.get("outputs") or ev.get("outputMap"))}
    unknown = [name for name in mapped if name not in form_queries.OUTPUTS]
    if unknown:
        raise UsageError(f"a query event has no output {unknown}; "
                         f"use {' | '.join(form_queries.OUTPUTS)}")
    outputs = [{"id": i, "left": name, "right": mapped.get(name) or ""}
               for i, name in enumerate(form_queries.OUTPUTS)]
    return {"action": "RUN_DATA_STORE_OPERATION", "config": {
        "dataStoreId": None, "operation": "QUERY", "inputMap": inputs,
        "outputMap": outputs, "filters": [], "queryId": query["id"]}}


def _trigger(ev: dict, ctx) -> dict:
    """The {action, config} for one event trigger.
    do = map | process | js | form | datastore."""
    do = (ev.get("do") or "").strip().lower()
    if do in ("process", "run_process"):
        pid = ev["processId"]
        pvars = (ctx.get("process_vars") or {}).get(pid, {})
        return {"action": "RUN_PROCESS", "config": {
            "processId": pid, "syncRun": bool(ev.get("syncRun", False)),
            "mapLatestTriggerOnly": bool(ev.get("mapLatestTriggerOnly", False)),
            "inputMap": _proc_map(ev.get("inputs"), ctx, pvars, "in", pid),
            "outputMap": _proc_map(ev.get("outputs"), ctx, pvars, "out", pid),
            "conditions": [], "areConditionsConfigured": True}}
    if do in ("js", "javascript", "run_javascript"):
        return {"action": "RUN_JAVASCRIPT", "config": {"code": ev.get("code", "")}}
    if do in ("map", "map_form_data"):
        return {"action": "MAP_FORM_DATA", "config": {"mapping": _map_rows(ev.get("mapping"), ctx)}}
    if do in ("form", "trigger_form", "run_form", "open_form"):
        # EventAction.TRIGGER_FORM; config = EventTriggerFormConfig {formId, mapping, ...}
        # (verified vs ui-builder model/config/events/index.ts — NOT "RUN_FORM"/inputMap).
        return {"action": "TRIGGER_FORM", "config": {
            "formId": ev.get("formId"),
            "mapping": _map_rows(ev.get("mapping") or ev.get("inputs"), ctx)}}
    if do in ("datastore", "data_store", "run_data_store_operation", "run_data_store"):
        # EventAction.RUN_DATA_STORE_OPERATION; config = EventRunDataStoreOperationConfig
        # {dataStoreId, operation, inputMap, outputMap, filters?, areFiltersConfigured?}
        # (ui-builder model/config/events/index.ts). operation = DataStoreOperation
        # READ/ADD/UPDATE/DELETE; filters apply to every op except ADD. The map item is
        # {id, left, right} (DataStoreMapItem); the operation wire encoding + map
        # orientation must be re-verified live. See PROCESIO-RESOURCE-MODEL-NOTES.md.
        operation = str(ev.get("operation") or "").strip().upper()
        if operation == "QUERY":
            return _query_trigger(ev, ctx)
        inputs = _ds_map(ev.get("inputs") or ev.get("inputMap"))
        outputs = _ds_map(ev.get("outputs") or ev.get("outputMap"))
        if operation == "READ":
            # as a designer save writes a READ: page and countPerPage always present, and
            # all four outputs with an empty right side for the ones not mapped
            given = {row["left"]: row["right"] for row in inputs}
            inputs = [{"id": 0, "left": "page", "right": str(given.pop("page", "1"))},
                      {"id": 1, "left": "countPerPage",
                       "right": str(given.pop("countPerPage", "1000"))}]
            if given:
                raise UsageError(f"a READ takes only page and countPerPage as inputs, not "
                                 f"{sorted(given)}; filter rows with `filters`")
            mapped = {row["left"]: row["right"] for row in outputs}
            unknown = [n for n in mapped if n not in form_queries.OUTPUTS]
            if unknown:
                raise UsageError(f"a READ has no output {unknown}; use "
                                 f"{' | '.join(form_queries.OUTPUTS)}")
            outputs = [{"id": i, "left": n, "right": mapped.get(n) or ""}
                       for i, n in enumerate(form_queries.OUTPUTS)]
        filters = ev.get("filters")
        if operation in _DS_WRITES:
            outputs = _ds_write_outputs(operation, outputs)
            _check_ds_write(operation, ev.get("dataStoreId"), inputs, filters, ctx)
        cfg = {
            "dataStoreId": ev.get("dataStoreId"),
            "operation": operation or ev.get("operation"),
            "inputMap": inputs,
            "outputMap": outputs,
        }
        if filters is not None:
            cfg["filters"] = _ds_filters(filters, ev.get("logic"), ctx)
            cfg["areFiltersConfigured"] = bool(filters)
        else:
            cfg["areFiltersConfigured"] = bool(ev.get("areFiltersConfigured", False))
        if operation in _DS_WRITES:
            # as a designer save writes a row operation
            cfg.setdefault("filters", [])
            cfg["queryId"] = None
            cfg["areFiltersConfigured"] = True
        return {"action": "RUN_DATA_STORE_OPERATION", "config": cfg}
    raise UsageError(
        f"unknown event trigger do={ev.get('do')!r} (use map|process|js|form|datastore)")


def _apply_events(spec: dict, configs: list, ctx) -> None:
    """Attach control events. Each spec event: {on, do, ...}. Grouped by the
    control's event config key as {debounce, events:[{id,type,action,config}]}."""
    grouped: dict[str, list] = {}
    for ev in spec.get("events") or []:
        on = (ev.get("on") or "click").strip().lower()
        key = _EVENT_KEY.get(on)
        if not key:
            raise UsageError(f"unknown event on={ev.get('on')!r}; known: {sorted(_EVENT_KEY)}")
        obj = {"id": _new_id(ctx), "type": _EVENT_TYPE[on]}
        obj.update(_trigger(ev, ctx))
        grouped.setdefault(key, []).append(obj)
    for key, objs in grouped.items():
        _set_config(configs, key, {"debounce": 0, "events": objs}, ctx)


def _resolve_late_field_refs(elements: list, ctx, form_events: list | None = None) -> None:
    """Second pass, over every event of the form (element slots and the form's own
    `Data.events`): resolve map rows that named a form field declared AFTER the event.

    `ctx['field_paths']` is filled as elements are built, so a trigger placed above its
    target fields keeps the raw field NAME in the map instead of the value-path. That is
    the normal layout for any form that shows results (submit button above the results
    panel), and the failure is silent: the API accepts the row, the designer renders it
    blank, and the fields never populate. Runs once every path is known, so ordering in
    the config no longer changes the wiring."""
    paths = ctx.get("field_paths") or {}
    row_sources = ctx.get("row_source_paths") or {}
    tables = ctx.get("table_rows") or {}
    options = ctx.get("option_sources") or {}

    def fix(rows, sides) -> None:
        for row in rows or []:
            if not isinstance(row, dict) or row.get(TYPED_MARK):
                continue
            for side in sides:
                v = row.get(side)
                # a RUN_PROCESS side is the designer's {value, isList, path} object
                holder, key = (v, "value") if isinstance(v, dict) and "value" in v else (row, side)
                text = holder.get(key)
                if isinstance(text, str) and text in paths:
                    holder[key] = paths[text]

    def list_target(target: str, what: str):
        """A list of rows reaches a dynamic table through its row's source, and a dropdown
        through its own source (which then needs a source type to build options)."""
        if target in row_sources:
            return row_sources[target]
        named = next((n for n, o in options.items() if o[0] == target), None)
        if target in options or named:
            path, source_type, source_value = options[target if target in options else named]
            if not source_type.get("value"):
                source_type["value"] = "JSON"
            if not isinstance(source_value.get("value"), list):
                # declares the source in the data model as the list of options it becomes
                source_value["value"] = []
            return path
        if target in tables:
            raise UsageError(
                f"{what} cannot fill table {target!r}: only a dynamic table (dynamic: true) "
                f"takes them, through its row's source. Written anywhere else the rows "
                f"arrive with every cell empty.")
        return None

    def filter_fields(conds) -> None:
        for cond in conds or []:
            if not isinstance(cond, dict):
                continue
            for side in ("rightOperator", "auxOperator"):
                operand = cond.get(side)
                v = operand.get("value") if isinstance(operand, dict) else None
                if isinstance(v, str) and v.startswith(_FIELD_REF):
                    name = v[len(_FIELD_REF):]
                    if name in paths:
                        operand["value"] = paths[name]
                    elif "." not in name:
                        # a dotted name may be a data-model path: _resolve_model_paths decides
                        raise UsageError(f"a Data Store filter names form field {name!r}, "
                                         f"which the form does not have")
            filter_fields(cond.get("value") if isinstance(cond.get("value"), list) else None)

    def resolve(ev: dict) -> None:
        ecfg = ev.get("config") or {}
        action = ev.get("action")
        if action == "RUN_DATA_STORE_OPERATION":
            # The left side of a Data Store map is a Data Store name (page, countPerPage,
            # a column, a parameter, rows / count ...), never a form field, even when a
            # field happens to share it.
            sides = ("right",)
            reads = ecfg.get("operation") in ("QUERY", "READ")
            for row in (ecfg.get("outputMap") or []) if reads else []:
                target = row.get("right")
                if row.get("left") == "rows" and isinstance(target, str):
                    limit = (_ROW_LIMIT_TABLE if target in row_sources
                             else _ROW_LIMIT_OPTIONS if target in options else None)
                    hit = list_target(target, "a Data Store read's rows")
                    if hit:
                        row["right"] = hit
                    if limit:
                        _row_limit_check(ecfg, limit, target, ctx)
            filter_fields(ecfg.get("filters"))
        else:
            sides = ("left", "right")
            if action == "RUN_PROCESS":
                # A process's list output fills a table or a dropdown the same way (verified
                # in the form runtime for a table). The form side of a process map is `right`.
                for row in ecfg.get("outputMap") or []:
                    side = row.get("right")
                    holder, key = (side, "value") if isinstance(side, dict) else (row, "right")
                    target = holder.get(key)
                    if isinstance(target, str) and (target in row_sources or target in options):
                        holder[key] = list_target(target, "a process output")
        for key in ("inputMap", "outputMap", "mapping"):
            fix(ecfg.get(key), sides)

    for ev in _all_events(elements, form_events):
        resolve(ev)


def _all_events(elements: list, form_events: list | None = None):
    """Every event of the form: each element's trigger slots, then the form's own events."""
    for el in elements:
        for cfg in el.get("configs") or []:
            # {debounce, events} or a bare list of events (older / hand-written slots)
            yield from formlint.slot_events(cfg.get("key"), cfg.get("value"))
    for ev in form_events or []:
        if isinstance(ev, dict):
            yield ev


def _resolve_model_paths(data: dict) -> None:
    """Third pass, once the data model exists: a form side written as data-model attribute
    NAMES (`instance.currentUser.id`, the signed-in user) becomes the id path the runtime
    reads, `<form root>.<attribute id>...`, through the resolver form-set-element-event uses
    (`fieldpath.LiveForm.model_path`).

    Without it the row kept the words: the API accepted them, the designer showed them, and
    the runtime sent them to the process as a typed value (seen on production). Only the form
    side is read (`right` of a process or Data Store map row, a filter's `field`). A text whose
    first name is not a top-level attribute of the model (instance, flow, fields,
    preventFormSubmit, browserTitle) stays as written, so a typed value stays typed; a first
    name that matches and a later one that does not is refused with the attributes that exist."""
    live = fieldpath.LiveForm({"data": data})

    def model_path(text: str, where: str):
        try:
            return live.model_path(text.strip())
        except UsageError as e:
            raise UsageError(f"{where}: {e}") from None

    def fix_row(row: dict, where: str) -> None:
        if row.get(TYPED_MARK):
            return                                  # a typed value is sent as written
        right = row.get("right")
        holder, key = (right, "value") if isinstance(right, dict) else (row, "right")
        text = holder.get(key)
        if isinstance(text, str):
            resolved = model_path(text, where)
            if resolved is not None:
                holder[key] = resolved

    def fix_filters(conds) -> None:
        for cond in conds or []:
            if not isinstance(cond, dict):
                continue
            for side in ("rightOperator", "auxOperator"):
                operand = cond.get(side)
                v = operand.get("value") if isinstance(operand, dict) else None
                if isinstance(v, str) and v.startswith(_FIELD_REF):
                    name = v[len(_FIELD_REF):]
                    resolved = model_path(name, "a Data Store filter")
                    if resolved is None:
                        raise UsageError(f"a Data Store filter names form field {name!r}, "
                                         f"which the form does not have")
                    operand["value"] = resolved
            fix_filters(cond.get("value") if isinstance(cond.get("value"), list) else None)

    for ev in _all_events(data.get("elements") or [], data.get("events")):
        action = ev.get("action")
        if action not in ("RUN_PROCESS", "RUN_DATA_STORE_OPERATION"):
            continue
        ecfg = ev.get("config") or {}
        for key in ("inputMap", "outputMap"):
            for i, row in enumerate(ecfg.get(key) or []):
                if isinstance(row, dict):
                    fix_row(row, f"{action} {key} row {i}")
        if action == "RUN_DATA_STORE_OPERATION":
            fix_filters(ecfg.get("filters"))


# Rows a form should load into one element. The backend does not limit what a form read
# returns; these are the form-runtime team's numbers for a smooth form (2026-11-19).
_ROW_LIMIT_TABLE = 200
_ROW_LIMIT_OPTIONS = 100
_LIMIT_CLAUSE = re.compile(r"\bLIMIT\b", re.IGNORECASE)


def _row_limit_check(ecfg: dict, limit: int, target: str, ctx) -> None:
    what = "a table" if limit == _ROW_LIMIT_TABLE else "a dropdown"
    if ecfg.get("operation") == "QUERY":
        query = form_queries.find(ctx.get("queries") or [], ecfg.get("queryId"))
        sql = str((query or {}).get("value") or "")
        if query and not _LIMIT_CLAUSE.search(form_queries.code_only(sql)):
            _warn(ctx, f"query {query.get('name')!r} fills {what} ({target}) with no LIMIT, and "
                       f"the backend returns every row. Add LIMIT {limit} (the form-runtime "
                       f"team's limit for {what}).")
        return
    page = next((r.get("right") for r in ecfg.get("inputMap") or []
                 if r.get("left") == "countPerPage"), None)
    try:
        size = int(str(page))
    except (TypeError, ValueError):
        return
    if size > limit:
        _warn(ctx, f"a READ fills {what} ({target}) with up to {size} rows per call "
                   f"(countPerPage). Keep it at {limit} or fewer for {what}, and page or filter "
                   f"for more.")


def _element_configs_by_name(elements) -> dict:
    out = {}
    for e in elements or []:
        cfgs = e.get("configs") or []
        name = next((c.get("value") for c in cfgs if c.get("key") == "name"), None)
        if name and e.get("id"):
            out[name] = (e["id"], {c.get("key"): c.get("id") for c in cfgs if c.get("id")})
    return out


def _remap_live_events(events, old_elements, new_elements, ctx) -> list:
    """A form's own events kept by an edit name fields by value path
    (<root>.<fields>.<element id>.<config id>), and the rebuild gives every element new
    ids. Map each old element's paths to the new element of the same name, config by
    config; warn about a path whose element the edit removed."""
    old = _element_configs_by_name(old_elements)
    new = _element_configs_by_name(new_elements)
    pairs = {}
    for name, (oid, ocfg) in old.items():
        if name in new:
            nid, ncfg = new[name]
            for key, ocid in ocfg.items():
                if key in ncfg:
                    pairs[f"{oid}.{ocid}"] = f"{nid}.{ncfg[key]}"

    def walk(v):
        if isinstance(v, str):
            for o, n in pairs.items():
                if o in v:
                    v = v.replace(o, n)
            return v
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v

    out = walk(copy.deepcopy(events or []))
    prefix = f"{ctx.get('dm_root_id')}.{_FIELDS_NS}."
    live_ids = {e.get("id") for e in new_elements or []}
    stale = set(re.findall(re.escape(prefix) + r"([0-9a-fA-F-]{36})", json.dumps(out)))
    gone = sorted(stale - live_ids)
    if gone:
        _warn(ctx, f"a form-level event (onLoad / submit) still names element(s) {gone} that "
                   f"this edit does not have: those maps now point at nothing. List the form's "
                   f"`events` in the config to rebuild them.")
    return out


# The form's own triggers (Data.events), as the designer saves them.
_FORM_EVENT_TYPE = {"load": "FORM_LOAD", "beforesubmit": "FORM_BEFORE_SUBMIT",
                    "aftersubmit": "FORM_AFTER_SUBMIT"}


def _form_events(specs, ctx) -> list:
    """Config `events` -> `Data.events`: [{id, type, action, config}], one per trigger, in
    the order given. Same `do` vocabulary as an element event."""
    out = []
    for ev in specs or []:
        on = str(ev.get("on") or "load").strip().lower().replace("_", "").replace(" ", "")
        if on not in _FORM_EVENT_TYPE:
            raise UsageError(f"{ev.get('on')!r} is not a form-level event; use one of "
                             f"{sorted(_FORM_EVENT_TYPE)} (element triggers go on the element)")
        obj = {"id": _new_id(ctx), "type": _FORM_EVENT_TYPE[on]}
        obj.update(_trigger(ev, ctx))
        out.append(obj)
    return out


_HEADER = {"heading"}
# Elements whose options come from `sourceType` + `sourceValue`. The runtime builds an
# option from each item as {name: item.label or item.name, value: item.value}
# (ui-builder js/model/config/option.ts), and only when a source type is set.
_OPTION_KINDS = {"select", "radiobox"}
_FOOTER = {"button"}
_CLEAR_DEFAULT = ("placeholder", "tooltip", "info-text")  # reset golden leftovers


def _config_value(el: dict, key: str):
    return next((c.get("value") for c in el.get("configs", []) if c.get("key") == key), None)


# Controls whose field-source config is NOT named `value`. A file-viewer holds its file
# in `src` (the platform's own empty state for it reads "Field source not set"), and
# _VALUE_TYPE already types file-viewer as File — so without this the control gets a
# data-model attribute but no field path, and an outputMap row targeting it silently
# keeps the raw field name instead of resolving to a value path.
#
# Shared with the surgical event editor (handlers/form_events.py), which has to CHECK the
# same paths against a live form: one rule, one place. Two copies would be a rule nothing
# enforces, and a wrong value path is accepted by the platform without any error at all.
_VALUE_CONFIG_KEY = fieldpath.VALUE_CONFIG_KEY
_value_key = fieldpath.value_key


_SKIP_OVERRIDE = {"type", "name", "options", "children", "configs", "events",
                  "columns", "cells", "hasHeader", "hasIndexColumn"}


def _build_element(spec: dict, ctx: dict, out: list) -> dict:
    """Build one element (flat) into `out`, recursing children with parentId set.
    PROCESIO uses a FLAT elements list + parentId (NOT nested `children`)."""
    kind = spec.get("type")
    if not kind:
        raise UsageError("each form element needs a 'type'")
    if kind == "table":
        return _build_table(spec, ctx, out)
    el = copy.deepcopy(_golden(kind))
    el["id"] = _new_id(ctx)
    el.pop("children", None)
    el["parentId"] = ctx.get("parent_id")
    section = el.get("section")
    if section not in ("header", "body", "footer"):
        section = "header" if kind in _HEADER else "footer" if kind in _FOOTER else "body"
    el["section"] = section
    configs = el.get("configs", [])
    for c in configs:
        c["id"] = _new_id(ctx)
        if c.get("key") == "visible":
            c["value"] = True
        if c.get("key") in ("required", "readonly"):
            c["value"] = False
        if c.get("key") in _CLEAR_DEFAULT:
            c["value"] = ""
    field = spec.get("name") or _field_slug(spec.get("label") or kind, kind)
    _set_config(configs, "name", field, ctx)
    _set_config(configs, "id", field, ctx)
    val_cfg = next((c for c in configs if c.get("key") == _value_key(kind)), None)
    if val_cfg and ctx.get("form_id"):
        # The field-path value segment MUST be the element's OWN `value` config id.
        # Verified against real forms (OMS, eTransport): the data-model value-attr id
        # equals the element's value config id. A fresh id here resolves to "Unknown"
        # in the process-designer trigger-map "Form variable" selector.
        vaid = val_cfg["id"]
        ctx.setdefault("value_attr_ids", {})[el["id"]] = vaid
        ctx.setdefault("field_paths", {})[field] = fieldpath.build(
            ctx["dm_root_id"], el["id"], vaid)
    for ck, cv in spec.items():
        if ck in _SKIP_OVERRIDE:
            continue
        key = _KEY_ALIASES.get(ck, ck)
        if key in _OVERRIDE_KEYS:
            _set_config(configs, key, cv, ctx)
    for ck, cv in (spec.get("configs") or {}).items():
        _set_config(configs, ck, cv, ctx)
    if "optionsSource" in spec:
        src = spec["optionsSource"] or {}
        st = {"json": "JSON", "static-list": "static-list", "url": "URL"}.get(
            str(src.get("type", "static-list")).lower(), "static-list")
        val = src.get("value")
        _set_config(configs, "sourceType", st, ctx)
        _set_config(configs, "sourceValue",
                    _options(val) if st == "static-list" and isinstance(val, list) else val, ctx)
    elif "options" in spec:
        _set_config(configs, "sourceType", "static-list", ctx)
        _set_config(configs, "sourceValue", _options(spec["options"]), ctx)
    if kind in _OPTION_KINDS and ctx.get("form_id"):
        # a Data Store read or a process can fill these options at run time: `rows` aimed
        # at the element writes its source (see _resolve_late_field_refs)
        src_val = next((c for c in configs if c.get("key") == "sourceValue"), None)
        src_type = next((c for c in configs if c.get("key") == "sourceType"), None)
        if src_val is not None and src_type is not None:
            ctx.setdefault("option_sources", {})[field] = (
                fieldpath.build(ctx["dm_root_id"], el["id"], src_val["id"]), src_type, src_val)
    _apply_events(spec, configs, ctx)
    _apply_element_style(spec, kind, configs, ctx)
    _apply_element_classes(spec, configs, ctx)
    # array-valued control -> its `value` defaults to an empty array + is typed isList,
    # so the runtime emits/sends an ARRAY (not a single object/null). See _value_is_list.
    if val_cfg is not None and _value_is_list(el):
        val_cfg["value"] = []
        val_cfg["isList"] = True
    out.append(el)
    # children -> FLAT with parentId; columns/tabs keep an ordered child-name list
    child_els = [_build_element(ch, {**ctx, "parent_id": el["id"]}, out)
                 for ch in spec.get("children") or []]
    if kind == "columns":
        _set_config(configs, "columns", [_config_value(ce, "name") for ce in child_els], ctx)
    elif kind == "tabs":
        _set_config(configs, "tabs", [_config_value(ce, "name") for ce in child_els], ctx)
    elif kind == "carousel":
        # like tabs: the carousel lists its slides by NAME; a slide missing from the list
        # exists and is never shown
        _set_config(configs, "slides", [_config_value(ce, "name") for ce in child_els], ctx)
    return el


def _build_table(spec: dict, ctx: dict, out: list) -> dict:
    """A table = the table element + a static-table-row + the row's cell controls,
    wired by `childrenIdPerColumn` (colId -> [cellElementId]). All FLAT in `out`."""
    el = copy.deepcopy(_golden("table"))
    el["id"] = _new_id(ctx)
    el.pop("children", None)
    el["parentId"] = ctx.get("parent_id")
    el["section"] = "body"
    configs = el.get("configs", [])
    for c in configs:
        c["id"] = _new_id(ctx)
        if c.get("key") == "visible":
            c["value"] = True
    name = spec.get("name") or _field_slug(spec.get("label") or "table", "table")
    _set_config(configs, "name", name, ctx)
    _set_config(configs, "id", name, ctx)
    if spec.get("label") is not None:
        _set_config(configs, "label", spec["label"], ctx)
    _set_config(configs, "hasHeader", bool(spec.get("hasHeader", True)), ctx)
    _set_config(configs, "hasIndexColumn", bool(spec.get("hasIndexColumn", False)), ctx)
    cols, col_ids = [], {}
    for col in spec.get("columns", []):
        cid = _new_id(ctx)
        col_ids[col["key"]] = cid
        cols.append({"id": cid, "key": col["key"], "label": col.get("label", col["key"])})
    _set_config(configs, "tableColumnsSourceType", "static-list", ctx)
    _set_config(configs, "tableColumnsSourceValue", cols, ctx)
    out.append(el)
    # the row: dynamic-table-row (user can add/remove rows) when spec.dynamic, else a
    # fixed static-table-row. Cells live in childrenIdPerColumn[colId] either way.
    dynamic = bool(spec.get("dynamic"))
    row = copy.deepcopy(_golden("dynamic-table-row" if dynamic else "static-table-row"))
    row["id"] = _new_id(ctx)
    row.pop("children", None)
    row["parentId"] = el["id"]
    row["section"] = "body"
    rcfg = row.get("configs", [])
    for c in rcfg:
        c["id"] = _new_id(ctx)
    rowname = name + "row"
    # every table and row name, so a query's `rows` aimed at one that cannot take them
    # (a static table) is refused instead of being saved to a path that shows nothing
    is_dynamic = bool(spec.get("dynamic"))
    ctx.setdefault("table_rows", {}).update({name: is_dynamic, rowname: is_dynamic})
    _set_config(rcfg, "name", rowname, ctx)
    _set_config(rcfg, "id", rowname, ctx)
    out.append(row)
    cipc: dict = {}
    for col in spec.get("columns", []):
        cell = col.get("cell")
        if not cell:
            continue
        ce = _build_element(dict(cell), {**ctx, "parent_id": row["id"]}, out)
        cipc[col_ids[col["key"]]] = [ce["id"]]
    _set_config(rcfg, "childrenIdPerColumn", cipc, ctx)
    if dynamic:
        # the dynamic row carries the add/remove affordances + its own column mirror
        _set_config(rcfg, "canAdd", True, ctx)
        _set_config(rcfg, "canRemove", True, ctx)
        _set_config(rcfg, "addText", spec.get("addText", "Add row"), ctx)
        _set_config(rcfg, "hasHeader", bool(spec.get("hasHeader", True)), ctx)
        _set_config(rcfg, "hasIndexColumn", bool(spec.get("hasIndexColumn", False)), ctx)
        _set_config(rcfg, "tableColumnsSourceType", "static-list", ctx)
        _set_config(rcfg, "tableColumnsSourceValue", cols, ctx)
        _apply_events(spec, rcfg, ctx)   # onTableRowAdded/Deleted events, if any
        source = next((c for c in rcfg if c.get("key") == "sourceValue"), None)
        if source and ctx.get("form_id"):
            path = fieldpath.build(ctx["dm_root_id"], row["id"], source["id"])
            ctx.setdefault("row_source_paths", {}).update({name: path, rowname: path})
    _set_config(configs, "rows", [rowname], ctx)
    return el


def _build_code(config: dict, ctx: dict) -> str:
    """Form-level CSS + JavaScript (the designer's 'Switch to code' editor) -> the
    encrypted `Data.code` blob. Accepts `css`/`javascript` (or a `code:{css,javascript}`
    object). Empty -> "" (forms render fine without it; verified live). The AES key comes
    from ctx['form_code_key'] (tests) or the key stored for the call's environment
    (form_code_keys: one per installation)."""
    code = config.get("code") if isinstance(config.get("code"), dict) else {}
    css = code.get("css", config.get("css"))
    js = code.get("javascript", config.get("javascript", config.get("js")))
    if not (css or js):
        return ""
    # the saved blob is encrypted, so a lint of the DTO cannot read it: check it here
    from tools.procesio import formlint
    for w in (formlint.lint_form_code_scope(css, js) + formlint.lint_form_code_runtime(css, js)
              + formlint.lint_form_code_sandbox(js)):
        _warn(ctx, w)
    key = ctx.get("form_code_key")
    if not key:
        # The key stored for THIS call's environment, never another installation's:
        # a blob encrypted with the wrong key blanks the form.
        from tools.procesio import form_code_keys
        key = form_code_keys.key_for(ctx.get("form_code_env"))
    from tools.procesio.dto.form import code_cipher
    return code_cipher.encrypt_code(js or "", css or "", key)


def _apply_theme(theme: list, overrides: dict) -> list:
    """Apply {cssVariable: value} overrides onto the shell theme (deep-copied). A group
    whose properties are {light, dark} (the Colors group, as the designer saves it) takes
    `theme` overrides on its light side; `themeDark` sets the dark side (_apply_dark)."""
    if not overrides:
        return theme
    theme = copy.deepcopy(theme)
    norm = _norm_vars(overrides)
    for section in theme or []:
        for prop in _group_props(section):
            cv = prop.get("cssVariable")
            if cv in norm:
                prop["value"] = norm[cv]
    return theme


# The texts the form runtime shows after a submit, an approval, or a failure (`Data.messages`,
# ui-builder model/index.ts getDefaultFormMessages). The designer lets a user edit only the
# `customizable` ones; NOT_FOUND and NOT_ALLOWED are shown when the form itself cannot be
# used. A type the shell does not carry (it was captured before NOT_AUTHORIZED existed) is
# added from the ui-builder default when a config sets it.
_EXTRA_MESSAGES = {
    "NOT_AUTHORIZED": {"title": "\U0001F512", "customizable": True,
                       "text": "Oops! You are not authorized to submit this form. <br />"
                               "Please contact the form administrator."},
}


def _message_type(key) -> str:
    """`SUBMIT_SUCCESS`, `submit_success`, `submitSuccess` and `submit-success` are one type."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(key or "").strip())
    return re.sub(r"[\s-]+", "_", text).upper()


def _build_messages(spec, base) -> list:
    """Config `messages` -> `Data.messages`: the platform defaults with the types the config
    names replaced. (A config without `messages` keeps the live form's on an edit: `base` is
    then the live list and `spec` is None.)

    `spec` maps a message type to its text, or to {text, title} (title is the line above the
    text, an emoji by default); a list of {type, text, title} is read the same way. Text may
    carry the same HTML the designer saves (`<br />`)."""
    messages = copy.deepcopy(base or [])
    if spec in (None, {}, []):
        return messages
    if isinstance(spec, list):
        if not all(isinstance(m, dict) and m.get("type") for m in spec):
            raise UsageError("messages as a list takes objects {type, text, title}")
        spec = {m["type"]: {k: v for k, v in m.items() if k != "type"} for m in spec}
    if not isinstance(spec, dict):
        raise UsageError("messages must map a message type to its text, e.g. "
                         "{\"SUBMIT_SUCCESS\": \"Thank you, we got your message.\"}")
    by_type = {m.get("type"): m for m in messages if isinstance(m, dict)}
    known = sorted({*by_type, *_EXTRA_MESSAGES})
    for raw_type, value in spec.items():
        mtype = _message_type(raw_type)
        current = by_type.get(mtype)
        if current is None and mtype in _EXTRA_MESSAGES:
            current = {"type": mtype, **copy.deepcopy(_EXTRA_MESSAGES[mtype])}
            messages.append(current)
            by_type[mtype] = current
        if current is None:
            raise UsageError(f"messages: {raw_type!r} is not a form message type; use one of "
                             f"{', '.join(t for t in known if t)}")
        if not current.get("customizable"):
            editable = sorted(t for t, m in {**by_type, **_EXTRA_MESSAGES}.items()
                              if t and m.get("customizable"))
            raise UsageError(f"messages: {mtype} is shown when the form itself cannot be used, "
                             f"and the designer does not offer it; set one of "
                             f"{', '.join(editable)}")
        fields = value if isinstance(value, dict) else {"text": value}
        unknown = sorted(set(fields) - {"text", "title"})
        if unknown:
            raise UsageError(f"messages.{raw_type}: takes `text` and `title`, not {unknown}")
        for key in ("text", "title"):
            if key in fields:
                if not isinstance(fields[key], str):
                    raise UsageError(f"messages.{raw_type}.{key} must be text")
                current[key] = fields[key]
    return messages


def _norm_vars(overrides: dict) -> dict:
    return {(k if k.startswith("--") else f"--{k}"): v for k, v in (overrides or {}).items()}


def _group_props(group: dict, mode: str = "light") -> list:
    """A theme group's CSSProperty list; for a {light, dark} group, the `mode` side."""
    props = (group or {}).get("properties")
    if isinstance(props, dict):
        props = props.get(mode)
    return [p for p in props or [] if isinstance(p, dict)]


def _unknown_theme_vars(theme: list, overrides: dict) -> list:
    """Override keys the theme does not define: they would be dropped without a word."""
    known = {p.get("cssVariable") for g in theme or [] for p in _group_props(g)}
    return sorted(k for k in _norm_vars(overrides) if k not in known)


def _warn(ctx, message: str) -> None:
    """A non-blocking build finding. `ctx["_build_warnings"]` is a list the caller created
    before any copy of ctx was made, so every copy appends to the same one."""
    found = ctx.get("_build_warnings") if isinstance(ctx, dict) else None
    if isinstance(found, list) and message not in found:
        found.append(message)


# DARK_PALETTE — the 16 dark-mode color variables (ui-builder theme.ts DARK_PALETTE).
# A form carries both a light and a dark palette; the runtime swaps by themeMode
# (store state themeMode/activeThemeMode; getPaletteStyleSheet injects the active one).
# Persisted INSIDE the single `theme` array on the COLORS group as {light, dark}
# (see _apply_dark). Emitted only when the caller opts in via config `dark`/`themeDark`.
_DARK_PALETTE = {
    "--c-primary": "#4663f5", "--c-primary-variant": "#8aa0ff",
    "--c-error": "#ff6b6b", "--c-success": "#32d583", "--c-info": "#53b1fd",
    "--c-neutral--900": "#f8fafd", "--c-neutral--800": "#f2f5fa",
    "--c-neutral--700": "#c8cfdb", "--c-neutral--600": "#b0b8c4",
    "--c-neutral--500": "#98a0ae", "--c-neutral--400": "#3b4557",
    "--c-neutral--300": "#2a3241", "--c-neutral--200": "#222936",
    "--c-neutral--100": "#1a202b", "--c-neutral--50": "#0b0e14",
    "--c-neutral--0": "#141922",
}


def _apply_dark(theme_list: list, overrides: dict) -> list:
    """Enable dark mode on a built theme: turn the COLORS group's `properties` into a
    {light, dark} ModeProperties object (the shape ui-builder's getPaletteStyleSheet reads).
    light = the theme-applied color props; dark = the same props with values from the 16-var
    DARK_PALETTE plus any caller `themeDark` overrides, keyed by cssVariable. Every other
    group keeps a flat CSSProperty[]. themeMode is editor-only and never persisted."""
    theme_list = copy.deepcopy(theme_list)
    for group in theme_list or []:
        props = group.get("properties")
        if str(group.get("label", "")).strip().lower() == "colors" and isinstance(props, dict):
            # the shell already carries the designer's own dark palette: only the
            # caller's themeDark overrides change it
            norm = _norm_vars(overrides)
            for pr in props.get("dark") or []:
                if pr.get("cssVariable") in norm:
                    pr["value"] = norm[pr["cssVariable"]]
            return theme_list
    dark_vals = {**_DARK_PALETTE, **(overrides or {})}
    dark_vals = {(k if k.startswith("--") else f"--{k}"): v for k, v in dark_vals.items()}
    for group in theme_list or []:
        if str(group.get("label", "")).strip().lower() == "colors":
            light = group.get("properties")
            if isinstance(light, list):
                dark = [{**pr, "value": dark_vals.get(pr.get("cssVariable"), pr.get("value"))}
                        for pr in light]
                group["properties"] = {"light": light, "dark": dark}
            break
    return theme_list


_STR = "0317bfee-b2f5-4bde-bfe8-121212121214"
_BOOL = "0317bfee-b2f5-4bde-bfe8-121212121210"
_INT = "0317bfee-b2f5-4bde-bfe8-121212121211"
_DT = "0317bfee-b2f5-4bde-bfe8-121212121218"
_FILE = "10c6ac59-3929-49e6-99dc-121212121219"
_JSON = "0317bfee-b2f5-4bde-bfe8-121212121220"
# PROCESIO's generic Object type. A select's STATIC option list is a list of these in
# the data model (designer capture, 2026-10-01).
_OBJECT = "0317bfee-b2f5-4bde-bfe8-121212121221"
# A config of type `function` (stepper goToNextStep/goToPreviousStep, the side panel's
# open/close) is callable from form JS only when its data-model attribute has this type:
# the runtime builds the callable for dataTypeId FUNCTION and nothing else, so a function
# typed as a string throws "... is not a function". The designer also hides it
# (user-playground Form.model.ts, NonPrimitives.FUNCTION).
_FUNCTION = "1c2fd144-836e-419a-aa25-9e624a4c7e40"
_BOOL_CFG = {"visible", "readonly", "required", "submit", "multiple", "searchable",
             "clearable", "hasNow", "disabledIfFormIsInvalid", "canAdd", "canRemove",
             "outlined", "disabled",
             # document-signing toggles (the designer types a config by its value)
             "allowDecline", "setupEditable", "fieldsEditable"}
_INT_CFG = {"maxFileSize"}
_VALUE_TYPE = {"number-input": _INT, "checkbox": _BOOL, "datetime-input": _DT,
               "file-upload": _FILE, "file-viewer": _FILE, "chat": _JSON}
# Controls whose `value` is a JSON ARRAY -> DM attr isList:true + value config default [].
# Inherently array-valued: chat + the array elements (list/table/dynamic-table-row).
# Array-valued ONLY when multiple:true: file-upload/select. Confirmed by Liza (PROCESIO):
# a multiple file-upload MUST be isList + default [] or the form sends a single object and
# a List<File> process input fails at launch ("... item is not an array: StartObject").
_VALUE_LIST = {"chat", "list", "table", "dynamic-table-row"}
_MULTIPLE_ARRAY_TYPES = {"file-upload", "select"}

def _value_is_list(el: dict) -> bool:
    t = el.get("type")
    if t in _VALUE_LIST:
        return True
    if t in _MULTIPLE_ARRAY_TYPES:
        return bool(next((c.get("value") for c in el.get("configs", [])
                          if c.get("key") == "multiple"), None))
    return False
# Configs that get NO data-model attribute. `sourceType` / `sourceValue` used to be here,
# grouped with the layout configs, but the designer writes both into the data model, and
# only data-model attributes reach `ProcesioForm` in form JS: with them skipped, a script
# on an API-built form could never read a select's options (measured live 2026-10-01;
# FORM-DEV-GUIDE/08, "A script reads a select's options and gets nothing").
_SKIP_DM_ATTR = {"options", "childrenIdPerColumn",
                 "tableColumnsSourceValue", "tableColumnsSourceType", "rows", "columns",
                 "tabs", "slides", "style",
                 # a document-signing element's design (exposed: false): the designer gives
                 # them no attribute, and the envelope is seeded from the saved form instead
                 "templateSigners", "templateSpots", "blockFields"}


def _attr_name(key: str) -> str:
    """Data-model attribute name = camelCase of the config key (PROCESIO compiles
    `info-text` -> `infoText`). Single-word keys pass through unchanged."""
    parts = str(key).split("-")
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:] if p)


def _dm_attr(name, aid, type_id, parent, is_list=False):
    return {"id": aid, "name": name, "displayName": name, "dataTypeId": type_id,
            "isDataModel": False, "isList": is_list, "isProcesio": False,
            "isPublic": False, "parentDataTypeId": parent, "jsonProperty": None,
            "attributes": [], "hidden": type_id == _FUNCTION}


def _dm_shape(el: dict, c: dict) -> tuple[str, bool] | None:
    """(dataTypeId, isList) of the data-model attribute one element config gets, or None
    when it gets none. Shared by form-create and form-add-element, so the two can never
    disagree about what the designer would write.

    `sourceValue` follows a designer capture: a STATIC option list is a list of Objects.
    A JSON or URL source has not been captured from the designer, so its `sourceValue`
    stays out rather than be given a guessed type. `sourceType` is a plain string."""
    k = c.get("key")
    if not k or k.endswith("Events") or k in _SKIP_DM_ATTR:
        return None
    if k == "sourceValue":
        if el.get("type") == "dynamic-table-row":
            return _OBJECT, True   # designer capture: present on every dynamic row, set or not
        return (_OBJECT, True) if isinstance(c.get("value"), list) else None
    vkey = _value_key(el.get("type"))
    if k == vkey:
        return _VALUE_TYPE.get(el.get("type"), _STR), _value_is_list(el)
    if c.get("type") == "function":
        return _FUNCTION, False
    return (_BOOL if k in _BOOL_CFG else _INT if k in _INT_CFG else _STR), False


def _build_data_model(form_id: str, elements: list, ctx: dict) -> dict:
    """Build the form's `Data.dataModel` mirror. PROCESIO backs every form control
    with a data-model attribute: root "form" (id=form_id) -> `fields` container
    (id=_FIELDS_NS) -> one sub-model per element (id=elementId) -> an attribute per
    config (incl. `value`). RUN_PROCESS/MAP triggers reference fields by the path
    formId.fields.elementId.valueAttrId, and the runtime stores the field value in
    that attribute. Without this, the designer shows raw guids and values don't flow."""
    dm = copy.deepcopy(_shell().get("dataModel") or {})
    dm["id"] = form_id
    dm["name"] = dm.get("name") or "form"
    attrs = dm.get("attributes") or []
    fields = next((a for a in attrs if a.get("id") == _FIELDS_NS), None)
    if fields is None:
        fields = {"id": _FIELDS_NS, "dataTypeId": _FIELDS_NS, "name": "fields",
                  "displayName": "fields", "isDataModel": True, "isList": False,
                  "isProcesio": False, "isPublic": True, "jsonProperty": None,
                  "attributes": []}
        attrs.append(fields)
        dm["attributes"] = attrs
    fields["parentDataTypeId"] = form_id
    val_ids = ctx.get("value_attr_ids", {})
    submodels = []
    for el in elements:
        eid = el["id"]
        nm = next((c.get("value") for c in el.get("configs", []) if c.get("key") == "name"), None) or eid
        sub = {"id": eid, "dataTypeId": eid, "name": nm, "displayName": nm,
               "isDataModel": True, "isList": False, "isProcesio": False,
               "isPublic": False, "parentDataTypeId": _FIELDS_NS, "jsonProperty": None,
               "attributes": []}
        for c in el.get("configs", []):
            shape = _dm_shape(el, c)
            if shape is None:
                continue
            # The data-model attribute id MUST equal the element's config id for that
            # key (verified against real forms: every fields sub-model attr id == the
            # element's config id; 15/16 in OMS vs 0/16 with fresh ids -> "Unknown" in
            # the trigger-map UI). Reuse the config's own id.
            aid = c.get("id") or _new_id(ctx)
            sub["attributes"].append(
                _dm_attr(_attr_name(c["key"]), aid, shape[0], eid, shape[1]))
        submodels.append(sub)
    fields["attributes"] = submodels
    # Every top-level attribute (instance, flow, fields, preventFormSubmit, browserTitle — the
    # set the designer's generateFormDataModel writes) hangs off the root.
    for a in attrs:
        a["parentDataTypeId"] = form_id
    return dm


# The designer writes "1" for a form it creates (user-playground Builder.component.vue: a new
# form gets FormDataModelAttributeFormatVersion.VERSION_1 = "same attribute as name"). A form
# with NO version is read as the legacy "0" format, and the designer's next save lower-cases
# every field attribute (measured on QA 2026-09-25: `RequestText` -> `requesttext`), which
# breaks any form script that addresses the field by its real name. This builder names field
# attributes exactly as the element name, i.e. format "1", so it must say so.
_DM_FORMAT_VERSION = "1"

# Who works a step and who approves it, read the way the designer does before it saves
# (ui-builder form-builder/assignee::getElementAssignees and approval::getElementApprovers).
_ASSIGNEE_KEYS = ("assignee", "assigneeReplacement", "additionalAssignment")
_APPROVER_KEYS = ("approver", "approverReplacement", "additionalApprovers")
_ASSIGNEE, _APPROVER = 1, 2


def _unique_ids(values) -> list:
    users: list = []
    for uid in values:
        if isinstance(uid, str) and uid.strip() and uid not in users:
            users.append(uid)
    return users


def _step_users(el: dict, keys: tuple) -> list:
    values: list = []
    for key in keys:
        value = _config_value(el, key)
        values.extend(value if isinstance(value, list) else [value])
    return _unique_ids(values)


def _hidden_by_config(el: dict) -> bool:
    # ui-builder elementAvailability::isElementHiddenByConfig: hidden only when `visible` is
    # present and falsy.
    visible = next((c.get("value") for c in el.get("configs", []) if c.get("key") == "visible"),
                   None)
    return any(c.get("key") == "visible" for c in el.get("configs", [])) and not visible


def _approver_steps(el: dict, by_id: dict) -> list:
    """[(stepId, users)] for one element, as ui-builder approval::getElementApproversByStepId.

    A dynamic table row does not approve as itself: each entry of its `approvalSteps` with a
    `rowIndex` is its own step (id = the step id, users = approver + approverReplacement), and
    only while the row sits in a table and is not hidden (model/config/table/approvals.ts::
    getDynamicRowApprovalSteps). Every other element is one step under its own id.
    """
    if el.get("type") != "dynamic-table-row":
        return [(el["id"], _step_users(el, _APPROVER_KEYS))]
    parent = by_id.get(el.get("parentId"))
    if not parent or parent.get("type") != "table" or _hidden_by_config(el):
        return []
    steps = _config_value(el, "approvalSteps") or []
    out = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict) or step.get("rowIndex") is None or not step.get("id"):
            continue
        replacement = step.get("approverReplacement") or []
        out.append((step["id"], _unique_ids([step.get("approver"), *replacement])))
    return out


def derive_assignees(elements: list) -> list:
    """The form's top-level `Assignees`, built like the designer's save.

    ASSIGNEE (1) steps first, then APPROVER (2) steps, `orderId` counting 1, 2, 3 within each
    list, a step only when it has users, each step id once, users sent as `{userId}` only (the
    platform fills in the names). Mirrors ui-builder utils/formBuilder/payload.ts::
    getFormBuilderUsersFullData and user-playground Builder.component.vue::save. Checked against
    19 designer-saved forms on QA (2026-10-05), dynamic-row approvals included: identical.
    The designer also drops users who are not in the workspace; that needs a live lookup and is
    not done here.
    """
    by_id = {e.get("id"): e for e in elements}
    out: list = []
    for kind in (_ASSIGNEE, _APPROVER):
        order, seen = 0, set()
        for el in elements:
            steps = ([(el["id"], _step_users(el, _ASSIGNEE_KEYS))] if kind == _ASSIGNEE
                     else _approver_steps(el, by_id))
            for step_id, users in steps:
                if not users or step_id in seen:
                    continue
                seen.add(step_id)
                order += 1
                out.append({"stepId": step_id, "orderId": order, "type": kind,
                            "users": [{"userId": u} for u in users]})
    return out


def _assignee_key(rows) -> list:
    """Assignees compared by what routes a step (names and key casing ignored)."""
    out = []
    for r in rows or []:
        g = {str(k).lower(): v for k, v in r.items()}
        users = [str({str(k).lower(): v for k, v in u.items()}.get("userid")) for u in g.get("users") or []]
        out.append((str(g.get("stepid")), int(g.get("orderid") or 0), int(g.get("type") or 0), tuple(users)))
    return out


def reconcile_assignees(current: list, before: list, after: list) -> tuple[list, dict | None]:
    """(the Assignees to save, a report or None) for a surgical change from `before` to `after`
    elements.

    The designer re-derives the list on every save, so a surgical edit that echoes the old list
    leaves a removed approver still routed, or a new approval control unrouted. Only a change
    that alters the derived routing re-derives it, and then the WHOLE list is saved as the
    designer would save it; any other edit keeps `current` byte-for-byte, so it never rewrites
    routing it did not touch."""
    derived = derive_assignees(after)
    if _assignee_key(derive_assignees(before)) == _assignee_key(derived):
        return current, None
    return derived, {"rederived": True, "before": _assignee_key(current),
                     "after": _assignee_key(derived)}


def build(config: dict, ctx: dict) -> dict:
    ctx = dict(ctx)
    ctx["form_id"] = ctx.get("form_id") or _new_id(ctx)
    shell = _shell()
    # The designer's field-name resolver walks from the "form" handle variable
    # (Data.variables[0]) into Data.dataModel. So the dataModel ROOT id, the
    # field-path first segment, AND variables[0].id MUST be the SAME id, else a stored
    # field path can't be turned back into its name -> input shows the raw guid, output
    # shows blank (live-confirmed: variables[0]=65396456 but a fresh root id => unresolved).
    # The shell ships the FORM-scope root (scopes:["FORM"]) as that shared id; derive the
    # root from it so the three always agree. It is still != the form template id (what the
    # earlier "root != form id" fix required), so both invariants hold.
    _form_var = (shell.get("variables") or [{}])[0]
    ctx["dm_root_id"] = (ctx.get("dm_root_id") or _form_var.get("dataType")
                         or _form_var.get("id") or _new_id(ctx))
    ctx["field_paths"] = {}
    ctx["value_attr_ids"] = {}
    # Created here, not with setdefault where a table is built: a table inside a section,
    # column or tab is built with a COPY of ctx, and a dict first created on the copy is
    # lost, so the query wiring would never see that table.
    ctx["row_source_paths"] = {}
    ctx["table_rows"] = {}
    ctx["option_sources"] = {}
    # The PUT replaces the whole template, so a save without `Queries` deletes them. A
    # config that lists `queries` decides them; one that does not keeps whatever the edit
    # read from the live form, and a create sends none.
    if "queries" in config:
        queries = [form_queries.from_config(q, lambda: _new_id(ctx)) for q in config["queries"] or []]
        form_queries.check(queries)
    else:
        queries = ctx.get("live_queries") or None
    ctx["queries"] = queries or []
    elements: list = []
    for e in config.get("elements", []):
        _build_element(e, ctx, elements)
    # The form's own triggers (onLoad, before / after submit). A config that lists `events`
    # decides them; one that does not keeps the live form's (an edit) or the shell's (a
    # create), because the PUT replaces the whole template and would drop them.
    if "events" in config:
        form_events = _form_events(config["events"], ctx)
    elif ctx.get("live_events") is not None:
        # the rebuild gives every element a new id: point the kept events at them
        form_events = _remap_live_events(ctx["live_events"], ctx.get("live_elements"),
                                         elements, ctx)
    else:
        form_events = shell.get("events", [])
    _resolve_late_field_refs(elements, ctx, form_events)
    data = {
        "code": _build_code(config, ctx),
        "theme": _apply_theme(shell.get("theme"), config.get("theme")),
        "events": form_events,
        "images": shell.get("images", {"logo": None, "header": None}),
        "elements": elements,
        # A config that lists `messages` changes those types; one that does not keeps the
        # live form's (an edit, the PUT replaces the whole template) or the defaults.
        "messages": _build_messages(config.get("messages"),
                                    ctx["live_messages"] if ctx.get("live_messages") is not None
                                    else shell.get("messages")),
        "dataModel": _build_data_model(ctx["dm_root_id"], elements, ctx),
        "variables": shell.get("variables"),
        "browserTitle": config.get("browserTitle", config["name"]),
        "hideBranding": bool(config.get("hideBranding", False)),
        "dataModelAttributeFormatVersion": _DM_FORMAT_VERSION,
    }
    _resolve_model_paths(data)
    strip_typed_marks(data["elements"], data.get("events"))
    if config.get("chainConfig") is not None:
        data["chainConfig"] = config["chainConfig"]
    # Dark theme: the dark palette is persisted INSIDE the single `theme` array, as the
    # COLORS group's {light, dark} ModeProperties. The shell theme is the designer's own
    # getDefaultTheme() (sync_theme.py), which carries both sides on every form, as a form
    # saved in the designer does; `themeDark` overrides the dark side. themeMode is
    # editor-only and never saved. An older flat shell still gets the opt-in conversion.
    if config.get("dark") or config.get("themeDark") is not None or config.get("themeMode") == "dark":
        data["theme"] = _apply_dark(data["theme"], config.get("themeDark"))
    for key, label in (("theme", "theme"), ("themeDark", "themeDark")):
        unknown = _unknown_theme_vars(shell.get("theme"), config.get(key))
        if unknown:
            _warn(ctx, f"{label} sets {', '.join(unknown)}, which the form theme does not define, "
                       f"so the form ignores {'it' if len(unknown) == 1 else 'them'}. The theme "
                       f"follows the designer's ui-builder (dto/form/theme_source.json).")
    # Guard the field-name-resolution invariant (see dm_root_id above): the dataModel
    # root and every field-path root must equal the form handle variable id, or the
    # designer renders process<->form maps as raw guids/blanks. Fail loudly here so a
    # future change can't silently reintroduce the bug.
    _fv = (data.get("variables") or [{}])[0].get("id")
    if data["dataModel"].get("id") != _fv:
        raise UsageError(f"form data-model root {data['dataModel'].get('id')!r} must "
                         f"equal the form handle variable id {_fv!r}")
    _bad = [p for p in ctx["field_paths"].values() if not str(p).startswith(f"{_fv}.")]
    if _bad:
        raise UsageError(f"form field paths must start with the form root {_fv!r}: {_bad[:3]}")
    # An explicit `assignees` list still wins verbatim; otherwise derive it the way the
    # designer's save does, so an approver actually receives the approval step.
    assignees = config["assignees"] if "assignees" in config else derive_assignees(elements)
    # The designer saves a form that involves users as a USER_TASK. Only fill the gap when
    # the caller did not choose a type.
    if "type" in config:
        ftype = config["type"]
    else:
        involves_users = bool(assignees) or any(e.get("type") == "assignee" for e in elements)
        ftype = "usertask" if involves_users else "general"
    dto = {
        "Id": ctx["form_id"],
        "Name": config["name"],
        "IsPrivate": _is_private(config, ctx),
        "Type": _FORM_TYPE.get(str(ftype).strip().lower(), ftype),
        "Status": 1 if config.get("publish", True) else 0,
        "State": bool(config.get("enabled", True)),
        "Assignees": assignees,
        "Data": data,
        "CustomUrl": _custom_url_request(config, ctx),
    }
    if queries is not None:
        dto["Queries"] = queries
    return dto


def _is_private(config: dict, ctx: dict) -> bool:
    """Whether the form is built private. The config's own `isPrivate` always decides. Without
    one the form is open to anyone, unless the caller asked for the careful default
    (--default-private): then a new form is private, and an edited one keeps what it has."""
    if "isPrivate" in config:
        return bool(config["isPrivate"])
    if not ctx.get("_default_private"):
        return False
    return bool(ctx.get("live_is_private", True))


def _custom_url_request(config: dict, ctx: dict):
    """The custom URL record a config's `publicUrl` asks for, or None.

    The form POST and PUT ignore this field (the record is a separate entity, created after
    the save by _create / _edit through /api/CustomUrl/FormTemplate). It is written here so a
    dry run shows the request and the read-back can tell a link that was asked for and not
    made (_persist_check)."""
    wanted = publicurl.requested_slug(config.get("publicUrl"), config.get("name") or "")
    if not wanted:
        return None
    if config.get("isPrivate"):
        _warn(ctx, "publicUrl on a private form: its link answers \"Form not found\" to anyone "
                   "not signed in to the workspace (there is no sign-in prompt). Leave isPrivate "
                   "off for a link people open anonymously.")
    if not config.get("enabled", True):
        # a draft (publish false) is reported by _lint already
        _warn(ctx, "publicUrl on a disabled form (enabled false): the link answers \"Form not "
                   "found\" until the form is enabled.")
    return {"EntityId": ctx["form_id"], "EntityType": publicurl.ENTITY_FORM,
            "Type": publicurl.TYPE_ENTITY, "Url": wanted}


def _collect_process_ids_config(config: dict, out: set) -> None:
    """Every process a RUN_PROCESS event names, on the elements and on the form itself."""
    _collect_process_ids(config.get("elements"), out)
    _collect_process_ids([{"events": config.get("events") or []}], out)


def _collect_process_ids(elements: list, out: set) -> None:
    for e in elements or []:
        for ev in e.get("events") or []:
            if (ev.get("do") or "").strip().lower() in ("process", "run_process") and ev.get("processId"):
                out.add(ev["processId"])
        _collect_process_ids(e.get("children"), out)
        for col in e.get("columns") or []:
            if col.get("cell"):
                _collect_process_ids([col["cell"]], out)


def _collect_write_stores(elements: list, out: set) -> None:
    """Every Data Store an ADD / UPDATE / DELETE event writes, on elements (with their
    children and table cells) and on the form itself."""
    for e in elements or []:
        for ev in e.get("events") or []:
            if (str(ev.get("do") or "").lower() in ("datastore", "data_store", "run_data_store_operation",
                                                     "run_data_store")
                    and str(ev.get("operation") or "").upper() in _DS_WRITES
                    and ev.get("dataStoreId")):
                out.add(ev["dataStoreId"])
        _collect_write_stores(e.get("children"), out)
        _collect_write_stores([c["cell"] for c in e.get("columns") or [] if c.get("cell")], out)


def _store_columns(client, store_id: str) -> dict:
    """{names, pk}: the store's own columns (display names) and its primary key."""
    try:
        body = client.get(f"/api/DataStore/{store_id}")
    except Exception as e:  # noqa: BLE001
        raise UsageError(f"a Data Store event writes store {store_id!r}, which could not be "
                         f"read ({e}); check the dataStoreId.")
    if isinstance(body, dict) and isinstance(body.get("result"), dict):
        body = body["result"]
    cols = [c for c in (body.get("columns") or []) if isinstance(c, dict) and not c.get("isSystemColumn")]
    return {"names": [c.get("name") for c in cols],
            "pk": [c.get("name") for c in cols if c.get("isPrimaryKey")]}


def _prepare_ctx(client, config: dict) -> dict:
    """Impure pre-build step (has the live client): resolve every process referenced by a
    RUN_PROCESS event to its variable name->id map, so the builder can wire inputMap/
    outputMap by GUID (the backend rejects variable names). Fail loud on a bad processId.
    Also records the call's environment, which decides the form-code-key."""
    env = getattr(client, "env", None)
    ctx: dict = {"form_code_env": env.get("name") if isinstance(env, dict) else None}
    stores: set = set()
    _collect_write_stores([*(config.get("elements") or []),
                           {"events": config.get("events") or []}], stores)
    if stores:
        ctx["ds_columns"] = {sid: _store_columns(client, sid) for sid in sorted(stores)}
    pids: set = set()
    _collect_process_ids_config(config, pids)
    if not pids:
        return ctx
    pvars: dict = {}
    lists: dict = {}
    notes: dict = {}
    for pid in pids:
        try:
            # a form starts the active version, so its variables are the ones a map can fill
            body = processread.read_as_caller(client, pid, VARIABLES_ONLY)
        except Exception as e:  # noqa: BLE001
            raise UsageError(f"RUN_PROCESS references process {pid!r} which could not be "
                             f"fetched ({e}); check the processId.")
        active = processread.active_of(body)
        if active:
            notes[pid] = (f" (in active version {active['number']}, which is what a form runs; a variable only the "
                          "draft has needs a new version: process-version-save, then process-version-activate)")
        if isinstance(body, dict) and "flow" not in body and isinstance(body.get("result"), dict):
            body = body["result"]
        flow = body.get("flow") if isinstance(body, dict) else None
        src = flow if isinstance(flow, dict) else (body if isinstance(body, dict) else {})
        variables = src.get("variables") or []
        pvars[pid] = {v.get("name"): v.get("id") for v in variables if v.get("name")}
        # whether each variable holds a list: the process side of a map row says so (isList)
        lists[pid] = {v.get("id"): bool(v.get("isList")) for v in variables if v.get("id")}
    ctx["process_vars"] = pvars
    ctx["process_var_lists"] = lists
    ctx["process_versions"] = notes
    return ctx


def _extract_id(resp, dto):
    if isinstance(resp, dict) and (resp.get("id") or resp.get("Id")):
        return resp.get("id") or resp.get("Id")
    if isinstance(resp, str) and resp.strip():
        return resp.strip().strip('"')
    return dto.get("Id") if isinstance(dto, dict) else None


def _live_form(client, resource_id) -> dict:
    body = client.get(f"/api/FormTemplate/{resource_id}")
    if isinstance(body, dict) and isinstance(body.get("result"), dict):
        body = body["result"]
    if not isinstance(body, dict) or "data" not in body:
        raise UsageError(f"could not read form {resource_id!r} to keep its saved queries, "
                         f"form events and messages; nothing was written")
    return body


def _edit_ctx(client, resource_id, config, ctx):
    """What an edit carries over from the LIVE form: its saved queries, its own events
    (onLoad, before / after submit) and its messages (the thank-you after a submit, ...),
    each unless the config lists it. A config that lists all three is not read against the
    live form at all. Shared with the dry-run preview."""
    ctx = dict(ctx)
    ctx["form_id"] = resource_id
    keeps_privacy = bool(ctx.get("_default_private")) and "isPrivate" not in config
    # An edit that may not remove elements has to know which ones the live form has.
    guards = "_live" in ctx and not ctx.get("_allow_remove")
    if guards or keeps_privacy or any(key not in config for key in ("queries", "events", "messages")):
        live = _live_form(client, resource_id)
        if guards:
            live_data = live.get("data") if isinstance(live.get("data"), dict) else {}
            ctx["_live"]["form_elements"] = list(_element_configs_by_name(live_data.get("elements") or []))
        if keeps_privacy:
            ctx["live_is_private"] = bool(live.get("isPrivate"))
        if "queries" not in config:
            ctx["live_queries"] = live.get("queries") or []
        if "events" not in config:
            ctx["live_events"] = (live.get("data") or {}).get("events") or []
            ctx["live_elements"] = (live.get("data") or {}).get("elements") or []
        messages = (live.get("data") or {}).get("messages")
        if "messages" not in config and isinstance(messages, list) and messages:
            ctx["live_messages"] = messages
        ctx["live_workspace_id"] = live.get("workspaceId")
    return ctx


def _public_url_after_save(client, dto, ctx, workspace_id=None) -> dict | None:
    """Create the public link a config's `publicUrl` asked for (dto CustomUrl), once the form
    is saved. The outcome goes to the validation report (`after_save`) and to
    ctx["_public_url"]; a refusal is reported, never raised, because the form already exists."""
    wanted = (dto or {}).get("CustomUrl") if isinstance(dto, dict) else None
    if not isinstance(wanted, dict) or not wanted.get("Url"):
        return None
    form_id = dto.get("Id")
    if workspace_id is None:
        try:
            workspace_id = (_live_form(client, form_id) or {}).get("workspaceId")
        except Exception:  # noqa: BLE001 - the client's own scope is the fallback
            workspace_id = getattr(client, "workspace_id", None) or (
                getattr(client, "profile", None) or {}).get("workspace_id")
    from tools.procesio import config as pconfig
    # a slug made from the form name may already be taken (names repeat, slugs are unique in a
    # workspace) or still be refused: then a shorter one ending in the form id's first block
    # is tried. A chosen slug stays.
    derived = wanted["Url"] == publicurl.slug(dto.get("Name"))
    report = publicurl.ensure(client, form_id, workspace_id, wanted["Url"],
                              pconfig.forms_base(getattr(client, "profile", None)),
                              fallback_slug=publicurl.fallback_slug(wanted["Url"], form_id)
                              if derived else None)
    ctx["_public_url"] = report
    validation = ctx.get("_validation")
    if isinstance(validation, dict):
        for check in validation.get("after_save") or []:
            if check.get("check") == "public URL":
                check.clear()
                check.update({"check": "public URL", **report})
    return report


def _forms_host(client) -> str | None:
    """The forms host of the installation this client talks to, or None when it is not known.

    It comes from the active environment. A profile that names its own Web API host and no
    forms host is reaching an installation the environment does not describe, and the
    environment's forms host would then be another installation's: no link is better than a
    link to the wrong one."""
    own = getattr(client, "own_urls", None)
    if own is not None and "web_base" in own and "forms_base" not in own:
        return None
    from tools.procesio import config as pconfig
    return pconfig.forms_base(getattr(client, "profile", None))


def _link(client, stored) -> dict | None:
    """Where the saved form opens, and for whom (the `form_link` of a create / edit result)."""
    body = stored.get("result") if isinstance(stored, dict) and isinstance(
        stored.get("result"), dict) else stored
    if not isinstance(body, dict) or not body.get("id"):
        return None
    host = _forms_host(client)
    if not host:
        return None
    record = body.get("customUrl") if isinstance(body.get("customUrl"), dict) else {}
    out = {"url": publicurl.links(host, body["id"], body.get("workspaceId"),
                                  record.get("tinyUrl"))["link"]}
    if body.get("status") != 1:
        out["opens_for"] = "nobody yet: the form is a draft (publish it first)"
    elif body.get("state") is False:
        out["opens_for"] = "nobody: the form is disabled"
    elif body.get("isPrivate"):
        out["opens_for"] = ("people signed in to PROCESIO who belong to the form's workspace; "
                            "anyone else sees \"Form not found\"")
    else:
        out["opens_for"] = "anyone who has the link, without a login"
    return out


def _create(client, dto, ctx):
    """POST the form, then create its public link when the config asked for one."""
    method, path = COMPONENT.create_endpoint
    resp = client.request(method, path, body=dto)
    _public_url_after_save(client, dto, ctx)
    return resp


def _edit(client, resource_id, config, ctx):
    ectx = _edit_ctx(client, resource_id, config, ctx)
    dto = build(config, ectx)
    gone = _gone_elements(dto, (ctx.get("_live") or {}).get("form_elements"))
    if gone and not ctx.get("_allow_remove"):
        from tools.procesio.errors import RemovalBlocked
        from tools.procesio.handlers.dto_actions import removal_text
        raise RemovalBlocked(removal_text("form", {"element(s)": gone}, "nothing was written"),
                             {"element(s)": gone})
    client.put("/api/FormTemplate", dto)
    ctx["_sent_dto"] = dto   # for persist_check on the read-back
    _public_url_after_save(client, dto, ctx, ectx.get("live_workspace_id"))
    return client.get(f"/api/FormTemplate/{resource_id}")


# What form-create and a dry run report under `validation`. PROCESIO has no pre-save
# validator for a form, unlike a process (POST /api/Projects/validate): the FormTemplate API
# has no validate route and accepts any well-formed DTO, including one the designer cannot
# render. These are the checks this tool runs instead.
_NO_SERVER_VALIDATOR = (
    "PROCESIO has no pre-save validator for forms: the platform accepts any well-formed "
    "form, including one the designer cannot render or a field "
    "reference that points at nothing. The checks below are the ones this tool ran; their "
    "findings are under `warnings`.")


def _validate(client, dto, ctx) -> dict:
    """The validation report for a form: the checks that ran before the save, and the ones
    that run on the read-back after it. Pure (no request); the create hook fills in the
    after-save results it owns (the public link)."""
    findings = len(_lint(dto)) + len(ctx.get("_build_warnings") or [])
    report: dict = {
        "server_validator": False,
        "note": _NO_SERVER_VALIDATOR,
        "checks": [
            {"check": "config schema", "result": "passed",
             "covers": "the JSON Schema of the form config"},
            {"check": "build", "result": "passed",
             "covers": "every form field an event names exists; process variables in a "
                       "RUN_PROCESS map exist on the process; Data Store columns and key "
                       "rules for writes; saved-query parameter names; message types; the "
                       "data-model root and every value path"},
            {"check": "lint", "result": f"{findings} finding(s)" if findings else "no findings",
             "covers": "field names a designer save renames, phantom parents, form code that "
                       "the runtime or the sandbox breaks, Data Store reads without a row "
                       "limit, a draft form"},
        ],
    }
    after = []
    if isinstance(dto, dict) and dto.get("Queries"):
        after.append({"check": "saved queries kept", "result": "runs after the save",
                      "covers": "the read-back lists every saved query sent; one the server "
                                "did not keep comes back under `warnings`"})
    wanted = dto.get("CustomUrl") if isinstance(dto, dict) else None
    if isinstance(wanted, dict) and wanted.get("Url"):
        after.append({"check": "public URL", "slug": wanted["Url"], "result": "runs after the save",
                      "covers": "creates the custom URL record unless the form has one, and "
                                "asks the Web API whether its tinyUrl resolves to this form "
                                "(the forms host answers 200 for any path, so its status "
                                "proves nothing)"})
    if after:
        report["after_save"] = after
    ctx["_validation"] = report
    return report


def _persist_check(dto, stored) -> list[str]:
    """Parts of the save the server accepted and did not keep, read on the read-back:
    - saved queries: a build without the saved-query feature ignores `Queries` and answers
      200, so the form exists while every QUERY event points at a query that is not there;
    - the public link a config's `publicUrl` asked for, when the form came back without one."""
    body = stored.get("result") if isinstance(stored, dict) and isinstance(
        stored.get("result"), dict) else stored
    if not isinstance(body, dict) or not isinstance(dto, dict):
        return []
    out = []
    sent = dto.get("Queries")
    kept = {str(q.get("id") or "").lower() for q in body.get("queries") or [] if isinstance(q, dict)}
    lost = [q.get("name") for q in sent or [] if str(q.get("id") or "").lower() not in kept]
    if lost:
        why = ("this environment returns no `queries` at all, so its build does not have saved "
               "form queries yet (they need Web-Api v3.3.0, form-runtime v1.34.0 and "
               "user-playground v1.117.0; `server-build` reads the Web-Api version)"
               if "queries" not in body else "another save may have replaced them")
        out.append(f"the form was saved but the server did not keep its saved queries "
                   f"{', '.join(map(repr, lost))}: {why}. Every QUERY event on the form points "
                   f"at a query that does not exist.")
    wanted = dto.get("CustomUrl")
    if isinstance(wanted, dict) and wanted.get("Url") and not (
            isinstance(body.get("customUrl"), dict) and body["customUrl"].get("tinyUrl")):
        if publicurl.personal(body.get("workspaceId")):
            out.append(f"publicUrl: {publicurl.PERSONAL_NOTE} (validation.after_save has it)")
        else:
            out.append("publicUrl: the form was saved without a public link: the server did not "
                       "create the custom URL (its answer is under validation.after_save). A "
                       "slug is unique in a workspace, so one another form uses is refused "
                       "(\"Duplicate Entry\"), and one longer than "
                       f"{publicurl.MAX_SLUG} characters is refused as \"Invalid request\": run "
                       "a form-edit with publicUrl set to another slug, or create the record "
                       "with post-customurl-formtemplate.")
    return out


def _lint(resource) -> list[str]:
    """Non-blocking formlint warnings for a built DTO (`Data`) or a fetched form (`data`)."""
    from tools.procesio import formlint
    if not isinstance(resource, dict):
        return []
    data = resource.get("Data") or resource.get("data")
    queries = resource.get("Queries") or resource.get("queries")
    elements = data.get("elements") if isinstance(data, dict) else []
    events = data.get("events") if isinstance(data, dict) else []
    out = formlint.lint_form_data(data) + form_queries.warnings(queries, elements, events)
    status = resource.get("Status", resource.get("status"))
    if status == 0:
        out.append("the form is a draft (status 0, what a Save in the designer leaves): it is "
                   "not reachable by its link, which answers \"Form not found\", until it is "
                   "published (Publish in the designer, or a form-edit / form-create with "
                   "publish left on)")
    return out


def _gone_elements(dto, live_names) -> list:
    """The named elements of the live form that the rebuilt one does not have. Compared on
    the built form, not on the config: an element the config does not name gets a name there."""
    data = (dto.get("Data") or dto.get("data") or {}) if isinstance(dto, dict) else {}
    kept = set(_element_configs_by_name(data.get("elements") or []))
    return [n for n in live_names or [] if n not in kept]


def _removals(_client, _resource_id, _config: dict, dto, ctx) -> dict:
    """For a dry run, from the live elements _edit_ctx read. Before a save there is no built
    form to compare, so this answers {} and _edit refuses."""
    if dto is None:
        return {}
    return {"element(s)": _gone_elements(dto, (ctx.get("_live") or {}).get("form_elements"))}


COMPONENT = Component(
    name="form",
    description="PROCESIO form template: a control tree (elements) rendered at runtime.",
    dir=DIR,
    build=build,
    create_endpoint=("POST", "/api/FormTemplate"),
    get_path="/api/FormTemplate/{id}",
    extract_id=_extract_id,
    prepare_ctx=_prepare_ctx,
    create=_create,
    validate=_validate,
    edit=_edit,
    removals=_removals,
    edit_ctx=_edit_ctx,
    persist_check=_persist_check,
    link=_link,
    link_key="form_link",
    patch_action="form-update",
    add_action="form-add-element",
    lint=_lint,
)
