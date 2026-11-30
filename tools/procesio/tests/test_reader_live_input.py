"""Flow readers on a live process id and on an API envelope - zero live HTTP.

Three gaps agents hit, each pinned here:
  * read-flow-graph / inspect-flow on a live process id answered an EMPTY graph with exit 0:
    GET /api/Projects/{id} wraps the flow as {"flow": {...}} and the reader read the envelope.
  * verify-layout took no process id and refused --profile / --workspace-id.
  * verify-layout counted only For Each frames as `areas`, so a flow with canvas area shapes
    reported 0.
The live GET is faked by patching flowgraph._fetch_live (or a FakeSession for the actions that
hold a client).
"""
from __future__ import annotations

import json

import pytest

from tools.procesio import errors, main
from tools.procesio.client import ProcesioClient
from tools.procesio.handlers import flowgraph
from tools.procesio.tests.conftest import FakeResp, FakeSession

PID = "7bd43a7e-6f9b-4e9b-bf99-93f9560d438e"
WS = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
APIKEY = {"type": "apikey", "key": "N", "value": "V"}


def _act(aid, tmpl, x, y, ports=(), parent=None, area=None, name=None):
    cd = {"type": "area" if area else "square", "name": name or tmpl,
          "position": {"x": x, "y": y}}
    if area:
        cd["areaSize"] = {"width": area[0], "height": area[1]}
    return {"id": aid, "actionTemplateName": tmpl, "parentId": parent, "customData": cd,
            "ports": [{"sourceId": aid, "destinationId": d, "type": 0} for d in ports]}


def _flow(shapes=None):
    """Start -> A -> B -> Stop plus a For Each with one child; two canvas areas (one split into
    a '(cont.)' rectangle) and one free note."""
    acts = [
        _act("s", "Start", 0, 0, ports=["a"]),
        _act("a", "Javascript", 200, 0, ports=["b"]),
        _act("b", "Javascript", 400, 0, ports=["fe"]),
        _act("fe", "For Each", 600, -40, ports=["t"], area=(200, 140), name="For Each"),
        _act("c", "Javascript", 60, 50, parent="fe"),
        _act("t", "Stop", 900, 0),
    ]
    flow = {"id": PID, "title": "Demo", "actions": acts, "variables": []}
    if shapes is not None:
        flow["canvasData"] = {"x": 0, "y": 0, "zoom": 1, "shapes": shapes}
    return flow


def _shape(sid, title, x, y, w, h, text=""):
    return {"id": sid, "kind": 0, "position": {"x": x, "y": y},
            "dimension": {"width": w, "height": h}, "title": title, "text": text, "zIndex": -500}


SHAPES = [
    _shape("r1", "Prepare", 150, -60, 180, 160),             # holds a
    _shape("r2", "Prepare (cont.)", 350, -60, 180, 160),     # holds b: same area
    _shape("r3", "Loop", 560, -90, 300, 260),                # holds the For Each
    _shape("n1", "A note", 2000, 2000, 100, 60),             # holds nothing: a note
]


@pytest.fixture
def live(monkeypatch):
    """Patch the live GET: {route+id: answer}; records the args each call saw."""
    answers: dict = {}
    seen: list = []

    def fake(args, rid, route="/api/Projects/", client=None):
        seen.append({"id": rid, "route": route,
                     "workspace_id": getattr(args, "workspace_id", None), "client": client})
        return answers.get(rid)

    monkeypatch.setattr(flowgraph, "_fetch_live", fake)
    return answers, seen


# -- read-flow-graph / inspect-flow ------------------------------------------

def test_read_flow_graph_on_a_live_id_reads_the_flow_inside_the_envelope(live):
    answers, seen = live
    answers[PID] = {"flow": _flow()}
    out = main.dispatch("read-flow-graph", ["--in", PID, "--workspace-id", WS])
    g = out["result"]
    assert g["flow_id"] == PID and g["title"] == "Demo"
    assert len(g["nodes"]) == 6 and g["start_id"] == "s" and g["edges"]
    assert seen[0]["workspace_id"] == WS


def test_inspect_flow_on_a_live_id_is_not_empty(live):
    answers, _ = live
    answers[PID] = {"flow": _flow()}
    out = main.dispatch("inspect-flow", ["--in", PID])
    assert out["result"]["counts"]["actions"] == 6


def test_a_live_id_that_returns_no_flow_fails_loudly(live):
    answers, _ = live
    answers[PID] = None                       # what an empty 200 / 204 parses to
    with pytest.raises(errors.UsageError, match=f"process {PID} returned no flow"):
        main.dispatch("read-flow-graph", ["--in", PID, "--workspace-id", WS])


def test_json_that_is_not_a_flow_fails_instead_of_an_empty_graph():
    with pytest.raises(errors.UsageError, match="holds no flow"):
        main.dispatch("read-flow-graph", ["--in", '{"something": {"else": 1}}'])


