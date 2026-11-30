"""Scheduler curated actions — faked client boundary (zero live HTTP).

Mirrors tests/test_transport.py / test_dispatch.py: a FakeSession records every
HTTP call and serves canned responses, so we assert the method, URL, query, and
body each curated schedule action emits.
"""
from __future__ import annotations

import pytest

from tools.procesio import errors, main
from tools.procesio.client import ProcesioClient
from tools.procesio.tests.conftest import FakeResp, FakeSession


def _builder(profile, session):
    return lambda prof: ProcesioClient(profile=profile, name="t", session=session)


APIKEY = {"type": "apikey", "key": "N", "value": "V"}


def _last(sess):
    return sess.calls[-1]


# -- list / get -------------------------------------------------------------

def test_list_schedules_hits_endpoint():
    sess = FakeSession(queue=[FakeResp(200, {"pageItems": []})])
    out = main.dispatch("list-schedules", [], client_builder=_builder(APIKEY, sess))
    assert out["result"] == {"pageItems": []}
    c = _last(sess)
    assert c["method"] == "GET"
    assert c["url"].endswith("/api/Schedules")


def test_list_schedules_maps_paging():
    sess = FakeSession(queue=[FakeResp(200, [])])
    main.dispatch("list-schedules",
                  ["--page", "2", "--page-size", "25", "--search", "nightly"],
                  client_builder=_builder(APIKEY, sess))
    assert _last(sess)["params"] == {"pageNumber": 2, "pageItemCount": 25,
                                     "searchName": "nightly"}


def test_get_schedule_uses_id_in_path():
    sess = FakeSession(queue=[FakeResp(200, {"id": "S1"})])
    out = main.dispatch("get-schedule", ["--id", "S1"],
                        client_builder=_builder(APIKEY, sess))
    assert out["result"] == {"id": "S1"}
    c = _last(sess)
    assert c["method"] == "GET"
    assert c["url"].endswith("/api/Schedules/S1")


def test_get_schedule_preserves_process_inputs_by_default():
    payload = {"id": "S1", "processInputs": [{"id": "V1", "value": "clear"}]}
    sess = FakeSession(queue=[FakeResp(200, payload)])

    out = main.dispatch("get-schedule", ["--id", "S1"],
                        client_builder=_builder(APIKEY, sess))

    assert out["result"]["processInputs"][0]["value"] == "clear"


def test_get_schedule_can_redact_process_inputs_without_losing_structure():
    payload = {
        "id": "S1",
        "processInputs": [
            {"id": "V1", "value": "clear", "type": 0},
            {"id": "V2", "value": None, "type": 0},
        ],
        "nested": {"ProcessInputs": [{"Id": "V3", "Value": "also-clear"}]},
    }
    sess = FakeSession(queue=[FakeResp(200, payload)])

    out = main.dispatch(
        "get-schedule",
        ["--id", "S1", "--redact-process-inputs"],
        client_builder=_builder(APIKEY, sess),
    )["result"]

    assert out["id"] == "S1"
    assert out["processInputs"] == [
        {"id": "V1", "value": "[REDACTED]", "type": 0},
        {"id": "V2", "value": None, "type": 0},
    ]
    assert out["nested"]["ProcessInputs"][0] == {
        "Id": "V3",
        "Value": "[REDACTED]",
    }
    assert payload["processInputs"][0]["value"] == "clear"


@pytest.mark.parametrize("value", [False, 0, "", {"nested": "synthetic-value"}, ["synthetic-value"]])
def test_redaction_masks_entire_non_null_value_without_mutating_source(value):
    payload = {"ProcessInputs": [{"Id": "V1", "Value": value}], "name": "example"}
    sess = FakeSession(queue=[FakeResp(200, payload)])
    result = main.dispatch(
        "get-schedule", ["--id", "S1", "--redact-process-inputs"],
        client_builder=_builder(APIKEY, sess),
    )["result"]
    assert result == {"ProcessInputs": [{"Id": "V1", "Value": "[REDACTED]"}], "name": "example"}
    assert payload["ProcessInputs"][0]["Value"] == value


