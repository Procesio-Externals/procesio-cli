"""Generic <component>-create / <component>-edit actions for the DTO sub-tools.

One pair per registered component (dto/registry.py). Each:
  - validates --config against the component's JSON Schema (fail-fast),
  - builds the full DTO by merging onto the golden template (pure),
  - --dry-run: returns the built DTO (+ validate@source oracle if any), sends nothing,
  - otherwise create (POST) or edit (desired-state), then re-GET and return it,
  - --brief: returns an outline of that DTO or resource in its place (`_outline`).
"""
from __future__ import annotations

import argparse
import functools
import json

from tools._lib import fileroot
from tools.procesio.actiondef import ActionDef
from tools.procesio.dto import framework, registry
from tools.procesio.errors import RemovalBlocked, UsageError
from tools.procesio.handlers.common import add_profile_arg


def _load_config(args) -> dict:
    raw = None
    if getattr(args, "config_file", None):
        with open(args.config_file, encoding="utf-8") as f:
            raw = f.read()
    elif getattr(args, "config", None):
        raw = args.config
    if raw is None:
        raise UsageError("provide --config '<json>' or --config-file <path>")
    try:
        cfg = json.loads(raw)
    except json.JSONDecodeError as e:
        raise UsageError(f"--config must be valid JSON: {e}") from e
    if not isinstance(cfg, dict):
        raise UsageError("--config must be a JSON object")
    return cfg


# An outline is read, not replayed: past these it stops being short.
MAX_NAMES = 100
MAX_TEXT = 120
OUTLINE_DEPTH = 3
_NAME_KEYS = ("Name", "name", "ActionName", "actionName", "Title", "title")


def _item_name(item):
    """What a list item is called, when it says so: its own name field, or - for a form
    element, which keeps its name among its configs - the value of the `name` config."""
    if not isinstance(item, dict):
        return None
    for key in _NAME_KEYS:
        value = item.get(key)
        if isinstance(value, str) and value:
            return value[:MAX_TEXT]
    for cfg in item.get("configs") or []:
        if (isinstance(cfg, dict) and cfg.get("key") == "name"
                and isinstance(cfg.get("value"), str) and cfg["value"]):
            return cfg["value"][:MAX_TEXT]
    return None


def _outline(value, depth: int = OUTLINE_DEPTH):
    """A built DTO or a fetched resource, short enough to read whole.

    The whole object of a real process or form runs to tens of kilobytes. A caller that is
    given a limited answer then gets none of it, and loses the validation report that came
    with it. The outline keeps what a reader checks a build by: the short fields as they
    are, and for every list its count and the names of its items. Long text and anything
    deeper than `depth` is described, not printed."""
    if isinstance(value, dict):
        if depth <= 0:
            return {"keys": len(value)}
        return {key: _outline(item, depth - 1) for key, item in value.items()}
    if isinstance(value, list):
        out: dict = {"count": len(value)}
        names = [name for name in map(_item_name, value) if name]
        if names:
            out["names"] = names[:MAX_NAMES]
            if len(names) > MAX_NAMES:
                out["names_not_listed"] = len(names) - MAX_NAMES
        return out
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return {"text_chars": len(value)}
    return value


def _shown(key: str, value, args) -> dict:
    """`value` under `key`, or its outline under `summary` when the caller asked for --brief."""
    if getattr(args, "brief", False):
        return {"summary": _outline(value)}
    return {key: value}


_BRIEF_HELP = ("leave the built or saved object out of the answer and return an outline of it "
               "under `summary`: its short fields, and for each list the count and the names of "
               "its items. The validation, documentation and warnings stay. For a caller whose "
               "answer is limited in size: the whole object of a real resource does not fit")


def _add_gate_args(p: argparse.ArgumentParser) -> None:
    """Shared save-gate flags (process only enforces them; harmless elsewhere)."""
    p.add_argument("--force", action="store_true",
                   help="bypass the pre-save FE (designer) + BE validation gate")
    p.add_argument("--no-types", dest="no_types", action="store_true",
                   help="skip the advisory data-type-mismatch (warning) layer in the gate")


