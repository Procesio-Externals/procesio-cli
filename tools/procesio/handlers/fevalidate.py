"""Front-end (designer-layer) process validation — live action + the save gate.

This is the impure (client-facing) layer over flowmodel.fevalidation (pure). It:
  * gathers the datatype catalog + subprocess-variable resolver from the live API,
  * runs the pure FE validator (the designer "Process Errors" checks),
  * exposes `process-fe-validate` (validate a live process by id),
  * provides `pre_save_validate()` — the gate every process save runs: FE first, then
    the BE validator (POST /api/Projects/validate), blocking the save on either unless
    --force is passed.
  * provides `gate_save()` + `record_save()` — the same gate for the SURGICAL writers
    (node-*, variable-*, sql-*, rename-actions, relayout-process), which block only on the
    findings their edit ADDS, so a process stored with findings stays editable.

Why a gate: POST /api/Projects/validate only checks the RUNTIME layer and returns EMPTY
even when the designer would REFUSE to save. Running the FE checks here means a
tool-driven save is held to the SAME bar as a human clicking Save in the designer —
without a conscious decision each time (CLAUDE.md: verify before done).
"""
from __future__ import annotations

import argparse

from tools.procesio import processread
from tools.procesio.actiondef import ActionDef
from tools.procesio.client import VARIABLES_ONLY
from tools.procesio.errors import ProcesioAPIError, ValidationBlocked
from tools.procesio.flowmodel import fevalidation as fv
from tools.procesio.handlers.common import add_profile_arg

_SUB_TEMPLATES = ("Call Subprocess", "Trigger Subprocess")


# -- gather live context for the pure validator -------------------------------

def _load_datatypes(client) -> list[dict]:
    try:
        r = client.get("/api/DataTypes", {"pageNumber": 1, "pageItemCount": 1000,
                                          "includeProcesioEntries": True,
                                          "includeExternalEntries": True})
    except Exception:  # noqa: BLE001 - the type layer is best-effort / non-blocking
        return []
    items = r.get("pageItems") if isinstance(r, dict) else r
    return items or []


def _subprocess_resolver(client):
    """target_vars_of(flow_id) -> {var_id: var_dict}, cached, network-tolerant."""
    cache: dict = {}

    def resolve(fid: str) -> dict:
        if fid not in cache:
            try:
                r = processread.read_as_caller(client, fid, VARIABLES_ONLY)
                f = r.get("flow", r) if isinstance(r, dict) else r
                cache[fid] = {v["id"]: v for v in (f.get("variables") or [])}
            except Exception:  # noqa: BLE001 - unreadable target: can't assert its contract
                cache[fid] = {}
        return cache[fid]

    return resolve


def run_fe_validation(client, flow: dict, *, include_types: bool = True,
                      with_datatypes: bool = True) -> dict:
    """Run the pure FE validator against a flow DTO, gathering live context. Returns a
    report: {clean, error_count, warning_count, errors, warnings}."""
    flow = flow.get("flow", flow) if isinstance(flow, dict) else flow
    datatypes = _load_datatypes(client) if (include_types and with_datatypes) else None
    resolver = _subprocess_resolver(client)
    all_w = fv.validate_flow(flow, datatypes=datatypes, target_vars_of=resolver,
                             include_types=include_types)
    all_w.extend(_flowlint_extras(client, flow, resolver))
    errs, warns = fv.split_severity(all_w)
    return {"clean": not errs, "error_count": len(errs), "warning_count": len(warns),
            "errors": errs, "warnings": warns}


# flow-lint (handlers/flowlint.py) covers three designer save-blockers that are NOT in the
# FE reference file: a stale subprocess side-pannel id, an Execute-Query with a null/bad
# Output, and Node code binding an error-scope/undeclared variable. Fold ONLY those unique
# checks into the gate (the subprocess-mapping ones overlap fevalidation's checkSubprocess,
# so they're excluded to avoid double-reporting). Best-effort: a flow-lint infra hiccup must
# never break a legitimate save, so any failure yields no extra findings.
_FLOWLINT_UNIQUE = {
    "SIDEPANEL_ID", "EXECQUERY_NO_OUTPUT", "EXECQUERY_OUTPUT_UNDECLARED",
    "EXECQUERY_OUTPUT_TYPE", "CODE_ERROR_SCOPE", "CODE_UNDECLARED", "missing_error_variable",
}


