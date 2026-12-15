"""Deterministic canvas auto-layout actions.

`layout-flow` recomputes tidy positions for a flow's actions and writes them back into a
re-importable .procesio bundle. `layout-resource-map` positions the cross-process call
graph. `verify-layout` and `layout-report` measure a flow's current positions.

`--in` takes a file, '-' (stdin), raw JSON, or the id (GUID) of a live process, which is
then read from the workspace with --profile / --workspace-id (the only network call; the
layout itself is pure). A saved GET /api/Projects/{id} answer ({"flow": ...}) is unwrapped
first, so a reader never measures the envelope as an empty flow.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools._lib import fileroot
from tools.procesio.actiondef import ActionDef
from tools.procesio import errors
from tools.procesio.handlers.common import add_profile_arg
from tools.procesio.handlers.flowgraph import _process_id, load_flow
from tools.procesio.layout import adapter, report

_IN_HELP = (".procesio export or flow JSON: a path, '-' for stdin, raw JSON, or the id (GUID) "
            "of a live process, read from the workspace (with --workspace-id)")


def _flow_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)   # --profile / --workspace-id (for a live process id in --in)
    p.add_argument("--in", dest="in_path", required=True, help=_IN_HELP)
    p.add_argument("--flow-id", dest="flow_id",
                   help="which flow when the bundle has more than one")
    p.add_argument("--out", type=fileroot.arg, dest="out_path",
                   help="write the re-laid-out bundle here (omit to print it)")
    p.add_argument("--only", dest="only",
                   help="comma-separated action ids to reposition WITHOUT reshuffling the "
                        "rest (re-tidy just these; everything else stays byte-identical)")
    p.add_argument("--cluster", action="store_true",
                   help="cluster consecutive horizontal actions: fold a long run (>=5 "
                        "1-in/1-out actions, outside a For-Each) into a compact serpentine "
                        "grid to conserve space. Opt-in.")
    p.add_argument("--min-crossings", dest="min_crossings", action="store_true",
                   help="best-effort edge-crossing reduction: nudge movable actions to cut "
                        "line crossings (minimizes, not guaranteed zero). Opt-in.")
    p.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="emit the computed positions only; write/print nothing else")


def layout_flow(args) -> dict:
    obj = load_flow(args.in_path, args)
    only = [s.strip() for s in args.only.split(",") if s.strip()] if args.only else None
    res = adapter.layout_flow(obj, flow_id=args.flow_id, only=only, cluster=args.cluster,
                              minimize_crossings=args.min_crossings)
    summary = {"flow_id": res["flow_id"], "nodes_moved": res["nodes_moved"],
               "areas_resized": res["areas_resized"], "bbox": res["bbox"]}
    if args.dry_run:
        return {"result": {**summary, "positions": res["positions"], "areas": res["areas"]}}
    if args.out_path:
        Path(args.out_path).write_text(json.dumps(res["bundle"]), encoding="utf-8")
        return {"result": {**summary, "out": args.out_path}}
    return {"result": res["bundle"]}


def _verify_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)   # --profile / --workspace-id (for a live process id)
    p.add_argument("--in", dest="in_path",
                   help=_IN_HELP + ". Or pass --id instead.")
    p.add_argument("--id", dest="process_id",
                   help="a LIVE process id to verify (same as --in <id>; needs --workspace-id "
                        "when the profile's workspace is not the process's)")
    p.add_argument("--flow-id", dest="flow_id",
                   help="which flow when the bundle has more than one")


def _source(args) -> str:
    """--in, else --id (which must be a process GUID)."""
    if getattr(args, "in_path", None):
        return args.in_path
    pid = getattr(args, "process_id", None)
    if not pid:
        raise errors.UsageError(
            "pass --in <file | - | JSON | process id> or --id <process id> (+ --workspace-id)")
    if _process_id(pid) is None:
        raise errors.UsageError(f"--id {pid!r} is not a process id (a GUID)")
    return pid


def verify_layout(args) -> dict:
    obj = load_flow(_source(args), args, opt="--id" if not args.in_path else "--in")
    return {"result": adapter.verify_render(obj, flow_id=args.flow_id)}


def _rmap_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--in", dest="in_path", required=True,
                   help=".procesio export bundle: a path, '-' for stdin, or raw JSON")
    p.add_argument("--root-flow-id", dest="root_flow_id",
                   help="the LVL0 process to center the map on (optional)")
    p.add_argument("--levels", type=int, help="max depth each side (default: unlimited)")


def layout_resource_map(args) -> dict:
    # Offline only: the map is the call graph BETWEEN the flows of an export bundle, which one
    # live process cannot supply. load_flow refuses a process id with a pointed message.
    obj = load_flow(args.in_path)
    return {"result": adapter.layout_resource_map(
        obj, root_flow_id=args.root_flow_id, levels=args.levels)}


def _report_args(p: argparse.ArgumentParser) -> None:
    add_profile_arg(p)   # --profile / --workspace-id (for live --id fetch)
    p.add_argument("--in", dest="in_path",
                   help=_IN_HELP + ". Omit and pass --id to verify a LIVE process instead.")
    p.add_argument("--id", dest="process_id",
                   help="verify a LIVE process by id (needs --workspace-id); alternative to --in")
    p.add_argument("--flow-id", dest="flow_id",
                   help="which flow when the bundle has more than one")


def layout_report(client, args) -> dict:
    """Engine-agnostic layout verification: measure a laid-out flow's readability (overlaps,
    children-outside-frame, crossings, edge lengths, vertical rows, For-Each padding/size).
    Works on the OUTPUT of ANY layout engine (legacy or elk)."""
    obj = load_flow(_source(args), args, client=client,
                    opt="--id" if not args.in_path else "--in")
    return {"result": report.build_report(obj, flow_id=args.flow_id)}


ACTIONS = {
    "layout-flow": ActionDef(
        func=layout_flow, add_args=_flow_args, needs_client=False,
        description="Recompute tidy canvas positions for a flow (deterministic). Writes "
                    "positions back into a re-importable bundle (--out) or prints it. --in a "
                    "file, raw JSON, or a live process id (read only; relayout-process saves).",
    ),
    "layout-resource-map": ActionDef(
        func=layout_resource_map, add_args=_rmap_args, needs_client=False,
        description="Position the cross-process (process→process) call graph from a "
                    "bundle (offline).",
    ),
    "verify-layout": ActionDef(
        func=verify_layout, add_args=_verify_args, needs_client=False,
        description="Simulate the designer's rendering of a flow's positions and report "
                    "problems (container children outside their frame, node overlaps). Counts "
                    "`containers` (For Each frames), `areas` (canvas area shapes that group "
                    "actions) and `notes` (shapes holding no action) separately. --in a file, "
                    "raw JSON, or a live process id (or --id).",
    ),
    "layout-report": ActionDef(
        func=layout_report, add_args=_report_args, needs_client=True,
        description="Engine-agnostic layout verification: readability report for a laid-out "
                    "flow (hard issues + crossings, edge lengths, vertical rows, For-Each "
                    "padding/size). Works for ANY layout engine. Offline via --in, or LIVE "
                    "via --id (or --in <process id>) + --workspace-id.",
    ),
}
