"""Who calls a process: the forms and processes of one workspace that start it.

Pure and offline. Input is the raw DTOs as the Web API returns them (or export bundles, in either
key casing): the flows of every process and the templates of every form. Kinds of caller:

  - a FORM event: a RUN_PROCESS whose config.processId is the process, found anywhere in the form's
    data (element events, form-level events, nested chains), with the element and trigger;
  - a PROCESS action: a Call Subprocess / Trigger Subprocess (identified by templateId, since its
    ActionTemplateName is often null) whose flow-list setting is the process;
  - a WEBHOOK call: an action that names one of the process's own webhook ids (a Call API on
    api/Webhooks/launch/<id>). Reported as a mention of that process, never counted;
  - a MENTION: the process id appears somewhere else in a form or an action (a script, a Call API
    hitting its run endpoint, a parameter). Reported, never counted as a structural call.

What this cannot see: a schedule (the census reads those apart), an outside system calling the API,
and a form's global JavaScript (it is not part of the template).
"""
from __future__ import annotations

import json
import re

from tools.procesio.flowmodel import digest as _d
from tools.procesio.flowmodel import formdigest as _fd
from tools.procesio.flowmodel import templates as _t

_GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_EVENT_KEY = re.compile(r"^on[A-Z].*Events$")


def flows_of(obj) -> list[dict]:
    """Every flow in a get-process answer, a bare flow or an export bundle, camelCased."""
    return _d.unwrap(obj)


def forms_of(obj) -> list[dict]:
    """Every form in a form-get answer, a bare template or an export bundle, camelCased."""
    obj = _d._camel(obj)
    if not isinstance(obj, dict):
        return []
    if isinstance(obj.get("result"), dict):
        return forms_of(obj["result"])
    if isinstance(obj.get("forms"), list):
        return [f for f in obj["forms"] if isinstance(f, dict)]
    if "data" in obj and "actions" not in obj and "flows" not in obj:
        return [obj]
    return []


def form_of(obj) -> dict:
    """The form template of a form-get answer or a bare template, camelCased."""
    found = forms_of(obj)
    return found[0] if found else {}


def low(value) -> str:
    return str(value or "").strip().lower()


def _settings(node):
    """Every setting dict of an action's customData.configuration, nested side panels included."""
    if isinstance(node, dict):
        if "label" in node or "type" in node:
            yield node
        for v in node.values():
            yield from _settings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _settings(v)


def subprocess_kind(action: dict) -> str | None:
    if _t.is_template(action, _t.CALL_SUBPROCESS, "call subprocess"):
        return "call"
    if _t.is_template(action, _t.TRIGGER_SUBPROCESS, "trigger subprocess"):
        return "trigger"
    return None


def subprocess_target(action: dict) -> str | None:
    """The process a Call/Trigger Subprocess action starts (its flow-list setting), else None."""
    if subprocess_kind(action) is None:
        return None
    conf = (action.get("customData") or {}).get("configuration")
    for s in _settings(conf):
        if s.get("type") == "flow-list" and isinstance(s.get("value"), str):
            return s["value"]
    return None


def _form_data(form: dict):
    data = form.get("data")
    if isinstance(data, str):
        return json.loads(data)            # a ValueError here is the caller's "skipped" form
    return data if isinstance(data, (dict, list)) else {}


def _element_name(node: dict, default: str) -> str:
    for c in node.get("configs") or []:
        if isinstance(c, dict) and c.get("key") == "name" and c.get("value"):
            return str(c["value"])
    return default


