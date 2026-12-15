"""Process (Flow) builder — data-driven from the action catalog.

config -> FlowRequestDto (POST /api/Projects). Verified live: a built flow passes
POST /api/Projects/validate, persists with the client-supplied Id, and runs to
STATUS_FINISH with output variables populated.

Design:
  * variables    -> VariableDto[]  (INPUT/PROCESS/OUTPUT, primitive or model type, isList)
  * actions      -> ActionDto[]    (any catalog template by name; Start/Stop auto-injected)
  * params       -> ParametersDto[] bound to the template's properties (TabPropertyId),
                    as a literal Value, a variable ref ("<%0%>" + Variable[]), a variable
                    with an attribute path, or a multi-var template.
  * edges        -> PortDto[]       (explicit branching, or implicit linear chain)

The action template structure (property ids/labels) comes from ctx["catalog"] —
the live workspace catalog (custom/connector actions included), with the bundled
snapshot as the offline default. The build step itself is PURE.
"""
from __future__ import annotations

import copy
import json
import re
import uuid
from functools import lru_cache
from pathlib import Path

from tools.procesio import processread
from tools.procesio.dto import refdata
from tools.procesio.dto.framework import Component
from tools.procesio.dto.process import baseline, naming, selfdoc
from tools.procesio.sqlformat import format_sql, is_unreadable
from tools.procesio.errors import ProcesioAPIError, RemovalBlocked, UsageError

DIR = Path(__file__).resolve().parent
_CATALOG = DIR.parent / "data" / "action_catalog.json"

START_TEMPLATE = "c0e32108-6e3e-4ab8-96bd-cd61be6edb33"
STOP_TEMPLATE = "c0e32108-6e3e-4ab8-96bd-cd61be6edb34"
JOIN_TEMPLATE = "fb6a9d14-dd15-420d-a2b2-fc637c0c37c6"   # flow-control Join (inputPorts=-1)
NULL_GUID = "00000000-0000-0000-0000-000000000000"
# Setting types the designer never binds a variable to: it saves the template's own value
# verbatim. `auto` (engine-written, read-only) joined `ignore` with the Auto variable type;
# the designer treats the two identically, so the builder must too.
_HIDDEN_SETTING_TYPES = ("ignore", "auto")
_STARTED_FLOW_SUFFIX = "a03fe2"      # Call Subprocess: the started-flow (instance id) slot
_BUILTIN_MODELS = {"file": "10c6ac59-3929-49e6-99dc-121212121219"}   # the platform File model
_GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                      r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
ERROR_MODEL = "10c6ac59-3929-49e6-99dc-121212121220"    # ErrorDataModel (error-port variable type)
_DIRECTION = {"input": 10, "process": 20, "output": 30, "processinfo": 40}

# The platform's own per-run facts (workspaceId, instanceId, templateId, name, startedOn).
# It is an ordinary flow variable of a fixed model, NOT an ambient runtime object, and the
# designer adds it the first time something references it - so a flow rebuilt from a config
# silently loses it unless the config can ask for it.
SYSTEM_DATA_MODEL_ID = "10c6ac59-3929-49e6-99dc-121212121221"
PROCESS_INFO_NAME = "ProcessInfo"
# actions that have NO error port (per PROCESIO) — onError is rejected on these
_NO_ERROR_PORT = {"start", "stop", "join", "for each", "foreach"}
# Some action names are ambiguous (a versioned/list variant shares the name). For
# the flow-control actions the exact template matters (Join's inputPorts=-1 lets
# branches converge), so pin them by id; everything else resolves by name/id.
_CONTROL_TEMPLATE = {"start": START_TEMPLATE, "stop": STOP_TEMPLATE, "join": JOIN_TEMPLATE}

# Superseded/frozen action versions -> (latest replacement, migration hint).
# PROCESIO keeps frozen version pins (e.g. "Call API v3") in the catalog next to
# the live/latest action ("Call API"); referencing a pin silently builds on an
# OLD generation (different output props, missing features). The builder BLOCKS a
# superseded ref with an actionable message so a build can't quietly regress —
# pass --force (ctx["_force"]) to pin one intentionally. "Unversioned = latest" is
# NOT a universal rule (e.g. Read Mailbox V2 > Read Mailbox), so this is a CURATED
# map, not a heuristic; extend it as PROCESIO deprecates actions (source of truth:
# the live "To be decommissioned" palette folder + /api/Actions). See
# dto/process/description.md "Call API version" gotcha.
SUPERSEDED_ACTIONS = {
    "call api v1": ("Call API", "outputs are Response Status / Response Body / Response Headers / Response File"),
    "call api v2": ("Call API", "outputs are Response Status / Response Body / Response Headers / Response File"),
    "call api v3": ("Call API", "rename output params Status Output -> Response Status, Body Output -> Response Body"),
    "execute query v1": ("Execute Query", "bind SQL via @params (config map), not inline <%N%>"),
    "execute query v2": ("Execute Query", "bind SQL via @params (config map), not inline <%N%>"),
    "execute command v1": ("Execute Command", ""),
}


def _new_id(ctx) -> str:
    return (ctx.get("new_id") or (lambda: str(uuid.uuid4())))()


# -- catalog ------------------------------------------------------------------

@lru_cache(maxsize=1)
def _bundled_catalog() -> list[dict]:
    return json.loads(_CATALOG.read_text(encoding="utf-8")).get("actions", [])


def catalog_index(extra: list[dict] | None = None) -> dict:
    """name(lower)->template and actionId->template. `extra` (a live catalog) wins."""
    idx: dict[str, dict] = {}
    for a in _bundled_catalog():
        idx[(a.get("name") or "").strip().lower()] = a
        if a.get("actionId"):
            idx[a["actionId"]] = a
    for a in (extra or []):
        idx[(a.get("name") or "").strip().lower()] = a
        if a.get("actionId"):
            idx[a["actionId"]] = a
    return idx


def _resolve_template(ref: str, ctx: dict) -> dict:
    idx = ctx.get("catalog") or catalog_index()
    key = (ref or "").strip().lower()
    sup = SUPERSEDED_ACTIONS.get(key)
    if sup and not ctx.get("_force"):                    # block frozen version pins
        latest, hint = sup
        raise UsageError(
            f"action {ref!r} is a superseded/frozen version — use {latest!r} (the "
            f"live/latest action)" + (f"; {hint}" if hint else "") +
            ". Pass --force to pin the old version intentionally.")
    if key in _CONTROL_TEMPLATE:                         # pin ambiguous control actions
        t = idx.get(_CONTROL_TEMPLATE[key])
        if t:
            return t
    t = idx.get(key) or idx.get(ref)
    if not t:
        raise UsageError(f"unknown action {ref!r} — not in the action catalog")
    return t


def _property_index(template: dict) -> dict:
    """label(lower)->property and id->property, across all tabs (recursing into
    side-pannel nested sub-properties whose `value` holds child settings)."""
    out: dict[str, dict] = {}

    def walk(settings):
        for s in settings or []:
            if s.get("label"):
                out.setdefault(s["label"].strip().lower(), s)
            if s.get("id"):
                out[s["id"]] = s
            val = s.get("value")
            if isinstance(val, list):                  # side-pannel nested props
                walk(val)
    for tab in template.get("configuration", []):
        walk(tab.get("settings", []))
    return out


# -- parameter binding --------------------------------------------------------

_GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                      r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _attr_chain(path, model_id, ctx: dict):
    """A VariableAttributeDto chain {attributeId, nextAttribute} from a list of attribute names.

    `attributeId` is parsed as a Guid by the API, so a NAME written there is not a soft failure —
    the whole save is rejected. Each step is resolved against the model the previous step lands in
    (`ctx['model_attrs']`, filled by prepare_ctx), which is also what lets a nested path work.

    A value that already looks like a Guid passes straight through, so a caller who knows the
    attribute id never needs the model resolved. When the model is unknown (offline, or an untyped
    variable) the name passes through unchanged, preserving the old behaviour rather than
    inventing an id.
    """
    if not path:
        return None
    head, *rest = path
    key = str(head).strip()
    attrs = (ctx.get("model_attrs") or {}).get(model_id) if model_id else None

    if attrs is None or _GUID_RE.match(key):
        return {"attributeId": key, "nextAttribute": _attr_chain(rest, None, ctx)}

    found = attrs.get(key.lower())
    if found is None:
        known = ", ".join(sorted(a.get("name", k) for k, a in attrs.items())) or "(none)"
        raise UsageError(
            f"attribute {head!r} is not on this variable's data model. Known attributes: {known}")
    return {"attributeId": found["id"],
            "nextAttribute": _attr_chain(rest, found.get("dataTypeId"), ctx)}


def _model_of(ctx: dict, var_name) -> str | None:
    """The data-model id of a bound variable, so its attribute path can be resolved."""
    return (ctx.get("var_models") or {}).get(str(var_name).strip().lower())


def _make_parameter(prop_id: str, binding, ctx: dict, counter: list | None = None) -> dict:
    """Build one ParametersDto. Binding forms:
       literal scalar | {"value": x} -> Value=x, Variable=[]
       {"var": name[, "path": [...]]} -> Value="<%N%>", Variable=[{N, varId, attr}]
       {"template": "..<%0%>..<%1%>..", "vars": [name, ...]} -> multi-var
    `counter` is a per-ACTION global index ([next]); the <%N%> ids are unique
    across all of an action's parameters so actions that reuse one property id for
    several params (Javascript Code+Output, Decisional Cases+Default) don't collide.
    """
    var_ids = ctx.get("var_ids", {})
    counter = counter if counter is not None else [0]

    def resolve_var(name):
        vid = var_ids.get(str(name).strip().lower())
        if not vid:
            raise UsageError(f"parameter binds unknown variable {name!r}")
        return vid

    def take():
        i = counter[0]
        counter[0] += 1
        return i

    variable = []
    if isinstance(binding, dict) and "var" in binding:
        attr = _attr_chain(binding.get("path"), _model_of(ctx, binding["var"]), ctx)
        idx = take()
        variable = [{"id": idx, "variableId": resolve_var(binding["var"]), "attribute": attr}]
        value = f"<%{idx}%>"
    elif isinstance(binding, dict) and "template" in binding:
        # remap the template's local <%i%> -> a global index unique to the action
        local_to_global: dict[int, int] = {}
        for i, nm in enumerate(binding.get("vars", [])):
            g = take()
            local_to_global[i] = g
            if isinstance(nm, dict):                     # {"var": name, "path": [...]} attr ref
                attr = _attr_chain(nm.get("path"), _model_of(ctx, nm["var"]), ctx)
                variable.append({"id": g, "variableId": resolve_var(nm["var"]),
                                 "attribute": attr})
            else:
                variable.append({"id": g, "variableId": resolve_var(nm), "attribute": None})
        def _remap(t):                                # remap <%i%> in str/list/dict leaves
            if isinstance(t, str):
                return re.sub(r"<%(\d+)%>",
                              lambda m: f"<%{local_to_global.get(int(m.group(1)), m.group(1))}%>", t)
            if isinstance(t, list):
                return [_remap(x) for x in t]
            if isinstance(t, dict):
                return {k: _remap(v) for k, v in t.items()}
            return t
        value = _remap(binding["template"])
    elif isinstance(binding, dict) and "credential" in binding:
        # a credential reference: Value = the credential INSTANCE gid; the action's
        # credentialsTemplateId (the credential TYPE) is already in the template config.
        gid = binding["credential"]
        if not _GUID_RE.match(str(gid or "")):
            raise UsageError(
                f"credential binding must be a credential instance GUID, got {gid!r}")
        value = gid
    elif isinstance(binding, dict) and "value" in binding:
        value = binding["value"]
    else:
        value = binding                                 # bare literal
    return {"TabPropertyId": prop_id, "Variable": variable, "Value": value}


def _operand(spec, var_ids: dict, counter: list, ctx: dict) -> dict:
    """A decisional operand {value, variable}. A var operand -> value '<%N%>' with
    the variable recorded; a literal -> value=literal, variable=[]."""
    if isinstance(spec, dict) and "var" in spec:
        vid = var_ids.get(spec["var"].strip().lower())
        if not vid:
            raise UsageError(f"condition references unknown variable {spec['var']!r}")
        idx = counter[0]
        counter[0] += 1
        attr = _attr_chain(spec.get("path"), _model_of(ctx, spec.get("var")), ctx)
        return {"value": f"<%{idx}%>",
                "variable": [{"id": idx, "variableId": vid, "attribute": attr}]}
    val = spec.get("value") if isinstance(spec, dict) else spec
    return {"value": val, "variable": []}


# A rule Decisional condition's `logicOperator` joins it to the NEXT condition. The engine's
# LogicOperators enum is NONE = 0, AND = 1, OR = 2, and NONE STOPS the evaluation
# (Process-Execution EvaluateConditionsHelper): `or` written as 0 made every condition after
# it silently ignored. The last condition's operator is ignored since Process-Execution v0.25.
_LOGIC = {"and": 1, "or": 2}


