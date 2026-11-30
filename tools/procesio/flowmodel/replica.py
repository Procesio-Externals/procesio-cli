"""The model a form replica runs: a form's own DTO, the processes it calls, and the mock answers.

Pure and offline. `build` turns a form-get answer (or a bare template), the definitions of the
processes it starts and a mocks object into what the replica engine
(tools/procesio/assets/replica/engine.js) draws and runs, plus what the local server answers
for each process. `inventory` lists every chain, for `form-replica --dry-run`.

Mocks: `{"<process id or title>": {"<variable name or id>": value, ...}, "scenario": {...},
"instance": {...}, "datastore": {...}}`. A model-typed variable takes an object of its attributes.
`scenario` switches one process's answer: "fail" (the run ends at status 40, so the form drops its
outputs), "delay:<ms>" (the answer lands that much later), "status:<n>". `instance` is what
`ProcesioForm.data.instance` holds (the signed-in viewer a login gate reads: `currentUser` id /
name / email), `datastore` the rows `ProcesioDataStore.get(<name>)` resolves to.
"""
from __future__ import annotations

import copy
import json
import re

from tools.procesio.flowmodel import callers as _c

_LOWER = _c.low


def form_data(form: dict) -> dict:
    data = form.get("data")
    if isinstance(data, str):
        data = json.loads(data)
    return data if isinstance(data, dict) else {}