def test_projection_does_not_claim_arbitrary_field_sanitization():
    payload = {"processInputs": ["synthetic-value", None, {"id": "V1"}],
               "unrelated": "visible-metadata"}
    sess = FakeSession(queue=[FakeResp(200, payload)])
    result = main.dispatch(
        "get-schedule", ["--id", "S1", "--redact-process-inputs"],
        client_builder=_builder(APIKEY, sess),
    )["result"]
    assert result == {"processInputs": ["[REDACTED]", None, {"id": "V1"}],
                      "unrelated": "visible-metadata"}


def test_get_schedule_requires_id():
    with pytest.raises(errors.UsageError):
        main.dispatch("get-schedule", [], client_builder=_builder(APIKEY, FakeSession()))


# -- create / update --------------------------------------------------------

def test_create_schedule_posts_payload():
    sess = FakeSession(queue=[FakeResp(200, {"id": "NEW"})])
    body = '{"name":"nightly","flowId":"P1","isActive":false}'
    out = main.dispatch("create-schedule", ["--payload", body],
                        client_builder=_builder(APIKEY, sess))
    assert out["result"] == {"id": "NEW"}
    c = _last(sess)
    assert c["method"] == "POST"
    assert c["url"].endswith("/api/Schedules")
    assert c["json"] == {"name": "nightly", "flowId": "P1", "isActive": False}


def test_update_schedule_puts_payload():
    sess = FakeSession(queue=[FakeResp(200, {"ok": True})])
    body = '{"id":"S1","name":"nightly-v2"}'
    main.dispatch("update-schedule", ["--payload", body],
                  client_builder=_builder(APIKEY, sess))
    c = _last(sess)
    assert c["method"] == "PUT"
    assert c["url"].endswith("/api/Schedules")
    assert c["json"] == {"id": "S1", "name": "nightly-v2"}


def test_create_schedule_cron_sets_recurrence_block():
    sess = FakeSession(queue=[FakeResp(200, {"id": "NEW"})])
    body = '{"name":"nightly","targetProcess":"P1"}'
    main.dispatch("create-schedule",
                  ["--payload", body, "--cron", "0 6 * * *", "--timezone", "Europe/Bucharest"],
                  client_builder=_builder(APIKEY, sess))
    rec = _last(sess)["json"]["recurrence"]
    assert rec["recurrence"] == 8              # RecurrenceTypes.CRON
    assert rec["cronExpression"] == "0 6 * * *"
    assert rec["timeZone"] == "Europe/Bucharest"


def test_create_schedule_cron_drops_the_calendar_recurrence_fields():
    """This test asserted the OPPOSITE until the designer's own PUT was captured.

    Carrying a calendar field such as `isWeekendExcluded` into a cron recurrence makes the
    API refuse the whole body with a generic 400 that names no field. The contract is a
    REPLACEMENT, not an overlay — see tests/test_schedule_cron_shape.py.
    """
    sess = FakeSession(queue=[FakeResp(200, {})])
    body = '{"name":"n","recurrence":{"isWeekendExcluded":true}}'
    main.dispatch("create-schedule", ["--payload", body, "--cron", "*/5 * * * *"],
                  client_builder=_builder(APIKEY, sess))
    rec = _last(sess)["json"]["recurrence"]
    assert "isWeekendExcluded" not in rec
    assert rec["recurrence"] == 8


def test_create_schedule_without_cron_posts_verbatim():
    sess = FakeSession(queue=[FakeResp(200, {})])
    main.dispatch("create-schedule", ["--payload", '{"name":"n"}'],
                  client_builder=_builder(APIKEY, sess))
    assert _last(sess)["json"] == {"name": "n"}   # no recurrence injected


def test_validate_crontab_posts_body():
    sess = FakeSession(queue=[FakeResp(200, {"occurrences": []})])
    main.dispatch("validate-crontab",
                  ["--cron", "0 9 * * 1-5", "--timezone", "UTC", "--count", "3"],
                  client_builder=_builder(APIKEY, sess))
    c = _last(sess)
    assert c["method"] == "POST"
    assert c["url"].endswith("/api/Schedules/validate-crontab")
    assert c["json"] == {"cronExpression": "0 9 * * 1-5", "timeZone": "UTC", "count": 3}