def _config_doc(name: str) -> str:
    """Where a component's config format is written down. Stated in --config's help and in the
    action description, because neither argparse nor the generated manual can show the
    schema itself, and a caller that only sees those reverse-engineers the shape from
    validation errors one layer at a time."""
    if not name:
        return ""
    return (f"Format: tools/procesio/dto/{name}/description.md (the reference, with examples); "
            f"JSON Schema: tools/procesio/dto/{name}/config.schema.json")


def _config_args(p: argparse.ArgumentParser, name: str, what: str) -> None:
    doc = _config_doc(name)
    p.add_argument("--config", help=f"{what} as a JSON object." + (f" {doc}" if doc else ""))
    p.add_argument("--config-file", type=fileroot.arg, dest="config_file",
                   help="path to a UTF-8 JSON file holding the same config as --config")


def _create_args(p: argparse.ArgumentParser, name: str = "") -> None:
    add_profile_arg(p)
    _config_args(p, name, f"the {name or 'resource'} config")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="build + validate the DTO and return it without creating")
    p.add_argument("--brief", action="store_true", help=_BRIEF_HELP)
    _add_gate_args(p)


def _edit_args(p: argparse.ArgumentParser, name: str = "") -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="id of the resource to edit")
    _config_args(p, name, f"the desired-state {name or 'resource'} config (the WHOLE definition)")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="build the DTO and return it without editing")
    p.add_argument("--brief", action="store_true", help=_BRIEF_HELP)
    # Separate from --force on purpose: --force answers "save it even though it is
    # invalid"; this answers "yes, delete what the config leaves out". A create has
    # nothing to remove, so the flag is only offered on edit.
    p.add_argument("--allow-remove", dest="allow_remove", action="store_true",
                   help="permit this desired-state config to REMOVE actions/variables "
                        "the live resource has (refused by default)")
    _add_gate_args(p)


_UNDOC_HELP = ("save even when the process does not document itself (no process purpose, an "
               "action without its own description, or no areas on a process with more than 3 "
               "actions besides Start/Stop); the gaps come back under `documentation`")


def _process_create_args(p: argparse.ArgumentParser) -> None:
    _create_args(p, "process")
    p.add_argument("--allow-undocumented", dest="allow_undocumented", action="store_true",
                   help=_UNDOC_HELP)


_DEFAULT_PRIVATE_HELP = (
    "when the config does not say isPrivate: build a NEW form private (only people signed in "
    "to its workspace can open it), and on an edit keep what the live form has. Without this "
    "flag a config that does not say isPrivate gives a form open to anyone. A config that "
    "says isPrivate is always obeyed")


def _form_create_args(p: argparse.ArgumentParser) -> None:
    _create_args(p, "form")
    p.add_argument("--default-private", dest="default_private", action="store_true",
                   help=_DEFAULT_PRIVATE_HELP)


def _form_edit_args(p: argparse.ArgumentParser) -> None:
    _edit_args(p, "form")
    p.add_argument("--default-private", dest="default_private", action="store_true",
                   help=_DEFAULT_PRIVATE_HELP)


_CREATE_ARGS = {"process": _process_create_args, "form": _form_create_args}


def _doc_report(component, ctx, *, enforce: bool):
    """The self-documentation report for the result; with `enforce`, the gate itself (raises
    DocumentationMissing unless --allow-undocumented). None for components without one."""
    if not component.doc_gate:
        return None
    return component.doc_gate(ctx if enforce else {**ctx, "_allow_undocumented": True})


def _gate(component, client, dto, ctx, *, preview: bool):
    """The component's pre-save gate report (process: FE designer + BE validation), or the
    validate@source oracle for a component without one. `preview` reports blocking errors
    instead of raising them, for a dry run."""
    if component.save_gate:
        return component.save_gate(client, dto, {**ctx, "_preview": True} if preview else ctx)
    return framework.run_validate(component, client, dto, ctx)