def _events_of(value) -> list:
    if isinstance(value, dict):
        return [e for e in value.get("events") or [] if isinstance(e, dict)]
    return [e for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def chains(data: dict) -> list[dict]:
    """[{owner, element_id, trigger, events}] for the form's own events and every element's."""
    out = []
    form_events = [e for e in data.get("events") or [] if isinstance(e, dict)]
    by_type: dict[str, list] = {}
    for e in form_events:
        by_type.setdefault(str(e.get("type") or "?"), []).append(e)
    for trigger, events in by_type.items():
        out.append({"owner": "(form)", "element_id": None, "trigger": trigger, "events": events})
    for el in data.get("elements") or []:
        if not isinstance(el, dict):
            continue
        for c in el.get("configs") or []:
            key = c.get("key") if isinstance(c, dict) else None
            if isinstance(key, str) and key.startswith("on") and key.endswith("Events"):
                events = _events_of(c.get("value"))
                if events:
                    out.append({"owner": _element_name(el), "element_id": el.get("id"),
                                "trigger": key[2:-6], "events": events})
    return out


def _element_name(el: dict) -> str:
    for key in ("name", "label"):
        for c in el.get("configs") or []:
            if isinstance(c, dict) and c.get("key") == key and c.get("value"):
                return str(c["value"])
    return str(el.get("id"))


def _walk_events(events):
    """Every event of a chain, nested ones included."""
    for e in events:
        yield e
        nested = (e.get("config") or {}).get("events") if isinstance(e.get("config"), dict) else None
        if isinstance(nested, list):
            yield from _walk_events([x for x in nested if isinstance(x, dict)])


def process_targets(data: dict) -> list[str]:
    seen, out = set(), []
    for ch in chains(data):
        for e in _walk_events(ch["events"]):
            if e.get("action") == "RUN_PROCESS":
                pid = (e.get("config") or {}).get("processId")
                if pid and _LOWER(pid) not in seen:
                    seen.add(_LOWER(pid))
                    out.append(pid)
    return out


def _variables(flow: dict | None) -> list[dict]:
    return [{"id": v.get("id"), "name": v.get("name"), "type": v.get("type"),
             "isList": bool(v.get("isList"))}
            for v in (flow or {}).get("variables") or [] if isinstance(v, dict) and v.get("id")]


def _apply_plan(elements: list[dict], plan: dict) -> list[str]:
    """Set config values first: {element id | name | DOM id: {config key: value}}."""
    done = []
    for ref, values in (plan or {}).items():
        el = next((e for e in elements if e.get("id") == ref or _element_name(e) == ref or
                   any(c.get("key") == "id" and c.get("value") == ref for c in e.get("configs") or [])), None)
        if el is None:
            raise ValueError(f"--plan names no element {ref!r}")
        for key, value in (values or {}).items():
            c = next((c for c in el.get("configs") or [] if c.get("key") == key), None)
            if c is None:
                raise ValueError(f"--plan: element {ref!r} has no config {key!r}")
            c["value"] = value
            done.append(f"{_element_name(el)}.{key}")
    return done


def _mock_for(mocks: dict, pid: str, flow: dict | None) -> dict | None:
    title = (flow or {}).get("title")
    for key, value in (mocks or {}).items():
        if key == "scenario":
            continue
        if _LOWER(key) == _LOWER(pid) or (title and key == title):
            return value if isinstance(value, dict) else {}
    return None


_SCENARIO = re.compile(r"^(fail|delay:\d+|status:\d+)$")
_OUTPUT = 30                      # VariableType.OUTPUT
DEFAULT_INSTANCE = {"currentUser": {"id": "", "name": "", "email": ""},
                    "submitter": {"id": "", "name": ""}, "ID": ""}


def _scenario_for(mocks: dict, pid: str, flow: dict | None) -> str | None:
    title = (flow or {}).get("title")
    for key, value in ((mocks or {}).get("scenario") or {}).items():
        if _LOWER(key) == _LOWER(pid) or (title and key == title):
            if not _SCENARIO.match(str(value)):
                raise ValueError(f"scenario {key!r}: {value!r} is not fail, delay:<ms> or status:<n>")
            return str(value)
    return None


def build(form_raw, processes: dict | None = None, mocks: dict | None = None,
          plan: dict | None = None, code: dict | None = None, sandbox_idle_ms: int = 60000) -> dict:
    """{"engine": what the page runs, "server": what the local API answers, "summary": counts}.

    `processes` maps a process id to its flow (from --procs or read live); a process without a
    definition still runs, with its variables addressed by id."""
    form = _c.form_of(form_raw)
    if not form:
        raise ValueError("--in is not a form template (form-get output or a bare template)")
    data = form_data(form)
    elements = copy.deepcopy([e for e in data.get("elements") or [] if isinstance(e, dict)])
    applied = _apply_plan(elements, plan or {})
    flows = {_LOWER(k): v for k, v in (processes or {}).items()}
    targets = process_targets({**data, "elements": elements})
    engine_procs, server_procs, mocked, unmocked = {}, {}, [], []
    for pid in targets:
        flow = flows.get(_LOWER(pid))
        variables = _variables(flow)
        mock = _mock_for(mocks or {}, pid, flow)
        title = (flow or {}).get("title") or pid
        engine_procs[_LOWER(pid)] = {"id": pid, "title": title, "variables": variables}
        values = {}
        for key, value in (mock or {}).items():
            var = next((v for v in variables if v["name"] == key or _LOWER(v["id"]) == _LOWER(key)), None)
            values[_LOWER(var["id"]) if var else _LOWER(key)] = {
                "name": var["name"] if var else key, "value": value,
                # without a definition the mocked variable is taken as an output
                "type": (var.get("type") if var and var.get("type") is not None else _OUTPUT)}
        server_procs[_LOWER(pid)] = {"title": title, "values": values, "variables": variables,
                                     "scenario": _scenario_for(mocks or {}, pid, flow),
                                     "mocked": mock is not None}
        (mocked if mock is not None else unmocked).append({"id": pid, "title": title})
    root = (data.get("dataModel") or {}).get("id") or form.get("id")
    engine = {"form": {"id": form.get("id"), "name": form.get("name"), "rootId": root},
              "elements": elements, "events": data.get("events") or [],
              "variables": data.get("variables") or [], "processes": engine_procs,
              "code": {"css": (code or {}).get("css") or "", "js": (code or {}).get("js") or ""},
              "instance": (mocks or {}).get("instance") or DEFAULT_INSTANCE,
              "datastore": (mocks or {}).get("datastore") or {},
              "sandboxIdleMs": int(sandbox_idle_ms)}
    return {"engine": engine, "server": {"processes": server_procs},
            "summary": {"elements": len(elements), "chains": len(chains({**data, "elements": elements})),
                        "processes": len(targets), "mocked": mocked, "unmocked": unmocked,
                        "plan_applied": applied}}


def inventory(model: dict) -> list[dict]:
    """Every chain: owner, trigger and what each event does, in the order the engine runs it."""
    eng = model["engine"]
    procs = eng["processes"]
    out = []
    for ch in chains({"events": eng["events"], "elements": eng["elements"]}):
        steps = []
        for e in ch["events"]:
            c = e.get("config") or {}
            step = {"action": e.get("action")}
            if e.get("action") == "RUN_PROCESS":
                p = procs.get(_LOWER(c.get("processId"))) or {}
                step.update(process=p.get("title") or c.get("processId"), sync=bool(c.get("syncRun")),
                            inputs=len(c.get("inputMap") or []), outputs=len(c.get("outputMap") or []))
            elif e.get("action") == "MAP_FORM_DATA":
                step["rows"] = len(c.get("mapping") or [])
            elif e.get("action") == "RUN_JAVASCRIPT":
                step["chars"] = len(c.get("code") or "")
            if isinstance(c.get("conditions"), list) and c["conditions"]:
                step["conditions"] = len(c["conditions"])
            steps.append(step)
        out.append({"owner": ch["owner"], "trigger": ch["trigger"], "events": steps})
    return out
