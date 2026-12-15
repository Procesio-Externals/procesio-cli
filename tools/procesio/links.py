"""The PROCESIO resource an action created, changed or deleted, and where it opens in the app.

Such an action returns `link` first in its result:

    {"link": {"kind": "process", "id": "...", "change": "updated", "name": "Invoice approval",
              "workspaceId": "...",
              "path": "/admin/process/designer/<id>#<workspaceId>",
              "url": "https://procesio.app/admin/process/designer/<id>#<workspaceId>"}, ...}

`kind` is a ResourceKind and `change` a ResourceChange. The platform's assistant reports the
resources of a turn to the app with them, which tells the user to reload the page it changed.
`path` is the page inside the app, for an answer shown in the app itself; `url` is the same page
on the active environment's front-end host, for any other reader, left out when the profile does not
say which host that is. The address a FORM opens at for the people who fill it in is something else:
the create and edit results carry it as `form_link`. `path` and `url` are there only when the
resource has a page of its own (a webhook, a schedule, a custom action have none) and still
exists (not after a delete). The `#<workspaceId>` is there only on the pages where the app checks
that workspace out when it opens them, and only when the call knows its workspace.

A dry run, a run and a failed call get no link. An action whose result does not name the id of
what it made (a form duplicate, a data model clone) gets none either: no link beats a wrong one.
The curated actions say where their id is in ACTIONS; the actions generated from the Web-API spec
(by the route their ActionDef carries), and `request`, are matched by method and path in API_WRITES.
"""
from __future__ import annotations

import json
import re
from enum import Enum

from tools.procesio import config


class ResourceKind(str, Enum):
    """A PROCESIO resource as the app knows it."""

    PROCESS = "process"
    FORM = "form"
    DATA_STORE = "data-store"
    CREDENTIAL = "credential"
    DATA_MODEL = "data-model"
    DOCUMENT = "document"
    WEBHOOK = "webhook"
    SCHEDULE = "schedule"
    CUSTOM_ACTION = "custom-action"


class ResourceChange(str, Enum):
    """What an action did to a resource."""

    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"


# every PROCESIO resource is known by a GUID; anything else in an id slot is not one
_GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")

# kind -> (the page that shows one, whether the app takes the workspace from the URL's hash)
PAGES: dict[ResourceKind, tuple[str, bool]] = {
    ResourceKind.PROCESS: ("/admin/process/designer/{id}", True),
    ResourceKind.FORM: ("/admin/forms/designer/{id}", True),
    ResourceKind.DATA_STORE: ("/admin/data-store/{id}", True),
    ResourceKind.CREDENTIAL: ("/admin/credentials-manager/{id}", False),
    ResourceKind.DATA_MODEL: ("/admin/data-model/{id}", False),
    ResourceKind.DOCUMENT: ("/admin/document-designer/edit/{id}", False),
}

# Where an action finds the id and the name of what it touched. `arg:<dest>` is a parsed
# argument, `result:<dotted path>` a key of the action's result, `config:<key>`, `payload:<key>`
# and `body:<key>` a top-level key of its --config, --payload or --body JSON (the Web API reads
# a body's keys in any case). The first that holds a value wins.
_CREATED = ("result:id",)
_SAME = ("arg:id",)
_FORM_OF = ("arg:form_id",)
_ANSWERED = ("result:result.id", "result:result.Id", "result:result")
_ANSWERED_NAME = ("result:result.name", "result:result.Name", "result:result.title",
                  "result:result.Title")
_PAYLOAD_ID = ("payload:id", "payload:Id")
_PAYLOAD_NAME = ("payload:name", "payload:Name")
_BODY_ID = ("body:id", "body:Id")

_C, _U, _D = ResourceChange.CREATED, ResourceChange.UPDATED, ResourceChange.DELETED


def _rule(kind: ResourceKind, change: ResourceChange, ids: tuple[str, ...],
          names: tuple[str, ...] = ()) -> dict:
    return {"kind": kind, "change": change, "ids": ids, "names": names}


