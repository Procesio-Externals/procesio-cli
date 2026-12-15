"""Curated read actions for workspaces, data types, the action catalog, stored
connection credentials, and API keys. All are safe GETs over exact v1.19 paths.
"""
from __future__ import annotations

import argparse
import re

from tools.procesio.actiondef import ActionDef
from tools.procesio.errors import UsageError
from tools.procesio.flowmodel import families
from tools.procesio.handlers.common import add_paging_args, add_profile_arg


def list_workspaces(client, _args) -> dict:
    return {"result": client.get("/api/Workspaces")}


def _subworkspaces_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    add_paging_args(p)
    p.add_argument("--parent-id", dest="parent_id", required=True,
                   help="master workspace GUID whose sub-workspaces to list")
    p.add_argument("--include-removed", dest="include_removed", action="store_true",
                   help="include soft-deleted (workspaceState='removed') workspaces")


def list_subworkspaces(client, args) -> dict:
    """Sub-workspaces of a master. ACTIVE-ONLY by default — the raw endpoint also
    returns soft-deleted ones (workspaceState='removed'), which the UI hides.
    Needs owner/admin context (use the userpass `account` profile)."""
    q = {"pageNumber": args.page, "pageItemCount": args.page_size}
    res = client.get(f"/api/Workspace/{args.parent_id}/subworkspaces", q)
    rows = res.get("pageItems") if isinstance(res, dict) else res
    rows = rows if isinstance(rows, list) else []
    if not args.include_removed:
        rows = [w for w in rows if str(w.get("workspaceState", "")).lower() != "removed"]
    return {"parent_id": args.parent_id, "count": len(rows),
            "include_removed": bool(args.include_removed), "workspaces": rows}


def _ws_users_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    add_paging_args(p)
    p.add_argument("--target-workspace", dest="target_workspace",
                   help="targetWorkspace id (sub-workspace)")


def list_workspace_users(client, args) -> dict:
    q = {"pageNumber": args.page, "pageItemCount": args.page_size,
         "targetWorkspace": args.target_workspace}
    return {"result": client.get("/api/Workspace/users", q)}


def _search_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    add_paging_args(p)
    p.add_argument("--search", help="searchName filter")


def list_datatypes(client, args) -> dict:
    q = {"pageNumber": args.page, "pageItemCount": args.page_size,
         "searchName": args.search}
    return {"result": client.get("/api/DataTypes", q)}


def _actions_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--filter", dest="action_filter", help="actionFilter value")
    p.add_argument("--full", action="store_true",
                   help="the FULL raw catalog (getFullAction=true) - ~280KB, opt-in")
    p.add_argument("--raw", action="store_true",
                   help="the raw /api/Actions list (large) instead of the compact view")
    p.add_argument("--by-family", dest="by_family", action="store_true",
                   help="(default already groups by family; kept for back-compat)")
    p.add_argument("--family", help="return only one family's actions")
    p.add_argument("--brief", action="store_true",
                   help="the compact view with only what a build needs: each action's name, and "
                        "its one-line description where it has one (no icon, no shape). About a "
                        "quarter of the compact view")
    p.add_argument("--template",
                   help="one action template's INPUT and OUTPUT property labels (with type, "
                        "data type, required, list, setting id, select options, side-panel "
                        "settings): an action name (case-insensitive; a name two templates share "
                        "returns both) or an actionId; comma-separated for several. A few KB, "
                        "where --full is ~280KB. These labels are what a process build binds by")


# Setting `direction` in an action template (the SDK's BEDecorator IOProperty): 1 input,
# 2 input and output (a value the action reads and rewrites, e.g. a list it appends to),
# 3 output. Settings of type `ignore` / `auto` are written by the engine and never bound.
_DIRECTIONS = {1: "inputs", 2: "in_out", 3: "outputs"}
_ENGINE_TYPES = {"ignore", "auto"}
_PANEL_TYPES = {"side-pannel", "side-panel"}
_GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _type_names() -> dict:
    """{data type GUID: name} for the platform primitives and procesio built-in models."""
    try:
        from tools.procesio.dto import refdata
        pt = refdata.platform_types()
    except (OSError, ValueError):
        return {}
    return {d["id"]: d["name"] for d in (pt.get("procesio") or []) + (pt.get("primary") or [])
            if d.get("id") and d.get("name")}


def _setting_row(s: dict, names: dict, panel: str | None = None) -> dict:
    dt = s.get("dataTypeId")
    row = {"label": s.get("label"), "type": s.get("type"),
           "dataType": names.get(dt, dt), "isList": bool(s.get("isList")),
           "required": bool(s.get("isRequired")), "id": s.get("id")}
    if panel:
        row["panel"] = panel
    opts = s.get("options")
    if isinstance(opts, list) and opts:
        row["options"] = [o.get("value", o.get("name")) if isinstance(o, dict) else o
                          for o in opts[:25]]
    if s.get("value") not in (None, "", [], {}) and not isinstance(s.get("value"), (list, dict)):
        row["default"] = s.get("value")
    return row


