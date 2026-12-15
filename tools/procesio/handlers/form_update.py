"""form-update — apply an arbitrary change to a LIVE form and save it safely.

The canonical GET -> modify -> PUT path for raw form surgery that no narrower
action covers (change a label, a theme var, a table column header, a select
option, publish a draft, rename). It fetches the form, deep-merges a caller
`--data` patch into its `Data`, optionally overrides top-level Name/Status/State,
and PUTs the accepted PascalCase envelope via `form_code.build_put_body` — the
only body shape the server accepts (the camelCase GET echo is rejected 403).

Unlike `form-edit`, it does NOT rebuild the form from a desired-state config, so
existing elements/theme/code/logic survive untouched — only what the patch names
changes. Like the other surgical actions it is a last-write-wins read-modify-write
guarded by `guard_unchanged` (--force to override); see form_code.py.

Merge semantics (deep merge, deliberately NOT RFC-7386): nested objects merge
recursively; arrays, scalars, and null REPLACE the target value (null sets the key
to null — it does not delete it). To swap an array wholesale (elements, variables,
theme) pass the whole new array; to flip one scalar deep in Data pass just that
key, e.g. --data '{"hideBranding": true}'.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools._lib import fileroot
from tools.procesio import formlint
from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import UsageError
from tools.procesio.handlers.common import add_force_arg, add_profile_arg, guard_unchanged
from tools.procesio.dto.form import addelement
from tools.procesio.dto.form.builder import reconcile_assignees
from tools.procesio.handlers.form_code import _fetch, build_put_body


def _deep_merge(target, patch):
    """Deep-merge `patch` into `target`. Nested dicts merge; arrays/scalars/null replace."""
    if not isinstance(patch, dict) or not isinstance(target, dict):
        return patch
    out = dict(target)
    for k, v in patch.items():
        out[k] = _deep_merge(out.get(k), v) if isinstance(v, dict) else v
    return out


# A preview is read by a person or a model, not replayed: past these it stops being readable.
MAX_CHANGES = 50
MAX_VALUE_CHARS = 300
_ABSENT = object()


def _brief(value):
    """`value` itself when it is short, or what it is when it is long."""
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= MAX_VALUE_CHARS:
        return value
    if isinstance(value, list):
        return {"long": "array", "items": len(value), "chars": len(text)}
    if isinstance(value, dict):
        return {"long": "object", "keys": sorted(map(str, value))[:20], "chars": len(text)}
    return {"long": "text", "chars": len(text), "starts": str(value)[:120]}


def _diff(before, after, path: str, out: list) -> None:
    """Append one entry per value that differs, at the deepest path that names it.

    Objects are compared key by key, and arrays of the same length item by item, so a change
    to one config of one element is one short entry. An array whose length changed is one
    entry: its items no longer line up, and guessing which moved would report noise."""
    if before == after:
        return
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after), key=str):
            _diff(before.get(key, _ABSENT), after.get(key, _ABSENT),
                  f"{path}.{key}" if path else str(key), out)
        return
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        for index, (old, new) in enumerate(zip(before, after)):
            _diff(old, new, f"{path}[{index}]", out)
        return
    change = {"path": path}
    if before is not _ABSENT:
        change["before"] = _brief(before)
    if after is not _ABSENT:
        change["after"] = _brief(after)
    out.append(change)


def _changes(form: dict, body: dict) -> dict:
    """What a save of `body` changes in `form`: the top-level fields, then the Data."""
    found: list = []
    for field, source in (("Name", "name"), ("Status", "status"), ("State", "state"),
                          ("IsPrivate", "isPrivate")):
        _diff(form.get(source), body.get(field), field, found)
    _diff(form.get("data") or {}, body.get("Data") or {}, "Data", found)
    report = {"changes": found[:MAX_CHANGES], "change_count": len(found)}
    if len(found) > MAX_CHANGES:
        report["changes_note"] = (f"the first {MAX_CHANGES} of {len(found)} changes are listed; "
                                  f"a narrower patch gives a list you can read whole")
    return report


def _load_patch(args) -> dict | None:
    raw = None
    if args.data_file:
        raw = Path(args.data_file).read_text(encoding="utf-8")
    elif args.data:
        raw = args.data
    if raw is None:
        return None
    try:
        patch = json.loads(raw)
    except json.JSONDecodeError as e:
        raise UsageError(f"--data must be valid JSON: {e}") from e
    if not isinstance(patch, dict):
        raise UsageError("--data must be a JSON object (a merge patch for the form's Data)")
    return patch


def form_update(client, args) -> dict:
    patch = _load_patch(args)
    state = None if args.state is None else (args.state == "true")
    is_private = None if args.is_private is None else (args.is_private == "true")
    if (patch is None and args.name is None and args.status is None
            and state is None and is_private is None):
        raise UsageError(
            "nothing to update: pass --data/--data-file (a Data merge patch) "
            "and/or --name/--status/--state/--is-private"
        )

    form = _fetch(client, args.id)
    existing = dict(form.get("data") or {})
    data = existing
    if patch is not None:
        data = _deep_merge(existing, patch)

    # Non-blocking safety lints (warnings only — never refuse the save). They catch
    # traps the server accepts silently: a phantom parentId, duplicate id/name
    # configs, a multiple-select missing isList, and a patch key that isn't an
    # existing Data field (the {"Data": {...}} wrapping mistake). See formlint.py.
    lints = formlint.lint_form_data(data)
    if patch is not None:
        lints = formlint.lint_patch_keys(existing, patch) + lints

    body = build_put_body(form, data=data, name=args.name, status=args.status, state=state,
                          is_private=is_private)
    result = {
        "id": form.get("id"),
        "name": body["Name"],
        "status": body["Status"],
        "state": body["State"],
        "isPrivate": body["IsPrivate"],
        "patched_keys": sorted(patch) if patch else [],
        "dry_run": bool(args.dry_run),
        "applied": False,
    }
    if lints:
        result["lints"] = lints
    if args.changes_only:
        result.update(_changes(form, body))
    if args.dry_run:
        if not args.changes_only:
            result["dto"] = body
        return result
    guard = guard_unchanged(lambda: _fetch(client, args.id), form, force=args.force)
    client.put("/api/FormTemplate", body)
    result["applied"] = True
    result["concurrency"] = guard
    return result


def form_add_element(client, args) -> dict:
    raw = (Path(args.elements_file).read_text(encoding="utf-8") if args.elements_file
           else args.elements)
    if not raw:
        raise UsageError("pass --elements '<json>' or --elements-file <path>")
    try:
        specs = json.loads(raw)
    except json.JSONDecodeError as e:
        raise UsageError(f"--elements must be valid JSON: {e}") from e
    if isinstance(specs, dict):
        specs = [specs]
    if not isinstance(specs, list):
        raise UsageError("--elements must be an element object or a list of them")

    form = _fetch(client, args.id)
    build_warnings: list = []
    data = addelement.add_elements(form, specs, parent=args.parent, warnings=build_warnings)
    # fails loudly before any write, as form-set-element-event does
    typed_values, map_warnings = _resolve_added_events(client, form, data)

    lints = formlint.lint_form_data(data)
    assignees, routing = reconcile_assignees(
        form.get("assignees") or [], (form.get("data") or {}).get("elements") or [],
        data.get("elements") or [])
    body = build_put_body(form, data=data, assignees=assignees if routing else None)
    added = [e for e in data["elements"] if e not in (form.get("data") or {}).get("elements", [])]
    result = {
        "id": form.get("id"), "name": body["Name"],
        "added": [{"id": e["id"], "type": e.get("type"), "name": addelement._name_of(e),
                   **({"events": evs} if (evs := _event_summary(e, form)) else {})}
                  for e in added],
        "element_count": len(data["elements"]),
        "parent": args.parent,
        "dry_run": bool(args.dry_run), "applied": False,
    }
    warning = addelement.unreachable_in_row(data["elements"], args.parent and
                                           addelement._resolve_parent(data["elements"], args.parent))
    if warning:
        result["warning"] = warning
    if routing:
        result["assignees"] = routing
    if lints:
        result["lints"] = lints
    if build_warnings or map_warnings:
        result["warnings"] = build_warnings + map_warnings
    if typed_values:
        result["typed_values"] = typed_values
        result["typed_values_note"] = (
            "These right sides name no field, variable or path of this form, so the form sends "
            "each one as written, as a typed value. To send a form value instead, pass the "
            "field's name.")
    if args.dry_run:
        return result
    guard = guard_unchanged(lambda: _fetch(client, args.id), form, force=args.force)
    client.put("/api/FormTemplate", body)
    result["applied"] = True
    result["concurrency"] = guard
    return result


def _resolve_added_events(client, form: dict, data: dict) -> tuple:
    """Resolve the form side of every map in the NEW controls' events, against the form as it
    will be saved (existing controls and the new ones) -> (typed values, warnings).

    The builder resolves a field name only among the controls it builds in the same call, so a
    map naming an EXISTING field kept the bare name: the API accepts it, the designer shows it,
    and the event sends the name as text or fills nothing. The same resolvers as
    form-set-element-event run here: a Data Store map's inputs and outputs (a list of `rows` to
    a table's dynamic row or a dropdown's source), and both sides of a RUN_PROCESS map (the
    process variable name becomes its id, which reads the process's variables)."""
    from tools.procesio.handlers import form_events

    before = {e.get("id") for e in (form.get("data") or {}).get("elements") or []}
    live = {**form, "data": data}
    typed, warnings = [], []
    for el in data.get("elements") or []:
        if el.get("id") in before:
            continue
        name = addelement._name_of(el) or el.get("id")
        for cfg in el.get("configs") or []:
            value = cfg.get("value")
            events = value.get("events") if isinstance(value, dict) else None
            for ev in events if isinstance(events, list) else []:
                if not isinstance(ev, dict) or not isinstance(ev.get("config"), dict):
                    continue
                action = ev.get("action")
                where = f"{name!r} {cfg.get('key')}"
                try:
                    if action == "RUN_DATA_STORE_OPERATION":
                        _prepare_ds_config(ev["config"], live, where)
                        ev["config"], found, warned = form_events._resolve_ds_maps(
                            ev["config"], live)
                        typed += [{"element": name, **t} for t in found]
                        warnings += [f"{where}: {w}" for w in warned]
                        warnings += [f"{where}: {w}" for w in _row_limits(ev["config"], data, form)]
                    elif action == "RUN_PROCESS":
                        _let_the_variable_decide_is_list(ev["config"])
                        ev["config"] = form_events._resolve_maps(ev["config"], client, live)
                except UsageError as e:
                    raise UsageError(f"{where}: {e}") from e
    return typed, warnings


def _prepare_ds_config(config: dict, live: dict, where: str) -> None:
    """Undo what only the builder's late pass resolves, before the live-form resolver runs:
    a typed row (builder.TYPED_MARK) becomes {"left", "value"}, which the resolver sends as
    written, and a filter that names a form field (builder._FIELD_REF) gets that field's value
    path. A splice skips the builder's late pass, so without this the marker itself was saved."""
    from tools.procesio.dto.form import builder, fieldpath

    for key in ("inputMap", "outputMap"):
        for row in config.get(key) or []:
            if isinstance(row, dict) and row.pop(builder.TYPED_MARK, None):
                row["value"] = row.pop("right", "")
    resolver = fieldpath.LiveForm(live)

    def walk(conds) -> None:
        for i, cond in enumerate(conds or []):
            if not isinstance(cond, dict):
                continue
            for side in ("rightOperator", "auxOperator"):
                operand = cond.get(side)
                value = operand.get("value") if isinstance(operand, dict) else None
                if isinstance(value, str) and value.startswith(builder._FIELD_REF):
                    operand["value"] = resolver.resolve(value[len(builder._FIELD_REF):],
                                                        f"{where} filter {i}")
            walk(cond.get("value") if isinstance(cond.get("value"), list) else None)

    walk(config.get("filters"))


def _let_the_variable_decide_is_list(config: dict) -> None:
    """The builder writes `isList: false` on both sides of a RUN_PROCESS row when it does not
    know the process's variables (a splice never does), and the resolver reads an explicit
    `isList` as the caller's choice. Drop the builder's default so the variable decides, as it
    does for form-set-element-event; an explicit true is kept."""
    for key in ("inputMap", "outputMap"):
        for row in config.get(key) or []:
            for side in ("left", "right"):
                value = row.get(side) if isinstance(row, dict) else None
                if isinstance(value, dict) and value.get("isList") is False:
                    del value["isList"]


def _queries_of(form: dict) -> list:
    return list(form.get("queries") or form.get("Queries") or [])


def _row_limits(config: dict, data: dict, form: dict) -> list:
    """The builder's row-count warning for a read whose `rows` fill a table (through its dynamic
    row) or a dropdown: a query with no LIMIT, or a READ paging more than the runtime handles.
    Run here because a splice does not go through the builder's late pass."""
    from tools.procesio.dto.form import builder

    if str(config.get("operation") or "").upper() not in ("QUERY", "READ"):
        return []
    by_id = {e.get("id"): e for e in data.get("elements") or []}
    found: list = []
    ctx = {"queries": _queries_of(form), "_build_warnings": found}
    for row in config.get("outputMap") or []:
        parts = str(row.get("right") or "").split(".")
        if row.get("left") != "rows" or len(parts) != 4 or parts[2] not in by_id:
            continue
        target = by_id[parts[2]]
        if target.get("type") == "dynamic-table-row":
            limit = builder._ROW_LIMIT_TABLE
        elif target.get("type") in builder._OPTION_KINDS:
            limit = builder._ROW_LIMIT_OPTIONS
        else:
            continue
        builder._row_limit_check(config, limit, addelement._name_of(target) or parts[2], ctx)
    return found


def _event_summary(element: dict, form: dict) -> list:
    """The events an added control carries, as they will be saved: slot, trigger type and
    action, plus the resolved queryId (and the query's name) for a saved-query event."""
    names = {str(q.get("id") or "").lower(): q.get("name")
             for q in _queries_of(form) if isinstance(q, dict)}
    out = []
    for cfg in element.get("configs") or []:
        value = cfg.get("value")
        events = value.get("events") if isinstance(value, dict) else None
        for ev in events if isinstance(events, list) else []:
            if not isinstance(ev, dict):
                continue
            item = {"slot": cfg.get("key"), "type": ev.get("type"), "action": ev.get("action")}
            qid = (ev.get("config") or {}).get("queryId")
            if qid:
                item.update(queryId=qid, query=names.get(str(qid).lower()))
            out.append(item)
    return out


def _add_element_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="form template id")
    p.add_argument("--elements", help="one authoring-config element object, or a JSON list of them")
    p.add_argument("--elements-file", type=fileroot.arg, dest="elements_file",
                   help="path to a JSON file with the element(s)")
    p.add_argument("--parent", help="place them inside this container, by element name or id")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="build the new Data and report what would be added, without saving")
    add_force_arg(p)


