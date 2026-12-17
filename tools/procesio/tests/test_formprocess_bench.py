"""formprocess-bench: publish + synchronous launch through the FormProcess routes, timed.

No live calls: a fake client answers the two routes, so the test pins the call sequence,
the workspace header, the aggregation and the error path."""
from __future__ import annotations

import argparse
import json

from tools.procesio.handlers import formprocess as fp


class FakeClient:
    profile = {"workspace_id": "ws-profile"}

    def __init__(self, launch_status=200):
        self.calls = []
        self.launch_status = launch_status

    def request_bytes(self, method, path, *, query=None, body=None, headers=None, timeout=None):
        self.calls.append((method, path, dict(headers or {}), body, dict(query or {})))
        if path.endswith("/publish"):
            return 200, json.dumps({"id": "11111111-2222-3333-4444-555555555555"}).encode(), {}
        if path.endswith("/launch"):
            if self.launch_status != 200:
                return self.launch_status, b'{"message":"no"}', {}
            return 200, json.dumps({"variables": [{"name": "y", "defaultValue": "pong"}]}).encode(), {}
        return 404, b"", {}


def _args(**kw):
    base = dict(form_id="f1", process_id="p1", payload='{"x":"a"}', fill=None, runs=3,
                concurrency=1, warmup=0, anonymous=False, timeout=30, sample_chars=100,
                workspace_id="ws-1", profile=None)
    base.update(kw)
    return argparse.Namespace(**base)


def test_bench_publishes_then_launches_with_workspace_header():
    c = FakeClient()
    out = fp.formprocess_bench(c, _args())
    assert out["ok"] == 3 and out["failed"] == 0
    paths = [p for _, p, _, _, _ in c.calls]
    assert paths[0] == "/api/FormProcess/f1/p1/publish"
    assert paths[1] == "/api/FormProcess/f1/11111111-2222-3333-4444-555555555555/launch"
    assert all(h.get("formTemplateWorkspaceId") == "ws-1" for _, _, h, _, _ in c.calls)
    assert c.calls[1][4]["runSynchronous"] == "true"
    assert out["total_ms"]["n"] == 3 and out["sample_response"].startswith('{"variables"')


def test_bench_fill_builds_large_input():
    c = FakeClient()
    fp.formprocess_bench(c, _args(runs=1, fill=["s=2048"], payload=None))
    body = c.calls[0][3]
    assert body == {"s": "x" * 2048}


def test_bench_reports_launch_failure():
    c = FakeClient(launch_status=401)
    out = fp.formprocess_bench(c, _args(runs=2))
    assert out["ok"] == 0 and out["failed"] == 2
    assert out["errors"][0]["stage"] == "launch" and out["errors"][0]["status"] == 401
    assert out["total_ms"] is None


def test_bench_is_registered():
    assert "formprocess-bench" in fp.ACTIONS