ACTIONS: dict[str, dict] = {
    # the DTO builders: one config holds the whole definition, with its name
    "process-create": _rule(ResourceKind.PROCESS, _C, _CREATED, ("config:title",)),
    "process-edit": _rule(ResourceKind.PROCESS, _U, _SAME, ("config:title",)),
    "form-create": _rule(ResourceKind.FORM, _C, _CREATED, ("config:name",)),
    "form-edit": _rule(ResourceKind.FORM, _U, _SAME, ("config:name",)),
    "credential-create": _rule(ResourceKind.CREDENTIAL, _C, _CREATED, ("config:name",)),
    "credential-edit": _rule(ResourceKind.CREDENTIAL, _U, _SAME, ("config:name",)),
    "datatype-create": _rule(ResourceKind.DATA_MODEL, _C, _CREATED, ("config:name",)),
    "datatype-edit": _rule(ResourceKind.DATA_MODEL, _U, _SAME, ("config:name",)),
    "document-create": _rule(ResourceKind.DOCUMENT, _C, _CREATED, ("config:name",)),
    "document-edit": _rule(ResourceKind.DOCUMENT, _U, _SAME, ("config:name",)),
    "webhook-create": _rule(ResourceKind.WEBHOOK, _C, _CREATED, ("config:name",)),
    "webhook-edit": _rule(ResourceKind.WEBHOOK, _U, _SAME, ("config:name",)),
    # copies that say which id they made
    "duplicate-process": _rule(ResourceKind.PROCESS, _C, ("result:result.copy_id",),
                               ("result:result.title",)),
    "credential-copy": _rule(ResourceKind.CREDENTIAL, _C, _CREATED, ("result:name",)),
    # a process changed in place
    **{action: _rule(ResourceKind.PROCESS, _U, _SAME) for action in (
        "node-add-binding", "node-delete", "node-edit-batch", "node-insert", "node-repair-designer",
        "node-replace-text", "node-set-error-port", "node-set-param", "node-set-query",
        "variable-add", "variable-delete", "variable-set-default", "variable-set-required",
        "variable-set-type", "process-rename", "process-toggle-activation", "relayout-process",
        "rename-actions", "sql-convert", "sql-parameterize",
        # a saved version belongs to the process page: the app shows the list and the active one there
        "process-version-save", "process-version-activate", "process-version-rename",
        "process-version-restore", "process-version-delete",
    )},
    # a form changed in place
    **{action: _rule(ResourceKind.FORM, _U, _SAME, ("result:name",)) for action in (
        "form-add-element", "form-delete-element", "form-set-code", "form-set-element-chains",
        "form-set-element-config", "form-set-element-event", "form-update",
    )},
    **{action: _rule(ResourceKind.FORM, _U, _FORM_OF) for action in (
        "form-set-saved-statement", "form-delete-saved-statement", "form-signing-upload-document",
    )},
    # data stores: a new one answers with what the Web API returned
    **{action: _rule(ResourceKind.DATA_STORE, _C, _ANSWERED, ("result:result.name",))
       for action in ("datastore-create", "datastore-from-json", "datastore-from-data-model")},
    **{action: _rule(ResourceKind.DATA_STORE, _U, _SAME) for action in (
        "datastore-add-rows", "datastore-delete-rows", "datastore-update-row",
        "datastore-modify-column", "datastore-import-start",
    )},
    "datastore-update": _rule(ResourceKind.DATA_STORE, _U, _PAYLOAD_ID, _PAYLOAD_NAME),
    # a data model's attributes
    **{action: _rule(ResourceKind.DATA_MODEL, _U, _SAME) for action in (
        "datatype-add-attribute", "datatype-edit-attribute", "datatype-delete-attribute",
    )},
    # schedules and custom actions
    "create-schedule": _rule(ResourceKind.SCHEDULE, _C, _ANSWERED, _PAYLOAD_NAME),
    "update-schedule": _rule(ResourceKind.SCHEDULE, _U, _PAYLOAD_ID, _PAYLOAD_NAME),
    "set-schedule-status": _rule(ResourceKind.SCHEDULE, _U, _SAME),
    "customaction-upload": _rule(ResourceKind.CUSTOM_ACTION, _C, _CREATED, ("result:actionName",)),
    # deletes: the id the call was given
    **{action: _rule(kind, _D, _SAME) for action, kind in (
        ("process-delete", ResourceKind.PROCESS), ("form-delete", ResourceKind.FORM),
        ("credential-delete", ResourceKind.CREDENTIAL), ("datastore-delete", ResourceKind.DATA_STORE),
        ("datatype-delete", ResourceKind.DATA_MODEL), ("document-delete", ResourceKind.DOCUMENT),
        ("webhook-delete", ResourceKind.WEBHOOK), ("delete-schedule", ResourceKind.SCHEDULE),
        ("customaction-delete", ResourceKind.CUSTOM_ACTION),
    )},
}