def form_delete_element(client, args) -> dict:
    form = _fetch(client, args.id)
    data, report = addelement.delete_element(form, args.element, force=bool(args.force_refs))

    lints = formlint.lint_form_data(data)
    assignees, routing = reconcile_assignees(
        form.get("assignees") or [], (form.get("data") or {}).get("elements") or [],
        data.get("elements") or [])
    body = build_put_body(form, data=data, assignees=assignees if routing else None)
    result = {"id": form.get("id"), "name": body["Name"], **report,
              "dry_run": bool(args.dry_run), "applied": False}
    if routing:
        result["assignees"] = routing
    if lints:
        result["lints"] = lints
    if args.dry_run:
        return result
    guard = guard_unchanged(lambda: _fetch(client, args.id), form, force=args.force)
    client.put("/api/FormTemplate", body)
    result["applied"] = True
    result["concurrency"] = guard
    return result


def _delete_element_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="form template id")
    p.add_argument("--element", required=True,
                   help="the control to remove, by its `name` config or its id")
    p.add_argument("--force-refs", dest="force_refs", action="store_true",
                   help="delete even when the control is still referenced, or still contains "
                        "other controls, and report what that breaks")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="report what would be removed, without saving")
    add_force_arg(p)


def _update_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="form template id")
    p.add_argument("--data", help="JSON object deep-merged into the form's Data (a merge patch)")
    p.add_argument("--data-file", type=fileroot.arg, dest="data_file",
                   help="path to a JSON file with the Data merge patch")
    p.add_argument("--name", help="rename the form (top-level Name)")
    p.add_argument("--status", type=int, choices=[0, 1],
                   help="publication status: 1=published, 0=draft")
    p.add_argument("--state", choices=["true", "false"], help="enabled flag (true/false)")
    p.add_argument("--is-private", dest="is_private", choices=["true", "false"],
                   help="reachability: false + --status 1 makes the form answer an anonymous "
                        "visitor on its custom URL; true keeps it behind a PROCESIO login")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="build the PUT DTO and return it without saving (GET only)")
    p.add_argument("--changes-only", dest="changes_only", action="store_true",
                   help="report what changes as a list of paths, each with its value before "
                        "and after (long values are described, not printed); a --dry-run then "
                        "leaves out the whole DTO, which for a real form is too long to read")
    add_force_arg(p)


