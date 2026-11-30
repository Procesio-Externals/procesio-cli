"""Static analysis of a PROCESIO process (flow) DTO.

Two kinds of findings:
  - correctness: the designer-vs-runtime parity bugs that make Validate fail even
    when the process runs (the hard-won PHASE4-E2E lessons). `verify` gates on these.
  - practice: best-practice smells (too many actions, slow actions, error ports per
    node family, inline SQL, disabled nodes, Decisionals without a Default, no
    description, possible inline secret). The `audit` action reports them; `census`
    sums them over a workspace with its call graph.

DTO case matters: the LIVE Web-API returns camelCase (`actions`, `parameters`,
`value`), while the offline .procesio EXPORT bundles use PascalCase (`Actions`,
`Parameters`, `Value`). Every lookup goes through `ci()` (case-insensitive) so the
agent works on a live process AND on an export golden. Beyond that the auditor is
defensive: an unknown shape downgrades a check to "skipped" rather than crashing
or emitting a false finding. It never invents certainty it does not have.
"""
from __future__ import annotations

import re

_STRUCTURAL = {"start", "stop"}  # no configuration expected (compared lowercased)
# A node whose human NAME signals a Data Store / cache operation while its action
# TYPE is 'Call API' is a masquerade: a Call API does NOT touch the Data Store, it
# just calls an HTTP endpoint (the FX-usecase bug - a Call API node wearing a cache
# icon). Intent keywords are matched on the action NAME, the type on the template.
_DATASTORE_INTENT = ("cache", "data store", "datastore")
_CALLAPI_TEMPLATE = "call api"
_SLOW_KEYWORDS = ("call api", "sql", "ftp", "decisional",
                  "data store", "mysql", "redis")  # network/DB-bound: count toward speed
_GUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_SECRET_KEYWORDS = ("password", "passwd", "apikey", "api_key", "api-key",
                    "secret", "client_secret", "bearer ", "authorization")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9+/_=-]{24,}$")
# A process whose only work is reading a Data Store: a form should read those rows itself.
_SQL_READ = re.compile(r"\bselect\b", re.I)
_SQL_WRITE = re.compile(r"\b(insert|update|delete|replace|create|alter|drop|truncate|"
                        r"merge|call|grant|revoke|load|rename|set)\b", re.I)
_DS_READ_OP = "selectrows"
_DS_WRITE_OPS = {"insertrows", "updaterows", "deleterows"}


def ci(d, *names):
    """Case-insensitive dict get: first `names` value whose key matches ignoring
    case. Handles live camelCase and export PascalCase from one call site."""
    if not isinstance(d, dict):
        return None
    lowered = {k.lower(): k for k in d.keys()}
    for n in names:
        k = lowered.get(n.lower())
        if k is not None:
            return d[k]
    return None


def _actions(flow: dict) -> list[dict]:
    a = ci(flow, "actions")
    return [x for x in a if isinstance(x, dict)] if isinstance(a, list) else []


def _templates():
    """The procesio tool's template resolver (templateId -> name), or None when the tool package
    cannot be imported: the auditor then falls back to the names, as it always did."""
    try:
        from tools.procesio.flowmodel import templates
    except Exception:  # noqa: BLE001 - tool package absent: degrade, never crash the audit
        return None
    return templates


def _template(a: dict) -> str:
    """The action's template. Keyed on templateId: ActionTemplateName is null on about half the
    actions of an export, so a name-keyed audit misses them (and counts a nameless Start as work)."""
    t = _templates()
    if t is not None:
        return t.template_name(a)
    return str(ci(a, "actionTemplateName") or ci(a, "actionName") or "")


def _name(a: dict) -> str:
    return str(ci(a, "actionName") or _template(a) or "?")


def _is_structural(a: dict) -> bool:
    return _template(a).strip().lower() in _STRUCTURAL


