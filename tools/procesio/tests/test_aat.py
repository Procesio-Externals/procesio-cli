"""PROCESIO AI (AAT) actions: send a turn or a goal, wait, measure. Faked client, zero live HTTP."""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import pytest

from tools.procesio import errors, main
from tools.procesio.client import ProcesioClient
from tools.procesio.handlers import aat
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V"}


def _builder(session):
    return lambda prof: ProcesioClient(profile=APIKEY, name="t", session=session)


def _body(call):
    raw = call.get("json") if call.get("json") is not None else call.get("data")
    return json.loads(raw) if isinstance(raw, (str, bytes)) else raw


class _Clock:
    """A monotonic clock that only moves when the code under test sleeps."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


class _FakeClient:
    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.posts = []
        self.gets = []

    def post(self, path, body=None, query=None, **kw):
        self.posts.append((path, body))
        return {"status": "queued"}

    def get(self, path, query=None, **kw):
        self.gets.append(path)
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return {"status": status, "createdAt": "2026-11-24T14:38:44.259+00:00",
                "finishedAt": "2026-11-24T14:38:50.753+00:00", "resultSummary": "READY"}


def _ask_ns(**kw):
    base = dict(message="hi", message_file=None, session_id=None, no_wait=False,
                timeout=60, poll_interval=5)
    base.update(kw)
    return SimpleNamespace(**base)


def test_ask_posts_caller_minted_ids_and_waits_for_a_terminal_status():
    client, clock = _FakeClient(["queued", "processing", "done"]), _Clock()
    out = aat.aat_ask(client, _ask_ns(), sleep=clock.sleep, clock=clock)
    path, body = client.posts[0]
    assert path == "/api/aat/messages"
    uuid.UUID(body["messageId"]), uuid.UUID(body["sessionId"])
    assert body["message"] == "hi"
    assert client.gets == [f"/api/aat/messages/{body['messageId']}"] * 3
    assert out["status"] == "done" and out["timed_out"] is False and out["polls"] == 3
    assert [s for _, s in out["transitions"]] == ["queued", "processing", "done"]
    assert out["timing"]["server_s"] == 6.5
    assert out["timing"]["wall_s"] == 10.0


def test_ask_continues_a_given_session():
    client, clock = _FakeClient(["done"]), _Clock()
    out = aat.aat_ask(client, _ask_ns(session_id="s-1"), sleep=clock.sleep, clock=clock)
    assert client.posts[0][1]["sessionId"] == "s-1" and out["sessionId"] == "s-1"


def test_ask_no_wait_returns_without_polling():
    client = _FakeClient(["queued"])
    out = aat.aat_ask(client, _ask_ns(no_wait=True))
    assert client.gets == [] and out["accepted"] == {"status": "queued"} and "status" not in out


def test_ask_stops_at_the_timeout_and_says_so():
    client, clock = _FakeClient(["queued"]), _Clock()
    out = aat.aat_ask(client, _ask_ns(timeout=12, poll_interval=5), sleep=clock.sleep, clock=clock)
    assert out["timed_out"] is True and out["status"] == "queued" and out["polls"] == 4


def test_unknown_status_counts_as_terminal_rather_than_hanging():
    client, clock = _FakeClient(["queued", "failed_permanently"]), _Clock()
    out = aat.aat_ask(client, _ask_ns(), sleep=clock.sleep, clock=clock)
    assert out["status"] == "failed_permanently" and out["timed_out"] is False


def test_message_file_is_read_as_utf8(tmp_path):
    f = tmp_path / "m.txt"
    f.write_text("Construiește un proces – „test”", encoding="utf-8")
    client, clock = _FakeClient(["done"]), _Clock()
    aat.aat_ask(client, _ask_ns(message=None, message_file=str(f)), sleep=clock.sleep, clock=clock)
    assert client.posts[0][1]["message"] == "Construiește un proces – „test”"


def test_empty_message_is_a_usage_error():
    with pytest.raises(errors.UsageError):
        aat.aat_ask(_FakeClient(["done"]), _ask_ns(message="  "))


def test_goal_posts_run_and_max_steps():
    client, clock = _FakeClient(["running", "completed"]), _Clock()
    ns = SimpleNamespace(goal="build it", goal_file=None, session_id=None, max_steps=7,
                         no_wait=False, timeout=60, poll_interval=5)
    out = aat.aat_goal(client, ns, sleep=clock.sleep, clock=clock)
    path, body = client.posts[0]
    assert path == "/api/aat/runs" and body["maxSteps"] == 7 and body["goal"] == "build it"
    assert client.gets[0] == f"/api/aat/runs/{body['runId']}"
    assert out["status"] == "completed" and out["kind"] == "run"


def test_dispatch_status_cancel_sessions_settings_routes():
    sess = FakeSession(queue=[FakeResp(200, {"status": "done"}), FakeResp(200, {}),
                              FakeResp(200, {"items": []}), FakeResp(200, {"items": []}),
                              FakeResp(200, {"configured": True}), FakeResp(200, {"configured": True})])
    b = _builder(sess)
    main.dispatch("aat-status", ["--message-id", "m1"], client_builder=b)
    assert sess.calls[-1]["method"] == "GET" and sess.calls[-1]["url"].endswith("/api/aat/messages/m1")
    main.dispatch("aat-cancel", ["--run-id", "r1"], client_builder=b)
    assert sess.calls[-1]["method"] == "POST" and sess.calls[-1]["url"].endswith("/api/aat/runs/r1/cancel")
    main.dispatch("aat-sessions", [], client_builder=b)
    assert sess.calls[-1]["url"].endswith("/api/aat/sessions")
    main.dispatch("aat-sessions", ["--session-id", "s1"], client_builder=b)
    assert sess.calls[-1]["url"].endswith("/api/aat/sessions/s1/messages")
    out = main.dispatch("aat-settings", [], client_builder=b)
    assert out["ai_credential"] == {"configured": True}