def _build_decisional(template: dict, spec: dict, node_id: dict, var_ids: dict, ctx: dict):
    """Build the Cases + Default ParametersDto and the branch PortDto list for a
    Decisional / AI Decisional action. Returns (params, ports). For AI Decisional a
    case `condition` is a natural-language STRING (not an operator tree)."""
    pidx = _property_index(template)
    cases_prop = pidx["cases"]
    cases_pid = cases_prop["id"]
    is_ai = cases_prop.get("type") == "ai-decisional-case"
    default_pid = pidx["default"]["id"]
    branches = spec["branches"]
    counter = [0]                       # shared <%N%> index across all conditions
    all_vars: list = []
    cases = []
    ports = []
    ai_meta: list = []                  # designer name/internalId per case (AI only)
    dec_meta: list = []                 # designer name per case (rule-based Decisional)
    default_target = None
    src = node_id[spec["id"]]
    for i, br in enumerate(b for b in branches if not b.get("default")):
        to = br["to"]
        if to not in node_id:
            raise UsageError(f"branch target {to!r} is not an action id")
        if is_ai:
            cond = br.get("condition")
            if not isinstance(cond, str) or not cond.strip():
                raise UsageError(
                    f"AI Decisional case -> {to!r} needs a natural-language 'condition' string")
            cases.append({"id": i, "actionid": node_id[to], "condition": cond})
            ai_meta.append({"id": i,
                            "name": br.get("name") or naming.derive_branch_name(br, True) or f"Case {i + 1}",
                            "internalId": _new_id(ctx)})
        else:
            conds = []
            for j, cnd in enumerate(br.get("when", [])):
                left = _operand(cnd.get("left"), var_ids, counter, ctx)
                right = _operand(cnd.get("right", ""), var_ids, counter, ctx)
                all_vars.extend(left["variable"]); all_vars.extend(right["variable"])
                conds.append({"id": j, "operator": cnd["op"],
                              "logicOperator": _LOGIC.get(str(cnd.get("logic", "and")).lower(), 1),
                              "leftOperator": left, "rightOperator": right, "auxOperator": None})
            cases.append({"id": i, "actionid": node_id[to], "condition": conds})
            dec_meta.append({"id": i,
                             "name": br.get("name") or naming.derive_branch_name(br, False) or f"Case {i + 1}"})
        ports.append(_port(src, node_id[to], ctx))
    for br in branches:
        if br.get("default"):
            default_target = node_id[br["to"]]
            ports.append(_port(src, node_id[br["to"]], ctx, {"Data": {"isDefault": "default"}}))
    if is_ai:
        ctx.setdefault("_ai_case_meta", {})[src] = ai_meta
    else:
        ctx.setdefault("_dec_case_meta", {})[src] = dec_meta
    params = [
        {"TabPropertyId": cases_pid, "Variable": all_vars, "Value": cases},
        {"TabPropertyId": default_pid, "Variable": [], "Value": default_target},
    ]
    return params, ports


def _doc_mapper_property(template: dict) -> dict | None:
    for tab in template.get("configuration", []):
        for s in tab.get("settings", []):
            if isinstance(s.get("value"), list):
                for sub in s["value"]:
                    if sub.get("type") == "document-mapper":
                        return sub
    return None


def _build_doc_mapper(template: dict, doc_map: dict, doc_vars: dict, var_ids: dict,
                      ctx: dict, counter: list) -> dict | None:
    """Build the Map Document Data (document-mapper) parameter: map each document
    template variable -> a process variable. doc_map = {docVarName: procVarName | {var:...}}."""
    prop = _doc_mapper_property(template)
    if prop is None:
        raise UsageError("this action has no document-mapper property")
    rows = []
    for i, (doc_var, binding) in enumerate(doc_map.items()):
        doc_id = doc_vars.get(doc_var.strip().lower()) or doc_var
        dst_idx = counter[0]
        counter[0] += 1
        destination = {"id": dst_idx, "variableId": doc_id, "attribute": None}
        src = _operand(binding if isinstance(binding, dict) else {"var": binding},
                       var_ids, counter, ctx)
        rows.append({"id": i, "source": src, "destination": destination})
    # source/destination carry their variables inline; the param-level Variable is empty
    return {"TabPropertyId": prop["id"], "Variable": [], "Value": rows}


# -- Data Store node: Set Values (data-store-mapper) + Where (data-store-decisional) --
# The Set Values row reuses the document-mapper source operand but names its target
# `column` (resolved by NAME). The Where value is a DataStoreQueryFilterGroupDto -- the
# filter tree shared verbatim with Process-Execution (Domain/Enums/DataStore/Filter).
_DS_OPERATORS = {
    "equals": "EQUALS", "eq": "EQUALS", "==": "EQUALS",
    "notequals": "DOES_NOT_EQUAL", "ne": "DOES_NOT_EQUAL", "!=": "DOES_NOT_EQUAL",
    "contains": "CONTAINS", "notcontains": "DOES_NOT_CONTAIN",
    "doesnotcontain": "DOES_NOT_CONTAIN",
    "greaterthan": "GREATER_THAN", "gt": "GREATER_THAN",
    "greaterthanorequal": "GREATER_THAN_OR_EQUAL_TO", "gte": "GREATER_THAN_OR_EQUAL_TO",
    "lessthan": "LESS_THAN", "lt": "LESS_THAN",
    "lessthanorequal": "LESS_THAN_OR_EQUAL_TO", "lte": "LESS_THAN_OR_EQUAL_TO",
    "istrue": "IS_TRUE", "isfalse": "IS_FALSE",
    "isempty": "IS_EMPTY", "isnotempty": "IS_NOT_EMPTY",
    "belongs": "BELONGS", "notbelongs": "DOES_NOT_BELONG", "doesnotbelong": "DOES_NOT_BELONG",
}
_DS_LOGIC = {"and": 1, "or": 2}


def _ds_side_property(template: dict, wanted_type: str) -> dict | None:
    """Find a Data Store side-panel child setting by its control `type`."""
    for tab in template.get("configuration", []):
        for s in tab.get("settings", []):
            if s.get("type") == wanted_type:
                return s
            if isinstance(s.get("value"), list):
                for sub in s["value"]:
                    if sub.get("type") == wanted_type:
                        return sub
    return None


def _ds_resolve_operator(raw) -> str:
    if isinstance(raw, bool):
        raise UsageError("Data Store Where operator must be an operator name")
    key = str(raw).strip().lower().replace("_", "").replace(" ", "")
    if key in _DS_OPERATORS:
        return _DS_OPERATORS[key]
    up = str(raw).strip().upper()
    if up in set(_DS_OPERATORS.values()):        # already a decisional token
        return up
    raise UsageError(f"unknown Data Store Where operator {raw!r}; known: "
                     f"{', '.join(sorted(_DS_OPERATORS))}")


def _build_ds_mapper(template: dict, ds_map: dict, var_ids: dict, ctx: dict, counter: list) -> dict:
    """Data Store `Set Values` (data-store-mapper) for InsertRows/UpdateRows: each entry
    maps a COLUMN NAME -> a value binding. Runtime row {id, source:{value,variable}, column}.
    A bare string/number binding is a LITERAL value (unlike docMap, where bare = variable)."""
    prop = _ds_side_property(template, "data-store-mapper")
    if prop is None:
        raise UsageError("this action has no data-store-mapper property "
                         "(Set Values renders only for a Data Store Insert/Update)")
    rows = []
    for i, (col, binding) in enumerate(ds_map.items()):
        rows.append({"id": i, "source": _operand(binding, var_ids, counter, ctx), "column": col})
    return {"TabPropertyId": prop["id"], "Variable": [], "Value": rows}


def _ds_mapper_config(rows):
    """data-store-mapper designer rows -- the shape PROCESIO's designer actually stores:
    {id, left:<columnName>, right:<varId|literal>} (verified against a live export)."""
    out = []
    for r in rows or []:
        src = r.get("source") or {}
        right = _ref_from_variable(src.get("variable"))
        if right is None:
            right = src.get("value")
        out.append({"id": r.get("id"), "left": r.get("column"), "right": right})
    return out


def _build_ds_where(template: dict, where_spec, var_ids: dict, ctx: dict, counter: list) -> dict:
    """Data Store `Where` (data-store-decisional) for Select/Update/Delete. The runtime value
    is a JSON ARRAY of InputDataStoreDecisional (Domain.DTOs.DataStore.Decisional) -- the SAME
    operand/condition tree a rule `Decisional` uses, NOT the REST filter group. Verified live:
      [{id:<GUID>, condition:[{id, operator, logicOperator, leftOperator, rightOperator, auxOperator}]}]
    The element `id` MUST be a GUID (an int there deserializes into a .NET Guid? as null ->
    'Nullable object must have a value.'). The LEFT operand is the COLUMN (a literal display
    name); the RIGHT operand is the compared value/variable, whose `<%N%>` binding lives INLINE
    (the parameter-level `Variable` stays EMPTY, unlike a rule Decisional). `logicOperator`
    connects a condition to the NEXT one (last condition = 0). Spec forms:
      [{column, op, value}]                          -> ANDed conditions
      {logic:'and'|'or', conditions:[{column, op, value}]}
    `op` is a decisional operator name (equals, notEquals, contains, greaterThan, ...)."""
    prop = _ds_side_property(template, "data-store-decisional")
    if prop is None:
        raise UsageError("this action has no data-store-decisional property "
                         "(Where renders only for a Data Store Select/Update/Delete)")
    if isinstance(where_spec, dict):
        logic = _DS_LOGIC.get(str(where_spec.get("logic", "and")).strip().lower(), 1)
        conds_spec = where_spec.get("conditions") or where_spec.get("where") or []
    else:
        logic = 1
        conds_spec = where_spec or []
    n = len(conds_spec)
    conds = []
    for j, c in enumerate(conds_spec):
        if not isinstance(c, dict):
            raise UsageError("each Data Store Where condition is {column, op, value}")
        col = c.get("column") or c.get("name")
        if not col:
            raise UsageError("each Data Store Where condition needs a 'column' (display name)")
        op = _ds_resolve_operator(c.get("op", c.get("operator", "equals")))
        left = {"value": col, "variable": []}
        right = _operand(c.get("value", ""), var_ids, counter, ctx)
        conds.append({"id": j, "operator": op,
                      "logicOperator": (logic if j < n - 1 else 0),
                      "leftOperator": left, "rightOperator": right, "auxOperator": None})
    element = {"id": _new_id(ctx), "condition": conds}
    return {"TabPropertyId": prop["id"], "Variable": [], "Value": [element]}


def _ds_where_config(value, ctx):
    """data-store-decisional designer value -- the shape PROCESIO's designer stores (verified
    against a live export): [{id, name:'Where', target:'', condition:[{id, uid, operator,
    leftOperator, rightOperator, auxOperator, logicOperator}]}]. Operands -> designer form via
    _operand_config; the element `id` is carried over from the runtime element so the two layers
    agree, and each condition gets a fresh `uid` (a client render key)."""
    out = []
    for el in value or []:
        conds = []
        for c in el.get("condition") or []:
            conds.append({
                "id": c.get("id"), "uid": _new_id(ctx), "operator": c.get("operator"),
                "leftOperator": _operand_config(c.get("leftOperator")),
                "rightOperator": _operand_config(c.get("rightOperator")),
                "auxOperator": {"variable": "", "attribute": {"id": "", "nextAttribute": None}, "value": ""},
                "logicOperator": c.get("logicOperator", 1),
            })
        out.append({"id": el.get("id"), "name": "Where", "target": "", "condition": conds})
    return out


# -- Query Store node: one SQL statement over the workspace's Data Stores ------
# The Query (code-editor) carries `<%N%>` placeholders whose Variable[] entries are
# CHIPS bound to a Data Store / column id (type dataStoreTable / dataStoreColumn), NOT a
# process variable. `@param` in the SQL is bound by the Parameters map (b103). Outputs
# (Result Rows / Total Count) bind like any {var}. One <%N%> id sequence per node.
# Verified against a live export. Query Store is MySQL and runs SELECT/WITH plus
# INSERT/UPDATE/DELETE/REPLACE; see PROCESIO-QUERY-STORE-NOTES.md.
_QS_TOKEN = re.compile(r"{{\s*(ds|table|col|column)\s*:\s*([^}]+?)\s*}}", re.I)


def _qs_prop(pidx: dict, label: str, ctype: str) -> dict:
    p = pidx.get(label) or next((s for s in pidx.values() if s.get("type") == ctype), None)
    if p is None:
        raise UsageError(f"Query Store template has no {label!r} ({ctype}) property")
    return p


def _qs_store_id(ref: str, ctx: dict) -> str:
    ref = ref.strip()
    if _GUID_RE.match(ref):
        return ref
    ent = (ctx.get("datastore_meta") or {}).get(ref.lower())
    if not ent:
        known = ", ".join(sorted(k for k in (ctx.get("datastore_meta") or {})
                                 if not _GUID_RE.match(k))) or "(none)"
        raise UsageError(f"queryStore references unknown Data Store {ref!r}; known: {known}")
    return ent["id"]


def _qs_col_id(store_ref: str, store_id: str, col: str, ctx: dict) -> str:
    col = col.strip()
    if _GUID_RE.match(col):
        return col
    meta = ctx.get("datastore_meta") or {}
    ent = meta.get(store_ref.strip().lower()) or meta.get(str(store_id).lower()) or {}
    cid = (ent.get("columns") or {}).get(col.lower())
    if not cid:
        known = ", ".join(sorted(ent.get("columns") or {})) or "(none)"
        raise UsageError(f"queryStore column {col!r} is not on Data Store {store_ref!r}; known: {known}")
    return cid