def _param_set(p: dict) -> bool:
    val = ci(p, "value")
    return (val not in (None, "")) or bool(ci(p, "variable"))


def _config_settings(a: dict) -> list[dict]:
    conf = ci(ci(a, "customData") or {}, "configuration")
    if not isinstance(conf, list):
        return []
    settings: list[dict] = []
    for tab in conf:
        if isinstance(tab, dict):
            for s in ci(tab, "settings") or []:
                if isinstance(s, dict):
                    settings.append(s)
    return settings


def _config_set(s: dict) -> bool:
    return ci(s, "value") not in (None, "", [], {})


def _f(kind, severity, code, message, citation, action=None) -> dict:
    out = {"kind": kind, "severity": severity, "code": code,
           "message": message, "citation": citation}
    if action:
        out["action"] = action
    return out


def _datastore_masquerade(flow: dict) -> list[dict]:
    """A node named like a Data Store/cache op whose TYPE is 'Call API' does not read
    or write the Data Store - it just calls an endpoint. Hard-fail: the cache never
    works, which is invisible because the process still 'runs' green (FX-usecase bug)."""
    out: list[dict] = []
    for a in _actions(flow):
        if _is_structural(a):
            continue
        if any(k in _name(a).lower() for k in _DATASTORE_INTENT) \
                and _CALLAPI_TEMPLATE in _template(a).lower():
            out.append(_f(
                "correctness", "fail", "datastore-as-callapi",
                "action is named like a Data Store / cache operation but its type is "
                "'Call API' - a Call API node does NOT read or write the Data Store. "
                "Use a native Data Store action (Select/Insert/Update/Delete), not a "
                "Call API dressed with a cache icon.",
                "FX-usecase diagnosis; PROCESIO-DATASTORE", _name(a)))
    return out


def _param_texts(a: dict) -> list[str]:
    params = ci(a, "parameters")
    return [str(ci(p, "value")) for p in (params if isinstance(params, list) else [])
            if isinstance(p, dict) and isinstance(ci(p, "value"), str)]


def _reads_only(a: dict) -> bool | None:
    """True when this action reads a Data Store and writes nothing, False when it is a
    Data Store action that writes, None when it is not a Data Store action at all."""
    template = _template(a).strip().lower()
    texts = _param_texts(a)
    if template == "query store":
        from tools.procesio.dto.form.queries import code_only
        code = " ".join(code_only(t) for t in texts)
        return bool(_SQL_READ.search(code)) and not _SQL_WRITE.search(code)
    if template == "data store":
        ops = {t.strip().lower() for t in texts}
        return _DS_READ_OP in ops and not (ops & _DS_WRITE_OPS)
    return None


def _datastore_read_only(nonstructural: list[dict]) -> list[dict]:
    """A process whose every action only reads a Data Store. Called from a form, it is
    a whole process run per click for what the form can do itself."""
    if not nonstructural or not all(_reads_only(a) for a in nonstructural):
        return []
    return [_f("practice", "info", "datastore-read-only",
               "this process only reads a Data Store. If a form calls it to show or check "
               "those rows, read them in the form instead: a Data Store event on the element "
               "(operation READ, or QUERY running a saved query, SQL stored on the form). It "
               "runs no process: one call of about 40-80 ms against a process run per click "
               "(measured on production: about 220-270 ms for a one-action process, more as "
               "actions are added, and a process instance every time).",
               "best-practices 9; PROCESIO-DATASTORE forms")]


