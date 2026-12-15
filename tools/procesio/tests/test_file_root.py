"""Under a file root (AAT_FILE_ROOT) every path a caller of the procesio tool names stays in it.

The guard itself is tools/_lib/fileroot.py (tests beside it). This file is about the tool using
it everywhere: each argument that is a path is tried with a path that is absolute, one that
climbs out with `..`, one that goes out through a link, and one that is valid; the places where a
handler works a path out for itself are tried the same way; and one test fails when a new
argument looks like a path and nobody has said whether it is one."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools._lib import fileroot
from tools._lib.tests.test_fileroot import link_folder
from tools.procesio import client as client_module
from tools.procesio import errors, main
from tools.procesio.handlers import census, files, flowgraph, form_chains, form_replica, transport

PATH_TYPES = (fileroot.arg, fileroot.arg_or_stdin, fileroot.keyed_arg)

# Arguments that can be a path OR something else (a live id, raw JSON), so the parser cannot
# convert them: the handler resolves the value where it treats it as a path. Each is covered by
# a test of its own below.
HANDLER_RESOLVED = {
    ("inspect-flow", "--in"), ("read-flow-graph", "--in"), ("flow-digest", "--in"),
    ("form-digest", "--in"), ("form-digest", "--processes"), ("form-replica", "--in"),
    ("layout-flow", "--in"), ("layout-report", "--in"), ("layout-resource-map", "--in"),
    ("verify-layout", "--in"),
}

# Arguments whose NAME looks like a path and that are not one. Saying so here is deliberate: a
# new argument that looks like a path fails the last test until it is typed or listed.
NOT_A_PATH = {
    ("request", "--path"): "the endpoint path of the request",
    ("ui-screenshot", "--path"): "an app route",
    ("file-download", "--file-path"): "the path field of a PROCESIO file object, sent to the API",
    ("customaction-upload", "--icon-path"): "an icon name or URL, sent as a header",
    ("form-set-element-chains", "--plan"): "the plan as inline JSON",
    ("export", "--processes"): "process names or ids",
    ("sql-convert", "--output-variable"): "a flow variable",
}

_LOOKS_LIKE_A_PATH = re.compile(
    r"(^|-)(file|path|dir|folder|out|output|in|pdf|mocks|plan|procs|names|processes)($|-)")


def _arguments():
    """(action name, option, argparse action) for every value-taking option of every action."""
    for name, defn in sorted(main.ACTIONS.items()):
        parser = argparse.ArgumentParser(prog=name, add_help=False)
        defn.add_args(parser)
        for action in parser._actions:
            if action.nargs == 0 or not action.option_strings:
                continue
            yield name, action.option_strings[0], action


PATH_ARGUMENTS = [(name, option) for name, option, action in _arguments() if action.type in PATH_TYPES]
_KEYED = {(name, option) for name, option, action in _arguments() if action.type is fileroot.keyed_arg}


def _argv(name: str, option: str, value: str) -> list[str]:
    """An argument list for the action that gives `value` to `option` and something to every
    other required option, so that a parse reaches the end."""
    parser = argparse.ArgumentParser(prog=name, add_help=False)
    main.ACTIONS[name].add_args(parser)
    argv = [option, f"Var={value}" if (name, option) in _KEYED else value]
    for action in parser._actions:
        if not action.required or not action.option_strings or action.option_strings[0] == option:
            continue
        if action.nargs == 0:
            argv.append(action.option_strings[0])
        else:
            filler = (str(action.choices[0]) if action.choices
                      else "1" if action.type in (int, float) else "x")
            argv += [action.option_strings[0], filler]
    return argv


def _parse(name: str, argv: list[str]) -> argparse.Namespace:
    parser = main._Parser(prog=name)
    main.ACTIONS[name].add_args(parser)
    return parser.parse_args(argv)


@pytest.fixture
def root(tmp_path, monkeypatch):
    inside = tmp_path / "root"
    (inside / "sub").mkdir(parents=True)
    (inside / "sub" / "in.json").write_text('{"ok": true}', encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.json").write_text('{"secret": true}', encoding="utf-8")
    monkeypatch.setenv(fileroot.ENV, str(inside))
    monkeypatch.chdir(outside)
    return Path(os.path.realpath(inside))


@pytest.fixture
def way_out(root):
    """A link inside the root that leads to the folder beside it."""
    if not link_folder(root / "way-out", root.parent / "outside"):
        pytest.skip("this system makes neither a symbolic link nor a junction")
    return "way-out/secret.json"


def _no_client(profile):
    raise AssertionError("the path was not refused before the action reached PROCESIO")


# --- every argument that is a path ----------------------------------------------------------------

def test_the_tool_has_the_path_arguments_this_file_was_written_for():
    """A guard against the table below going empty without anyone noticing."""
    assert len(PATH_ARGUMENTS) >= 80
    assert {"export", "import", "file-download", "form-set-code", "request"} <= {n for n, _ in PATH_ARGUMENTS}


@pytest.mark.parametrize("name, option", PATH_ARGUMENTS)
def test_a_path_argument_refuses_what_leaves_the_root(root, name, option):
    absolute = str(root.parent / "outside" / "secret.json")
    for value in (absolute, "../outside/secret.json", "sub/../../outside/secret.json"):
        with pytest.raises(fileroot.PathOutsideRoot):
            main.dispatch(name, _argv(name, option, value), client_builder=_no_client)


@pytest.mark.parametrize("name, option", PATH_ARGUMENTS)
def test_a_path_argument_refuses_a_link_that_leads_out(root, way_out, name, option):
    with pytest.raises(fileroot.PathOutsideRoot):
        main.dispatch(name, _argv(name, option, way_out), client_builder=_no_client)


@pytest.mark.parametrize("name, option", PATH_ARGUMENTS)
def test_a_path_argument_takes_a_relative_path_from_the_root(root, name, option):
    parsed = _parse(name, _argv(name, option, "sub/in.json"))
    action = next(a for n, o, a in _arguments() if (n, o) == (name, option))
    got = getattr(parsed, action.dest)
    got = got[0] if isinstance(got, list) else got
    expected = str(root / "sub" / "in.json")
    assert got == (f"Var={expected}" if (name, option) in _KEYED else expected)


@pytest.mark.parametrize("name, option", PATH_ARGUMENTS)
def test_without_a_root_a_path_argument_is_what_the_caller_wrote(monkeypatch, name, option):
    monkeypatch.delenv(fileroot.ENV, raising=False)
    parsed = _parse(name, _argv(name, option, "../anywhere/in.json"))
    action = next(a for n, o, a in _arguments() if (n, o) == (name, option))
    got = getattr(parsed, action.dest)
    got = got[0] if isinstance(got, list) else got
    assert got == ("Var=../anywhere/in.json" if (name, option) in _KEYED else "../anywhere/in.json")


def test_the_refusal_is_reported_with_its_own_code(root):
    with pytest.raises(fileroot.PathOutsideRoot) as refused:
        main.dispatch("import", ["--file", "../outside/secret.json"], client_builder=_no_client)
    code, message, details, exit_code = errors.classify(refused.value)
    assert code == "path_outside_root" and exit_code == 2
    assert details == {"path": "../outside/secret.json"}
    assert str(root.parent) not in message


def test_standard_input_is_still_standard_input(root):
    parsed = _parse("repair-datastore-mapper", ["--in", "-"])
    assert parsed.in_path == "-"


# --- @path in a JSON argument ---------------------------------------------------------------------

def test_an_at_path_is_read_from_the_root(root):
    assert client_module.parse_json_arg("@sub/in.json", "body") == {"ok": True}
    assert client_module.parse_json_arg('{"inline": 1}', "body") == {"inline": 1}


@pytest.mark.parametrize("value", ["@../outside/secret.json", "@sub/../../outside/secret.json"])
def test_an_at_path_that_leaves_the_root_is_refused(root, value):
    with pytest.raises(fileroot.PathOutsideRoot):
        client_module.parse_json_arg(value, "body")
    with pytest.raises(fileroot.PathOutsideRoot):
        client_module.parse_json_arg("@" + str(root.parent / "outside" / "secret.json"), "body")


def test_an_at_path_through_a_link_that_leads_out_is_refused(root, way_out):
    with pytest.raises(fileroot.PathOutsideRoot):
        client_module.parse_json_arg("@" + way_out, "body")


def test_an_at_path_reaches_an_action_through_the_shared_loader(root):
    with pytest.raises(fileroot.PathOutsideRoot):
        main.dispatch("request", ["--method", "POST", "--path", "/api/x",
                                  "--body", "@../outside/secret.json"],
                      client_builder=lambda profile: SimpleNamespace(workspace_id=None))


# --- a value that is a path or something else: the handler resolves it ----------------------------

ESCAPES = ["../outside/secret.json", "sub/../../outside/secret.json"]


@pytest.mark.parametrize("value", ESCAPES)
def test_the_flow_loader_refuses_a_path_that_leaves_the_root(root, value):
    """`--in` of inspect-flow, read-flow-graph and the four layout actions goes through it."""
    with pytest.raises(fileroot.PathOutsideRoot):
        flowgraph._load_in(value)
    with pytest.raises(fileroot.PathOutsideRoot):
        flowgraph._load_in(str(root.parent / "outside" / "secret.json"))


def test_the_flow_loader_refuses_a_link_that_leads_out(root, way_out):
    with pytest.raises(fileroot.PathOutsideRoot):
        flowgraph._load_in(way_out)


def test_the_flow_loader_reads_a_file_in_the_root_and_leaves_raw_json_alone(root):
    assert flowgraph._load_in("sub/in.json") == '{"ok": true}'
    raw = '{"actions": [], "note": "../outside/secret.json"}'
    assert flowgraph._load_in(raw) == raw          # raw JSON that mentions a path is not a path


@pytest.mark.parametrize("name", ["inspect-flow", "read-flow-graph", "layout-flow", "layout-report",
                                  "layout-resource-map", "verify-layout"])
def test_the_actions_that_take_a_flow_refuse_a_path_that_leaves_the_root(root, name):
    argv = _argv(name, "--in", "../outside/secret.json")
    # Some of these build their client before they read --in (a process id is also accepted).
    # The client here has no way to call PROCESIO, so reaching it would fail differently.
    with pytest.raises(fileroot.PathOutsideRoot):
        main.dispatch(name, argv, client_builder=lambda profile: SimpleNamespace(workspace_id="ws"))


@pytest.mark.parametrize("name, option", [("flow-digest", "--in"), ("form-digest", "--in")])
@pytest.mark.parametrize("value", ESCAPES)
def test_a_digest_refuses_an_input_that_leaves_the_root(root, name, option, value):
    with pytest.raises(fileroot.PathOutsideRoot):
        main.dispatch(name, _argv(name, option, value), client_builder=_no_client)


def test_a_digest_refuses_inputs_through_a_link_that_leads_out(root, way_out):
    for name in ("flow-digest", "form-digest"):
        with pytest.raises(fileroot.PathOutsideRoot):
            main.dispatch(name, ["--in", "way-out"], client_builder=_no_client)
    with pytest.raises(fileroot.PathOutsideRoot):
        main.dispatch("form-digest", ["--in", "sub", "--processes", "way-out"],
                      client_builder=_no_client)


def test_a_form_digest_refuses_a_process_folder_that_leaves_the_root(root):
    with pytest.raises(fileroot.PathOutsideRoot):
        main.dispatch("form-digest", ["--in", "sub", "--processes", "../outside"],
                      client_builder=_no_client)


def test_a_flow_digest_reads_a_folder_in_the_root(root):
    (root / "flows").mkdir()
    (root / "flows" / "one.json").write_text(
        json.dumps({"flow": {"id": "f1", "title": "One", "actions": []}}), encoding="utf-8")
    result = main.dispatch("flow-digest", ["--in", "flows", "--out", "digest"])
    assert (root / "digest" / "INDEX.md").is_file()
    assert not (root.parent / "outside" / "digest").exists()
    assert str(root) not in json.dumps(result)


def _replica_args(in_path: str) -> SimpleNamespace:
    return SimpleNamespace(in_path=in_path, code_css=None, code_js=None, offline=True, procs=None,
                           mocks=None, plan=None, profile=None, environment=None, workspace_id=None)


@pytest.mark.parametrize("value", ESCAPES)
def test_the_form_replica_refuses_a_form_file_that_leaves_the_root(root, value):
    with pytest.raises(fileroot.PathOutsideRoot):
        form_replica.load_inputs(_replica_args(value))


def test_the_form_replica_refuses_a_link_that_leads_out(root, way_out):
    with pytest.raises(fileroot.PathOutsideRoot):
        form_replica.load_inputs(_replica_args(way_out))


def test_the_form_replica_reads_a_form_file_in_the_root(root):
    (root / "form.json").write_text(json.dumps({"id": "f", "name": "F", "data": {"elements": []}}),
                                    encoding="utf-8")
    (root / "form.code.json").write_text(json.dumps({"css": "a{}", "javascript": ""}), encoding="utf-8")
    loaded = form_replica.load_inputs(_replica_args("form.json"))
    assert loaded["code"]["css"] == "a{}"


# --- a path the handler builds from something the caller wrote ------------------------------------

def test_a_dump_index_cannot_name_a_file_outside_the_root(root):
    dump = root / "dump"
    dump.mkdir()
    (dump / "INDEX.json").write_text(json.dumps(
        {"files": [{"file": "../../outside/secret.json"}]}), encoding="utf-8")
    with pytest.raises(fileroot.PathOutsideRoot):
        census.load_dump(str(dump))


def test_a_plan_cannot_name_a_script_outside_the_root(root, monkeypatch):
    (root / "plan.json").write_text("{}", encoding="utf-8")
    args = SimpleNamespace(plan=json.dumps({"chains": [{"element": "x"}]}), plan_file=None)
    assert form_chains._load_plan(args)["_base"] == str(root)      # not the current directory
    source = Path(form_chains.__file__).read_text(encoding="utf-8")
    joined = 'path = body if os.path.isabs(body) else os.path.join(plan["_base"], body)'
    assert source.index(joined) < source.index("path = fileroot.resolve(path)") < \
        source.index("with open(path, encoding=\"utf-8\") as f:\n                    new_events.append(_js_event(f.read()")


class _DownloadClient:
    workspace_id = "ws"

    def __init__(self, disposition: str):
        self.disposition = disposition

    def request_bytes(self, method, path, query=None, headers=None, body=None):
        return 200, b"content", {"Content-Disposition": self.disposition, "Content-Type": "text/plain"}


def _download_args(out=None) -> SimpleNamespace:
    return SimpleNamespace(file_path="flow/flow-1/flow-instance-2/variable-3/file-4",
                           variable_id="3", instance_id="2", flow_template_id="1",
                           from_run=None, var=None, out=out, is_archived=False)


def test_a_download_lands_in_the_root_when_no_place_is_given(root):
    result = files.file_download(_DownloadClient('attachment; filename="report.txt"'), _download_args())
    assert (root / "report.txt").read_bytes() == b"content"
    assert not (root.parent / "outside" / "report.txt").exists()      # not the current directory
    assert fileroot.relative_names(result)["path"] == "report.txt"


def test_a_file_name_from_the_server_cannot_carry_a_download_out_of_the_root(root):
    with pytest.raises(fileroot.PathOutsideRoot):
        files.file_download(_DownloadClient('attachment; filename="../../outside/planted.txt"'),
                            _download_args(out=str(root / "sub")))
    assert not (root.parent / "outside" / "planted.txt").exists()


def test_an_export_without_a_name_lands_in_the_root(root, monkeypatch):
    class Client:
        workspace_id = "ws"
        profile = {}

        def request_bytes(self, method, path, body=None):
            return 200, b'{"Flows": []}', {}

    monkeypatch.setattr(transport, "_resolve", lambda client, spec, *rest: (["id-1"] if spec else [], []))
    result = main.dispatch("export", ["--processes", "all"], client_builder=lambda profile: Client())
    assert (root / "procesio-export.procesio").is_file()
    assert not (root.parent / "outside" / "procesio-export.procesio").exists()
    assert str(root) not in json.dumps(result)


def test_the_usage_guide_is_not_written_into_the_tool_under_a_root(root):
    result = main.dispatch("usage-guide", ["--check"])
    assert result["path"] == "USAGE-GUIDE.md" or not os.path.isabs(result["path"])


# --- what a result says about a file --------------------------------------------------------------

def test_a_result_names_a_written_file_relative_to_the_root(root):
    (root / "pack.procesio").write_text(json.dumps({"Flows": []}), encoding="utf-8")
    (root / "out").mkdir()
    result = main.dispatch("strip-webhook-bindings", ["--in", "pack.procesio", "--out", "out/clean.procesio"])
    assert (root / "out" / "clean.procesio").is_file()
    assert result["result"]["written"] == "out/clean.procesio"


def test_without_a_root_a_result_is_untouched(monkeypatch, tmp_path):
    monkeypatch.delenv(fileroot.ENV, raising=False)
    pack = tmp_path / "pack.procesio"
    pack.write_text(json.dumps({"Flows": []}), encoding="utf-8")
    out = tmp_path / "clean.procesio"
    result = main.dispatch("strip-webhook-bindings", ["--in", str(pack), "--out", str(out)])
    assert result["result"]["written"] == str(out)


# --- nothing that looks like a path is left undecided ---------------------------------------------

def test_every_argument_that_looks_like_a_path_is_typed_or_accounted_for():
    undecided = []
    for name, option, action in _arguments():
        if not _LOOKS_LIKE_A_PATH.search(option.lstrip("-")):
            continue
        if action.type in PATH_TYPES or (name, option) in HANDLER_RESOLVED or (name, option) in NOT_A_PATH:
            continue
        undecided.append(f"{name} {option}")
    assert undecided == [], (
        "these arguments look like paths. Give each `type=fileroot.arg` (or keyed_arg / "
        "arg_or_stdin), or resolve it in the handler and list it in HANDLER_RESOLVED with a "
        "test, or list it in NOT_A_PATH with the reason: " + ", ".join(undecided))


def test_the_lists_in_this_file_name_arguments_that_exist():
    known = {(name, option) for name, option, _ in _arguments()}
    assert HANDLER_RESOLVED <= known, sorted(HANDLER_RESOLVED - known)
    assert set(NOT_A_PATH) <= known, sorted(set(NOT_A_PATH) - known)
    typed = set(PATH_ARGUMENTS)
    assert not (HANDLER_RESOLVED & typed) and not (set(NOT_A_PATH) & typed)