def test_create_schedule_requires_payload():
    with pytest.raises(errors.UsageError):
        main.dispatch("create-schedule", [],
                      client_builder=_builder(APIKEY, FakeSession()))


def test_create_schedule_rejects_bad_json():
    with pytest.raises(errors.UsageError):
        main.dispatch("create-schedule", ["--payload", "{bad"],
                      client_builder=_builder(APIKEY, FakeSession()))


# -- delete -----------------------------------------------------------------

def test_delete_schedule_uses_id_in_path():
    sess = FakeSession(queue=[FakeResp(200, {})])
    main.dispatch("delete-schedule", ["--id", "S9"],
                  client_builder=_builder(APIKEY, sess))
    c = _last(sess)
    assert c["method"] == "DELETE"
    assert c["url"].endswith("/api/Schedules/S9")


# -- enable / disable -------------------------------------------------------

def test_set_status_maps_active_to_enable_query():
    sess = FakeSession(queue=[FakeResp(200, {})])
    main.dispatch("set-schedule-status", ["--id", "S1", "--active", "false"],
                  client_builder=_builder(APIKEY, sess))
    c = sess.calls[0]                            # the PATCH; the read-back follows it
    assert c["method"] == "PATCH"
    assert c["url"].endswith("/api/Schedules/S1/status")
    assert c["params"] == {"enable": "false"}   # API param is `enable`
    assert c["json"] is None


def test_set_status_active_true():
    sess = FakeSession(queue=[FakeResp(200, {})])
    main.dispatch("set-schedule-status", ["--id", "S1", "--active", "true"],
                  client_builder=_builder(APIKEY, sess))
    assert sess.calls[0]["params"] == {"enable": "true"}


def _status_platform(status_after, rows=None, get_status=200):
    """PATCH answers an empty body (as the platform does); GET by id answers the
    definition WITHOUT nextDate; the list answers rows that carry it."""
    def responder(method, url, kw):
        if method == "PATCH":
            return FakeResp(200, None, text="")
        if url.endswith("/api/Schedules/S1"):
            if get_status != 200:
                return FakeResp(get_status, {"message": "nope"})
            return FakeResp(200, {"id": "S1", "name": "nightly", "status": status_after,
                                  "recurrence": {"recurrence": 8}})
        if url.endswith("/api/Schedules"):
            items = rows if rows is not None else [
                {"id": "OTHER", "name": "nightly", "nextDate": "2030-01-01T00:00:00"},
                {"id": "S1", "name": "nightly", "processName": "P", "status": status_after,
                 "nextDate": "2026-11-26T07:00:00" if status_after else None,
                 "previousDate": None, "endDate": None, "recurrence": "At 09:00"}]
            return FakeResp(200, {"totalItemCount": len(items), "pageItems": items})
        raise AssertionError(url)
    return responder


def test_set_status_reads_the_schedule_back_instead_of_an_empty_body():
    sess = FakeSession(responder=_status_platform(True))
    out = main.dispatch("set-schedule-status", ["--id", "S1", "--active", "true"],
                        client_builder=_builder(APIKEY, sess))
    res = out["result"]
    assert res["active"] is True and res["requested"] is True and res["applied"] is True
    assert res["nextDate"] == "2026-11-26T07:00:00"     # from S1's row, not OTHER's
    assert res["name"] == "nightly" and res["processName"] == "P"
    assert "raw_text" not in res and "patch_response" not in out and "warning" not in out
    assert [c["method"] for c in sess.calls] == ["PATCH", "GET", "GET"]
    assert sess.calls[2]["params"]["searchName"] == "nightly"


def test_set_status_inactive_reads_back_no_next_date():
    sess = FakeSession(responder=_status_platform(False))
    res = main.dispatch("set-schedule-status", ["--id", "S1", "--active", "false"],
                        client_builder=_builder(APIKEY, sess))["result"]
    assert res["active"] is False and res["applied"] is True and res["nextDate"] is None


def test_set_status_warns_when_the_read_back_disagrees():
    sess = FakeSession(responder=_status_platform(False))
    out = main.dispatch("set-schedule-status", ["--id", "S1", "--active", "true"],
                        client_builder=_builder(APIKEY, sess))
    assert out["result"]["applied"] is False
    assert "did not land" in out["warning"]