def _flowlint_extras(client, flow: dict, resolver) -> list[dict]:
    try:
        from tools.procesio.handlers import flowlint
        tmpl_sp = flowlint._template_sidepanel_ids(client)
        problems = flowlint.lint_flow_dto(flow, tmpl_sp, resolver)
    except Exception:  # noqa: BLE001 - extras are best-effort; never block a save on them
        return []
    out: list[dict] = []
    for p in problems:
        if p.get("kind") not in _FLOWLINT_UNIQUE:
            continue
        name = p.get("action")
        out.append({"severity": "error", "code": p["kind"], "text": p.get("detail", ""),
                    "badges": [name] if name else [], "actionId": None, "action": name})
    return out


def run_be_validation(client, flow: dict) -> dict:
    """Run PROCESIO's own validator (POST /api/Projects/validate). Empty 200 => valid."""
    dto = flow.get("flow", flow) if isinstance(flow, dict) and "flow" in flow else flow
    try:
        res = client.post("/api/Projects/validate", dto)
    except ProcesioAPIError as e:
        det = e.details if isinstance(e.details, dict) else {"body": e.details}
        return {"valid": False, "errors": det.get("body", det)}
    empty = (not res) or (isinstance(res, dict)
                          and list(res.keys()) == ["raw_text"] and not res["raw_text"])
    if empty:
        return {"valid": True, "errors": []}
    errs = (res.get("errors") or res.get("validationErrors")) if isinstance(res, dict) else None
    valid = res.get("isValid") if isinstance(res, dict) else None
    return {"valid": valid if valid is not None else (not errs), "errors": errs, "result": res}


# -- findings an edit ADDED ---------------------------------------------------

def finding_key(finding: dict) -> tuple:
    """What identifies a finding across an edit. No action id: a finding on a node the edit
    did not touch must match before and after it."""
    return (finding.get("code") or finding.get("kind"), finding.get("action"),
            finding.get("text") if "text" in finding else finding.get("detail"))


def label_free_key(finding: dict) -> tuple:
    """finding_key without the node label, for an edit that renames nodes. The label is the one
    thing such an edit changes, and no finding text carries it, so a fault the node already had
    must match under its new name; a fault the new name itself causes (an empty name) still has
    a code and a text of its own."""
    code, _label, text = finding_key(finding)
    return (code, text)


def added_findings(before: list, after: list, key=finding_key) -> list:
    """The findings of `after` that `before` did not have, counted per key.

    A surgical writer answers only for what it changes: a process stored with findings (our
    lint is stricter than the designer's, and a forced save keeps whatever it had) must stay
    editable, so only the surplus blocks. Counted rather than set-compared, because two nodes
    with the same template name and the same fault produce the same key, and a second one is
    still a new fault."""
    from collections import Counter
    known = Counter(key(f) for f in before or [])
    out = []
    for f in after or []:
        k = key(f)
        if known[k] > 0:
            known[k] -= 1
        else:
            out.append(f)
    return out


# -- the gate every surgical writer shares --------------------------------------

FORCE_HELP = ("save even though the edit ADDS a blocking finding (the runtime validator "
              "rejects the process, a new designer error, a new leftover customData "
              "placeholder); the process is saved stamped invalid. Without it such a save "
              "is refused with exit 2 and nothing is written. Findings the stored process "
              "already had never block")

GATE_RULE = (" A save that ADDS a blocking finding (runtime-validator rejection, new designer "
             "error, new leftover placeholder) is refused with exit 2 and nothing written, "
             "unless --force; findings the process already had do not block.")