ACTIONS = {
    "form-add-element": ActionDef(
        func=form_add_element,
        add_args=_add_element_args,
        needs_client=True,
        description=(
            "Add one or more controls to a LIVE form (authoring-config elements), splicing them "
            "into Data.elements AND the data model without regenerating what is already there - "
            "so every existing field path, and every process map that references one, survives. "
            "--parent places them in a container by name or id; --dry-run previews. A new "
            "control with an assignee or approver is routed: the form's top-level Assignees is "
            "re-derived as the designer would, reported under `assignees`. An event can run one "
            "of the form's saved queries ({\"on\":\"click\",\"do\":\"datastore\",\"operation\":"
            "\"query\",\"query\":\"<name or id>\",\"inputs\":[...],\"outputs\":[...]}), resolved "
            "against the live queries and checked like form-create (parameter names exactly as "
            "declared, outputs rows|columns|count|success); the queries themselves are never "
            "changed. Each added control lists its events under `added[].events`; a query that "
            "fills a table or dropdown with no LIMIT is reported under `warnings`. The form side "
            "of every map is resolved as form-set-element-event does it: a RUN_PROCESS form side "
            "must name a field, a variable or a path (a literal is refused), and a Data Store "
            "typed value is given as {\"left\",\"value\"}."
        ),
    ),
    "form-delete-element": ActionDef(
        func=form_delete_element,
        add_args=_delete_element_args,
        needs_client=True,
        description=(
            "Remove one control from a LIVE form: out of Data.elements, out of the form's data "
            "model, and out of its container's own list - leaving every other element's id and "
            "field path untouched, the same property that makes form-add-element safe. REFUSES "
            "by default when the control still contains other controls or is still referenced "
            "(an event, a RUN_PROCESS input/output map, a visibility condition), because a "
            "dangling field path is saved without any error and the control that pointed at it "
            "then silently launches nothing; --force-refs deletes anyway and reports what it "
            "broke. References are found by element id, so one made by NAME is not detected. "
            "Removing a control that routes a step (an approval control, an assigned section) "
            "re-derives the form's top-level Assignees, reported under `assignees`. "
            "--dry-run previews."
        ),
    ),
    "form-update": ActionDef(
        func=form_update,
        add_args=_update_args,
        needs_client=True,
        description=(
            "Safely save an arbitrary change to a LIVE form: GET it, deep-merge a --data "
            "patch into its Data (and/or override --name/--status/--state/--is-private), then PUT the "
            "server-accepted PascalCase DTO. Preserves elements/theme/code (never rebuilds "
            "like form-edit). Last-write-wins guard (--force); --dry-run previews the DTO, and "
            "--changes-only lists what changes instead."
        ),
    ),
}