# The Web-API collections that hold one kind of resource: the first segment after /api/.
API_COLLECTIONS: dict[str, ResourceKind] = {
    "projects": ResourceKind.PROCESS,
    "formtemplate": ResourceKind.FORM,
    "credentials": ResourceKind.CREDENTIAL,
    "datastore": ResourceKind.DATA_STORE,
    "datatypes": ResourceKind.DATA_MODEL,
    "documenttemplate": ResourceKind.DOCUMENT,
    "webhooks": ResourceKind.WEBHOOK,
    "schedules": ResourceKind.SCHEDULE,
    "actions": ResourceKind.CUSTOM_ACTION,
}

# The writes that create, change or delete one resource of a collection, as method and path.
# `{collection}` is any of API_COLLECTIONS, `{id}` the resource's id. A POST on the collection
# answers with the new id, a PUT carries the id in its body. Every other write (a search, a
# validation, a run or a launch, notifications, folders, a duplicate that does not name its copy)
# changes no resource the app shows.
API_WRITES: tuple[tuple[str, str, ResourceChange], ...] = (
    ("POST", "/api/{collection}", _C),
    ("PUT", "/api/{collection}", _U),
    ("DELETE", "/api/{collection}/{id}", _D),
    ("PATCH", "/api/FormTemplate/{id}", _U),
    ("PATCH", "/api/Projects/{id}/toggle-activation", _U),
    ("PATCH", "/api/Projects/{id}/dataRetention", _U),
    ("PATCH", "/api/Schedules/{id}/status", _U),
    ("PATCH", "/api/DataStore/{id}/column", _U),
    ("POST", "/api/DataStore/{id}/rows", _U),
    ("PUT", "/api/DataStore/{id}/rows", _U),
    ("DELETE", "/api/DataStore/{id}/rows", _U),
    ("POST", "/api/DataStore/{id}/import-start", _U),
    ("POST", "/api/DataStore/from-json", _C),
    ("POST", "/api/DataStore/from-data-model", _C),
    ("POST", "/api/DataTypes/attribute/{id}", _U),
    ("PUT", "/api/DataTypes/attribute/{id}", _U),
    ("DELETE", "/api/DataTypes/attribute/{id}/{attribute}", _U),
)

_COLLECTION = "(?P<collection>" + "|".join(API_COLLECTIONS) + ")"
_SEGMENT = r"[^/]+"


def _template(path: str) -> re.Pattern:
    pattern = re.escape(path)
    pattern = pattern.replace(re.escape("{collection}"), _COLLECTION)
    pattern = pattern.replace(re.escape("{id}"), f"(?P<id>{_SEGMENT})")
    pattern = pattern.replace(re.escape("{attribute}"), _SEGMENT)
    return re.compile(pattern + "/?", re.IGNORECASE)