def runtime_validate(client, flow: dict):
    """(is_valid, errors) from the runtime validator. Empty 200 == valid (the oracle of
    process-validate); any other answer, or an HTTP error, is a rejection."""
    try:
        res = client.post("/api/Projects/validate", flow)
    except ProcesioAPIError as e:
        det = e.details if isinstance(e.details, dict) else {"body": e.details}
        return False, det.get("body", det)
    empty = (not res) or (isinstance(res, dict) and list(res.keys()) == ["raw_text"] and not res["raw_text"])
    return (True, None) if empty else (False, res)


def designer_lint(client, flow: dict) -> list[dict]:
    """flow-lint over a flow DTO: designer save-blockers the runtime validator does not report."""
    from tools.procesio.handlers.flowlint import _template_sidepanel_ids, lint_flow_dto
    try:
        tmpl_sp = _template_sidepanel_ids(client)
    except Exception:  # noqa: BLE001 - catalog unreachable -> lint what does not need it
        tmpl_sp = {}

    def target_vars_of(fid: str) -> dict:
        try:
            r = processread.read_as_caller(client, fid, VARIABLES_ONLY)
            f = r.get("flow", r) if isinstance(r, dict) else r
            return {v["id"]: v for v in f.get("variables") or []}
        except Exception:  # noqa: BLE001 - unreadable target -> can't assert its contract
            return {}
    return lint_flow_dto(flow, tmpl_sp, target_vars_of)


def gate_save(client, flow: dict, result: dict, *, force: bool, dry_run: bool, stored,
              validate=None, lint=None, fe_validate=None, runtime: bool = True,
              block_on_lint: bool = True, key=finding_key) -> bool:
    """Decide whether a surgical writer may save `flow`, and with which validity mark.

    The process-create gate's rule, applied to what the edit CHANGES: a save that adds a
    blocking finding is refused with ValidationBlocked (exit 2, nothing written) unless
    `force`. Blocking means the runtime validator rejects the flow, a designer (FE +
    flow-lint) error, or a leftover customData placeholder. Designer findings and
    placeholders the stored process already had do not block: our lint is stricter than the
    designer's, so a process saved valid there can carry findings, and a process saved
    half-built with --force must stay editable. A runtime rejection always blocks. Without
    the refusal a writer saved a process the designer then refused to save, reporting
    `put: true` and exit 0, and the fault surfaced only by hand.

    `stored()` returns the process as the platform holds it before the edit: the baseline the
    findings are compared with, called at most once and only when a finding needs it. `key`
    is what identifies a finding across the edit (label_free_key for a rename). `runtime=False`
    skips the runtime validator (a writer's --no-validate); the designer checks still run.
    `validate`, `lint` and `fe_validate` default to this module's oracles, looked up when
    called. `errors` is set only when the runtime validator rejects.

    Returns the mark to stamp on the save: the patched flow's verdict, except that a flow the
    platform holds as valid stays valid unless the edit ADDED a designer finding. A dry run
    never raises: it reports `blocked`, `blocked_reasons` and `would_save`, and the caller
    returns without saving. The caller saves (save_flow) and then calls record_save.
    """
    validate = validate or runtime_validate
    lint = lint or designer_lint
    fe_validate = fe_validate or run_fe_validation
    stored_cache: list = []

    def baseline() -> dict:              # read once, and only when a finding needs a baseline
        if not stored_cache:
            stored_cache.append(stored() or {})
        return stored_cache[0]

    reasons: list[str] = []
    valid, errors = validate(client, flow) if runtime else (True, None)
    problems = lint(client, flow)
    result["lint_problems"] = problems
    if not valid:
        result["errors"] = errors
        reasons.append("the runtime validator (POST /api/Projects/validate) rejects the "
                       "edited process")
    if block_on_lint:
        placeholders = [p for p in problems if p.get("kind") == "CUSTOMDATA_PLACEHOLDER"]
        if placeholders:
            had = [p for p in lint(client, baseline()) if p.get("kind") == "CUSTOMDATA_PLACEHOLDER"]
            new_placeholders = added_findings(had, placeholders, key=key)
            if new_placeholders:
                result["blocked_by"] = new_placeholders
                reasons.append(f"{len(new_placeholders)} new leftover customData placeholder(s)")
    fe = fe_validate(client, flow)
    result["fe"] = fe
    stamp = bool(valid and fe["clean"])
    if not fe["clean"]:
        # the stored flow is still the one before the edit: its mark and findings are the baseline
        base = baseline()
        new = added_findings(fe_validate(client, base)["errors"], fe["errors"], key=key)
        result["fe_preexisting"] = len(fe["errors"]) - len(new)
        result["fe_new"] = new
        stamp = bool(valid and base.get("isValid") is not False and not new)
        if new:
            reasons.append(f"{len(new)} new designer error(s): " + "; ".join(
                f"{f.get('code')} on {f.get('action') or '(process)'}" for f in new[:5])
                + ("..." if len(new) > 5 else ""))
    result["blocked"] = bool(reasons)
    result["forced"] = bool(force)
    if reasons:
        result["blocked_reasons"] = reasons
    if dry_run:
        result["isValid"] = stamp
        result["put"] = False
        result["dry_run"] = True
        result["would_save"] = bool(force or not reasons)
        return stamp
    if reasons and not force:
        result["isValid"] = stamp
        result["put"] = False
        raise ValidationBlocked(
            "refusing to save: " + "; ".join(reasons) + ". Nothing was written. Fix the "
            "edit, or pass --force to save it anyway (stamped invalid); findings the stored "
            "process already had do not block.", result)
    return stamp


