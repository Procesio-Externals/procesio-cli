"""What an action IS, keyed on its templateId.

`ActionTemplateName` is not identity: in the export corpus about half the actions of common types
carry it as null (a For Each, a Call Subprocess, a Decisional), and `ActionName` is free text the
user types (PROCESIO-API-NOTES "ActionTemplateName IS NOT IDENTITY"). Every census therefore
resolves the template from `templateId` through the bundled action catalog
(dto/data/action_catalog.json) and falls back to the names only for an id the catalog does not
know (a custom action, a newer template). Pure, offline, case-insensitive on keys.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_CATALOG = Path(__file__).resolve().parents[1] / "dto" / "data" / "action_catalog.json"

START = "c0e32108-6e3e-4ab8-96bd-cd61be6edb33"     # not in the catalog: structural, built in
STOP = "c0e32108-6e3e-4ab8-96bd-cd61be6edb34"
FOR_EACH = "dbef0804-66a9-4f8f-872c-ece1b89b8fdb"
DECISIONAL = "f5dcbb04-253d-4061-99a1-9b2822c2e6d2"
CALL_SUBPROCESS = "c37e56fe-d924-4604-a86f-7c93f863fcdf"
TRIGGER_SUBPROCESS = "615365f9-9ccb-dd46-85a6-af824b7be897"

_FIXED = {START: ("Start", None), STOP: ("Stop", None)}
_SQL_ICONS = {"icon-sql", "icon-mssql"}


def _g(d, *names):
    if not isinstance(d, dict):
        return None
    low = {str(k).lower(): k for k in d}
    for n in names:
        k = low.get(n.lower())
        if k is not None:
            return d[k]
    return None


@lru_cache(maxsize=1)
def _index() -> dict:
    try:
        actions = json.loads(_CATALOG.read_text(encoding="utf-8")).get("actions") or []
    except (OSError, ValueError):
        actions = []
    idx = {k: v for k, v in _FIXED.items()}
    for a in actions:
        if isinstance(a, dict) and a.get("actionId"):
            idx[str(a["actionId"]).lower()] = (a.get("name"), a.get("icon"))
    return idx


def template_id(action: dict) -> str:
    return str(_g(action, "templateId") or "").strip().lower()


def template_name(action: dict) -> str:
    """The template's name from its id; else ActionTemplateName; else ActionName (free text)."""
    hit = _index().get(template_id(action))
    if hit and hit[0]:
        return str(hit[0])
    return str(_g(action, "actionTemplateName") or _g(action, "actionName") or "")


def icon(action: dict) -> str:
    hit = _index().get(template_id(action))
    if hit and hit[1]:
        return str(hit[1])
    return str(_g(_g(action, "customData") or {}, "icon") or "")


def is_template(action: dict, tid: str, name: str) -> bool:
    """True when the action is template `tid`, or, with an id the catalog does not know, is named
    `name` (case-insensitive)."""
    own = template_id(action)
    if own and own in _index():
        return own == tid
    return template_name(action).strip().lower() == name.lower()


def family(action: dict) -> str | None:
    """call_api | sftp | sql for the node types an error port exists for, else None."""
    name, ico = template_name(action).strip().lower(), icon(action).strip().lower()
    if "call api" in name or ico == "icon-call_api":
        return "call_api"
    if "ftp" in ico or "ftp" in name:
        return "sftp"
    if ico in _SQL_ICONS or "execute query" in name or "execute command" in name:
        return "sql"
    return None
