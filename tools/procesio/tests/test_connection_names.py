"""list-connection-names / list-connection-type-names: which credentials exist, nothing more.

A caller that may not read a credential still has to name one: an action that connects somewhere
takes a credential id. These two actions answer with id, name and type. Each row is built from
named fields, so nothing else of the answer can reach the caller - zero live HTTP.
"""
from __future__ import annotations

import json

from tools.procesio import main
from tools.procesio.client import ProcesioClient
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V"}
MARK = "MUST-NOT-LEAVE"

CREDENTIAL = {
    "gid": "c-1", "gtid": "t-1", "gtpid": "tp-1", "name": "Billing API", "tname": "REST API",
    "type": "REST_API", "status": True, "description": MARK,
    "firstName": MARK, "lastName": MARK, "createdBy": MARK, "updatedBy": MARK, "workspaceId": MARK,
    "properties": [{"id": "p-1", "value": MARK}], "somethingAddedLater": MARK,
}
TYPE = {
    "gid": "t-2", "pid": "t-1", "name": "REST API / GitHub", "type": "REST_API_OAUTH_PREDEFINED",
    "icon": MARK, "createdBy": MARK,
    "properties": [{"id": "p-1", "label": "Client secret", "value": MARK,
                    "options": [{"value": MARK}], "configurations": {"x": MARK}}],
}
ROOT_TYPE = {"gid": "t-1", "pid": "00000000-0000-0000-0000-000000000000", "name": "REST API",
             "type": "REST_API", "properties": [{"id": "p-1", "value": MARK}]}


def _run(action, argv, body):
    sess = FakeSession(queue=[FakeResp(200, body)])
    out = main.dispatch(action, argv, client_builder=lambda prof: ProcesioClient(
        profile=APIKEY, name="t", session=sess))
    return out, sess


def test_a_credential_is_listed_by_id_name_and_type_only():
    out, sess = _run("list-connection-names", ["--search", "bill", "--page", "1", "--page-size", "50"],
                     {"pageItems": [CREDENTIAL], "totalItems": 1, "pageNumber": 1, "hasMore": MARK})
    assert sess.calls[0]["method"].upper() == "GET"
    assert sess.calls[0]["url"].endswith("/api/Credentials")
    assert sess.calls[0]["params"] == {"pageNumber": 1, "pageItemCount": 50, "searchName": "bill"}
    assert out["result"]["credentials"] == [{
        "id": "c-1", "name": "Billing API", "type": "REST_API", "typeName": "REST API",
        "typeId": "t-1"}]
    assert out["result"]["totalItems"] == 1 and out["result"]["pageNumber"] == 1
    assert MARK not in json.dumps(out)


def test_a_bare_list_answer_is_read_too():
    out, _ = _run("list-connection-names", [], [CREDENTIAL, "junk", {"name": "no id"}])
    assert [row["id"] for row in out["result"]["credentials"]] == ["c-1"]
    assert MARK not in json.dumps(out)


def test_a_field_that_is_not_text_is_left_out():
    """A name is text. Anything else in its place is not a name, and is not passed on."""
    out, _ = _run("list-connection-names", [], [dict(CREDENTIAL, name={"value": MARK}, tname=[MARK])])
    assert out["result"]["credentials"] == [{"id": "c-1", "type": "REST_API", "typeId": "t-1"}]


def test_a_type_is_listed_without_its_properties():
    out, sess = _run("list-connection-type-names", [], [ROOT_TYPE, TYPE])
    assert sess.calls[0]["url"].endswith("/api/Credentials/types")
    assert out["result"]["types"] == [
        {"id": "t-1", "name": "REST API", "type": "REST_API"},
        {"id": "t-2", "name": "REST API / GitHub", "type": "REST_API_OAUTH_PREDEFINED",
         "parentId": "t-1"}]
    assert MARK not in json.dumps(out)