def record_save(result: dict, saved: dict) -> dict:
    """Fold save_flow's answer into a writer's result: the STORED mark, re-read after the PUT."""
    result["isValid"] = saved["isValid"]
    result["stamped"] = saved["stamped"]
    if "readback_error" in saved:
        result["readback_error"] = saved["readback_error"]
    if saved.get("versions"):          # an active version: what was changed is not what callers run
        result["versions"] = saved["versions"]
    result["put"] = True
    return result


# -- the save gate ------------------------------------------------------------

def pre_save_validate(client, dto: dict, *, force: bool = False,
                      include_types: bool = True, preview: bool = False) -> dict:
    """Gate a process SAVE: FE (designer) validation first, then BE validation.

    Returns a combined report {fe, be, blocked, forced}. Raises ValidationBlocked when there
    are blocking errors and force is False, so the caller (create/edit) aborts before the
    POST/PUT. FE-warning-only (type-mismatch) never blocks. --force bypasses everything.

    `preview` (a dry run) reports instead of raising, and keeps `forced` truthful: it says
    whether --force was passed, not that the preview let the report through. `would_save`
    then answers the question a dry run is asked: would the real call write?
    """
    fe = run_fe_validation(client, dto, include_types=include_types)
    be = run_be_validation(client, dto)
    blocked = (not fe["clean"]) or (be.get("valid") is False)
    report = {"fe": fe, "be": be, "blocked": blocked, "forced": bool(force)}
    if preview:
        report["would_save"] = bool(force or not blocked)
        return report
    if blocked and not force:
        n_fe = fe["error_count"]
        # the back end answers one text for a structural refusal ("Duplicate connection port! ...")
        # and a list for the per-action ones: a text is one error, not one per character
        errors = be.get("errors") or []
        n_be = 0 if be.get("valid") is not False else 1 if isinstance(errors, str) else len(errors)
        raise ValidationBlocked(
            f"Save blocked by validation: {n_fe} designer (front-end) error(s), "
            f"{n_be} back-end error(s). Fix them, or pass --force to override.", report)
    return report


# -- the live action ----------------------------------------------------------

def _args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)
    p.add_argument("--id", required=True, help="process (project) id to validate")
    p.add_argument("--no-types", dest="no_types", action="store_true",
                   help="skip the advisory data-type-mismatch (warning) layer")
    p.add_argument("--include-be", dest="include_be", action="store_true",
                   help="also run the back-end validator (POST /api/Projects/validate)")