def form_runs(form: dict) -> list[dict]:
    """Every RUN_PROCESS in a form: {process_id, element, trigger, sync}, nested chains included.
    Raises ValueError when the form's data is not JSON."""
    out: list[dict] = []

    def walk(node, element, trigger):
        if isinstance(node, dict):
            if node.get("action") == "RUN_PROCESS":
                cfg = node.get("config") if isinstance(node.get("config"), dict) else {}
                out.append({"process_id": cfg.get("processId"), "element": element,
                            "trigger": trigger or node.get("type"), "sync": cfg.get("syncRun")})
            el = _element_name(node, element) if isinstance(node.get("configs"), list) else element
            key = node.get("key")
            for k, v in node.items():
                trig = trigger
                if k == "value" and isinstance(key, str) and _EVENT_KEY.match(key):
                    trig = key[2:-6]
                walk(v, el, trig)
        elif isinstance(node, list):
            for v in node:
                walk(v, element, trigger)

    walk(_form_data(form), "(form)", None)
    return out


def live_webhooks(flow: dict) -> list[dict]:
    """The process's own webhooks that still work (an obsoleted one starts nothing)."""
    return [w for w in flow.get("webhooks") or []
            if isinstance(w, dict) and not w.get("isObsoleted")] \
        if isinstance(flow.get("webhooks"), list) else []


def _entry(target: str, graph: dict) -> dict:
    return graph.setdefault(target, {"forms": [], "processes": [], "mentions": []})


def call_graph(flows: list[dict], forms: list[dict]) -> dict:
    """{"callers": {process id (lowercase): {forms, processes, mentions}},
        "unresolved": [structural calls whose target is not a process of this workspace],
        "skipped": [forms whose data could not be read]}.

    Mentions count only GUIDs that are process ids (or webhook ids) of this workspace, so a
    credential or a data store id in a parameter is never taken for a call."""
    ids = {low(f.get("id")) for f in flows if f.get("id")}
    hook_owner = {low(w.get("webhookId") or w.get("id")): low(f.get("id"))
                  for f in flows for w in live_webhooks(f) if (w.get("webhookId") or w.get("id"))}
    graph: dict = {}
    unresolved: list[dict] = []
    skipped: list[dict] = []
    for f in flows:
        fid = low(f.get("id"))
        for a in f.get("actions") or []:
            if not isinstance(a, dict):
                continue
            where = {"process_id": f.get("id"), "process": f.get("title"),
                     "action": a.get("actionName"), "template": _t.template_name(a)}
            raw_target = subprocess_target(a)
            target = low(raw_target)
            if target:
                if target in ids:
                    _entry(target, graph)["processes"].append({**where, "kind": subprocess_kind(a)})
                else:
                    unresolved.append({**where, "kind": subprocess_kind(a), "target": raw_target})
            for g in {low(m) for m in _GUID.findall(json.dumps(a, default=str))}:
                if g in ids and g != target and g != fid:
                    _entry(g, graph)["mentions"].append({**where, "kind": "mention"})
                elif g in hook_owner and hook_owner[g] != fid:
                    _entry(hook_owner[g], graph)["mentions"].append({**where, "kind": "webhook"})
    for form in forms:
        where = {"form_id": form.get("id"), "form": form.get("name")}
        try:
            runs = form_runs(form)
        except ValueError as e:
            skipped.append({**where, "error": f"form data is not JSON: {e}"})
            continue
        run_targets = set()
        for r in runs:
            target = low(r["process_id"])
            if not target:
                continue
            run_targets.add(target)
            row = {**where, "element": r["element"], "trigger": r["trigger"], "sync": r["sync"]}
            if target in ids:
                _entry(target, graph)["forms"].append(row)
            else:
                unresolved.append({**row, "kind": "RUN_PROCESS", "target": r["process_id"]})
        for g in {low(m) for m in _GUID.findall(json.dumps(form, default=str))}:
            if g in ids and g not in run_targets:
                _entry(g, graph)["mentions"].append({**where, "kind": "mention"})
    return {"callers": graph, "unresolved": unresolved, "skipped": skipped}


def process_callers(target: str, flows: list[dict], forms: list[dict]) -> dict:
    """The callers of one process: {forms, processes, mentions, count, skipped}."""
    graph = call_graph(flows, forms)
    found = graph["callers"].get(low(target)) or {"forms": [], "processes": [], "mentions": []}
    return {**found, "count": len(found["forms"]) + len(found["processes"]),
            "skipped": graph["skipped"]}