def _make_create(component):
    def func(client, args):
        config = _load_config(args)
        ctx = framework.prepare(component, client, config)
        ctx["_force"] = getattr(args, "force", False)
        ctx["_no_types"] = getattr(args, "no_types", False)
        ctx["_allow_undocumented"] = getattr(args, "allow_undocumented", False)
        ctx["_default_private"] = getattr(args, "default_private", False)
        ctx["_doc"] = {}
        ctx["_build_warnings"] = []   # created before any copy of ctx, so builders share it
        dto = framework.build_dto(component, config, ctx)
        # Self-documentation first: it is cheap, and an undocumented process is not worth a
        # validation round trip. A dry-run reports the gaps instead of stopping on them.
        documentation = _doc_report(component, ctx, enforce=not args.dry_run)
        # Pre-save gate (process): FE designer + BE validation. Raises ValidationBlocked
        # on blocking errors unless --force. A --dry-run previews it: the report is shown
        # instead of raised, and `forced` still says whether --force was passed. Components
        # without a save_gate fall back to the oracle.
        oracle = _gate(component, client, dto, ctx, preview=args.dry_run)
        # Non-blocking lint of what is about to be saved (for a form: field names a
        # designer save would rename, phantom parents, ...). Reported, never enforced.
        warnings = (component.lint(dto) if component.lint else []) + ctx["_build_warnings"]
        if args.dry_run:
            out = {"dry_run": True, "component": component.name, **_shown("dto", dto, args),
                   "validation": oracle}
            if documentation is not None:
                out["documentation"] = documentation
            if warnings:
                out["warnings"] = warnings
            return out
        resp = framework.run_create(component, client, dto, ctx)
        if component.after_save:
            component.after_save(dto)
        rid = component.extract_id(resp, dto)
        verified = framework.run_get(component, client, rid, ctx) if rid else None
        out = {"created": True, "component": component.name, "id": rid, "validation": oracle,
               **_shown("result", verified if verified is not None else resp, args)}
        if isinstance(resp, dict) and resp.get("_capture"):   # AUTO webhook listen+capture log
            out["capture"] = resp["_capture"]
        if ctx.get("_public_url"):   # forms with publicUrl: the link record and whether it resolves
            out["public_url"] = ctx["_public_url"]
        link = component.link(client, verified) if component.link and verified is not None else None
        if link:
            out[component.link_key] = link
        if documentation is not None:
            out["documentation"] = documentation
        if component.persist_check and verified is not None:
            warnings = warnings + component.persist_check(dto, verified)
        if warnings:
            out["warnings"] = warnings
        return out
    return func


def _process_edit_args(p: argparse.ArgumentParser) -> None:
    _edit_args(p, "process")
    p.add_argument("--keep-layout", dest="keep_layout", action="store_true",
                   help="keep the current canvas positions and place only new actions "
                        "(default: re-arrange the whole canvas, classic engine + clustering, "
                        "exactly as process-create does)")
    p.add_argument("--allow-undocumented", dest="allow_undocumented", action="store_true",
                   help=_UNDOC_HELP + "; also lets an action that changed keep its old description")


_EDIT_ARGS = {"process": _process_edit_args, "form": _form_edit_args}


def _would_remove(component, client, resource_id, config, dto, ctx) -> dict:
    """What the live resource has and this edit leaves out, by kind; {} when the component
    does not check, the caller allowed removals, or nothing goes."""
    if not component.removals or ctx.get("_allow_remove"):
        return {}
    gone = component.removals(client, resource_id, config, dto, ctx) or {}
    return {kind: names for kind, names in gone.items() if names}


def removal_text(component_name: str, gone: dict, consequence: str) -> str:
    parts = [f"{len(names)} {kind}: " + ", ".join(names[:12]) + ("…" if len(names) > 12 else "")
             for kind, names in gone.items()]
    return (f"this config omits items the live {component_name} has, so saving it would REMOVE "
            f"them - " + "; ".join(parts) + f". Without --allow-remove {consequence}: include "
            f"them, or pass --allow-remove if the removal is intended.")