def fetch_datastore_meta(client) -> dict:
    """Data Store name and column name -> id, keyed lower-case and also by id.

    What a Query Store chip needs: a chip carries ids, while a statement is written with names.
    Separate from prepare_ctx because a surgical editor needs ONLY this - prepare_ctx also pulls
    the whole live action catalog, which is the expensive half and irrelevant when no node is
    being built from scratch.

    Failure is swallowed on purpose: with no metadata a caller can still pass GUIDs directly, and
    the resolver says which names it knows.
    """
    dsmeta: dict = {}
    try:
        r = client.get("/api/DataStore", {"pageNumber": 1, "pageItemCount": 500})
        items = r.get("pageItems") if isinstance(r, dict) else r
        for it in items or []:
            sid = it.get("id") or it.get("Id")
            cols = {}
            for c in (it.get("columns") or it.get("Columns") or []):
                cn = (c.get("name") or c.get("Name") or "").strip().lower()
                if cn:
                    cols[cn] = c.get("columnId") or c.get("ColumnId") or c.get("id")
            entry = {"id": sid, "columns": cols}
            nm = (it.get("name") or it.get("Name") or "").strip().lower()
            if nm:
                dsmeta[nm] = entry
            if sid:
                dsmeta[str(sid).lower()] = entry
    except Exception:  # noqa: BLE001 - names unresolved -> caller can pass GUIDs
        pass
    return dsmeta


def render_query_tokens(sql: str, ctx: dict, counter: list | None = None) -> tuple[str, list]:
    """Turn a Query Store statement's {{ds:Store}} / {{col:Store.Column}} tokens into the stored
    shape: `<%N%>` placeholders plus the CHIP list their Variable[] carries.

    Each token occurrence consumes its own index, so naming the same column five times yields
    five chips pointing at it - which is how a statement converts one column several times (a
    Guid column, for instance, has to be reassembled from its bytes, and a placeholder is not
    reusable). The caller owns the counter because a node numbers its Query chips and its
    Parameters-map sources from ONE sequence.

    Laid out over lines before it is stored. A Query Store node IS its statement, so a statement
    concatenated onto one line makes the node unreadable in the designer; the formatter only
    moves whitespace outside string literals and hands back the input untouched if it cannot
    prove that (tools/procesio/sqlformat.py).
    """
    if counter is None:
        counter = [0]
    chips: list = []

    def sub(m):
        kind = m.group(1).lower()
        ref = m.group(2).strip()
        idx = counter[0]
        counter[0] += 1
        if kind in ("ds", "table"):
            chips.append({"id": idx, "type": "dataStoreTable", "variableId": None,
                          "dataStoreId": _qs_store_id(ref, ctx), "attribute": None})
        else:
            store_ref, _, col = ref.rpartition(".")
            if not store_ref or not col:
                raise UsageError(f"queryStore column token must be col:Store.Column, got {ref!r}")
            sid = _qs_store_id(store_ref, ctx)
            chips.append({"id": idx, "type": "dataStoreColumn", "variableId": None,
                          "dataStoreId": sid, "columnId": _qs_col_id(store_ref, sid, col, ctx),
                          "attribute": None})
        return f"<%{idx}%>"

    return format_sql(_QS_TOKEN.sub(sub, sql)), chips


def _build_query_store(template: dict, spec: dict, var_ids: dict, ctx: dict, counter: list) -> list:
    """Query Store node Parameters (b102 Query + chips, b103 Parameters map, b104 Time Out,
    b105 Result Rows, b106 Total Count) from a friendly spec:
      {sql, params:{name: binding}, timeout?, resultRows?, totalCount?}
    sql uses {{ds:StoreNameOrId}} / {{col:StoreNameOrId.ColNameOrId}} tokens (-> id chips)
    and @param (-> Parameters map). ids resolve from ctx['datastore_meta'] or pass through
    when already a GUID. One <%N%> id sequence across the whole node."""
    if not isinstance(spec, dict) or not spec.get("sql"):
        raise UsageError("queryStore needs a 'sql' string")
    pidx = _property_index(template)
    q_prop = _qs_prop(pidx, "query", "code-editor")
    p_prop = _qs_prop(pidx, "parameters config tab", "map-parameters")
    text, chips = render_query_tokens(spec["sql"], ctx, counter)
    out = [{"TabPropertyId": q_prop["id"], "Variable": chips, "Value": text}]
    rows = []
    for i, (pname, binding) in enumerate((spec.get("params") or {}).items()):
        srcbind = binding if isinstance(binding, dict) else {"value": binding}
        rows.append({"id": i, "source": _operand(srcbind, var_ids, counter, ctx),
                     "destination": {"value": str(pname).lstrip("@"), "variable": []}})
    out.append({"TabPropertyId": p_prop["id"], "Variable": [], "Value": rows})
    t_prop = pidx.get("time out")
    if t_prop:
        out.append({"TabPropertyId": t_prop["id"], "Variable": [],
                    "Value": str(spec.get("timeout", 1800))})
    for label, key in (("result rows", "resultRows"), ("total count", "totalCount")):
        b = spec.get(key)
        prop = pidx.get(label)
        if b is not None and prop is not None:
            out.append(_make_parameter(prop["id"], b if isinstance(b, dict) else {"var": b},
                                       ctx, counter))
    return out


def _qs_params_config(rows) -> list:
    """map-parameters runtime rows {id, source:{value,variable}, destination:{value}} ->
    designer rows {id, destination:<paramName>, source:<varId|literal>} (verified export)."""
    out = []
    for r in rows or []:
        src = r.get("source") or {}
        source = _ref_from_variable(src.get("variable"))
        if source is None:
            source = src.get("value")
        dest = r.get("destination")
        out.append({"id": r.get("id"),
                    "destination": dest.get("value") if isinstance(dest, dict) else dest,
                    "source": source})
    return out


def _ensure_query_store_properties(template: dict, params: list) -> list:
    """Seed a Query Store node's Parameters map (b103) EMPTY when unbound, like the Execute
    Query bind: the designer renders it from the template and refuses the save without it."""
    if (template.get("name") or "").strip().lower() != "query store":
        return params
    pidx = _property_index(template)
    p = pidx.get("parameters config tab") or next(
        (s for s in pidx.values() if s.get("type") == "map-parameters"), None)
    if p and not any(x.get("TabPropertyId") == p["id"] for x in params):
        params = params + [{"TabPropertyId": p["id"], "Variable": [], "Value": []}]
    return params


# -- Map Data (assign values to process variables) ---------------------------------------------

def _map_data_pairs(spec) -> list:
    """(destination, source) pairs of a `mapData` spec. Two forms:
      {"<destVarName>": source}                       the common case
      [{"to": "<destVarName>" | {"var", "path"}, "from": source}]   an attribute destination
    A source is a literal (bare, or {"value": x}) or {"var": name[, "path": [...]]}."""
    if isinstance(spec, dict) and spec:
        return list(spec.items())
    if isinstance(spec, list) and spec:
        pairs = []
        for row in spec:
            if not isinstance(row, dict) or "to" not in row or "from" not in row:
                raise UsageError("each mapData row is {\"to\": <variable>, \"from\": <source>}")
            pairs.append((row["to"], row["from"]))
        return pairs
    raise UsageError("mapData needs at least one assignment: {\"<variable>\": <source>} "
                     "or [{\"to\": <variable>, \"from\": <source>}]")