def correctness_findings(flow: dict) -> list[dict]:
    """Designer-vs-runtime parity checks only (what `verify` gates on)."""
    findings: list[dict] = list(_datastore_masquerade(flow))
    for a in _actions(flow):
        if _is_structural(a):
            continue
        params = ci(a, "parameters")
        if not isinstance(params, list):
            continue
        set_params = [p for p in params if isinstance(p, dict) and _param_set(p)]
        settings = _config_settings(a)
        set_settings = [s for s in settings if _config_set(s)]
        if set_params and settings and not set_settings:
            findings.append(_f(
                "correctness", "warn", "designer-blank",
                "runtime parameters are set but the designer configuration is empty; "
                "the designer will show 'not configured' and Validate will fail "
                "(mirror parameters into customData.configuration)",
                "PHASE4-E2E process-builder fix", _name(a)))
        elif params and not set_params and not set_settings:
            findings.append(_f(
                "correctness", "info", "unconfigured-action",
                "action has parameters but none are set; confirm it is meant to be empty",
                "playbook A", _name(a)))
    return findings


def _practice_findings(flow: dict) -> tuple[list[dict], dict]:
    findings: list[dict] = []
    nonstructural = [a for a in _actions(flow) if not _is_structural(a)]
    n = len(nonstructural)

    if n > 5:
        findings.append(_f("practice", "warn", "high-action-count",
                           f"{n} non-structural actions; >5 is 'really bad' for a "
                           "form-called process - reduce/merge or move to one scripting action",
                           "best-practices 9-10"))
    elif n >= 4:
        findings.append(_f("practice", "info", "action-count",
                           f"{n} non-structural actions; aim for <=3 if a form calls this",
                           "best-practices 9-10"))

    slow = sorted({_template(a) for a in nonstructural
                   if any(k in _template(a).lower() for k in _SLOW_KEYWORDS)})
    if slow:
        findings.append(_f("practice", "info" if len(slow) <= 2 else "warn",
                           "slow-actions",
                           "latency-adding actions present: " + ", ".join(slow) +
                           " - use only where needed, minimize for form-called processes",
                           "best-practices 10"))

    has_desc = bool(str(ci(flow, "description") or "").strip())
    doc = documented_intent(flow)
    if doc is None:                       # reader unavailable: keep the old minimal check
        if not has_desc:
            findings.append(_f("practice", "warn", "missing-description",
                               "process has no description; document it and the trigger order (SOP)",
                               "best-practices 7"))
    else:
        for d in doc["findings"]:
            findings.append(_f("practice", "warn" if d["severity"] == "error" else "info",
                               "doc-" + d["code"].lower().replace("_", "-"),
                               d["detail"], "best-practices 7 (self-documenting processes)",
                               action=d.get("action")))

    shape = structure(flow)
    error_handling = None if shape["error_ports"] is None else shape["error_ports"] > 0
    if error_handling is False and n >= 2:
        findings.append(_f("practice", "info", "no-error-handling",
                           "no error port in this process (counted from its ports, type 1); "
                           "wire the error port of the actions that can fail to a handler",
                           "best-practices 5"))
    findings.extend(_structure_findings(shape))
    findings.extend(_secret_smells(nonstructural))
    findings.extend(_datastore_read_only(nonstructural))

    summary = {
        "action_count": len(_actions(flow)),
        "nonstructural_action_count": n,
        "slow_actions": slow,
        "has_description": has_desc,
        "error_handling_detected": error_handling,
        "structure": {k: v for k, v in shape.items() if k != "nodes"},
    }
    if doc is not None:
        summary["documented"] = doc["documented"]
        summary["documentation_coverage"] = doc["coverage"]
    return findings, summary


# -- structure: counted from the definition, never from words in it ---------------------------
# Error handling used to be a substring match on "error" in the flow's JSON, which reported it on
# processes that have no error port at all (any variable named e_error matched). It is now counted
# from the ports: an edge is an error edge when its Type is 1 or its data says isDefault "error"
# (the designer writes both), and a node "has" one when an error edge leaves it.

# the node families an error port exists for (tools/procesio/flowmodel/templates.family)
_FAMILIES = ("call_api", "sftp", "sql")
_FAMILY_WORDS = (("call_api", ("call api",)), ("sftp", ("ftp",)),
                 ("sql", ("execute query", "execute command")))     # fallback without the tool