def _make_edit(component):
    def func(client, args):
        config = _load_config(args)
        if getattr(args, "keep_layout", False) and isinstance(config, dict) and "actions" in config:
            config.setdefault("relayout", "new")   # processes only: keep positions, place new actions
        ctx = framework.prepare(component, client, config)
        ctx["_force"] = getattr(args, "force", False)
        ctx["_no_types"] = getattr(args, "no_types", False)
        ctx["_allow_remove"] = getattr(args, "allow_remove", False)
        ctx["_allow_undocumented"] = getattr(args, "allow_undocumented", False)
        ctx["_default_private"] = getattr(args, "default_private", False)
        ctx["_doc"] = {}
        ctx["_build_warnings"] = []   # created before any copy of ctx, so builders share it
        ctx["_gate_report"] = {}      # the save gate's report, filled by the component's edit
        ctx["_live"] = {}             # what a component's edit_ctx read of the live resource; shared by every copy of ctx
        if args.dry_run:
            # Build it the way the EDIT would, so the preview shows the ids the edit would keep.
            dto = framework.build_edit_dto(component, client, args.id, config, ctx)
            gone = _would_remove(component, client, args.id, config, dto, ctx)
            out = {"dry_run": True, "edit": True, "component": component.name,
                   "id": args.id, **_shown("dto", dto, args),
                   # the same gate the edit runs, previewed: the same block a create returns
                   "validation": _gate(component, client, dto, ctx, preview=True)}
            documentation = _doc_report(component, ctx, enforce=False)
            if documentation is not None:
                out["documentation"] = documentation
            if ctx.get("_live_read_error"):
                out["live_read_failed"] = (
                    f"{ctx['_live_read_error']}. This preview carries nothing over from the live "
                    f"resource, so its ids are new ones, and a real edit stops on the same failure.")
            warnings = (component.lint(dto) if component.lint else []) + ctx["_build_warnings"]
            if gone:
                out["would_remove"] = gone
                warnings = warnings + [removal_text(component.name, gone, "the real edit is refused")]
            if warnings:
                out["warnings"] = warnings
            return out
        if not component.edit:
            raise UsageError(f"{component.name} does not support edit yet")
        framework.validate_config(component, config)
        gone = _would_remove(component, client, args.id, config, None, ctx)
        if gone:
            raise RemovalBlocked(removal_text(component.name, gone, "nothing was written"), gone)
        resp = component.edit(client, args.id, config, ctx)
        if component.after_save:
            component.after_save(resp)
        out = {"edited": True, "component": component.name, "id": args.id,
               **_shown("result", resp, args)}
        if ctx["_gate_report"]:
            out["validation"] = ctx["_gate_report"]
        note = component.edit_note(resp) if component.edit_note else None
        if note:
            out["versions"] = note
        if ctx.get("_public_url"):   # forms with publicUrl: the link record and whether it resolves
            out["public_url"] = ctx["_public_url"]
        link = component.link(client, resp) if component.link else None
        if link:
            out[component.link_key] = link
        documentation = _doc_report(component, ctx, enforce=False)
        if documentation is not None:
            out["documentation"] = documentation
        warnings = (component.lint(resp) if component.lint else []) + ctx["_build_warnings"]
        if component.persist_check and ctx.get("_sent_dto") is not None:
            warnings = warnings + component.persist_check(ctx["_sent_dto"], resp)
        if warnings:
            out["warnings"] = warnings
        return out
    return func