def _map_data_literal(value):
    """A literal source as the designer stores it: text. The designer's source field is a text
    input, so every Map Data literal in a designer-built export is a string (a number typed
    into it, a JSON object, "[]"), and the runtime converts it to the destination's type. A
    dict or list is written as its JSON text; None stays None."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, float) else str(value)
    return json.dumps(value, ensure_ascii=False)


def _build_map_data(template: dict, spec, ctx: dict, counter: list) -> dict:
    """The Map Data action's `Map Process Variables` (map-process-data) parameter.

    Runtime row, as the designer writes it (read off designer-built exports):
      {id, source: {value: <literal> | "<%N%>", variable: [...]},
       destination: {id: <N>, variableId, attribute}}
    The destination takes an index from the action's one <%N%> sequence before its source does
    (designer exports number them 0/1, 2/3, ...). The parameter-level Variable stays EMPTY: the
    bindings live inline in each row, as in a subprocess map. The destination is resolved BY
    NAME at build time, like every other binding, so a typo is refused here instead of
    assigning nothing at run time."""
    prop = next((s for s in _property_index(template).values()
                 if s.get("type") == "map-process-data"), None)
    if prop is None:
        raise UsageError("mapData belongs on a 'Map Data' action: this action has no "
                         "map-process-data property")
    var_ids = ctx.get("var_ids", {})
    rows = []
    for i, (to, source) in enumerate(_map_data_pairs(spec)):
        dest, path = (to, None) if isinstance(to, str) else (
            (to.get("var"), to.get("path")) if isinstance(to, dict) else (None, None))
        vid = var_ids.get(str(dest or "").strip().lower())
        if not vid:
            raise UsageError(f"mapData assigns to {dest!r}, which is not a variable of this process")
        attr = _attr_chain(path, _model_of(ctx, dest), ctx)
        didx = counter[0]
        counter[0] += 1
        if isinstance(source, dict) and "var" in source:
            src = _operand(source, var_ids, counter, ctx)
        else:
            lit = source.get("value") if isinstance(source, dict) else source
            src = {"value": _map_data_literal(lit), "variable": []}
        rows.append({"id": i, "source": src,
                     "destination": {"id": didx, "variableId": vid, "attribute": attr}})
    return {"TabPropertyId": prop["id"], "Variable": [], "Value": rows}


def _map_data_config(rows):
    """map-process-data: runtime rows -> designer rows {id, destination: <varId[.attrId]>,
    source: <varId[.attrId]> | <literal>}."""
    out = []
    for r in rows or []:
        src = r.get("source") or {}
        source = _ref_from_variable(src.get("variable"))
        if source is None:
            source = src.get("value")
        out.append({"id": r.get("id"),
                    "destination": _ref_from_variable([r.get("destination") or {}]),
                    "source": source})
    return out


def _is_foreach(a: dict) -> bool:
    return (a.get("action") or "").strip().lower() in ("for each", "foreach")


def _build_subprocess(template: dict, spec: dict, var_ids: dict, ctx: dict, counter: list) -> list[dict]:
    """Build the Call/Trigger Subprocess params: started-flow placeholder, the target
    flow (flow-list), and the input/output variable maps. spec:
      {target, inputs: {subInputVarId: parentBinding}, outputs: {parentVarName: subOutputVarId}}.
    Sub-process variable ids are GUIDs the caller supplies (e.g. from read-flow-graph on
    the target flow); parent vars resolve by name. Runtime row shape matches the document
    mapper ({id, source, destination}); the designer shape is {id, subprocess, process}."""
    pidx = _property_index(template)
    out: list[dict] = []
    # The started-flow slot is the hidden property `...a03fe2`. Match it by id: the template
    # now declares further hidden slots (the child-instance-id outputs), so "the first hidden
    # property" only holds while the catalog keeps them in that order.
    hidden = [s for s in pidx.values() if s.get("type") in _HIDDEN_SETTING_TYPES]
    started = next((s for s in hidden if str(s.get("id", "")).endswith(_STARTED_FLOW_SUFFIX)),
                   hidden[0] if hidden else None)
    if started:
        out.append({"TabPropertyId": started["id"], "Variable": [], "Value": NULL_GUID})
    flowlist = next((s for s in pidx.values() if s.get("type") == "flow-list"), None)
    if not flowlist:
        raise UsageError("this action has no flow-list property (not a subprocess action)")
    out.append({"TabPropertyId": flowlist["id"], "Variable": [], "Value": spec.get("target")})
    in_prop = next((s for s in pidx.values() if s.get("type") == "process-inputs"), None)
    if in_prop:
        rows = []
        for i, (sub_var_id, binding) in enumerate((spec.get("inputs") or {}).items()):
            src = _operand(binding if isinstance(binding, dict) else {"var": binding},
                           var_ids, counter, ctx)
            rows.append({"id": i, "source": src,
                         "destination": {"id": i, "variableId": sub_var_id, "attribute": None}})
        out.append({"TabPropertyId": in_prop["id"], "Variable": [], "Value": rows})
    out_prop = next((s for s in pidx.values() if s.get("type") == "process-outputs"), None)
    if out_prop:
        rows = []
        for i, (parent_var, sub_var_id) in enumerate((spec.get("outputs") or {}).items()):
            pid = var_ids.get(str(parent_var).strip().lower())
            if not pid:
                raise UsageError(f"subprocess output binds unknown variable {parent_var!r}")
            idx = counter[0]
            counter[0] += 1
            rows.append({"id": i,
                         "source": {"value": f"<%{idx}%>",
                                    "variable": [{"id": idx, "variableId": sub_var_id, "attribute": None}]},
                         "destination": {"id": i, "variableId": pid, "attribute": None}})
        out.append({"TabPropertyId": out_prop["id"], "Variable": [], "Value": rows})
    return out


def _subprocess_map_config(rows, is_input):
    """process-inputs/outputs runtime rows {id, source:{value,variable}, destination:{variableId}}
    -> designer rows {id, subprocess:<sub var>, process:<parent var>}. Sub side = destination
    for inputs, source for outputs; parent side is the other."""
    out = []
    for r in rows or []:
        src = _ref_from_variable((r.get("source") or {}).get("variable")) or (r.get("source") or {}).get("value")
        dst = (r.get("destination") or {}).get("variableId")
        sub, proc = (dst, src) if is_input else (src, dst)
        out.append({"id": r.get("id"), "subprocess": sub, "process": proc})
    return out


def _refuse_unreadable_code(tpl: dict, params: list, action_name: str) -> None:
    """Refuse a script body stored as one long line.

    SQL can be laid out safely, because only whitespace outside string literals moves and the
    token stream is checked afterwards. A script cannot: reformatting someone's JavaScript or
    Python risks changing it. So the guard here REFUSES instead of rewriting - the author lays
    it out, which costs a moment, and nobody inherits a node whose logic is a single
    three-thousand-character line that the designer shows as one row scrolling off the screen.
    """
    by_id = {p["id"]: p for p in _property_index(tpl).values() if isinstance(p, dict) and p.get("id")}
    for prm in params:
        prop = by_id.get(prm.get("TabPropertyId"))
        if not prop or prop.get("type") != "code-editor":
            continue
        if str(prop.get("label", "")).strip().lower() == "query":
            continue                                   # SQL: the formatter already handled it
        value = prm.get("Value")
        if is_unreadable(value):
            raise UsageError(
                f"{action_name}: the script in '{prop.get('label')}' is "
                f"{len(value.strip())} characters on ONE line. Lay it out over lines, one "
                f"statement per line - a script node's body is its logic, and a single long "
                f"line is unreadable in the designer. (The builder will not reformat code for "
                f"you: rewriting a script risks changing it.)")


def _action_parameters(template: dict, params: dict, ctx: dict, counter: list | None = None) -> list[dict]:
    if not params:
        return []
    pidx = _property_index(template)
    counter = counter if counter is not None else [0]   # global <%N%> index per action
    out = []
    for key, binding in params.items():
        prop = pidx.get(str(key).strip().lower()) or pidx.get(key)
        if not prop:
            known = sorted({s["label"] for t in template.get("configuration", [])
                            for s in t.get("settings", []) if s.get("label")})
            raise UsageError(
                f"action {template.get('name')!r} has no property {key!r}; known: {known}")
        if prop.get("type") == "map-parameters" and isinstance(binding, dict) and "map" in binding:
            out.append(_map_parameters(prop["id"], binding["map"], ctx, counter))
            continue
        if prop.get("type") == "map-process-data" and isinstance(binding, dict) and "map" in binding:
            # {"params": {"Map Process Variables": {"map": {...}}}} is `mapData` under the
            # property's own label: one builder for both spellings
            out.append(_build_map_data(template, binding["map"], ctx, counter))
            continue
        out.append(_make_parameter(prop["id"], binding, ctx, counter))
    return out


def _map_parameters(prop_id: str, mapping: dict, ctx: dict, counter: list) -> dict:
    """A map-parameters property (Word Mail Merge's `Word Mail Parameters`, a script's
    parameters) from `{"map": {name: binding}}`: runtime rows {id, source:{value,variable},
    destination:{value:name}}. A bare string/number binding is a LITERAL (as in dsMap);
    `{var[, path]}` binds a variable or one of its attributes."""
    if not isinstance(mapping, dict):
        raise UsageError("a map-parameters binding needs {'map': {name: binding}}")
    var_ids = ctx.get("var_ids", {})
    rows = []
    for i, (name, b) in enumerate(mapping.items()):
        src = _operand(b if isinstance(b, dict) else {"value": b}, var_ids, counter, ctx)
        rows.append({"id": i, "source": src, "destination": {"value": str(name), "variable": []}})
    return {"TabPropertyId": prop_id, "Variable": [], "Value": rows}


def _is_template_default_output(s: dict) -> bool:
    """A template setting the builder must MATERIALISE rather than drop: a
    runtime-written OUTPUT slot the compact config never binds — `direction == 2`
    (output) or `type == "ignore"` — that the template gives a concrete SCALAR
    default `value`. The designer copies these verbatim into every flow; a
    binding-driven builder emits one param per binding and so drops them, and a
    `For Each` with no `Zero based list index` slot then hangs having iterated its
    body zero times (measured: iterations went 0→3 when exactly the two are
    restored, and the drop was located here). A list/dict `value` is a nested
    side-panel container, not a default; None/'' is no default, both skipped.
    Empirically, over the live 238-action catalog (2026-10), this class is exactly four
    settings across two actions: `For Each` (`61724e`=-1, `808b0d`=the datetime sentinel)
    and `Call Subprocess` (`a03fe2`=the null-guid started-flow slot, `a03fe3`=the
    null-guid child-instance-id output the engine fills; its list sibling `a03fe4` has no
    default and is skipped)."""
    if not ((s.get("direction") == 2) or (s.get("type") in _HIDDEN_SETTING_TYPES)):
        return False
    v = s.get("value")
    if v is None or isinstance(v, (list, dict)):
        return False
    if isinstance(v, str):
        return v.strip() != ""
    return isinstance(v, (int, float, bool))


def _template_default_params(template: dict, existing: list) -> list[dict]:
    """After an action's binding-driven params are assembled, materialise each
    template setting that is a defaulted output slot NO binding (nor a bespoke
    builder — subprocess/decisional/doc-mapper) already supplied. Emits the
    designer's own shape `{TabPropertyId, Value: <template default>, Variable: []}`,
    deduped by `TabPropertyId` against the params already built.

    ⚠ It is a pure APPEND, driven off the template: an action whose template has no
    such setting yields `[]`, so its build is BYTE-IDENTICAL to before this fix
    (verified by a byte-identical rebuild across the catalog). `Call Subprocess`'s `a03fe2` is already emitted
    by `_build_subprocess`, so the dedupe makes this a no-op there — no double.
    General over the catalog, not a `For Each` special-case."""
    have = {str(p.get("TabPropertyId")) for p in existing}
    seen: set = set()
    out: list[dict] = []

    def walk(settings):
        for s in settings or []:
            sid = s.get("id")
            if sid and sid not in seen:
                seen.add(sid)
                if _is_template_default_output(s) and str(sid) not in have:
                    out.append({"TabPropertyId": sid, "Value": s.get("value"), "Variable": []})
            val = s.get("value")
            if isinstance(val, list):                   # side-pannel nested props
                walk(val)
    for tab in template.get("configuration", []):
        walk(tab.get("settings", []))
    return out


# -- nodes / ports ------------------------------------------------------------

def _config_value_from_param(value, variable):
    """The DESIGNER reads each setting's `value` from CustomData.configuration; the
    RUNTIME reads Parameters[]. They mirror each other EXCEPT a variable reference is
    a raw variableId (with .attrId for attribute paths) in the config but a `<%N%>`
    placeholder in the Parameter. Convert a Parameter (Value + Variable[]) to the
    designer config value by replacing each `<%N%>` with its bound variable id."""
    if not variable:
        return value
    idmap = {}
    for v in variable:
        if v.get("type") == "dataStoreTable":          # Query Store chip (Data Store)
            idmap[v.get("id")] = f"ds.{v.get('dataStoreId')}"
            continue
        if v.get("type") == "dataStoreColumn":         # Query Store chip (column)
            idmap[v.get("id")] = f"ds.{v.get('dataStoreId')}.{v.get('columnId')}"
            continue
        ref = v.get("variableId")
        attr = v.get("attribute")
        while attr:
            ref = f"{ref}.{attr.get('attributeId')}"
            attr = attr.get("nextAttribute")
        idmap[v.get("id")] = ref

    def repl(t):
        if isinstance(t, str):
            return re.sub(r"<%(\d+)%>",
                          lambda m: str(idmap.get(int(m.group(1)), m.group(0))), t)
        if isinstance(t, list):
            return [repl(x) for x in t]
        if isinstance(t, dict):
            return {k: repl(x) for k, x in t.items()}
        return t
    return repl(value)


def _ref_from_variable(vs):
    """A param variable list -> the raw variableId (with .attrId for an attribute
    path), the way the designer config stores a variable reference."""
    if not vs:
        return None
    ref = vs[0].get("variableId")
    attr = vs[0].get("attribute")
    while attr:
        ref = f"{ref}.{attr.get('attributeId')}"
        attr = attr.get("nextAttribute")
    return ref


def _docmapper_config(rows):
    """document-mapper: runtime rows {id, source:{value,variable}, destination:{variableId}}
    -> designer rows {id, process:<varId|literal>, document:<docVarId>}."""
    out = []
    for r in rows or []:
        src = r.get("source") or {}
        proc = _ref_from_variable(src.get("variable")) or src.get("value")
        out.append({"id": r.get("id"), "process": proc,
                    "document": (r.get("destination") or {}).get("variableId")})
    return out


def _operand_config(op):
    """decisional operand: runtime {value:'<%N%>', variable:[{variableId,attr}]}
    -> designer {variable:'', attribute:{id:'',nextAttribute:None}, value:<varId|literal>}.
    Literal values are coerced to strings (the designer operand field is text)."""
    op = op or {}
    val = _ref_from_variable(op.get("variable"))
    if val is None:
        val = op.get("value", "")
    val = "" if val is None else val if isinstance(val, str) else str(val)
    return {"variable": "", "attribute": {"id": "", "nextAttribute": None}, "value": val}


def _decisional_cases_config(cases, ctx, aid=None):
    """decisional-case: runtime {id, actionid, condition:[{operator, leftOperator,...}]}
    -> designer {id, name, target, condition:[{id, uid, operator, leftOperator,...}]}.
    The per-case name comes from the meta _build_decisional stashes (keyed by node id),
    so a rule-based branch reads its condition label instead of "Case N"."""
    meta = {m["id"]: m for m in (ctx.get("_dec_case_meta") or {}).get(aid, [])}
    out = []
    for i, c in enumerate(cases or []):
        conds = []
        for cnd in c.get("condition") or []:
            conds.append({
                "id": cnd.get("id"), "uid": _new_id(ctx), "operator": cnd.get("operator"),
                "logicOperator": cnd.get("logicOperator", 1),
                "leftOperator": _operand_config(cnd.get("leftOperator")),
                "rightOperator": _operand_config(cnd.get("rightOperator")),
                "auxOperator": {"variable": "", "attribute": {"id": "", "nextAttribute": None}, "value": ""},
                # fields the designer requires to render/validate a condition
                "value": None,
                "rightOperandAsListRequired": False,
                "operandsAsListOptional": True,
            })
        out.append({"id": c.get("id"),
                    "name": meta.get(c.get("id"), {}).get("name") or c.get("name") or f"Case {i + 1}",
                    "target": c.get("actionid"), "condition": conds})
    return out


def _ai_decisional_cases_config(cases, ctx, aid):
    """ai-decisional-case: runtime {id, actionid, condition:<str>} -> designer
    {id, name, target, condition:<str>, internalId}. name/internalId come from the meta
    stashed by _build_decisional (keyed by node id); fall back to defaults if absent."""
    meta = {m["id"]: m for m in (ctx.get("_ai_case_meta") or {}).get(aid, [])}
    out = []
    for i, c in enumerate(cases or []):
        m = meta.get(c.get("id"), {})
        out.append({"id": c.get("id"), "name": m.get("name") or f"Case {i + 1}",
                    "target": c.get("actionid"), "condition": c.get("condition"),
                    "internalId": m.get("internalId") or _new_id(ctx)})
    return out


# config settings whose DESIGNER value shape differs from the runtime Parameter and
# needs a bespoke transform (otherwise the designer shows the row empty + invalid)
def _apply_values_to_config(cfg_tree: list, params: list, ctx: dict, aid=None) -> None:
    """Set each configuration setting's `value` to mirror its Parameter in the shape
    the DESIGNER expects, so the action shows configured (the flow runs from
    Parameters regardless). Most settings mirror the Parameter with <%N%>->varId;
    document-mapper / decisional-case need a bespoke shape."""
    byid: dict = {}

    def index(settings):
        for s in settings or []:
            if s.get("id"):
                byid[s["id"]] = s
            if isinstance(s.get("value"), list):
                index(s["value"])
    for tab in cfg_tree:
        index(tab.get("settings", []))
    for p in params:
        s = byid.get(p.get("TabPropertyId"))
        if s is None:
            continue
        stype = s.get("type")
        if stype == "document-mapper":
            s["value"] = _docmapper_config(p.get("Value"))
        elif stype == "data-store-mapper":
            s["value"] = _ds_mapper_config(p.get("Value"))
        elif stype == "data-store-decisional":
            s["value"] = _ds_where_config(p.get("Value"), ctx)
        elif stype == "decisional-case":
            s["value"] = _decisional_cases_config(p.get("Value"), ctx, aid)
        elif stype == "ai-decisional-case":
            s["value"] = _ai_decisional_cases_config(p.get("Value"), ctx, aid)
        elif stype == "process-inputs":
            s["value"] = _subprocess_map_config(p.get("Value"), True)
        elif stype == "process-outputs":
            s["value"] = _subprocess_map_config(p.get("Value"), False)
        elif stype == "map-parameters":
            s["value"] = _qs_params_config(p.get("Value"))
        elif stype == "map-process-data":
            s["value"] = _map_data_config(p.get("Value"))
        else:
            cv = _config_value_from_param(p.get("Value"), p.get("Variable"))
            # DESIGNER number inputs bind a STRING: a raw int/float renders EMPTY, then
            # the FE range-check reads Number("")=0 and flags "value between min and max"
            # (even though the RUNTIME Parameter, which stays numeric, executes fine).
            # PROCESIO's own templates store number settings as strings (e.g. "60").
            if stype == "number" and isinstance(cv, (int, float)) and not isinstance(cv, bool):
                cv = repr(cv) if isinstance(cv, float) else str(cv)
            s["value"] = cv


# value-shapes the designer reads for the bespoke types (used by the build audit)
_BESPOKE_REQUIRED = {"document-mapper": ("process", "document"),
                     "map-parameters": ("destination",),
                     "map-process-data": ("destination", "source"),
                     "data-store-mapper": ("left", "right"),
                     "data-store-decisional": ("condition",),
                     "decisional-case": ("target", "condition"),
                     "ai-decisional-case": ("target", "condition"),
                     "process-inputs": ("subprocess", "process"),
                     "process-outputs": ("subprocess", "process")}


def _audit_config(actions: list) -> None:
    """Build-time guard: catch params whose DESIGNER config didn't get filled in the
    expected shape (the cause of 'action not configured properly' in the designer even
    when the flow runs). Raises UsageError listing each problem."""
    problems: list[str] = []
    for a in actions:
        cd = a.get("CustomData") or {}
        byid: dict = {}

        def index(settings):
            for s in settings or []:
                if s.get("id"):
                    byid[s["id"]] = s
                if isinstance(s.get("value"), list):
                    index(s["value"])
        for tab in cd.get("configuration", []):
            index(tab.get("settings", []))
        an = a.get("ActionName")
        for p in a.get("Parameters", []):
            s = byid.get(p.get("TabPropertyId"))
            if s is None:
                problems.append(f"{an!r}: parameter {p.get('TabPropertyId')} has no config setting")
                continue
            stype = s.get("type")
            val = s.get("value")
            req = _BESPOKE_REQUIRED.get(stype)
            if req:
                rows = val if isinstance(val, list) else []
                if not all(isinstance(r, dict) and all(k in r for k in req) for r in rows):
                    problems.append(f"{an!r}: {stype} config rows missing {req} (designer would show empty)")
            elif p.get("Value") not in (None, "", [], {}) and val is None:
                problems.append(f"{an!r}: setting {s.get('label')!r} has a value at runtime but empty in the designer")
    if problems:
        nl = chr(10)
        raise UsageError("process config audit failed - the designer would flag these "
                         "as not configured:" + nl + "  - " + (nl + "  - ").join(problems))


def _ensure_sql_bind_property(template: dict, params: list) -> list:
    """Give an Execute Query / Execute Command node its `Parameters config tab`, empty if unbound.

    The builder emits only the properties a config names. The designer renders this one from the
    TEMPLATE, finds no value, and refuses the save with "Please make sure that the action is
    defined/configured properly" — so a SQL node built without it cannot be saved at all, bound or
    not. Keyed off the template NAME here because that is all the builder has; the two families
    have different bind ids and using the wrong one leaves every @param unbound at runtime.
    """
    from tools.procesio.flowmodel import sqlparam

    family = (template.get("name") or "").strip().lower()
    if family == "execute query":
        pid = sqlparam.PID_BIND
    elif family == "execute command":
        pid = sqlparam.EC_PID_BIND
    elif family == "execute query to file":     # exact name: never an "Execute Query" alias
        pid = sqlparam.EQF_PID_BIND
    else:
        return params
    if any(p.get("TabPropertyId") == pid for p in params):
        return params
    return params + [{"TabPropertyId": pid, "Variable": [], "Value": []}]


def _check_query_to_file(template: dict, params: list) -> list:
    """Normalise and check the literal options of an `Execute Query to File` node.

    The designer stores `File format` as the option VALUE (`XLSX` / `CSV`); the engine matches it
    without case, but the designer's select shows nothing for `csv`, and any other word only fails
    at run time ("File format '<v>' is not supported"). So a literal is upper-cased here and refused
    unless it is one of the two. `Time Out` has NO 60..1800 range on this action (0 = no limit, a
    value below 60 runs as 60, no upper clamp), so only a negative or non-integer literal is refused.
    A value bound to a variable is left alone: it cannot be judged at build time.
    """
    from tools.procesio.flowmodel import sqlparam

    if (template.get("name") or "").strip().lower() != "execute query to file":
        return params
    out = []
    for p in params:
        pid, literal = p.get("TabPropertyId"), not p.get("Variable")
        if pid == sqlparam.EQF_PID_FILE_FORMAT and literal and isinstance(p.get("Value"), str):
            fmt = p["Value"].strip().upper()
            if fmt not in sqlparam.EQF_FILE_FORMATS:
                raise UsageError(f"Execute Query to File: File format {p['Value']!r} is not supported; "
                                 f"use one of {list(sqlparam.EQF_FILE_FORMATS)}")
            p = {**p, "Value": fmt}
        elif pid == sqlparam.EQF_PID_TIMEOUT and literal and p.get("Value") not in (None, ""):
            v = p["Value"]
            try:
                n = int(str(v).strip()) if not isinstance(v, bool) else None
            except ValueError:
                n = None
            if n is None or n < 0:
                raise UsageError(f"Execute Query to File: Time Out {v!r} must be a whole number of "
                                 "seconds, 0 for no limit (a value below 60 runs as 60)")
            p = {**p, "Value": n}
        out.append(p)
    return out


def _ensure_engine_state_properties(template: dict, params: list) -> list:
    """Seed the ENGINE-STATE properties a template declares (`type: "ignore"`) with its own values.

    These never appear in the designer and no config names them, so the builder used to drop them —
    and the engine then reads its own defaults. On a `For Each` that is fatal and silent: without
    `Action start time` (seeded `2010-01-01T00:00:00Z`) the elapsed time is measured from year one,
    so the loop reports "Foreach timeout exceeded!" on its first iteration whatever the cap. The
    template carries the correct seed for each one, which is why they are copied rather than
    invented. Only For Each and Call Subprocess declare any.
    """
    have = {p.get("TabPropertyId") for p in params}
    extra = []
    for cfg in template.get("configuration") or []:
        for s in cfg.get("settings") or []:
            if s.get("type") in _HIDDEN_SETTING_TYPES and s.get("id") not in have:
                extra.append({"TabPropertyId": s["id"], "Variable": [], "Value": s.get("value")})
    return params + extra if extra else params


# Call API's two save-clean / run-fatal properties (PROCESIO-API-NOTES.md: "Verb is an OPTION GUID"
# and "Call API needs Request Parameters even for a bodyless verb"). The catalog serves `Verb` with
# no options and `Request Parameters` with no default, so neither the option resolver nor
# `_ensure_input_defaults` can help; both are seeded here from the recovered platform constants.
_CALL_API_VERB_GUIDS = {
    "GET": "3ab385bd-f8ae-b641-9176-e7db886aec01",
    "POST": "eb0b6e47-858e-fd43-a616-d8ffc1baec02",
    "PUT": "f0e5b463-9207-c44d-8ed5-937e5f4aec03",
    "PATCH": "2e1515c5-06e8-e24d-bc0d-b2c8ae1aec04",
    "DELETE": "cdf1a1fe-d4eb-e342-87d4-211c800aec05",
}
_CALL_API_VERB_SUFFIX = "8420f7790001"
_CALL_API_REQPARAMS_SUFFIX = "8420f7790003"


def _empty_request_parameters() -> dict:
    return {"body": {"type": "RAW", "value": {"BINARY": "", "FORM_DATA": [],
                                             "RAW": {"format": "json", "value": ""},
                                             "X_WWW_FORM_URLENCODED": []}},
            "headers": [], "queryParams": []}


def _ensure_call_api_properties(template: dict, params: list) -> list:
    """Seed a `Call API` node's run-time-mandatory properties the config could not express.

    `Verb` written as the word (`"GET"`) saves and validates, then dies at run time with
    `Http verb is invalid.` (Process-Execution v3.2.0+: `Property 'Verb': expected a verb id
    (GUID), received a 3-character string.`); a node with no `Request Parameters` at all dies with
    `CallApi has NULL value on request parameters.` (measured live 2026-09-21 building
    Chat Flow/Fetch WTB media). Resolve a verb NAME to its platform option guid, and add
    the empty payload structure when the caller bound no request parameters.
    """
    if (template.get("name") or "").strip().lower() != "call api":
        return params
    out = []
    have_req = False
    for p in params:
        pid = str(p.get("TabPropertyId") or "")
        if pid.endswith(_CALL_API_VERB_SUFFIX) and isinstance(p.get("Value"), str):
            word = p["Value"].strip().upper()
            if word in _CALL_API_VERB_GUIDS:
                p = {**p, "Value": _CALL_API_VERB_GUIDS[word]}
        if pid.endswith(_CALL_API_REQPARAMS_SUFFIX):
            have_req = True
        out.append(p)
    if not have_req:
        base = next((str(p["TabPropertyId"])[:-12] for p in params
                     if str(p.get("TabPropertyId") or "").endswith(_CALL_API_VERB_SUFFIX)), None)
        if base is None:
            for cfg in template.get("configuration") or []:
                for s in cfg.get("settings") or []:
                    subs = s["value"] if isinstance(s.get("value"), list) else [s]
                    for sub in subs:
                        if isinstance(sub, dict) and str(sub.get("id") or "").endswith(_CALL_API_REQPARAMS_SUFFIX):
                            base = str(sub["id"])[:-12]
        if base is not None:
            out.append({"TabPropertyId": base + _CALL_API_REQPARAMS_SUFFIX, "Variable": [],
                        "Value": _empty_request_parameters()})
    return out


# The input-setting types whose template default the DESIGNER pre-fills and persists,
# and which are safe to copy verbatim. `code-editor` is deliberately excluded: its
# default is a placeholder function/script, and an unbound Code is a caller error we
# do not want to paper over with a no-op body.
_INPUT_DEFAULT_TYPES = {"check-box", "select", "number", "text"}


def _ensure_input_defaults(template: dict, params: list) -> list:
    """Materialise the INPUT-side (direction 1) template defaults the designer pre-fills.

    When an action is dropped in the designer, every input setting starts at its template
    default (Node `Timeout` 60, Format DateTime `Language` en-US, Export To CSV `Column
    delimiter` ",", ...) and that value is PERSISTED on save. The builder only emitted the
    params the caller bound, so an unbound default-bearing input was DROPPED and the engine
    then received a zero/empty value — silently wrong, and fatal for `Node`: an unbound
    `Timeout` runs as 00:00:00 and the action dies with "value ('00:00:00') must be greater
    than '00:00:00'" (measured live, B-048 cluster 2). Copy the template's own default for
    any safe scalar input the caller left unbound, so a headless-built node matches a
    designer-built one. Restricted to check-box/select/number/text with a non-empty default;
    `code-editor` placeholders and empty defaults are left out. A caller who genuinely wants
    an input empty binds it to "" explicitly, which lands in `params` and skips this.
    """
    have = {p.get("TabPropertyId") for p in params}
    extra = []
    for cfg in template.get("configuration") or []:
        for s in cfg.get("settings") or []:
            if (s.get("direction") == 1
                    and s.get("type") in _INPUT_DEFAULT_TYPES
                    and s.get("id") not in have
                    and s.get("value") not in (None, "", [], {})):
                extra.append({"TabPropertyId": s["id"], "Variable": [], "Value": s.get("value")})
    return params + extra if extra else params


def _action_node(aid, template, name, params, x, y, ctx, parent_id=None) -> dict:
    cfg_tree = copy.deepcopy(template.get("configuration", []))
    _apply_values_to_config(cfg_tree, params, ctx, aid)
    is_area = (template.get("shape") == "area")
    area = ({"width": 416, "height": 200, "x": 0, "y": 0} if is_area
            else {"width": 48, "height": 48, "x": 0, "y": 0})
    return {
        "Id": aid, "FlowId": ctx["flow_id"], "TemplateId": template["actionId"],
        "ParentId": parent_id, "VariableErrorId": None, "Status": 1, "Category": "",
        "ActionName": name, "ActionTemplateName": template.get("name") or name,
        "Ports": [], "Parameters": params,
        "CustomData": {
            "type": template.get("shape") or "square", "name": name,
            "icon": template.get("icon") or "", "position": {"x": x, "y": y},
            "configuration": cfg_tree,
            "inputPorts": template.get("inputPorts", 1),
            "outputPorts": template.get("outputPorts", 1),
            "wasDropped": True, "areaSize": area,
        },
        "IsTestable": bool(template.get("isTestable")), "IsDisabled": False,
        "BreakPoint": None, "TestValues": None, "ErrorMessage": "", "Events": None,
    }


def _port(src, dst, ctx, extra=None) -> dict:
    p = {"Id": _new_id(ctx), "FlowId": ctx["flow_id"], "SourceId": src,
         "DestinationId": dst, "Type": 0, "State": 1, "Data": {}, "Errors": {}, "Config": {}}
    if extra:
        p.update(extra)
    return p


# -- variables ----------------------------------------------------------------

def _variable(v: dict, ctx: dict) -> dict:
    name = v["name"]
    if str(v.get("direction", "")).strip().lower() == "processinfo":
        # Fixed shape: the model is the platform's and the value is written by the runtime.
        return {
            "Id": ctx["var_ids"][name.strip().lower()], "ContextId": None,
            "DataType": SYSTEM_DATA_MODEL_ID, "Type": 40, "Name": name,
            "DefaultValue": None, "IsList": False, "IsError": False, "IsRequired": False,
        }
    if "model" in v:
        ref = v["model"].strip()
        dt = ctx.get("models", {}).get(ref.lower()) or ref
    else:
        dt = refdata.primitive_type_id(v.get("type", "string"))
    direction = _DIRECTION[v.get("direction", "process").strip().lower()]
    return {
        "Id": ctx["var_ids"][name.strip().lower()], "ContextId": None, "DataType": dt,
        "Type": direction, "Name": name, "DefaultValue": v.get("default"),
        "IsList": bool(v.get("isList", False)), "IsError": bool(v.get("isError", False)),
        "IsRequired": bool(v.get("required", False)),
    }


# -- main build ---------------------------------------------------------------

def _hoist_subprocess_literals(config: dict) -> dict:
    """Subprocess input mappings require the PARENT side to be a plain VARIABLE. PROCESIO
    tolerates a raw literal in a mapping's `process` field for **Call** Subprocess at
    runtime, but the designer marks a **Trigger** Subprocess with a literal input INVALID
    ("Mapping of required subprocess variable (X) is missing"), which blocks the launch
    (statusCode 373). For every literal subprocess input, synthesize a hidden process
    variable (DefaultValue = the literal, which IS delivered at runtime) and rewrite the
    binding to reference it. No-op when there are no literal subprocess inputs. NOTE: an
    attribute-path binding ({"var":x,"path":[...]}) also lands a dotted "varId.attrId" in
    the `process` field the designer dislikes — compute such values into a plain variable
    (e.g. a Node) before the subprocess call rather than passing a path.
    """
    def _literal(binding):
        if isinstance(binding, dict):
            if "var" in binding or "template" in binding:
                return (False, None)
            if "value" in binding:
                return (True, binding["value"])
            return (False, None)
        if isinstance(binding, (list, tuple)):
            return (False, None)
        return (True, binding)                      # bare scalar literal
    def _ptype(v):
        if isinstance(v, bool):  return "boolean"
        if isinstance(v, int):   return "integer"
        if isinstance(v, float): return "decimal"
        return "string"
    extra: list[dict] = []
    seen = {v["name"].strip().lower() for v in config.get("variables", [])}
    i = 0
    new_actions = []
    for a in config.get("actions", []):
        sp = a.get("subprocess")
        if not sp or not sp.get("inputs"):
            new_actions.append(a)
            continue
        new_inputs = dict(sp["inputs"])
        touched = False
        for sub_var_id, binding in list(new_inputs.items()):
            is_lit, lit = _literal(binding)
            if not is_lit:
                continue
            name = f"_sublit{i}"
            i += 1
            while name.lower() in seen:
                name = f"_sublit{i}"
                i += 1
            seen.add(name.lower())
            extra.append({"name": name, "type": _ptype(lit),
                          "direction": "process", "default": lit})
            new_inputs[sub_var_id] = {"var": name}
            touched = True
        if touched:
            a = dict(a)
            a["subprocess"] = dict(sp)
            a["subprocess"]["inputs"] = new_inputs
        new_actions.append(a)
    if not extra:
        return config
    config = dict(config)
    config["actions"] = new_actions
    config["variables"] = list(config.get("variables", [])) + extra
    return config


# ErrorDataModel's attributes. A platform model (workspace 0000...), fixed, so bundled: an
# `{"var": "<id>_error", "path": ["message"]}` binding then resolves offline and without a
# DataTypes round trip. Read live with `datatype-get --id 10c6ac59-...121220` (2026-11-25).
ERROR_MODEL_ATTRS = {
    "message": {"id": "737254e9-368c-40cd-b4b5-eb12a379a771", "name": "message",
                "dataTypeId": "0317bfee-b2f5-4bde-bfe8-121212121214"},
    "code": {"id": "737254e9-368c-40cd-b4b5-eb12a379a772", "name": "code",
             "dataTypeId": "0317bfee-b2f5-4bde-bfe8-121212121211"},
    "actionname": {"id": "737254e9-368c-40cd-b4b5-eb12a379a773", "name": "actionName",
                   "dataTypeId": "0317bfee-b2f5-4bde-bfe8-121212121214"},
}


def _register_error_variables(ids: dict, var_ids: dict, ctx: dict) -> dict:
    """Give every `onError` action its `<id>_error` variable id BEFORE any action is built.

    The variable used to be minted inside the build loop, after every binding had already
    been resolved by name, so no action of the same config could bind it (or its
    `.message`): only create-then-bind worked. Registering it here, next to the declared
    variables, makes `{"var": "call_error"}` and `{"var": "call_error", "path": ["message"]}`
    resolve like any other variable in the same config. Returns {action cid: variable id}.
    A declared variable of the same name is refused: two variables sharing a name make every
    later name-based lookup ambiguous."""
    out: dict = {}
    for cid, a in ids.items():
        if not a.get("onError"):
            continue
        key = f"{cid}_error".lower()
        if key in var_ids:
            raise UsageError(
                f"action {cid!r} has onError, which creates the error variable "
                f"{cid + '_error'!r}; the config also declares a variable of that name. Remove "
                f"the declared one (bind the generated one by that name) or rename it")
        out[cid] = var_ids[key] = _new_id(ctx)
    if out:
        ctx["var_models"] = {**(ctx.get("var_models") or {}),
                             **{f"{cid}_error".lower(): ERROR_MODEL for cid in out}}
        ctx["model_attrs"] = {ERROR_MODEL: ERROR_MODEL_ATTRS, **(ctx.get("model_attrs") or {})}
    return out


def build(config: dict, ctx: dict) -> dict:
    ctx = dict(ctx)
    ctx["flow_id"] = ctx.get("flow_id") or _new_id(ctx)
    config = _hoist_subprocess_literals(config)

    # variables: assign ids first so params can reference them. On EDIT, reuse the
    # existing flow's variable ids (by name) so EXTERNAL references stay valid (a form
    # RUN_PROCESS inputMap/outputMap binds a process variable by id).
    _existing = ctx.get("existing_var_ids", {})
    var_ids = {v["name"].strip().lower():
               (_existing.get(v["name"].strip().lower()) or _new_id(ctx))
               for v in config.get("variables", [])}
    ctx["var_ids"] = var_ids
    variables = [_variable(v, ctx) for v in config.get("variables", [])]

    # action nodes (auto Start/Stop unless the user defined their own — needed for
    # branching, where each branch must terminate at its own Stop: a Stop accepts
    # only one input port)
    user_actions = config.get("actions", [])
    ids = {a.get("id") or f"a{i}": a for i, a in enumerate(user_actions)}
    error_var_ids = _register_error_variables(ids, var_ids, ctx)
    node_id = {cid: _new_id(ctx) for cid in ids}
    has_start = any((a.get("action") or "").strip().lower() == "start" for a in user_actions)
    has_stop = any((a.get("action") or "").strip().lower() == "stop" for a in user_actions)
    start_id = node_id["start"] = _new_id(ctx) if not has_start else None
    stop_id = node_id["stop"] = _new_id(ctx) if not has_stop else None

    start_tpl = _resolve_template("Start", ctx)
    stop_tpl = _resolve_template("Stop", ctx)
    nodes = {}
    name_entries: list = []              # (cid, name, is_auto) for post-loop disambiguation
    order = list(ids.keys())
    branch_ports: list = []
    error_ports: list = []                              # (cid, handler_cid)
    error_vars: list = []                               # ErrorDataModel variables
    for i, cid in enumerate(order):
        a = ids[cid]
        tpl = _resolve_template(a["action"], ctx)
        counter = [0]                   # global <%N%> index shared across this action's params
        params = _action_parameters(tpl, a.get("params", {}), ctx, counter)
        if a.get("docMap"):             # Map Document Data (Generate Document)
            dv = (ctx.get("doc_vars") or {}).get(cid, {})
            params = params + [_build_doc_mapper(tpl, a["docMap"], dv, var_ids, ctx, counter)]
        if a.get("dsMap"):              # Data Store Set Values (Insert/Update)
            params = params + [_build_ds_mapper(tpl, a["dsMap"], var_ids, ctx, counter)]
        if a.get("dsWhere"):            # Data Store Where (Select/Update/Delete)
            params = params + [_build_ds_where(tpl, a["dsWhere"], var_ids, ctx, counter)]
        if a.get("queryStore"):         # Query Store (one SQL statement over Data Stores)
            params = params + _build_query_store(tpl, a["queryStore"], var_ids, ctx, counter)
        if a.get("mapData"):            # Map Data: assign literals / variables to variables
            params = params + [_build_map_data(tpl, a["mapData"], ctx, counter)]
        if a.get("branches"):           # Decisional routing
            bparams, bports = _build_decisional(tpl, a, node_id, var_ids, ctx)
            params = params + bparams
            branch_ports.append((cid, bports))
        if a.get("subprocess"):         # Call/Trigger Subprocess variable mapping
            params = params + _build_subprocess(tpl, a["subprocess"], var_ids, ctx, counter)
        # materialise the template's default-valued OUTPUT slots that no binding (nor a
        # bespoke builder above) supplied — the designer copies these verbatim and a
        # binding-driven builder drops them, which is why a programmatic For Each hangs.
        # Deduped against everything already built; a template with no
        # such setting appends nothing, so non-loop builds stay byte-identical.
        params = params + _template_default_params(tpl, params)
        _refuse_unreadable_code(tpl, params, a.get("action", cid))
        parent_id = None
        if a.get("parent"):
            pcid = a["parent"]
            if pcid not in node_id or node_id.get(pcid) is None:
                raise UsageError(f"action {cid!r} parent {pcid!r} is not an action id")
            if _is_foreach(a) and _is_foreach(ids.get(pcid, {})):
                raise UsageError(
                    f"a For Each ({cid!r}) cannot be nested directly inside another For "
                    f"Each ({pcid!r}); put a Call/Trigger Subprocess inside the loop and "
                    f"place the inner For Each in that subprocess")
            parent_id = node_id[pcid]
        explicit = a.get("name")
        derived = None if explicit else naming.derive_action_name(a, tpl.get("name") or "")
        node_name = explicit or derived or tpl.get("name")
        # ONLY an enriched name is disambiguated; a template-name fallback (Stop, Node,
        # Generate GUID) stays shared across nodes, exactly as before auto-naming.
        name_entries.append((cid, node_name, derived is not None))
        params = _ensure_sql_bind_property(tpl, params)
        params = _check_query_to_file(tpl, params)
        params = _ensure_engine_state_properties(tpl, params)
        params = _ensure_input_defaults(tpl, params)
        params = _ensure_call_api_properties(tpl, params)
        params = _ensure_query_store_properties(tpl, params)
        nodes[cid] = _action_node(node_id[cid], tpl, node_name,
                                  params, 100 + 300 * (i + 1), 300, ctx, parent_id)
        if a.get("onError"):            # error port -> handler + capture error variable
            if (a.get("action") or "").strip().lower() in _NO_ERROR_PORT:
                raise UsageError(f"action {a['action']!r} has no error port "
                                 f"(Start/Stop/Join/For Each don't) — remove onError")
            handler = a["onError"]
            if handler not in node_id:
                raise UsageError(f"onError target {handler!r} is not an action id")
            ev_id = error_var_ids[cid]
            error_vars.append({
                "Id": ev_id, "ContextId": None, "DataType": ERROR_MODEL, "Type": 20,
                "Name": f"{cid}_error", "DefaultValue": None, "IsList": False,
                "IsError": True, "IsRequired": False,
            })
            nodes[cid]["VariableErrorId"] = ev_id
            error_ports.append((cid, handler))
    if not has_start:
        nodes["start"] = _action_node(start_id, start_tpl, "Start", [], 100, 300, ctx)
    if not has_stop:
        nodes["stop"] = _action_node(stop_id, stop_tpl, "Stop", [],
                                     100 + 300 * (len(order) + 1), 300, ctx)
    entry = "start" if not has_start else order[0]

    # edges: explicit, or implicit linear start->...->stop
    edges = config.get("edges")
    if not edges:
        chain = (["start"] if not has_start else []) + order + (["stop"] if not has_stop else [])
        edges = [[chain[i], chain[i + 1]] for i in range(len(chain) - 1)]
    # An error port and a success edge from the same action to the same target are two
    # connections between one pair of nodes: the BE refuses the save with "Duplicate
    # connection port!" (seen when a Call Subprocess's failure was routed straight to the
    # Join its success edge also reaches). Refuse it here, with the fix, before the round trip.
    success_pairs = {(e["from"], e["to"]) if isinstance(e, dict) else (e[0], e[1]) for e in edges}
    for cid, handler in error_ports:
        if (cid, handler) in success_pairs:
            raise UsageError(
                f"action {cid!r} sends both its success edge and its error port (onError) to "
                f"{handler!r}: PROCESIO refuses two connections between the same pair of nodes "
                f"('Duplicate connection port!'). Route the error to its own action (e.g. a Node "
                f"that records the failure) and connect that action to {handler!r}.")
    # A Decisional's OUTGOING routing is defined entirely by its `branches` (added below),
    # so it must never also get a linear/explicit outgoing edge - that double-ports the
    # node and the BE validator rejects it ("multiple incoming"/"duplicate connection").
    branch_srcs = {cid for cid, _ in branch_ports}
    # entry edge (null -> first node)
    nodes[entry]["Ports"].append(_port(NULL_GUID, node_id[entry], ctx))
    for e in edges:
        if isinstance(e, dict):
            frm, to = e["from"], e["to"]
            extra = {k: v for k, v in e.items() if k in ("Type", "Config", "Data")}
        else:
            frm, to = e[0], e[1]
            extra = None
        if frm not in node_id or to not in node_id:
            raise UsageError(f"edge references unknown action id(s): {frm!r}->{to!r}")
        if node_id[frm] is None or node_id[to] is None:
            raise UsageError(
                f"edge {frm!r}->{to!r} references an auto Start/Stop that wasn't created "
                f"(you defined your own Start/Stop action) — wire to your own action id")
        if frm in branch_srcs:
            continue  # a Decisional routes only through its branch ports
        nodes[frm]["Ports"].append(_port(node_id[frm], node_id[to], ctx, extra))
    # branch (decisional) ports are defined by the action's `branches`, not edges
    for cid, bports in branch_ports:
        nodes[cid]["Ports"].extend(bports)
    # error ports (Type=1, Data isDefault=error) -> handler
    for cid, handler in error_ports:
        nodes[cid]["Ports"].append(_port(node_id[cid], node_id[handler], ctx,
                                         {"Type": 1, "Data": {"isDefault": "error"}}))

    seq = (["start"] if not has_start else []) + order + (["stop"] if not has_stop else [])
    # auto-name un-named actions by what they do and make the derived names unique
    # within the flow. Cosmetic only (every reference is by id); explicit names untouched.
    for cid, nm in naming.disambiguate(name_entries).items():
        if nodes[cid]["ActionName"] != nm:
            nodes[cid]["ActionName"] = nm
            nodes[cid]["CustomData"]["name"] = nm
    actions = [nodes[cid] for cid in seq]
    _audit_config(actions)
    # self-documentation: each action's purpose onto customData.description (config, or carried
    # over from the live action while it still does the same thing); see selfdoc.py
    doc_state = selfdoc.apply(config, ctx, nodes, seq, variables + error_vars)
    id_of = {cid: node_id[cid] for cid in seq if node_id.get(cid)}
    _engine_layout(actions, id_of, ctx, config)   # final tidy layout (create) / scoped (edit)
    # areas (canvas shapes) fitted around their members' FINAL positions
    canvas = selfdoc.canvas(config, ctx, doc_state, actions, id_of, lambda: _new_id(ctx))
    holder = ctx.get("_doc")
    if isinstance(holder, dict):          # read by the create/edit layer's documentation gate
        holder.clear()
        holder.update(doc_state)
    webhooks = _build_webhooks(config.get("webhooks", []), var_ids, ctx) + config.get("_webhooks", [])
    return {
        "Id": ctx["flow_id"], "ParentId": None, "Status": 1,
        "Title": config["title"],
        "Description": doc_state["process"]["description"] or config.get("description", ""),
        "IsValid": True, "Active": True, "Timeout": int(config.get("timeout", 0)),
        "CurrentActionId": None, "DebugMode": False, "IsNotification": False,
        "Variables": variables + error_vars, "Actions": actions, "Webhooks": webhooks,
        "CustomResponse": (_custom_response(config.get("customResponse"), var_ids, ctx)
                           or config.get("_customResponse")),
        "DataRetention": None, "CanvasData": canvas,
    }


def keep_layout_requested() -> bool:
    """PROCESIO_KEEP_LAYOUT=1 turns the automatic full layout off for every save."""
    import os
    return os.environ.get("PROCESIO_KEEP_LAYOUT", "").strip().lower() in ("1", "true", "yes")


def _resolve_subset(relayout, new_cids, all_cids):
    """Map a relayout directive to a list of config ids to re-tidy, or None for a full
    layout. new_cids/all_cids are config-local ids.

    DEFAULT on edit = a FULL layout (classic engine + clustering), the same arrangement a
    create gets, so a process edited many times never drifts into an unarranged canvas.
    Keeping the current positions is the opt-out: relayout "new" (or --keep-layout, or
    PROCESIO_KEEP_LAYOUT=1) places only the new actions, for a hand-arranged canvas."""
    if relayout is None:
        return list(new_cids or []) if keep_layout_requested() else None
    if relayout == "all":
        return None
    if relayout in ("none", []):
        return []
    if relayout == "new":
        return list(new_cids or [])
    if isinstance(relayout, list):
        return [c for c in relayout if c in all_cids]
    if isinstance(relayout, dict):
        s = set(new_cids or []) if relayout.get("new") else set()
        for c in (relayout.get("actions") or []) + (relayout.get("edited") or []):
            if c in all_cids:
                s.add(c)
        return list(s)
    return new_cids


def _engine_layout(actions, id_of, ctx, config):
    """Final layout step over the assembled actions.

    A FULL layout (a fresh build, or an edit with relayout="all") is routed through
    `adapter.layout_flow(..., cluster=True)` -- the SAME path as `relayout-process` -- so a
    newly-built process gets the whole reference arrangement: clustering (long chains fold
    into stacked shelves = the "stacking" arrangement), the branch-placement conventions
    (error/default dead-end branches drop perpendicular), fan lanes, and cycle-awareness.
    Calling the bare `engine.layout` here left `CLUSTER=False` (its default) and skipped
    every adapter post-pass, so freshly-built processes came out flat / un-stacked.

    A PARTIAL re-tidy (an edit that repositions only a subset) stays on the bare engine in
    `subset` mode, so every untouched action is left byte-stable."""
    from tools.procesio.layout import engine
    by_id = {a["Id"]: a for a in actions}
    existing = ctx.get("existing_positions")
    if existing:                          # apply carried-over positions before laying out
        for cid, pos in existing.items():
            a = by_id.get(id_of.get(cid))
            if a and pos and pos.get("x") is not None:
                a["CustomData"]["position"] = {"x": pos["x"], "y": pos["y"]}
    if existing is None:
        subset = None                     # CREATE -> full layout
    else:
        new_cids = [c for c in id_of if c not in existing]
        sub_cids = _resolve_subset(config.get("relayout"), new_cids, list(id_of))
        subset = None if sub_cids is None else [id_of[c] for c in sub_cids if c in id_of]

    if subset is None:
        # FULL layout: go through the adapter so clustering + the branch/fan/cycle
        # conventions apply (bare engine.layout defaults CLUSTER=False). The adapter reads
        # a flow dict, writes positions/areaSize onto a COPY of the actions, and returns
        # that bundle; copy the results back onto the real actions by id. The builder's
        # ports already carry Type=1/Data.isDefault ("error"/"default"), so the branch
        # conventions fire correctly on a fresh build.
        from tools.procesio.layout import adapter
        # Hand the adapter a position-FREE copy so its Start-anchor (built for in-place
        # relayout of a LIVE process, to keep the user's viewport) is a no-op here: a fresh
        # build has no viewport to preserve, so the layout normalizes to the canvas margin
        # (the established fresh-build contract) instead of anchoring to the provisional seed
        # grid. Arrangement (clustering / branch / fan / cycle conventions) is unaffected --
        # it is computed from the graph, not from the input positions.
        probe = [{**a, "CustomData": {k: v for k, v in a["CustomData"].items()
                                      if k != "position"}} for a in actions]
        res = adapter.layout_flow({"Actions": probe}, cluster=True)
        laid = {a["Id"]: a for a in (res["bundle"].get("Actions") or [])}
        for a in actions:
            src = laid.get(a["Id"])
            if src is None:
                continue
            cd = src.get("CustomData") or {}
            if cd.get("position"):
                a["CustomData"]["position"] = dict(cd["position"])
            if cd.get("areaSize") is not None:
                a["CustomData"]["areaSize"] = dict(cd["areaSize"])
        return

    # PARTIAL re-tidy: reposition only `subset` among fixed neighbours (byte-stable rest).
    enodes = [{"id": a["Id"], "width": a["CustomData"]["areaSize"]["width"],
               "height": a["CustomData"]["areaSize"]["height"], "parent_id": a.get("ParentId"),
               "kind": a["CustomData"]["type"], "position": a["CustomData"]["position"]}
              for a in actions]
    eedges = [{"source": p["SourceId"], "dest": p["DestinationId"], "type": p.get("Type", 0)}
              for a in actions for p in a["Ports"]
              if p["SourceId"] != NULL_GUID and p.get("DestinationId")]
    res = engine.layout(enodes, eedges, subset=subset)
    parent_of = {a["Id"]: a["ParentId"] for a in actions if a.get("ParentId") in res["areas"]}
    writes = engine.designer_writes(res["positions"], res["areas"], parent_of)
    targets = set(subset)
    for a in actions:
        w = writes.get(a["Id"])
        if w and a["Id"] in targets:
            a["CustomData"]["position"] = w["pos"]
            if w["areaSize"] is not None:
                a["CustomData"]["areaSize"] = w["areaSize"]


def _custom_response(spec, var_ids: dict, ctx: dict):
    """The flow's synchronous webhook response (CustomResponseDto). Returns the
    value of a process variable to the caller: {Variable:{id:0, variableId}, Value:"<%0%>"}.
    spec: {"var": name} | {"value": literal} | a bare literal."""
    if spec is None:
        return None
    if isinstance(spec, dict) and "var" in spec:
        vid = var_ids.get(spec["var"].strip().lower())
        if not vid:
            raise UsageError(f"customResponse binds unknown variable {spec['var']!r}")
        return {"Variable": {"id": 0, "variableId": vid, "attribute": None}, "Value": "<%0%>"}
    val = spec.get("value") if isinstance(spec, dict) else spec
    return {"Variable": None, "Value": val}


_WH_SOURCE = {"header": 1, "query": 2, "body": 3}


def _build_webhooks(specs: list, var_ids: dict, ctx: dict) -> list:
    """Attach webhooks to the flow. Each spec: {webhookId, variables:[{name, source}]}
    binds a process variable to the webhook's Header(1)/Query(2)/Body(3)."""
    out = []
    for w in specs or []:
        wvars = []
        for b in w.get("variables", []):
            vid = var_ids.get(b["name"].strip().lower())
            if not vid:
                raise UsageError(f"webhook binds unknown variable {b['name']!r}")
            wvars.append({"VariableId": vid,
                          "VariableType": _WH_SOURCE.get(str(b.get("source", "body")).strip().lower(), 3)})
        out.append({"Id": _new_id(ctx), "WebhookId": w["webhookId"],
                    "WebhookVariables": wvars, "IsObsoleted": False,
                    "FilterRules": {"Value": [], "Parameters": []}})
    return out


