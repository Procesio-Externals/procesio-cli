"""Entity Audit Log actions: routes, query params, enum refusal, page cap, --id rules, export."""
from __future__ import annotations

import json

import pytest

from tools.procesio import errors, main
from tools.procesio.client import ProcesioClient
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V"}
GUID = "1b4e28ba-2fa1-41d2-883f-0016d3cca427"
PAGE = {"totalItemCount": 0, "pageNumber": 1, "pageItemCount": 100, "pageItems": []}


def _builder(session):
    return lambda prof: ProcesioClient(profile=APIKEY, name="t", session=session)


def _run(action, argv, session):
    return main.dispatch(action, ["--workspace-id", "WS1", *argv], client_builder=_builder(session))


def _sess(body=None):
    return FakeSession(queue=[FakeResp(200, body if body is not None else PAGE)] * 3)


def test_audit_log_route_and_query():
    s = _sess()
    _run("audit-log", ["--page", "2", "--page-size", "50", "--entity-type", "process",
                       "--operation", "DELETE", "--user-id", GUID, "--correlation-id", GUID,
                       "--date-from", "2026-12-01", "--date-to", "2026-12-02T10:00:00Z",
                       "--target-workspace", GUID], s)
    c = s.calls[0]
    assert c["method"] == "GET" and c["url"].endswith("/api/AuditLog")
    assert c["params"] == {"pageNumber": 2, "pageItemCount": 50, "entityType": "Process",
                           "operation": "Delete", "userId": GUID, "correlationId": GUID,
                           "dateFrom": "2026-12-01", "dateTo": "2026-12-02T10:00:00Z",
                           "targetWorkspace": GUID}


@pytest.mark.parametrize("flag,value", [("--operation", "Rename"), ("--entity-type", "Flow")])
def test_unknown_enum_refused_naming_valid_ones(flag, value):
    s = _sess()
    with pytest.raises(errors.UsageError) as e:
        _run("audit-log", [flag, value], s)
    assert "valid:" in str(e.value) and s.calls == []
    assert "Restore" in str(e.value) or "CustomAction" in str(e.value)


@pytest.mark.parametrize("size", ["0", "101", "-1"])
def test_page_size_capped(size):
    s = _sess()
    with pytest.raises(errors.UsageError):
        _run("audit-log", ["--page-size", size], s)
    assert s.calls == []


def test_bad_date_and_guid_refused():
    with pytest.raises(errors.UsageError):
        _run("audit-log", ["--date-from", "01/03/2026"], _sess())
    with pytest.raises(errors.UsageError):
        _run("audit-log", ["--user-id", "abc"], _sess())


@pytest.mark.parametrize("kind,path", [
    ("process", "/api/Projects/X/audit-history"),
    ("schedule", "/api/Schedules/X/audit-history"),
    ("webhook", "/api/Webhooks/X/audit-history"),
    ("form", "/api/FormTemplate/X/audit-history"),
    ("form-application", "/api/FormApplication/X/audit-history"),
    ("document", "/api/DocumentTemplate/X/audit-history"),
    ("credential", "/api/Credentials/X/audit-history"),
    ("data-model", "/api/DataTypes/X/audit-history"),
    ("data-store", "/api/DataStore/X/audit-history"),
])
def test_history_routes_with_id(kind, path):
    s = _sess()
    _run("audit-history", ["--kind", kind, "--id", "X", "--operation", "update"], s)
    assert s.calls[0]["url"].endswith(path)
    assert s.calls[0]["params"]["operation"] == "Update"


def test_history_requires_id_for_entity_kinds():
    with pytest.raises(errors.UsageError, match="--id is required"):
        _run("audit-history", ["--kind", "process"], _sess())


@pytest.mark.parametrize("kind,path", [("custom-action", "/api/Actions/audit-history"),
                                       ("api-key", "/api/ApiKey/audit-history")])
def test_typewide_history_refuses_id_and_takes_user(kind, path):
    with pytest.raises(errors.UsageError, match="type-wide"):
        _run("audit-history", ["--kind", kind, "--id", "X"], _sess())
    s = _sess()
    _run("audit-history", ["--kind", kind, "--user-id", GUID], s)
    assert s.calls[0]["url"].endswith(path) and s.calls[0]["params"]["userId"] == GUID


def test_user_id_refused_on_entity_history():
    with pytest.raises(errors.UsageError, match="--user-id"):
        _run("audit-history", ["--kind", "process", "--id", "X", "--user-id", GUID], _sess())


def test_settings_and_users_routes():
    s = _sess({"retentionDays": 90})
    out = _run("audit-settings", [], s)
    assert s.calls[0]["url"].endswith("/api/AuditLog/settings")
    assert out["result"]["retentionDays"] == 90
    s = _sess([])
    _run("audit-users", ["--target-workspace", GUID], s)
    assert s.calls[0]["url"].endswith("/api/AuditLog/users")
    assert s.calls[0]["params"] == {"targetWorkspace": GUID}


CSV = ("\ufeffTimestamp,User name\r\n2026-12-15T10:00:00Z,Ana\r\n"
       "2026-12-15T11:00:00Z,\"B, C\"\r\n").encode("utf-8")


def test_export_writes_file_and_returns_no_content(tmp_path):
    s = FakeSession(queue=[FakeResp(200, content=CSV, headers={"Content-Type": "text/csv; charset=utf-8"})])
    out_file = tmp_path / "sub" / "a.csv"
    out = _run("audit-export", ["--out", str(out_file), "--date-from", "2026-12-15",
                                "--date-to", "2026-12-16", "--operation", "create"], s)
    assert out_file.read_bytes() == CSV
    assert out["exported"] and out["rows"] == 2 and out["bytes"] == len(CSV)
    assert "Ana" not in json.dumps(out)
    assert s.calls[0]["url"].endswith("/api/AuditLog/export")
    assert s.calls[0]["params"] == {"operation": "Create", "dateFrom": "2026-12-15",
                                    "dateTo": "2026-12-16"}


def test_export_requires_period(tmp_path):
    with pytest.raises(errors.UsageError, match="date-from"):
        _run("audit-export", ["--out", str(tmp_path / "a.csv")], _sess())


def test_export_coded_refusal_writes_nothing(tmp_path):
    body = [{"statusCode": 1018, "value": "too many rows", "target": "ExportMaxRows"}]
    s = FakeSession(queue=[FakeResp(400, content=json.dumps(body).encode())])
    f = tmp_path / "a.csv"
    with pytest.raises(errors.ProcesioAPIError) as e:
        _run("audit-export", ["--out", str(f), "--date-from", "2026-12-01", "--date-to", "2026-12-02"], s)
    assert not f.exists()
    code, _msg, details, _ = errors.classify(e.value)
    assert details["procesio_codes"] == [1018] and details["hints"]


@pytest.mark.parametrize("c", [146, 472, 473, 474, 1014, 1015, 1016, 1017, 1018])
def test_error_hints(c):
    assert c in errors._CODE_HINTS