def _payload_docs(comp) -> tuple[dict, list]:
    """The component's OWN schema and a working config, for the manifest.

    Both are read from the files the component already ships: the schema is the one
    `validate_config` enforces, and the example is a test fixture. Reading them here
    rather than restating them means a caller that only sees the manifest gets the same
    contract the tool enforces, and no second copy exists to fall behind. Absent files
    are not an error - a component without them simply publishes less.
    """
    schema: dict = {}
    try:
        if comp.schema_path.exists():
            schema = {"config": json.loads(comp.schema_path.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError):
        schema = {}

    examples: list = []
    fixtures = comp.dir / "fixtures"
    try:
        for f in sorted(fixtures.glob("*.config.json")):
            examples.append(json.loads(f.read_text(encoding="utf-8")))
            break                       # one worked example is the point, not a corpus
    except (OSError, json.JSONDecodeError):
        examples = []
    return schema, examples


def _list_properties(comp) -> list[str]:
    """The config's top-level LIST properties, read from the component's own schema.

    These are the collections the desired-state rule bites on, so naming them turns an
    abstract rule ("the config replaces the definition") into an instruction a caller can
    follow ("append to `actions` and send the whole list back"). Derived rather than
    written down, so a schema that grows a list cannot leave the description behind.
    """
    try:
        schema = json.loads(comp.schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, AttributeError):
        return []
    props = schema.get("properties")
    if not isinstance(props, dict):
        return []
    return [k for k, v in props.items()
            if not k.startswith("_") and isinstance(v, dict) and v.get("type") == "array"]


def build_actions() -> dict[str, ActionDef]:
    out: dict[str, ActionDef] = {}
    for name, comp in registry.all_components().items():
        arg_schemas, examples = _payload_docs(comp)
        lists = _list_properties(comp)
        # Named lists make both descriptions concrete; a component with none still gets
        # the rule, worded for a flat config.
        listed = ", ".join(lists[:5])
        # "node" is the word a caller reaches for when it wants to put one step on a
        # canvas, and it belongs ONLY to the component that has such a list. Spraying it
        # over every component would make a search for "add node" return six identical
        # -edit actions and bury the one that answers the question.
        node = " (no add-node either: a node IS an entry in actions)" if "actions" in lists else ""
        adder = getattr(comp, "add_action", "")

        out[f"{name}-create"] = ActionDef(
            func=_make_create(comp),
            add_args=_CREATE_ARGS.get(name) or functools.partial(_create_args, name=name),
            needs_client=True,
            description=(
                # the format pointer first: the generated manual keeps ~160 characters
                f"Create a PROCESIO {name} from --config (format: "
                f"tools/procesio/dto/{name}/description.md; schema: config.schema.json beside "
                f"it). build->validate->POST->re-GET. --config carries the WHOLE definition "
                f"in ONE call - not a skeleton to fill in later"
                + (f": put all of {listed} in it up front" if lists else "")
                + ". There is no separate add/insert step afterwards. "
                f"--dry-run previews the DTO without creating; --brief returns an outline "
                f"of the object in place of the object."
                + (" Non-blocking lint findings come back as `warnings`." if comp.lint else "")
            ),
            arg_schemas=arg_schemas, examples=examples,
        )
        # The single fact that cost the most re-discovery: an agent holding only the arg
        # schema knows --config takes a config, and reasonably assumes some add/insert/
        # append action exists for putting ONE node in. None does, so it searches, fails,
        # and eventually learns the rule by tripping the removal guard. Say it here, in
        # the first sentence, and the search that goes looking for "add node" lands on
        # this action and reads the answer.
        out[f"{name}-edit"] = ActionDef(
            func=_make_edit(comp),
            add_args=_EDIT_ARGS.get(name) or functools.partial(_edit_args, name=name),
            needs_client=True,
            description=(
                f"Edit a PROCESIO {name} (--id; format: tools/procesio/dto/{name}/description.md)"
                f". DESIRED STATE: the --config you send REPLACES the whole definition"
                + ((f". To ADD one item WITHOUT restating the rest, use {adder}; "
                    f"otherwise GET the {name}, append yours to the matching list "
                    f"({listed}), and send the WHOLE config back. Batch freely: N items "
                    f"cost the same single call as 1."
                    if adder else
                    f". There is NO add / insert / append action{node} - to ADD or change "
                    f"one item, GET the {name}, append yours to the matching list "
                    f"({listed}), and send the WHOLE config back. Batch freely: N items "
                    f"cost the same single call as 1.")
                   # A flat component has no lists to append to, so the add/insert
                   # vocabulary would only put it in the way of searches meant for the
                   # components that do.
                   if lists else
                   f" - send the COMPLETE config every time, not only the fields you "
                   f"want to change.")
                + " Anything you omit is REMOVED (refused unless --allow-remove)."
                + (f" To move ONE field without restating the rest, use "
                   f"{comp.patch_action} instead - it deep-merges a patch."
                   if getattr(comp, "patch_action", "") else "")
                + " --dry-run previews the DTO; --brief returns an outline of the object in "
                  "place of the object."
                + (" If the live resource cannot be read, the edit stops before writing; --dry-run "
                   "still previews and names the failure in `live_read_failed`."
                   if comp.edit_ctx else "")
                + (" Non-blocking lint findings come back as `warnings`." if comp.lint else "")
            ),
            arg_schemas=arg_schemas, examples=examples,
        )
    return out


ACTIONS = build_actions()