@pytest.mark.parametrize("wrap", [
    lambda f: {"flow": f},
    lambda f: {"result": {"flow": f}},          # a saved get-projects-by-id answer
    lambda f: {"Flow": f},
])
def test_a_saved_envelope_file_is_unwrapped(tmp_path, wrap):
    p = tmp_path / "proc.json"
    p.write_text(json.dumps(wrap(_flow())), encoding="utf-8")
    out = main.dispatch("read-flow-graph", ["--in", str(p)])
    assert out["result"]["flow_id"] == PID and len(out["result"]["nodes"]) == 6


def test_a_bundle_is_left_as_it_is():
    bundle = {"Flows": [_flow()]}
    assert flowgraph.unwrap_flow(bundle) is bundle
    out = main.dispatch("read-flow-graph", ["--in", json.dumps(bundle)])
    assert out["result"]["flow_id"] == PID


# -- verify-layout -------------------------------------------------------------

def test_verify_layout_accepts_a_live_process_id_and_the_profile_args(live):
    answers, seen = live
    answers[PID] = {"flow": _flow()}
    out = main.dispatch("verify-layout",
                        ["--in", PID, "--profile", "account", "--workspace-id", WS])
    assert out["result"]["nodes"] == 6
    assert seen[0]["id"] == PID and seen[0]["workspace_id"] == WS


def test_verify_layout_accepts_id_as_an_alternative_to_in(live):
    answers, _ = live
    answers[PID] = {"flow": _flow()}
    out = main.dispatch("verify-layout", ["--id", PID])
    assert out["result"]["nodes"] == 6


def test_verify_layout_still_reads_a_file(tmp_path):
    p = tmp_path / "f.json"
    p.write_text(json.dumps(_flow()), encoding="utf-8")
    assert main.dispatch("verify-layout", ["--in", str(p)])["result"]["nodes"] == 6


def test_verify_layout_without_input_is_a_usage_error():
    with pytest.raises(errors.UsageError, match="--in"):
        main.dispatch("verify-layout", [])


def test_verify_layout_refuses_an_id_that_is_not_a_guid():
    with pytest.raises(errors.UsageError, match="not a process id"):
        main.dispatch("verify-layout", ["--id", "my-process"])


def test_verify_layout_counts_canvas_areas_apart_from_for_each_frames(live):
    answers, _ = live
    answers[PID] = {"flow": _flow(SHAPES)}
    r = main.dispatch("verify-layout", ["--in", PID])["result"]
    assert r["containers"] == 1                  # the For Each frame
    assert r["areas"] == 2                       # Prepare (+ its cont. rectangle) and Loop
    assert [a["title"] for a in r["area_titles"]] == ["Prepare", "Loop"]
    assert r["area_titles"][0]["actions"] == 2
    assert r["area_shapes"] == 3 and r["notes"] == 1


def test_verify_layout_without_canvas_shapes_reports_zero_areas_and_the_frame():
    r = main.dispatch("verify-layout", ["--in", json.dumps(_flow())])["result"]
    assert r["areas"] == 0 and r["containers"] == 1 and r["notes"] == 0


def test_canvas_areas_read_a_pascal_case_export_with_a_string_canvas():
    flow = _flow(SHAPES)
    export = {"Id": flow["id"], "Actions": [
        {"Id": a["id"], "ParentId": a["parentId"], "CustomData": json.dumps(a["customData"]),
         "Ports": [{"SourceId": p["sourceId"], "DestinationId": p["destinationId"]}
                   for p in a["ports"]]} for a in flow["actions"]],
        "CanvasData": json.dumps(flow["canvasData"])}
    from tools.procesio.layout import adapter
    r = adapter.canvas_areas(export)
    assert r["areas"] == 2 and r["notes"] == 1


# -- the other layout readers --------------------------------------------------

def test_layout_report_reads_a_live_id_in_in_through_its_own_client():
    sess = FakeSession(queue=[FakeResp(200, {"flow": _flow()})])
    out = main.dispatch("layout-report", ["--in", PID, "--workspace-id", WS],
                        client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t",
                                                                   session=sess))
    assert out["result"]["flow_id"] == PID
    assert sess.calls[0]["url"].endswith(f"/api/Projects/{PID}")


def test_layout_report_by_id_still_works():
    sess = FakeSession(queue=[FakeResp(200, {"flow": _flow()})])
    out = main.dispatch("layout-report", ["--id", PID],
                        client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t",
                                                                   session=sess))
    assert out["result"]["metrics"]["nodes"] == 6


def test_layout_flow_dry_run_on_a_live_id(live):
    answers, _ = live
    answers[PID] = {"flow": _flow()}
    r = main.dispatch("layout-flow", ["--in", PID, "--dry-run"])["result"]
    assert r["flow_id"] == PID and r["nodes_moved"] == 6


def test_layout_resource_map_names_why_it_refuses_a_process_id():
    with pytest.raises(errors.UsageError, match="is a process id"):
        main.dispatch("layout-resource-map", ["--in", PID])
