"""audit action - static best-practice analysis of a process (no run), or a census of a workspace.

One process (`--process-id`): action count, slow actions, error ports counted from the real ports per
node family, inline SQL, disabled nodes, Decisionals without a Default, missing description, possible
inline secret, plus the designer-vs-runtime parity correctness findings.

A workspace (`--all`): the same audit on every process, summed into the numbers an inherited
workspace is judged by, with the call graph (forms, subprocesses, schedules, webhooks). It reads a
`workspace-dump` folder: `--dump` an existing one, or the action dumps the live workspace first
(`--out` keeps the raw files, so every number can be checked against them; without it the dump goes
to a temporary folder that is removed after reading). Read-only on the platform. A dump narrowed by
`--search` does not report unresolved calls or processes with no caller: it cannot see them.
"""
from __future__ import annotations

import argparse
import shutil
import tempfile

from agents._lib.actiondef import ActionDef
from agents.procesio import audit as auditlib
from agents.procesio import verifylib

_DUMP_TIMEOUT = 1800                     # seconds: one read per process, form and schedule


def _census(ctx, args) -> dict:
    from tools.procesio.handlers.census import load_dump
    scope = verifylib.scope_args(args.profile, args.workspace_id)
    folder, dumped, temporary = args.dump, None, False
    if not folder:
        temporary = not args.out
        folder = args.out or tempfile.mkdtemp(prefix="procesio-census-")
        extra = ["--search", args.search] if args.search else []
        try:
            dumped = ctx.invoke("procesio", "workspace-dump", "--out", folder, *extra, *scope,
                                timeout=_DUMP_TIMEOUT)
        except Exception:
            if temporary:
                shutil.rmtree(folder, ignore_errors=True)
            raise
    try:
        read = load_dump(folder)
    finally:
        # the raw definitions hold literal values and webhook ids: a dump nobody asked to keep
        # does not stay behind in a temp folder
        if temporary:
            shutil.rmtree(folder, ignore_errors=True)
    report = auditlib.census(read["flows"], read["forms"], read["schedules"],
                             partial=read.get("search"))
    report["source"] = {"folder": None if temporary else folder, "kept": not temporary,
                        "dumped": bool(dumped), "search": read.get("search"),
                        "truncated": {k: v for k, v in (read.get("truncated") or {}).items() if v},
                        "processes": len(read["flows"]), "forms": len(read["forms"]),
                        "schedules": len(read["schedules"]),
                        "errors": (dumped or {}).get("errors", []) + read["errors"]}
    if temporary:
        report["source"]["note"] = "the dump was temporary and is removed; pass --out <folder> to keep it"
    return report


def _audit(ctx, args) -> dict:
    if args.all or args.dump:
        return _census(ctx, args)
    if not args.process_id:
        from agents._lib.errors import UsageError
        raise UsageError("pass --process-id <id> for one process, or --all for the workspace")
    scope = verifylib.scope_args(args.profile, args.workspace_id)
    flow = verifylib._flow_from(
        ctx.invoke("procesio", "get-process", "--id", args.process_id, *scope))
    report = auditlib.audit_process(flow)
    report["process_id"] = args.process_id
    return report


def _args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--process-id", dest="process_id",
                   help="process (project) id to audit (or --all for the workspace)")
    p.add_argument("--all", action="store_true",
                   help="census of the whole workspace: every process audited and summed, with "
                        "callers, duplicate titles and calls nothing resolves")
    p.add_argument("--dump",
                   help="census of a workspace-dump folder, read offline (implies --all)")
    p.add_argument("--out",
                   help="with --all: write the live dump here and keep it (default: a temporary "
                        "folder, removed after reading)")
    p.add_argument("--search", help="with --all: only processes whose name matches")
    p.add_argument("--profile", help="procesio credential profile to use")
    p.add_argument("--workspace-id", dest="workspace_id",
                   help="workspace GUID the process lives in (required whenever it "
                        "is not the profile's default workspace)")


ACTIONS = {
    "audit": ActionDef(
        func=_audit, context=True, add_args=_args,
        description="Static best-practice + correctness audit of a process (action count, slow "
                    "actions, error ports per node family, inline SQL, disabled nodes, Decisionals "
                    "without a Default, inline secrets, designer-vs-runtime parity), or with --all "
                    "a census of the whole workspace (--dump a workspace-dump folder, else it dumps "
                    "first) with its call graph."),
}