def template_view(t: dict, names: dict | None = None) -> dict:
    """One action template reduced to its property labels, grouped by direction. A side panel's
    settings (Call API's Configure Request, Call Subprocess's configuration) are listed with
    `panel` naming it, because that is where most of such an action's inputs and outputs live."""
    names = _type_names() if names is None else names
    out = {"name": t.get("name"), "actionId": t.get("actionId"),
           "family": families.classify(t.get("name")),
           "description": t.get("description") or families.describe(t.get("name")),
           "inputs": [], "outputs": [], "in_out": [], "engine": [], "other": []}

    def put(s: dict, panel: str | None = None) -> None:
        row = _setting_row(s, names, panel)
        if s.get("type") in _ENGINE_TYPES:
            out["engine"].append(row)
        else:
            out[_DIRECTIONS.get(s.get("direction"), "other")].append(row)

    for cfg in t.get("configuration") or []:
        for s in cfg.get("settings") or []:
            if not isinstance(s, dict):
                continue
            value = s.get("value")
            if s.get("type") in _PANEL_TYPES and isinstance(value, list):
                for sub in value:
                    if isinstance(sub, dict) and (sub.get("label") or sub.get("type")):
                        put(sub, panel=s.get("label"))
                continue
            put(s)
    for k in ("in_out", "engine", "other"):
        if not out[k]:
            out.pop(k)
    return out


def _actions_of(res) -> list:
    """The template list of a GET /api/Actions answer: {actions: [...]}, or a bare list (the
    endpoint answers [] when nothing matches)."""
    items = res.get("actions") if isinstance(res, dict) else res
    return [a for a in (items if isinstance(items, list) else []) if isinstance(a, dict)]


def _find_templates(client, ref: str) -> tuple[list, str]:
    """(templates, how) for one --template value: an actionId, else an exact name (every
    template carrying it), else the single template whose name contains it. Stock actions come
    from the name-filtered catalog (small); custom actions (connectors) from the workspace's
    custom list, which the stock catalog does not carry."""
    ref = ref.strip()
    if _GUID_RE.match(ref):
        one = client.get(f"/api/Actions/{ref}")
        if isinstance(one, dict) and one.get("actionId"):
            return [one], "id"
        custom = _actions_of(client.get("/api/Actions/node",
                                        {"getFullAction": "true", "isCustom": "true"}))
        hit = [a for a in custom if str(a.get("actionId", "")).lower() == ref.lower()]
        if hit:
            return hit, "id"
        raise UsageError(f"--template {ref}: no action template has this actionId")
    low = ref.lower()
    stock = _actions_of(client.get("/api/Actions", {"actionFilter": ref, "getFullAction": "true"}))
    exact = [a for a in stock if str(a.get("name", "")).strip().lower() == low]
    if exact:
        return exact, "name"
    custom = _actions_of(client.get("/api/Actions/node",
                                    {"getFullAction": "true", "isCustom": "true"}))
    exact = [a for a in custom if str(a.get("name", "")).strip().lower() == low]
    if exact:
        return exact, "name"
    partial = [a for a in stock + custom if low in str(a.get("name", "")).lower()]
    if len(partial) == 1:
        return partial, "partial"
    if partial:
        raise UsageError(f"--template {ref!r} matches no action exactly and {len(partial)} "
                         "partially; pass one of: "
                         + ", ".join(sorted({str(a.get('name')) for a in partial})[:20]))
    raise UsageError(f"--template {ref!r}: no action template with this name; list the names "
                     "with list-actions-catalog (optionally --filter <part of the name>)")


def _template_result(client, spec: str) -> dict:
    names = _type_names()
    out = []
    for ref in [r for r in spec.split(",") if r.strip()]:
        found, how = _find_templates(client, ref)
        for t in found:
            view = template_view(t, names)
            if how == "partial":
                view["matched"] = f"partial match for {ref.strip()!r}"
            out.append(view)
    return {"result": {"count": len(out), "templates": out}}


def list_actions_catalog(client, args) -> dict:
    if getattr(args, "template", None):
        return _template_result(client, args.template)
    q = {"actionFilter": args.action_filter,
         "getFullAction": "true" if args.full else None}
    res = client.get("/api/Actions", q)
    # Default is a COMPACT family-grouped listing (name + desc per action). The full raw
    # catalog is ~280KB - big enough to strain a small context window on its own - so it
    # is opt-in via --full / --raw. --family filters the compact view to one family.
    if args.full or getattr(args, "raw", False):
        return {"result": res}
    items = res.get("actions") if isinstance(res, dict) else res
    items = items if isinstance(items, list) else []
    brief = getattr(args, "brief", False)
    buckets: dict[str, list] = {}
    for a in items:
        name = a.get("name") or a.get("Name")
        desc = families.describe(name)
        if brief:
            row = {"name": name, "desc": desc} if desc else {"name": name}
        else:
            row = {"name": name, "icon": a.get("icon"), "shape": a.get("shape"), "desc": desc}
        buckets.setdefault(families.classify(name), []).append(row)
    if args.family:
        return {"result": {args.family: buckets.get(args.family, [])}}
    hint = ("property labels are not in this view: ask again with template set to one action's "
            "name for its input and output labels" if brief else
            "property labels are not in this view: list-actions-catalog "
            "--template <name> gives one action's input and output labels")
    return {"result": {"families": buckets, "hint": hint}}