def _family(a: dict) -> str | None:
    t = _templates()
    if t is not None:
        return t.family(a)
    name = _template(a).strip().lower()
    return next((fam for fam, keys in _FAMILY_WORDS if any(k in name for k in keys)), None)


def _is_decisional(a: dict) -> bool:
    t = _templates()
    if t is not None:
        return t.is_template(a, t.DECISIONAL, "decisional")
    return _template(a).strip().lower() == "decisional"


def _disabled(a: dict) -> bool:
    return bool(ci(a, "isDisabled") or ci(ci(a, "customData") or {}, "isDisabled"))


def _inline_sql(a: dict) -> bool | None:
    """True when a SQL node pastes a value into its text as N'<%N%>' (the `sql-scan` detection),
    None when that detector cannot be imported. The detector reads the template NAME, so a node
    whose ActionTemplateName is null gets the name resolved from its templateId first."""
    try:
        from tools.procesio.flowmodel import digest, sqlparam
    except Exception:  # noqa: BLE001 - tool package absent: the check is skipped, not guessed
        return None
    node = {**digest._camel(a), "actionTemplateName": _template(a)}
    return sqlparam.is_sql_node(node) and sqlparam.is_inline(node)


def structure(flow: dict) -> dict:
    """What the definition really contains: error ports per node family, inline SQL nodes,
    disabled nodes and Decisionals without a Default. A count that the DTO cannot answer is None
    (a flow without any `ports` key carries no edges, so it says nothing about error ports).

    A node inside a For Each is one with a parent: across the export corpus every parented action
    resolves to a For Each, and the frame's own name is free text ("ForEach account")."""
    actions = _actions(flow)
    has_ports = any(isinstance(ci(a, "ports"), list) for a in actions)
    error_from, default_from, error_edges = set(), set(), 0
    for a in actions:
        for p in ci(a, "ports") or []:
            if not isinstance(p, dict):
                continue
            src = ci(p, "sourceId") or ci(a, "id")
            data = ci(p, "data") or {}
            flag = ci(data, "isDefault") if isinstance(data, dict) else None
            try:
                ptype = int(ci(p, "type") or 0)
            except (TypeError, ValueError):
                ptype = 0
            if ptype == 1 or flag == "error":
                error_from.add(src)
                error_edges += 1
            elif flag == "default":
                default_from.add(src)

    families = {fam: {"nodes": 0, "with_error_port": 0 if has_ports else None} for fam in _FAMILIES}
    nodes = {"without_error_port": [], "inline_sql": [], "disabled": [],
             "decisional_no_default": [], "decisional_error_as_default": []}
    sql_nodes, inline_known = 0, True
    for a in actions:
        if _is_structural(a):
            continue
        aid, name = ci(a, "id"), _name(a)
        fam = _family(a)
        if fam:
            families[fam]["nodes"] += 1
            if not has_ports:
                pass
            elif aid in error_from:
                families[fam]["with_error_port"] += 1
            else:
                nodes["without_error_port"].append({"action": name, "family": fam})
        if fam == "sql":
            sql_nodes += 1
            inline = _inline_sql(a)
            if inline is None:
                inline_known = False
            elif inline:
                nodes["inline_sql"].append(name)
        if _disabled(a):
            nodes["disabled"].append(name)
        if _is_decisional(a) and has_ports and aid not in default_from:
            row = {"action": name, "in_foreach": bool(ci(a, "parentId"))}
            # an error port wired as the fall-through is broken in a loop too: the run ends there
            if aid in error_from:
                nodes["decisional_error_as_default"].append(row)
            else:
                nodes["decisional_no_default"].append(row)
    no_default = nodes["decisional_no_default"]
    return {
        "error_ports": error_edges if has_ports else None,
        "error_ports_by_family": families,
        "sql_nodes": sql_nodes,
        "inline_sql_nodes": len(nodes["inline_sql"]) if inline_known else None,
        "disabled_nodes": len(nodes["disabled"]),
        # outside a For Each: the run ends silently at status 50 when no case is true
        "decisionals_without_default": sum(1 for r in no_default if not r["in_foreach"])
        if has_ports else None,
        # inside one: no case true moves to the next item, a valid pattern (counted, not a finding)
        "decisionals_without_default_in_foreach": sum(1 for r in no_default if r["in_foreach"])
        if has_ports else None,
        "decisionals_error_as_default": len(nodes["decisional_error_as_default"]) if has_ports else None,
        "skipped": sorted(k for k, ok in (("error-ports", has_ports), ("decisional-default", has_ports),
                                          ("inline-sql", inline_known)) if not ok),
        "nodes": nodes,
    }