# -- live context + transport -------------------------------------------------

_CATALOG_FETCH_SECONDS = 30


def _fetch_live_catalog(client, seconds: int = _CATALOG_FETCH_SECONDS):
    """`GET /api/Actions?getFullAction=true` on a HARD wall-clock deadline.

    That endpoint serialises every action's full configuration tree and is
    occasionally pathologically slow while the rest of the API stays sub-second.
    A `requests` timeout is per-socket-read, not total, so a trickling response
    can outlive it indefinitely — which means the caller's `except Exception`
    fallback to the bundled catalog would NEVER fire and the whole build hangs
    with no output. Run it on a daemon thread and abandon it at the deadline so
    the fallback is reachable. Losing the live catalog only costs custom /
    connector actions; every stock action is in the bundled catalog."""
    import threading
    box: dict = {}

    def _work():
        try:
            box["r"] = client.get("/api/Actions", {"getFullAction": "true"},
                                  read_timeout=seconds, deadline=seconds)
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller below
            box["err"] = exc

    t = threading.Thread(target=_work, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(
            f"live action catalog fetch exceeded {seconds}s - using the bundled catalog")
    if "err" in box:
        raise box["err"]
    return box.get("r")


_CUSTOM_FETCH_SECONDS = 20


def _fetch_custom_actions(client, seconds: int = _CUSTOM_FETCH_SECONDS):
    """The workspace's CUSTOM (connector) actions, full config, on a wall-clock
    deadline: `GET /api/Actions/node?getFullAction=true&isCustom=true`.

    This is the narrow, fast counterpart to `_fetch_live_catalog`. It serialises
    only the handful of connectors installed in the workspace, never the whole
    catalog, so it stays quick where the full fetch is occasionally pathologically
    slow. `prepare_ctx` merges its result into the catalog UNCONDITIONALLY, which
    is what lets a config reference ANY custom action in the workspace (by name or
    by actionId) with no per-action code - even when the full-catalog fetch times
    out and the build would otherwise be left with the bundled, built-in-only
    catalog. Same daemon-thread deadline as `_fetch_live_catalog`, for the same
    reason: a trickling response must not outlive the caller's fallback."""
    import threading
    box: dict = {}

    def _work():
        try:
            box["r"] = client.get("/api/Actions/node",
                                  {"getFullAction": "true", "isCustom": "true"},
                                  read_timeout=seconds, deadline=seconds)
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller below
            box["err"] = exc

    t = threading.Thread(target=_work, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(f"custom-action fetch exceeded {seconds}s")
    if "err" in box:
        raise box["err"]
    return box.get("r")


def prepare_ctx(client, config: dict) -> dict:
    """Fetch the live workspace action catalog (custom/connector actions included)
    and resolve any `model:` variable references to live data-model ids."""
    ctx: dict = {}
    # The catalog is the bundled built-ins plus whatever the live workspace adds.
    # Two live sources, fetched independently so one failing never costs the
    # other: (1) the full live catalog (built-ins + custom) - authoritative but
    # frequently slow, so it may time out to nothing; (2) the workspace's custom
    # /connector actions alone - small and fast. Merging (2) in unconditionally is
    # what makes ANY custom action installed in the workspace resolvable by name
    # or actionId, with no per-action code, even when (1) times out and would
    # otherwise leave only the built-in catalog.
    live: list = []
    try:
        r = _fetch_live_catalog(client)
        live = (r.get("actions") if isinstance(r, dict) else r) or []
    except Exception:  # noqa: BLE001 - offline / slow: lean on bundled + the custom fetch
        live = []
    custom: list = []
    try:
        rc = _fetch_custom_actions(client)
        custom = (rc.get("actions") if isinstance(rc, dict) else rc) or []
    except Exception:  # noqa: BLE001 - no custom actions reachable: built-ins still resolve
        custom = []
    ctx["catalog"] = catalog_index(extra=list(live) + list(custom))
    refs = {v["model"].strip().lower() for v in config.get("variables", []) if v.get("model")}
    if refs:
        # Platform models the workspace list never returns, so `{"model": "File"}` resolves by
        # name like a workspace model does. A workspace model of the same name still wins.
        models: dict[str, str] = dict(_BUILTIN_MODELS)
        r = client.get("/api/DataTypes", {"addProperties": False, "pageNumber": 1,
                                          "pageItemCount": 500, "includeProcesioEntries": True,
                                          "includeExternalEntries": True})
        for it in (r.get("pageItems") if isinstance(r, dict) else r) or []:
            nm = (it.get("name") or it.get("Name") or "").strip().lower()
            if nm:
                models[nm] = it.get("id") or it.get("Id")
        ctx["models"] = models

    # An attribute path is written into `attribute.attributeId`, which the API parses as a Guid, so
    # the NAME a config uses has to be resolved to an id before the save. Fetch each referenced
    # model's attributes (recursively, so a nested path can descend) and index them by name.
    model_attrs: dict[str, dict] = {}

    def index_attrs(model_id: str, attrs: list, seen: set) -> None:
        entries = {}
        for a in attrs:
            nm = (a.get("name") or a.get("Name") or "").strip()
            if not nm:
                continue
            child = a.get("dataTypeId") or a.get("DataTypeId")
            entries[nm.lower()] = {"id": a.get("id") or a.get("Id"), "name": nm,
                                   "dataTypeId": child}
            if a.get("isDataModel") or a.get("IsDataModel"):
                inline = a.get("attributes") or a.get("Attributes")
                if inline and child and child not in model_attrs and child not in seen:
                    # A PRIVATE inner model (from "Create from JSON") cannot be read on its own:
                    # `GET /api/DataTypes/{id}` answers 400 "Requested data type not found!".
                    # Its parent carries the attributes inline, so index those instead.
                    seen.add(child)
                    index_attrs(child, inline, seen)
                else:
                    index_model(child, seen)
        model_attrs[model_id] = entries

    def index_model(model_id: str, seen: set) -> None:
        if not model_id or model_id in model_attrs or model_id in seen:
            return
        seen.add(model_id)
        try:
            d = client.get(f"/api/DataTypes/{model_id}")
        except Exception:  # noqa: BLE001 - unreadable model -> paths fall back to pass-through
            return
        d = d.get("result", d) if isinstance(d, dict) else d
        if not isinstance(d, dict):
            # `GET /api/DataTypes/{x}` answers 200 with a null body for a value it does not know
            # (an unresolved model NAME lands on that route), so treat it as unreadable too.
            return
        index_attrs(model_id, d.get("attributes") or [], seen)

    var_models: dict[str, str] = {}
    for v in config.get("variables", []):
        ref = (v.get("model") or "").strip()
        if str(v.get("direction", "")).strip().lower() == "processinfo":
            # Its model is fixed, so a {var: ProcessInfo, path: [workspaceId]} binding can be
            # resolved to an attribute id like any other model-typed variable.
            ref = SYSTEM_DATA_MODEL_ID
        if not ref:
            continue
        mid = (ctx.get("models") or {}).get(ref.lower()) or ref
        var_models[v["name"].strip().lower()] = mid
        index_model(mid, set())
    if var_models:
        ctx["var_models"] = var_models
    if model_attrs:
        ctx["model_attrs"] = model_attrs

    # resolve document-template variables for any action that maps them (docMap)
    doc_vars: dict[str, dict] = {}
    for a in config.get("actions", []):
        if not a.get("docMap"):
            continue
        doc_id = (a.get("params", {}) or {}).get("Select Document Template")
        if isinstance(doc_id, dict):
            doc_id = doc_id.get("value")
        if not doc_id:
            continue
        try:
            d = client.get(f"/api/DocumentTemplate/{doc_id}")
            doc_vars[a.get("id")] = {(v.get("name") or "").strip().lower(): v.get("id")
                                     for v in (d.get("variables") or [])}
        except Exception:  # noqa: BLE001
            doc_vars[a.get("id")] = {}
    if doc_vars:
        ctx["doc_vars"] = doc_vars

    # resolve Data Store metadata (name/column-name -> id) for Query Store chips
    if any(a.get("queryStore") for a in config.get("actions", [])):
        ctx["datastore_meta"] = fetch_datastore_meta(client)
    return ctx


def _extract_id(resp, dto):
    # POST /api/Projects returns empty; the flow keeps the client-supplied Id.
    return dto.get("Id") if isinstance(dto, dict) else None


def _validate(client, dto, ctx):
    """validate@source oracle. POST /api/Projects/validate -> empty = valid; a
    non-empty body / 4xx is the validation error payload (returned, not raised, so
    a dry-run still yields the DTO + the reason)."""
    try:
        res = client.post("/api/Projects/validate", dto)
    except Exception as e:  # noqa: BLE001
        return {"valid": False, "detail": getattr(e, "details", str(e))}
    if isinstance(res, dict) and res.get("raw_text", "") == "":
        return {"valid": True}
    return {"valid": not res, "detail": res}


def _names(items, *keys):
    """Trimmed, non-empty names off a live-flow or DTO list, tolerating both casings."""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        for k in keys:
            v = it.get(k)
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
                break
    return out


def _removal_gate(dto, ctx):
    """Refuse a desired-state save that would DROP actions or variables the live flow has.

    A desired-state config replaces the definition, so anything it omits is deleted. The
    payload cannot say whether that was meant: a config with 4 actions against a live flow
    of 13 looks identical whether the author intended to remove 9 or had lost track of the
    flow. So this does not judge the removal - it makes the consequence visible BEFORE it
    is paid, and asks for a statement of intent (--allow-remove).

    Why it is worth a gate: a write here is not recoverable, and both writers delete
    silently. `PUT /api/Projects` persists even when it answers HTTP 400 (by design - an
    unfinished process must be saveable), and the validation gate only asks whether the
    RESULT is valid, which a truncated flow usually still is. Seen live: an incomplete
    write cut a 13-action flow to 2, and the next step - reading that state and rebuilding
    from a partial picture - dropped 8 more variables.
    """
    if ctx.get("_allow_remove"):
        return
    flow = ctx.get("_live_flow") or {}
    live_actions = flow.get("actions") or flow.get("Actions") or []
    live_vars = flow.get("variables") or flow.get("Variables") or []

    # Error ports are generated, not authored: they come and go with their owning action.
    # Keep SOURCE order - the list is read by a human or a model deciding whether the
    # removal matches intent, and a set would reshuffle it differently on every run.
    live_var_names = [
        (v.get("name") or v.get("Name") or "").strip()
        for v in live_vars
        if isinstance(v, dict) and (v.get("name") or v.get("Name"))
        and not (v.get("isError") or v.get("IsError"))]

    kept_actions = set(_names(dto.get("Actions"), "Name", "name", "ActionName", "actionName"))
    kept_vars = set(_names(dto.get("Variables"), "Name", "name"))

    gone_actions = [n for n in dict.fromkeys(
        _names(live_actions, "name", "Name", "actionName", "ActionName"))
        if n not in kept_actions]
    gone_vars = [n for n in dict.fromkeys(live_var_names) if n not in kept_vars]

    if not gone_actions and not gone_vars:
        return

    parts = []
    if gone_actions:
        parts.append(f"{len(gone_actions)} action(s): " + ", ".join(gone_actions[:12])
                     + ("…" if len(gone_actions) > 12 else ""))
    if gone_vars:
        parts.append(f"{len(gone_vars)} variable(s): " + ", ".join(gone_vars[:12])
                     + ("…" if len(gone_vars) > 12 else ""))
    raise RemovalBlocked(
        "refusing to write: this config omits items the live process has, so saving it "
        "would REMOVE them - " + "; ".join(parts)
        + ". Re-read the process and include them, or pass --allow-remove if the removal "
          "is intended.",
        {"actions": gone_actions, "variables": gone_vars})


def _save_gate(client, dto, ctx):
    """Front-end (designer) + back-end validation gate. Runs before EVERY process
    save (create + edit); raises errors.ValidationBlocked on blocking errors unless
    ctx['_force']. See handlers/fevalidate.pre_save_validate for the FE->BE order.

    It also STAMPS the verdict onto dto["IsValid"] before returning, which is why it
    takes the dto rather than just reporting. build() sets that field to a hardcoded
    True, and the platform never computes it - it stores whatever the body carries. So
    without the stamp every save asserts the process is valid, and a deliberate --force
    save of a half-built process is filed as a good one. Both create and edit run this,
    so stamping here covers every desired-state save from one place.
    """
    from tools.procesio.handlers.fevalidate import pre_save_validate
    report = pre_save_validate(client, dto, force=bool(ctx.get("_force")),
                               include_types=not ctx.get("_no_types"),
                               preview=bool(ctx.get("_preview")))
    fe_clean = (report.get("fe") or {}).get("clean") is not False
    be_ok = (report.get("be") or {}).get("valid") is not False
    dto["IsValid"] = bool(fe_clean and be_ok)
    holder = ctx.get("_gate_report")
    if isinstance(holder, dict):         # an edit's result carries it, as a create's does
        holder.clear()
        holder.update(report)
    return report


def _read_live_flow(client, resource_id) -> dict:
    """The live flow an edit builds on. An edit must not go on without it: every variable would get
    a new id, which breaks the form maps and subprocess calls bound to them by GUID, and the removal
    gate would have nothing to compare against, so a save that still went through would do that
    damage with no error. A failed read surfaces as its own error, and a reply that is not a flow is
    refused here, because an empty body reads as success at the HTTP layer."""
    needs_ids = "an edit needs its live variable ids, so nothing was written"
    try:
        cur = processread.read_draft(client, resource_id)
    except ProcesioAPIError as exc:
        # An id it does not know gets a 400 saying the user is not authorized, not a 404, so the reply
        # alone would not say what failed. Same status and body: the error code callers branch on stays.
        raise ProcesioAPIError(
            exc.status, f"could not read process {resource_id} ({exc}); {needs_ids}", exc.details) from exc
    if isinstance(cur, dict) and "flow" not in cur and isinstance(cur.get("result"), dict):
        cur = cur["result"]
    flow = cur.get("flow", cur) if isinstance(cur, dict) else None
    if not isinstance(flow, dict) or not ("variables" in flow or "actions" in flow):
        raise ProcesioAPIError(502, f"reading process {resource_id} returned no flow; {needs_ids}")
    return flow


def _edit_ctx(client, resource_id, config, ctx):
    """Everything an edit carries over from the LIVE flow. Shared with the dry-run preview, so
    `--dry-run` shows the ids and positions the edit would actually write rather than a create's."""
    ctx = dict(ctx)
    ctx["flow_id"] = resource_id
    flow = _read_live_flow(client, resource_id)
    ctx["existing_var_ids"] = {           # preserve variable ids across edits
        (v.get("name") or "").strip().lower(): v.get("id")
        for v in (flow.get("variables") or [])
        if v.get("name") and not v.get("isError")}
    try:                                  # preserve canvas positions across edits
        from collections import defaultdict, deque
        live = flow.get("actions") or flow.get("Actions") or []
        byname = defaultdict(deque)
        for la in live:
            cd = la.get("customData") or la.get("CustomData") or {}
            byname[(la.get("actionName") or la.get("name")
                    or la.get("ActionName") or "")].append((cd.get("position"), la))
        existing, matched = {}, {}
        for ca in config.get("actions", []):
            _tnm = _resolve_template(ca["action"], ctx).get("name")
            nm = ca.get("name") or naming.derive_action_name(ca, _tnm) or _tnm
            if byname[nm] and ca.get("id"):
                existing[ca["id"]], matched[ca["id"]] = byname[nm].popleft()
        for auto, nm in (("start", "Start"), ("stop", "Stop")):
            if byname[nm]:
                existing[auto], matched[auto] = byname[nm].popleft()
        ctx["existing_positions"] = {k: v for k, v in existing.items() if v}
        # the live action each config id continues: its description is carried over while it
        # still does the same thing, and the live areas' members map onto config ids through it
        ctx["existing_actions"] = matched
    except Exception:  # noqa: BLE001
        pass
    ctx["_live_flow"] = flow          # the edit still needs the live CanvasData blob
    return ctx


def _edit(client, resource_id, config, ctx):
    ctx = _edit_ctx(client, resource_id, config, ctx)
    if not isinstance(ctx.get("_doc"), dict):
        ctx["_doc"] = {}
    dto = build(config, ctx)
    # Preserve the designer canvas blob across a desired-state edit. build() resets
    # CanvasData to None (a fresh process has none), but an edit must NOT drop the live
    # value: it carries the viewport pan/zoom AND the decorative Shapes, which persist
    # under canvasData.shapes (canvas-engine PRC-4391). Dropping it wipes every shape on
    # the process. Live API is camelCase (canvasData); the PUT DTO is PascalCase.
    flow = ctx.get("_live_flow") or {}
    live_canvas = flow.get("canvasData")
    if live_canvas is None:
        live_canvas = flow.get("CanvasData")
    if live_canvas is not None and dto.get("CanvasData") is None:
        dto["CanvasData"] = live_canvas   # build() re-fits the areas and keeps the rest
    _removal_gate(dto, ctx)
    ctx["_doc_report"] = selfdoc.gate(ctx)  # refuse an undocumented / stale save
    _save_gate(client, dto, ctx)
    client.put("/api/Projects", dto)
    return processread.read_draft(client, resource_id)


COMPONENT = Component(
    name="process",
    description="PROCESIO process (flow): variables + actions wired into a runnable graph.",
    dir=DIR,
    build=build,
    create_endpoint=("POST", "/api/Projects"),
    get_path="/api/Projects/{id}",
    extract_id=_extract_id,
    prepare_ctx=prepare_ctx,
    validate=_validate,
    edit=_edit,
    edit_ctx=_edit_ctx,
    save_gate=_save_gate,
    doc_gate=selfdoc.gate,
    after_save=baseline.record,
    edit_note=processread.after_edit,
)
