"""run-process / list-instances / get-instance-status - faked client boundary (zero live HTTP).

What these guard, each a gap agents hit in practice:

* run-process is asynchronous by default and answered only `{instanceId}`, so callers read
  "done, no output". The answer now carries a `next` hint BESIDE the result.
* list-instances read only the LIVE tier (`/instances`). Finished runs move to `/history`
  within minutes, so it answered `totalItemCount: 0` for a process that ran many times. It
  now merges both tiers, newest first, de-duplicated, each row tagged with its source.
* get-instance-status showed `isValid: false` / `description: null`, fields the platform
  does not fill on a run, which read as facts about the process.
"""
from __future__ import annotations

import pytest

from tools.procesio import errors, main
from tools.procesio.client import ProcesioClient
from tools.procesio.handlers import processes
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V"}
PID = "P1"


def _builder(session):
    return lambda prof: ProcesioClient(profile=APIKEY, name="t", session=session)


def _row(rid, created, status=50, **extra):
    return {"id": rid, "parentId": PID, "status": status, "title": "T",
            "description": None, "isValid": False, "active": False,
            "createdOn": created, "updatedOn": created, **extra}


def _paged(rows, params):
    """Serve a list the way the platform does, past-the-end quirk included: a page number
    beyond the last page answers the LAST page again, never an empty one."""
    size = int(params.get("pageItemCount") or 10)
    page = int(params.get("pageNumber") or 1)
    total = len(rows)
    last = max(1, -(-total // size))
    served = min(page, last)
    items = rows[(served - 1) * size:served * size]
    return FakeResp(200, {"totalItemCount": total, "pageNumber": served if total else 0,
                          "pageItemCount": min(size, total), "pageItems": items})


def _platform(live=(), history=None):
    """A responder holding a live tier and history buckets {filter: rows}."""
    history = history or {}

    def responder(method, url, kw):
        params = kw.get("params") or {}
        if url.endswith(f"/api/Projects/{PID}/instances"):
            rows = list(live)
            wanted = params.get("filterStatus")
            if wanted:
                rows = [r for r in rows if r["status"] in wanted]
            return _paged(rows, params)
        if url.endswith(f"/api/Projects/{PID}/history"):
            return _paged(list(history.get(int(params.get("filter", 5)), [])), params)
        raise AssertionError(f"unexpected call {method} {url}")
    return responder


def _calls(sess, suffix):
    return [c for c in sess.calls if c["url"].endswith(suffix)]


# -- run-process: the asynchronous answer says what to do next ---------------

def test_async_run_adds_next_hint_beside_the_result():
    sess = FakeSession(queue=[FakeResp(200, {"instanceId": "I1"})])
    out = main.dispatch("run-process", ["--id", PID], client_builder=_builder(sess))
    assert out["result"] == {"instanceId": "I1"}          # unchanged: callers read it as is
    hint = out["next"]
    assert "--synchronous" in hint
    assert f"get-instance-status --id I1 --flow-template-id {PID}" in hint


def test_synchronous_run_that_finished_needs_no_hint():
    body = {"instanceId": "I1", "status": 50, "variable": {"x": 1}, "error": []}
    sess = FakeSession(queue=[FakeResp(200, body)])
    out = main.dispatch("run-process", ["--id", PID, "--synchronous"],
                        client_builder=_builder(sess))
    assert out == {"result": body}


def test_synchronous_run_whose_wait_ran_out_points_at_the_status_read():
    sess = FakeSession(queue=[FakeResp(200, {"instanceId": "I1", "status": 30})])
    out = main.dispatch("run-process", ["--id", PID, "--synchronous", "--timeout", "5"],
                        client_builder=_builder(sess))
    assert "status 30" in out["next"] and "get-instance-status --id I1" in out["next"]


def test_dry_run_carries_no_hint():
    out = main.dispatch("run-process", ["--id", PID, "--dry-run"],
                        client_builder=_builder(FakeSession()))
    assert out["dry_run"] is True and "next" not in out


# -- list-instances: live + history, merged -----------------------------------

def test_finished_runs_are_listed_although_the_live_tier_is_empty():
    """The defect itself: /instances is empty, /history holds the runs."""
    hist = [_row("h2", "2026-11-24T14:52:28"), _row("h1", "2026-11-24T14:44:16")]
    sess = FakeSession(responder=_platform(live=[], history={8: hist}))
    out = main.dispatch("list-instances", ["--id", PID], client_builder=_builder(sess))
    res = out["result"]
    assert res["totalItemCount"] == 2
    assert [r["id"] for r in res["pageItems"]] == ["h2", "h1"]
    assert {r["source"] for r in res["pageItems"]} == {"history"}
    assert res["totalItemCountExact"] is True
    assert res["sources"]["live"]["totalItemCount"] == 0
    assert [w["filter"] for w in res["sources"]["history"]["windows"]] == [8, 13]


def test_merge_is_newest_first_across_tiers_and_tags_each_row():
    live = [_row("L1", "2026-11-25T11:21:28.8808325Z", status=30)]
    this_year = [_row("H2", "2026-11-25T11:12:49"), _row("H1", "2026-11-24T14:44:16")]
    last_year = [_row("H0", "2025-12-31T23:59:59")]
    sess = FakeSession(responder=_platform(live, {8: this_year, 13: last_year}))
    res = main.dispatch("list-instances", ["--id", PID],
                        client_builder=_builder(sess))["result"]
    assert [(r["id"], r["source"]) for r in res["pageItems"]] == [
        ("L1", "live"), ("H2", "history"), ("H1", "history"), ("H0", "history")]
    assert res["totalItemCount"] == 4
    assert res["pageItemCount"] == 4 and res["pageCount"] == 1


def test_a_run_seen_in_both_tiers_is_listed_once_and_counted_once():
    """A move writes history before it deletes the live row, so a read can see both."""
    live = [_row("X", "2026-11-25T11:12:48.7094522Z")]
    hist = [_row("X", "2026-11-25T11:12:49"), _row("H1", "2026-11-24T10:00:00")]
    sess = FakeSession(responder=_platform(live, {8: hist}))
    res = main.dispatch("list-instances", ["--id", PID],
                        client_builder=_builder(sess))["result"]
    assert [(r["id"], r["source"]) for r in res["pageItems"]] == [("X", "both"), ("H1", "history")]
    assert res["totalItemCount"] == 2


def test_live_tier_is_read_before_history():
    """Reading history first could miss a run that moves between the two reads."""
    sess = FakeSession(responder=_platform([], {8: [_row("H", "2026-01-01T00:00:00")]}))
    main.dispatch("list-instances", ["--id", PID], client_builder=_builder(sess))
    assert sess.calls[0]["url"].endswith("/instances")


def test_rows_from_the_two_timestamp_formats_sort_by_real_time():
    key = processes._created_key
    live_early = {"createdOn": "2026-11-25T11:12:48.7094522Z"}
    hist_late = {"createdOn": "2026-11-25T11:12:49"}
    hist_early = {"createdOn": "2026-11-25T11:12:48"}
    assert key(hist_early) < key(live_early) < key(hist_late)
    assert key({"createdOn": "2026-11-25T13:00:00+02:00"}) == key({"createdOn": "2026-11-25T11:00:00Z"})
    assert key({"createdOn": None, "updatedOn": "2026-01-01T00:00:00"}) > key({})


def test_second_page_is_exact_and_paging_stops_at_the_last_page():
    hist = [_row(f"H{i}", f"2026-11-2{i}T10:00:00") for i in range(5, 0, -1)]   # H5..H1
    sess = FakeSession(responder=_platform([], {8: hist}))
    res = main.dispatch("list-instances", ["--id", PID, "--page", "3", "--page-size", "2"],
                        client_builder=_builder(sess))["result"]
    assert [r["id"] for r in res["pageItems"]] == ["H1"]
    assert res["pageNumber"] == 3 and res["pageCount"] == 3
    # Never past page 3 of 3: the platform would serve page 3 again and duplicate rows.
    pages = [c["params"]["pageNumber"] for c in _calls(sess, "/history")
             if c["params"].get("filter") == 8]
    assert pages == [1, 2, 3]


def test_a_page_past_the_end_is_empty_and_says_so():
    sess = FakeSession(responder=_platform([], {8: [_row("H", "2026-11-24T10:00:00")]}))
    out = main.dispatch("list-instances", ["--id", PID, "--page", "4"],
                        client_builder=_builder(sess))
    assert out["result"]["pageItems"] == [] and out["result"]["totalItemCount"] == 1
    assert "past the last page" in out["next"]


def test_nothing_anywhere_points_at_older_months():
    sess = FakeSession(responder=_platform([], {}))
    out = main.dispatch("list-instances", ["--id", PID], client_builder=_builder(sess))
    assert out["result"]["totalItemCount"] == 0
    assert "--history-month" in out["next"]


def test_a_full_first_bucket_still_counts_the_next_one_with_a_one_row_read():
    this_year = [_row(f"H{i}", f"2026-11-{10 + i}T10:00:00") for i in range(3)]
    last_year = [_row("O1", "2025-05-01T00:00:00"), _row("O2", "2025-04-01T00:00:00")]
    sess = FakeSession(responder=_platform([], {8: this_year, 13: last_year}))
    res = main.dispatch("list-instances", ["--id", PID, "--page-size", "2"],
                        client_builder=_builder(sess))["result"]
    assert res["totalItemCount"] == 5
    last_year_calls = [c["params"] for c in _calls(sess, "/history")
                       if c["params"].get("filter") == 13]
    assert last_year_calls == [{"filter": 13, "pageNumber": 1, "pageItemCount": 1}]


def test_rows_lose_the_unfilled_process_fields_and_the_answer_says_why():
    filled = _row("H2", "2026-11-25T10:00:00", isValid=True, description="real text")
    sess = FakeSession(responder=_platform([], {8: [filled, _row("H1", "2026-11-24T10:00:00")]}))
    out = main.dispatch("list-instances", ["--id", PID], client_builder=_builder(sess))
    first, second = out["result"]["pageItems"]
    assert first["isValid"] is True and first["description"] == "real text"   # filled: kept
    assert "isValid" not in second and "description" not in second
    assert set(out["omitted_fields"]) == {"pageItems[].isValid", "pageItems[].description"}


# -- list-instances: filters ---------------------------------------------------

def test_status_filter_goes_to_the_live_tier_and_is_applied_to_history_here():
    live = [_row("L", "2026-11-25T11:00:00Z", status=50)]
    hist = [_row("A", "2026-11-24T10:00:00", status=40), _row("B", "2026-11-23T10:00:00")]
    sess = FakeSession(responder=_platform(live, {8: hist}))
    res = main.dispatch("list-instances", ["--id", PID, "--status", "finished"],
                        client_builder=_builder(sess))["result"]
    assert _calls(sess, "/instances")[0]["params"]["filterStatus"] == [50]
    assert [r["id"] for r in res["pageItems"]] == ["L", "B"]
    assert res["totalItemCount"] == 2 and res["totalItemCountExact"] is True


def test_status_count_is_a_lower_bound_when_history_was_not_scanned_to_the_end():
    hist = [_row(f"H{i:03d}", "2026-11-24T10:00:00") for i in range(250)]
    sess = FakeSession(responder=_platform([], {8: hist, 13: [_row("O", "2025-01-01T00:00:00")]}))
    res = main.dispatch("list-instances", ["--id", PID, "--status", "50", "--page-size", "2"],
                        client_builder=_builder(sess))["result"]
    assert res["totalItemCountExact"] is False
    assert "LOWER bound" in res["totalItemCountBasis"]


@pytest.mark.parametrize("raw,expected", [
    ("50", [50]), ("finished,40", [50, 40]), ("STATUS_STOP_BY_USER", [6]),
    ("stopped", [6]), ("finished-with-errors", [40]), (" ", None), (None, None)])
def test_status_values_parse(raw, expected):
    assert processes._parse_statuses(raw) == expected


def test_an_unknown_status_is_refused():
    with pytest.raises(errors.UsageError, match="unknown status"):
        processes._parse_statuses("done")


def test_one_named_window_reads_only_that_bucket():
    sess = FakeSession(responder=_platform([], {5: [_row("H", "2026-11-24T10:00:00")]}))
    res = main.dispatch("list-instances", ["--id", PID, "--history-window", "last-30-days"],
                        client_builder=_builder(sess))["result"]
    assert [c["params"]["filter"] for c in _calls(sess, "/history")] == [5]
    assert res["totalItemCount"] == 1


def test_a_window_can_be_given_by_number():
    sess = FakeSession(responder=_platform([], {}))
    main.dispatch("list-instances", ["--id", PID, "--history-window", "2"],
                  client_builder=_builder(sess))
    assert [c["params"]["filter"] for c in _calls(sess, "/history")] == [2]


def test_history_month_reads_one_certain_month():
    sess = FakeSession(responder=_platform([], {}))
    main.dispatch("list-instances", ["--id", PID, "--history-month", "2026-10"],
                  client_builder=_builder(sess))
    (call,) = _calls(sess, "/history")
    assert call["params"]["filter"] == 14
    assert call["params"]["monthFilter"] == "2026-10-01T00:00:00Z"


@pytest.mark.parametrize("argv,match", [
    (["--history-window", "forever"], "unknown window"),
    (["--history-month", "2026-13"], "YYYY-MM"),
    (["--history-month", "2026-10", "--history-window", "this-year"], "alternatives"),
    (["--live-only", "--history-window", "this-year"], "reads no history"),
    (["--page", "0"], "1 or more"),
    (["--page", "51"], "deeper than"),
])
def test_contradictory_or_bad_arguments_are_refused_before_any_call(argv, match):
    sess = FakeSession(responder=_platform())
    with pytest.raises(errors.UsageError, match=match):
        main.dispatch("list-instances", ["--id", PID, *argv], client_builder=_builder(sess))
    assert sess.calls == []


def test_a_server_that_caps_the_page_size_is_paged_with_its_own_size():
    rows = [_row(f"H{i:02d}", f"2026-11-{25 - i:02d}T10:00:00") for i in range(5)]

    def responder(method, url, kw):
        params = dict(kw.get("params") or {})
        if url.endswith("/history") and params.get("filter") == 8:
            params["pageItemCount"] = min(int(params["pageItemCount"]), 2)   # server cap: 2
            return _paged(rows, params)
        return _paged([], params)
    sess = FakeSession(responder=responder)
    res = main.dispatch("list-instances", ["--id", PID, "--page-size", "5"],
                        client_builder=_builder(sess))["result"]
    assert [r["id"] for r in res["pageItems"]] == [f"H{i:02d}" for i in range(5)]


def test_a_scan_stopped_at_the_page_cap_warns_that_runs_can_be_missing(monkeypatch):
    monkeypatch.setattr(processes, "_MAX_TIER_PAGES", 2)
    hist = [_row(f"H{i:03d}", "2026-11-24T10:00:00", status=40) for i in range(300)]
    hist.append(_row("LAST", "2026-11-01T10:00:00", status=50))
    sess = FakeSession(responder=_platform([], {8: hist}))
    out = main.dispatch("list-instances", ["--id", PID, "--status", "50"],
                        client_builder=_builder(sess))
    assert out["result"]["pageItems"] == []
    assert "cap" in out["warning"]


# -- list-instances --live-only: the single-tier read, kept --------------------

def test_live_only_reads_only_the_live_tier_with_the_old_query():
    sess = FakeSession(responder=_platform([_row("L", "2026-11-25T11:00:00Z")],
                                           {8: [_row("H", "2026-11-24T10:00:00")]}))
    out = main.dispatch("list-instances",
                        ["--id", PID, "--live-only", "--page", "1", "--page-size", "5"],
                        client_builder=_builder(sess))
    assert len(sess.calls) == 1
    assert sess.calls[0]["url"].endswith(f"/api/Projects/{PID}/instances")
    assert sess.calls[0]["params"] == {"pageNumber": 1, "pageItemCount": 5}
    res = out["result"]
    assert res["totalItemCount"] == 1 and res["pageItems"][0]["source"] == "live"
    assert "next" not in out


def test_an_empty_live_only_answer_warns_that_finished_runs_are_elsewhere():
    sess = FakeSession(responder=_platform([], {8: [_row("H", "2026-11-24T10:00:00")]}))
    out = main.dispatch("list-instances", ["--id", PID, "--live-only"],
                        client_builder=_builder(sess))
    assert out["result"]["totalItemCount"] == 0
    assert "without --live-only" in out["next"]


# -- get-instance-status: fields the platform does not fill on a run -----------

def _status_body(**instance):
    base = {"id": "I1", "parentId": PID, "status": 50, "title": "T",
            "isValid": False, "description": None, "active": False, "variables": []}
    return {"instance": {**base, **instance}}


def test_instance_status_drops_the_unfilled_fields_and_explains_them():
    sess = FakeSession(queue=[FakeResp(200, _status_body())])
    out = main.dispatch("get-instance-status", ["--id", "I1", "--flow-template-id", PID],
                        client_builder=_builder(sess))
    inst = out["result"]["instance"]
    assert "isValid" not in inst and "description" not in inst
    assert inst["status"] == 50 and inst["title"] == "T"          # the rest is untouched
    assert "process-validate" in out["omitted_fields"]["instance.isValid"]
    assert "get-process" in out["omitted_fields"]["instance.description"]


def test_instance_status_keeps_them_once_the_platform_fills_them():
    sess = FakeSession(queue=[FakeResp(200, _status_body(isValid=True, description="d"))])
    out = main.dispatch("get-instance-status", ["--id", "I1", "--flow-template-id", PID],
                        client_builder=_builder(sess))
    assert out["result"]["instance"]["isValid"] is True
    assert out["result"]["instance"]["description"] == "d"
    assert "omitted_fields" not in out


def test_instance_status_query_is_unchanged():
    sess = FakeSession(queue=[FakeResp(200, _status_body())])
    main.dispatch("get-instance-status",
                  ["--id", "I1", "--flow-template-id", PID, "--variables", "--actions"],
                  client_builder=_builder(sess))
    call = sess.calls[0]
    assert call["url"].endswith("/api/Projects/instances/I1/status")
    assert call["params"] == {"flowTemplateId": PID, "getVariables": "true", "getActions": "true"}