def _structure_findings(shape: dict) -> list[dict]:
    out: list[dict] = []
    nodes = shape["nodes"]
    missing = nodes["without_error_port"]
    if missing:
        names = ", ".join(f"{m['action']} ({m['family']})" for m in missing[:8])
        more = f" and {len(missing) - 8} more" if len(missing) > 8 else ""
        out.append(_f("practice", "info", "external-without-error-port",
                      f"{len(missing)} Call API / SFTP / SQL action(s) have no error port: "
                      f"{names}{more}. The port takes a call that cannot finish (a host that does "
                      "not resolve, a timeout); an HTTP error answer is a success, so also branch "
                      "on the Call API's response status.",
                      "best-practices 5; IMPLEMENTATION-PATTERNS/03 H3"))
    for name in nodes["inline_sql"]:
        out.append(_f("practice", "warn", "inline-sql",
                      "SQL text pastes a value in as N'<%N%>' (injection-prone, and a quote in "
                      "the value breaks the statement); bind it as a named @parameter instead: "
                      "`procesio sql-parameterize --id <process> --node <name>`",
                      "PROCESIO-SQL-ACTIONS-NOTES; IMPLEMENTATION-PATTERNS/05 O18", name))
    for name in nodes["disabled"]:
        out.append(_f("practice", "info", "disabled-node",
                      "disabled action: it never runs. Delete it, or say in its description why "
                      "it is kept", "IMPLEMENTATION-PATTERNS/05 O1", name))
    for row in nodes["decisional_error_as_default"]:
        out.append(_f("practice", "warn", "decisional-error-as-default",
                      "this Decisional's fall-through is wired to its error port (the lower dot), "
                      "which the designer lists as Default; at runtime no case true ends the run at "
                      "status 50, silently. Give it a real Default branch",
                      "PROCESIO-API-NOTES Decisional", row["action"]))
    for row in nodes["decisional_no_default"]:
        if row["in_foreach"]:
            continue                      # inside a For Each, no case true moves to the next item
        out.append(_f("practice", "warn", "decisional-no-default",
                      "Decisional without a Default outside a For Each: when no case is true the "
                      "run ends at status 50 and nothing after it runs, with no error. Add a "
                      "Default branch that handles or reports the unmatched value",
                      "PROCESIO-API-NOTES Decisional", row["action"]))
    return out


def _secret_smells(actions: list[dict]) -> list[dict]:
    out: list[dict] = []
    for a in actions:
        params = ci(a, "parameters") or []
        for p in params:
            if not isinstance(p, dict) or ci(p, "variable"):
                continue  # bound to a variable -> not an inline literal
            val = ci(p, "value")
            if not isinstance(val, str) or not val or _GUID_RE.match(val):
                continue  # GUIDs (e.g. a credential id literal) are expected, not secrets
            low = val.lower()
            if any(k in low for k in _SECRET_KEYWORDS) or (
                    len(val) >= 24 and _TOKEN_RE.match(val) and not val.startswith("<%")):
                out.append(_f("practice", "warn", "possible-inline-secret",
                              "a parameter holds a literal that looks like a secret; "
                              "secrets must live in the Credential Manager, not in the process",
                              "best-practices 2", _name(a)))
                break
    return out