def test_set_status_survives_a_failed_read_back():
    sess = FakeSession(responder=_status_platform(True, get_status=400))
    out = main.dispatch("set-schedule-status", ["--id", "S1", "--active", "true"],
                        client_builder=_builder(APIKEY, sess))
    assert out["result"]["active"] is None and out["result"]["applied"] is None
    assert "get-schedule --id S1" in out["warning"]


def test_set_status_says_when_the_list_row_is_missing():
    sess = FakeSession(responder=_status_platform(True, rows=[]))
    out = main.dispatch("set-schedule-status", ["--id", "S1", "--active", "true"],
                        client_builder=_builder(APIKEY, sess))
    assert out["result"]["applied"] is True and out["result"]["nextDate"] is None
    assert "nextDate is unknown" in out["warning"]


def test_set_status_rejects_non_bool_active():
    with pytest.raises(errors.UsageError):
        main.dispatch("set-schedule-status", ["--id", "S1", "--active", "yes"],
                      client_builder=_builder(APIKEY, FakeSession()))


# -- notifications ----------------------------------------------------------

def test_get_notifications_uses_id_in_path():
    sess = FakeSession(queue=[FakeResp(200, {"emails": []})])
    main.dispatch("get-schedule-notifications", ["--id", "S1"],
                  client_builder=_builder(APIKEY, sess))
    c = _last(sess)
    assert c["method"] == "GET"
    assert c["url"].endswith("/api/Schedules/notifications/S1")


def test_set_notifications_posts_payload():
    sess = FakeSession(queue=[FakeResp(200, {})])
    body = '{"scheduleId":"S1","emails":["a@example.com"]}'
    main.dispatch("set-schedule-notifications", ["--payload", body],
                  client_builder=_builder(APIKEY, sess))
    c = _last(sess)
    assert c["method"] == "POST"
    assert c["url"].endswith("/api/Schedules/notifications")
    assert c["json"] == {"scheduleId": "S1", "emails": ["a@example.com"]}


# -- project schedules ------------------------------------------------------

def test_list_project_schedules_uses_id_in_path():
    sess = FakeSession(queue=[FakeResp(200, [])])
    main.dispatch("list-project-schedules", ["--id", "P1"],
                  client_builder=_builder(APIKEY, sess))
    c = _last(sess)
    assert c["method"] == "GET"
    assert c["url"].endswith("/api/Projects/P1/restricted/schedules")


def test_list_project_schedules_requires_id():
    with pytest.raises(errors.UsageError):
        main.dispatch("list-project-schedules", [],
                      client_builder=_builder(APIKEY, FakeSession()))


# -- time zone on calendar recurrences (Scheduler v3: rules run on the zone's local clock) --

def test_timezone_is_set_on_a_daily_recurrence():
    sess = FakeSession(queue=[FakeResp(200, {"id": "NEW"})])
    body = '{"name":"n","recurrence":{"recurrence":4,"every":1}}'
    main.dispatch("create-schedule", ["--payload", body, "--timezone", "Europe/Bucharest"],
                  client_builder=_builder(APIKEY, sess))
    rec = _last(sess)["json"]["recurrence"]
    assert rec == {"recurrence": 4, "every": 1, "timeZone": "Europe/Bucharest"}


def test_timezone_is_refused_on_a_recurrence_that_ignores_it():
    sess = FakeSession(queue=[FakeResp(200, {})])
    body = '{"name":"n","recurrence":{"recurrence":2,"every":15}}'
    with pytest.raises(errors.UsageError, match="no effect"):
        main.dispatch("update-schedule", ["--payload", body, "--timezone", "UTC"],
                      client_builder=_builder(APIKEY, sess))
    assert sess.calls == []


def test_a_payload_timezone_is_left_alone_without_the_flag():
    sess = FakeSession(queue=[FakeResp(200, {})])
    body = '{"name":"n","recurrence":{"recurrence":5,"timeZone":"Europe/Berlin"}}'
    main.dispatch("create-schedule", ["--payload", body],
                  client_builder=_builder(APIKEY, sess))
    assert _last(sess)["json"]["recurrence"]["timeZone"] == "Europe/Berlin"