_API_PATTERNS = [(method, _template(path), change) for method, path, change in API_WRITES]

def _dig(value, path: str):
    for key in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _json_arg(args, name: str) -> dict:
    raw = getattr(args, name, None)
    if raw is None and getattr(args, f"{name}_file", None):
        try:
            with open(getattr(args, f"{name}_file"), encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            return {}
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _first(sources: tuple[str, ...], args, result: dict) -> str | None:
    for source in sources:
        where, _, key = source.partition(":")
        if where == "arg":
            value = getattr(args, key, None)
        elif where in ("config", "payload", "body"):
            value = _json_arg(args, where).get(key)
        else:
            value = _dig(result, key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def link_for(kind: ResourceKind, resource_id: str, workspace_id: str | None, app_base: str | None,
             name: str | None = None, change: ResourceChange = ResourceChange.UPDATED) -> dict:
    """The record of one resource of `kind` that a call changed, with its page when it has one."""
    link = {"kind": kind.value, "id": resource_id, "change": change.value}
    if name:
        link["name"] = name
    if workspace_id:
        link["workspaceId"] = workspace_id
    page = PAGES.get(kind)
    if page and change is not ResourceChange.DELETED:
        template, checks_out = page
        path = template.format(id=resource_id)
        if checks_out and workspace_id:
            path += f"#{workspace_id}"
        link["path"] = path
        if app_base:
            link["url"] = app_base.rstrip("/") + path
    return link


def _api_write(action: str, args, result: dict, route: tuple[str, str] | None):
    """(kind, change, id, name) of a write sent by method and path: a generated action, or `request`."""
    if action == "request":
        method, path = result.get("method"), result.get("path")
    elif route:
        method, path = route
        for param in re.findall(r"\{([^}]+)\}", path):
            path = path.replace("{" + param + "}", str(getattr(args, param, "")))
    else:
        return None
    if not isinstance(method, str) or not isinstance(path, str):
        return None
    path = path.split("?", 1)[0]
    for write_method, pattern, change in _API_PATTERNS:
        match = pattern.fullmatch(path) if write_method == method.upper() else None
        if not match:
            continue
        groups = match.groupdict()
        kind = API_COLLECTIONS.get((groups.get("collection") or path.split("/")[2]).lower())
        if kind is None:
            return None
        if groups.get("id"):
            resource_id = groups["id"]
        else:
            resource_id = _first(_ANSWERED if change is ResourceChange.CREATED else _BODY_ID, args, result)
        return kind, change, resource_id, _first(_ANSWERED_NAME, args, result)
    return None


def _app_host(client) -> str | None:
    """The front-end host of the installation this client talks to, or None when it is not known.
    A profile that names its own Web API host and no app host reaches an installation the
    environment does not describe: the environment's host would open another one."""
    own = getattr(client, "own_urls", None)
    if own is not None and "web_base" in own and "app_base" not in own:
        return None
    return config.app_base(getattr(client, "profile", None))


def attach(action: str, args, client, result, route: tuple[str, str] | None = None):
    """`result` with the record of what `action` created, changed or deleted, first; otherwise as it is.

    `route` is the (method, path template) a generated action calls (its ActionDef's)."""
    if not isinstance(result, dict) or "link" in result:
        return result
    if result.get("dry_run") or _dig(result, "result.dry_run") or getattr(args, "dry_run", False):
        return result
    rule = ACTIONS.get(action)
    if rule:
        kind, change = rule["kind"], rule["change"]
        resource_id = _first(rule["ids"], args, result)
        name = _first(rule["names"], args, result)
    else:
        write = _api_write(action, args, result, route)
        if not write:
            return result
        kind, change, resource_id, name = write
    if not resource_id or not _GUID.fullmatch(resource_id):
        return result
    link = link_for(kind, resource_id, getattr(client, "workspace_id", None), _app_host(client),
                    name, change)
    return {"link": link, **result}