def process_fe_validate(client, args) -> dict:
    resp = processread.read_draft(client, args.id)
    flow = resp.get("flow", resp) if isinstance(resp, dict) else resp
    fe = run_fe_validation(client, flow, include_types=not args.no_types)
    out = {"id": args.id, "title": flow.get("title") or flow.get("Title"),
           "clean": fe["clean"], "error_count": fe["error_count"],
           "warning_count": fe["warning_count"],
           "errors": fe["errors"], "warnings": fe["warnings"]}
    if args.include_be:
        out["backend"] = run_be_validation(client, flow)
    return out


ACTIONS = {
    "process-fe-validate": ActionDef(
        func=process_fe_validate, add_args=_args, needs_client=True,
        description="Front-end (designer-layer) 'Process Errors' validation on a live "
                    "process — the client-side check that BLOCKS designer Save but which "
                    "POST /api/Projects/validate does NOT catch: unconnected actions, "
                    "missing Start/Stop, empty node names, required-empty fields, leftover "
                    "placeholders, bad number/integer values, out-of-range limits, "
                    "duplicate/primitive-named variables, and unmapped required subprocess "
                    "inputs. clean=true when no blocking errors. Data-type mismatches are "
                    "reported as (non-blocking) warnings. This same check auto-runs before "
                    "every process-create / process-edit. Add --include-be for the BE layer."),
}


# -- saving a fetched flow ----------------------------------------------------

def arrange(flow: dict) -> tuple[dict, str]:
    """The flow laid out with the default arrangement (classic engine + clustering).

    Returns (flow, note). Layout only moves positions and frame sizes; if it fails on an
    unusual graph the save goes ahead with the canvas as it was, and the note says so."""
    from tools.procesio.layout import adapter
    try:
        res = adapter.layout_flow(flow, cluster=True)
        return res["bundle"], "arranged"
    except Exception as e:  # noqa: BLE001 - a layout problem must never block a save
        return flow, f"not arranged ({type(e).__name__}: {e})"


def save_flow(client, flow: dict, *, flow_id: str, valid: bool, layout: bool | None = None) -> dict:
    """PUT a flow with its validity mark stamped to `valid`, and report what the server KEPT.

    Two measured facts about the platform put this in one place rather than a bare PUT at
    each call site. Both were established against the live API, not assumed:

    * `isValid` is never computed by the back end. It stores whatever the PUT body
      carries, and defaults it to TRUE when the body omits the field. So a writer that
      passes a fetched flow straight through leaves a corrected process marked broken
      for ever, and one that drops the field marks a broken process valid.
    * The runtime validator (POST /api/Projects/validate) answers EMPTY - "valid" - for
      flows the designer refuses to save, so `valid` has to carry the FE+BE verdict the
      create/edit gate applies, never the runtime answer alone.

    The mark is stamped, never blocked on. Saving a half-built process is deliberate
    platform behaviour; the point of the mark is to say so truthfully.

    The returned `isValid` is RE-READ after the PUT, because reporting the pre-save
    measurement describes the flow that was sent rather than the one the platform kept,
    and those two genuinely differ. A read-back that fails leaves it None with a note:
    the PUT already landed, so failing the whole call here would misreport a save that
    succeeded.
    """
    if layout is None:   # default: arrange on every save; PROCESIO_KEEP_LAYOUT=1 opts out
        from tools.procesio.dto.process.builder import keep_layout_requested
        layout = not keep_layout_requested()
    note = "kept"
    if layout:
        flow, note = arrange(flow)
    flow["isValid"] = bool(valid)
    out: dict = {"stamped": bool(valid), "layout": note}
    client.put("/api/Projects", flow)
    from tools.procesio.dto.process import baseline
    baseline.record(flow)              # what each action does, as documented now (best effort)
    try:
        stored = processread.read_draft(client, flow_id)
        f = stored.get("flow", stored) if isinstance(stored, dict) else stored
        out["isValid"] = f.get("isValid") if isinstance(f, dict) else None
        note = processread.after_edit(f)
        if note:
            out["versions"] = note
    except Exception as e:  # noqa: BLE001 - the PUT landed; only the read-back failed
        out["isValid"] = None
        out["readback_error"] = str(e)
    return out