def documented_intent(flow: dict) -> dict | None:
    """The process's documented intent (purpose, each action's purpose, areas) and its gaps,
    from the procesio tool's reader. None when that reader cannot be imported - the auditor
    stays usable on its own."""
    try:
        from tools.procesio.flowmodel import docs
    except Exception:  # noqa: BLE001 - tool package absent: degrade, never crash the audit
        return None
    try:
        return docs.read(flow, use_baseline=True)
    except Exception:  # noqa: BLE001 - unknown shape: skip rather than invent a finding
        return None


def _live_webhooks(flow: dict) -> int:
    hooks = ci(flow, "webhooks")
    return sum(1 for w in hooks if isinstance(w, dict) and not ci(w, "isObsoleted")) \
        if isinstance(hooks, list) else 0


def _dedupe(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """One copy per id (the first read). A folder of export bundles often holds the same process
    in two bundles; counted twice, every total and every caller sum would be inflated."""
    seen: dict[str, int] = {}
    kept, dups = [], {}
    for it in items or []:
        key = str(ci(it, "id") or "").strip().lower()
        if key and key in seen:
            dups.setdefault(key, {"id": ci(it, "id"), "title": ci(it, "title") or ci(it, "name"),
                                  "copies": 1})["copies"] += 1
            continue
        if key:
            seen[key] = 1
        kept.append(it)
    return kept, list(dups.values())


def census(flows: list[dict], forms: list[dict] | None = None,
           schedules: list[dict] | None = None, partial: str | None = None) -> dict:
    """The numbers an inherited workspace is judged by (IMPLEMENTATION-PATTERNS/05 O1), from the
    definitions of every process (and form, and schedule target): per-process rows, totals, finding
    counts, duplicate titles, calls nothing resolves and processes nothing here calls. Every count
    can be checked against the raw files a `workspace-dump` wrote."""
    flows, dup_flows = _dedupe(flows)
    forms, dup_forms = _dedupe(forms or [])
    rows: list[dict] = []
    by_code: dict[str, int] = {}
    fam_total = {fam: {"nodes": 0, "with_error_port": 0} for fam in _FAMILIES}
    totals = {"processes": len(flows), "actions": 0, "sql_nodes": 0, "inline_sql_nodes": 0,
              "error_ports": 0, "processes_with_error_port": 0, "processes_without_error_port": 0,
              "disabled_nodes": 0, "decisionals_without_default": 0,
              "decisionals_without_default_in_foreach": 0, "decisionals_error_as_default": 0,
              "skipped": {}}
    titles: dict[str, list] = {}
    for f in flows:
        rep = audit_process(f)
        s, st = rep["summary"], rep["summary"]["structure"]
        for fd in rep["findings"]:
            by_code[fd["code"]] = by_code.get(fd["code"], 0) + 1
        totals["actions"] += s["nonstructural_action_count"]
        totals["sql_nodes"] += st["sql_nodes"]
        totals["disabled_nodes"] += st["disabled_nodes"]
        for key in ("inline_sql_nodes", "error_ports", "decisionals_without_default",
                    "decisionals_without_default_in_foreach", "decisionals_error_as_default"):
            if st[key] is not None:
                totals[key] += st[key]
        for skip in st["skipped"]:
            totals["skipped"][skip] = totals["skipped"].get(skip, 0) + 1
        if st["error_ports"] is not None:
            totals["processes_with_error_port" if st["error_ports"] else
                   "processes_without_error_port"] += 1
        if st["error_ports"] is not None:      # coverage only where the ports are known
            for fam, c in st["error_ports_by_family"].items():
                fam_total[fam]["nodes"] += c["nodes"]
                fam_total[fam]["with_error_port"] += c["with_error_port"]
        title = str(ci(f, "title") or "").strip()
        titles.setdefault(title.lower(), []).append({"id": ci(f, "id"), "title": title})
        rows.append({"id": ci(f, "id"), "title": title,
                     "actions": s["nonstructural_action_count"],
                     "error_ports": st["error_ports"], "sql_nodes": st["sql_nodes"],
                     "inline_sql_nodes": st["inline_sql_nodes"],
                     "disabled_nodes": st["disabled_nodes"],
                     "decisionals_without_default": st["decisionals_without_default"],
                     "decisionals_error_as_default": st["decisionals_error_as_default"],
                     "findings_by_severity": s["findings_by_severity"]})
    totals["error_ports_by_family"] = fam_total
    out = {"totals": totals, "findings_by_code": dict(sorted(by_code.items())),
           "duplicate_titles": [v for v in titles.values() if len(v) > 1],
           "duplicate_ids": {"processes": dup_flows, "forms": dup_forms},
           "processes": sorted(rows, key=lambda r: r["title"].lower())}
    try:
        from tools.procesio.flowmodel import callers as _callers
    except Exception:  # noqa: BLE001 - tool package absent: no call graph, the rest still holds
        out["callers"] = {"skipped": "the procesio tool's call graph could not be imported"}
        return out
    # the call graph reads the Web API casing: an export bundle (PascalCase) is normalized first
    graph = _callers.call_graph([x for f in flows for x in _callers.flows_of(f)],
                                [_callers.form_of(x) for x in forms or []])
    schedules = [s for s in schedules if isinstance(s, dict)] if isinstance(schedules, list) else []
    scheduled = {str(s.get("targetProcess") or "").lower() for s in schedules}
    no_caller = []
    for r in rows:
        key = str(r["id"] or "").lower()
        c = graph["callers"].get(key) or {"forms": [], "processes": [], "mentions": []}
        flow = next((f for f in flows if str(ci(f, "id") or "").lower() == key), {})
        hooks = _live_webhooks(flow)
        r["callers"] = {"forms": len(c["forms"]), "processes": len(c["processes"]),
                        "mentions": len(c["mentions"]), "schedules": int(key in scheduled),
                        "webhooks": hooks}
        if not (c["forms"] or c["processes"] or c["mentions"] or key in scheduled or hooks):
            no_caller.append({"id": r["id"], "title": r["title"]})
    if partial:
        # only some processes were read: a call to an unread one looks unresolved, and a caller
        # among the unread ones is missing, so neither list means anything
        out["callers"] = {"forms_read": len(forms or []), "schedules_read": len(schedules),
                          "skipped_forms": graph["skipped"], "partial": partial,
                          "note": "only the processes matching the search were read: unresolved "
                                  "calls and processes with no caller are not reported"}
        return out
    out["callers"] = {"forms_read": len(forms or []), "schedules_read": len(schedules),
                      "unresolved": graph["unresolved"], "no_caller": no_caller,
                      "skipped_forms": graph["skipped"],
                      "note": "'no caller' is inferred, not verified: outside API callers and a "
                              "form's global JavaScript are not in these definitions"
                              + ("" if forms else "; no forms were read")
                              + ("" if schedules else "; no schedules were read")}
    return out


def audit_process(flow: dict) -> dict:
    """Full audit: correctness + practice findings + a summary + the documented intent."""
    correctness = correctness_findings(flow)
    practice, summary = _practice_findings(flow)
    findings = correctness + practice
    counts = {"fail": 0, "warn": 0, "info": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    summary["findings_by_severity"] = counts
    summary["title"] = ci(flow, "title") or ci(flow, "name")
    out = {"findings": findings, "summary": summary}
    doc = documented_intent(flow)
    if doc is not None:                   # what the process says it is for: read this first
        out["intent"] = {"purpose": doc["purpose"], "areas": doc["areas"],
                         "actions": [{"name": a["name"], "purpose": a["purpose"], "area": a["area"]}
                                     for a in doc["actions"]],
                         "notes": doc["notes"]}
    return out
