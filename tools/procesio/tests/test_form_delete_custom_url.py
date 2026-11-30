"""form-delete also removes the form's custom URL record.

`DELETE /api/FormTemplate/{id}` leaves the record behind: it still reads back by the form id,
the slug stays taken in the workspace, and the tiny URL answers 400 instead of 404 until
`DELETE /api/CustomUrl/FormTemplate/{record id}` removes it. These tests pin the order (read
the record, delete the form, delete the record by ITS id, read back) and every way the cleanup
can come out without ever losing the fact that the form itself is deleted.
"""
from __future__ import annotations

import pytest

from tools.procesio import main
from tools.procesio.client import ProcesioClient
from tools.procesio.errors import ProcesioAPIError
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V"}
FORM = "F-1"
RECORD = {"id": "CU-9", "url": "zzz-contact", "tinyUrl": "aB3dE", "entityId": FORM,
          "entityType": 1, "type": 3}


def _call(argv, session):
    return main.dispatch("form-delete", argv,
                         client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t",
                                                                    session=session))


def _empty():
    """A form with no link: the GET answers 200 with an EMPTY body (not a 404)."""
    return FakeResp(200, None, text="")


class Api:
    """A workspace with one form and, optionally, its custom URL record."""

    def __init__(self, record=None, lookup=None, form_delete=None, record_delete=None,
                 record_survives=False, wrap=False):
        self.record = record
        self.wrap = wrap                    # answer the GET as {"result": <record>}
        self.lookup = lookup                # a FakeResp to answer the GET with, instead
        self.form_delete = form_delete      # a FakeResp to answer the form DELETE with
        self.record_delete = record_delete  # a FakeResp to answer the record DELETE with
        self.record_survives = record_survives
        self.session = FakeSession(responder=self)

    @property
    def calls(self):
        return [(c["method"], c["url"].split("/api/", 1)[-1]) for c in self.session.calls]

    def __call__(self, method, url, kw):
        path = "/api/" + url.split("/api/", 1)[-1]
        if method == "GET" and path == f"/api/CustomUrl/FormTemplate/{FORM}":
            if self.lookup is not None:
                return self.lookup
            if not self.record:
                return _empty()
            return FakeResp(200, {"result": dict(self.record)} if self.wrap else dict(self.record))
        if method == "DELETE" and path == f"/api/FormTemplate/{FORM}":
            return self.form_delete or FakeResp(200, None, text="")
        if method == "DELETE" and self.record and path == f"/api/CustomUrl/FormTemplate/{self.record['id']}":
            if self.record_delete is not None:
                return self.record_delete
            if not self.record_survives:
                self.record = None
            return FakeResp(200, None, text="")
        raise AssertionError(f"unexpected call {method} {path}")


def test_deletes_the_record_by_its_own_id_after_the_form():
    api = Api(record=RECORD)
    out = _call(["--id", FORM], api.session)
    assert api.calls == [
        ("GET", f"CustomUrl/FormTemplate/{FORM}"),       # read while the form still exists
        ("DELETE", f"FormTemplate/{FORM}"),
        ("DELETE", "CustomUrl/FormTemplate/CU-9"),       # the RECORD id, not the form id
        ("GET", f"CustomUrl/FormTemplate/{FORM}"),       # proof it is gone
    ]
    assert out["deleted"] is True and out["id"] == FORM
    assert out["custom_url_deleted"] is True
    assert out["custom_url"] == {"id": "CU-9", "url": "zzz-contact", "tinyUrl": "aB3dE"}
    assert "warning" not in out and "custom_url_reason" not in out


def test_a_form_with_no_link_is_a_no_op():
    api = Api(record=None)
    out = _call(["--id", FORM], api.session)
    assert api.calls == [("GET", f"CustomUrl/FormTemplate/{FORM}"),
                         ("DELETE", f"FormTemplate/{FORM}")]
    assert out["deleted"] is True
    assert out["custom_url_deleted"] is False
    assert out["custom_url_reason"] == "the form had no custom URL"
    assert "warning" not in out


def test_a_result_wrapped_record_is_still_found():
    api = Api(record=RECORD, wrap=True)
    out = _call(["--id", FORM], api.session)
    assert ("DELETE", "CustomUrl/FormTemplate/CU-9") in api.calls
    assert out["custom_url_deleted"] is True


def test_a_failed_form_delete_raises_and_leaves_the_link_alone():
    api = Api(record=RECORD, form_delete=FakeResp(404, [{"value": "Not found"}]))
    with pytest.raises(ProcesioAPIError):
        _call(["--id", FORM], api.session)
    assert not any(m == "DELETE" and "CustomUrl" in p for m, p in api.calls)


def test_a_refused_record_delete_still_reports_the_form_deleted():
    api = Api(record=RECORD,
              record_delete=FakeResp(400, [{"statusCode": 1, "value": "Something went wrong."}]))
    out = _call(["--id", FORM], api.session)
    assert out["deleted"] is True
    assert out["custom_url_deleted"] is False
    assert "Something went wrong." in out["custom_url_reason"]
    assert "slug" in out["warning"]
    assert out["custom_url"]["id"] == "CU-9"


def test_a_record_that_survives_its_delete_is_not_reported_deleted():
    api = Api(record=RECORD, record_survives=True)
    out = _call(["--id", FORM], api.session)
    assert out["custom_url_deleted"] is False
    assert "still reads back" in out["custom_url_reason"]
    assert "warning" in out


def test_an_unreadable_record_is_reported_not_taken_for_no_link():
    api = Api(record=RECORD, lookup=FakeResp(403, [{"value": "Forbidden"}]))
    out = _call(["--id", FORM], api.session)
    assert api.calls == [("GET", f"CustomUrl/FormTemplate/{FORM}"),
                         ("DELETE", f"FormTemplate/{FORM}")]
    assert out["deleted"] is True
    assert out["custom_url_deleted"] is False
    assert "could not read" in out["custom_url_reason"] and "Forbidden" in out["custom_url_reason"]
    assert "warning" in out


def test_a_personal_workspace_is_a_no_op_without_a_warning():
    api = Api(lookup=FakeResp(400, {"statusCode": 1008, "value": "Not working on workspace."}))
    out = _call(["--id", FORM], api.session)
    assert out["deleted"] is True and out["custom_url_deleted"] is False
    assert "personal workspace" in out["custom_url_reason"]
    assert "warning" not in out


def test_form_create_still_reads_an_empty_lookup_as_no_link():
    """`read` (used by form-create / form-edit) keeps its contract on top of `lookup`."""
    from tools.procesio.dto.form import publicurl
    client = ProcesioClient(profile=APIKEY, name="t", session=Api(record=None).session)
    assert publicurl.read(client, FORM) is None
    client = ProcesioClient(profile=APIKEY, name="t", session=Api(record=RECORD).session)
    assert publicurl.read(client, FORM)["tinyUrl"] == "aB3dE"
    client = ProcesioClient(profile=APIKEY, name="t",
                            session=Api(lookup=FakeResp(403, [{"value": "x"}])).session)
    assert publicurl.read(client, FORM) is None