def list_connections(client, args) -> dict:
    """PROCESIO's stored connection credentials (GET /api/Credentials)."""
    q = {"pageNumber": args.page, "pageItemCount": args.page_size,
         "searchName": args.search}
    return {"result": client.get("/api/Credentials", q)}


def list_connection_types(client, _args) -> dict:
    return {"result": client.get("/api/Credentials/types")}


# --- credentials, by name only ---------------------------------------------------------------
#
# What a builder needs of a credential is which ones exist: an action that connects somewhere
# takes the id of one. These two actions answer that and nothing else. Each row is BUILT from
# the fields named here and never copied from the answer, so a field the API adds later, or one
# it already returns (a type carries its `properties` with their `value`), is not passed on.

def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _connection_row(item) -> dict | None:
    if not isinstance(item, dict) or not _text(item.get("gid")):
        return None
    row = {"id": item["gid"], "name": _text(item.get("name")), "type": _text(item.get("type")),
           "typeName": _text(item.get("tname")), "typeId": _text(item.get("gtid"))}
    return {k: v for k, v in row.items() if v is not None}


def _connection_type_row(item) -> dict | None:
    if not isinstance(item, dict) or not _text(item.get("gid")):
        return None
    row = {"id": item["gid"], "name": _text(item.get("name")), "type": _text(item.get("type"))}
    parent = _text(item.get("pid"))
    if parent and parent != item["gid"] and parent.strip("0-"):
        row["parentId"] = parent          # a type derived from another one
    return {k: v for k, v in row.items() if v is not None}


def _rows(answer, build) -> list:
    items = answer.get("pageItems") if isinstance(answer, dict) else answer
    return [row for row in map(build, items if isinstance(items, list) else []) if row]


def list_connection_names(client, args) -> dict:
    """The workspace's credentials as id, name and type (GET /api/Credentials)."""
    answer = client.get("/api/Credentials", {"pageNumber": args.page, "pageItemCount": args.page_size,
                                             "searchName": args.search})
    out = {"credentials": _rows(answer, _connection_row)}
    if isinstance(answer, dict):         # the page counters, which are whole numbers
        out.update({k: v for k, v in answer.items() if type(v) is int})
    return {"result": out}


def list_connection_type_names(client, _args) -> dict:
    """The credential types as id, name and type (GET /api/Credentials/types)."""
    return {"result": {"types": _rows(client.get("/api/Credentials/types"), _connection_type_row)}}


def list_api_keys(client, _args) -> dict:
    return {"result": client.get("/api/ApiKey")}


ACTIONS = {
    "list-workspaces": ActionDef(
        func=list_workspaces, add_args=add_profile_arg, needs_client=True,
        description="List the caller's workspaces (GET /api/Workspaces, active-only).",
    ),
    "list-subworkspaces": ActionDef(
        func=list_subworkspaces, add_args=_subworkspaces_args, needs_client=True,
        description="List a master's sub-workspaces, active-only by default (--include-removed for soft-deleted).",
    ),
    "list-workspace-users": ActionDef(
        func=list_workspace_users, add_args=_ws_users_args, needs_client=True,
        description="List users in a workspace (GET /api/Workspace/users).",
    ),
    "list-datatypes": ActionDef(
        func=list_datatypes, add_args=_search_args, needs_client=True,
        description="List data types (GET /api/DataTypes).",
    ),
    "list-actions-catalog": ActionDef(
        func=list_actions_catalog, add_args=_actions_args, needs_client=True,
        description="List the action/connector catalog (GET /api/Actions): compact by family. "
                    "--template <name or actionId> for one action's input/output property "
                    "labels (the names a build binds by); --brief for names and descriptions "
                    "only; --full for the raw ~280KB catalog.",
    ),
    "list-connections": ActionDef(
        func=list_connections, add_args=_search_args, needs_client=True,
        description="List stored connection credentials (GET /api/Credentials).",
    ),
    "list-connection-types": ActionDef(
        func=list_connection_types, add_args=add_profile_arg, needs_client=True,
        description="List supported connection types (GET /api/Credentials/types).",
    ),
    "list-connection-names": ActionDef(
        func=list_connection_names, add_args=_search_args, needs_client=True,
        description="List the workspace's credentials as id, name and type only "
                    "(GET /api/Credentials): which ones exist, for an action that takes the id "
                    "of one. No property and no secret of a credential is returned.",
    ),
    "list-connection-type-names": ActionDef(
        func=list_connection_type_names, add_args=add_profile_arg, needs_client=True,
        description="List the credential types as id, name and type only "
                    "(GET /api/Credentials/types). The properties of a type, which carry "
                    "values, are not returned.",
    ),
    "list-api-keys": ActionDef(
        func=list_api_keys, add_args=add_profile_arg, needs_client=True,
        description="List API keys in the workspace (GET /api/ApiKey).",
    ),
}
