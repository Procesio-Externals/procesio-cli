"""The `bearer` profile: an access token a host hands in through an environment
credential backend. No login, no refresh, no retry; the token never shows in output."""
from __future__ import annotations

import json

import pytest

from tools.procesio import auth, profiles
from tools.procesio.client import ProcesioClient
from tools.procesio.errors import (AuthError, BearerRejected, ProcesioAPIError, UsageError,
                                   classify)
from tools.procesio.handlers import auth_actions
from tools.procesio.tests.conftest import FakeResp, FakeSession

TOKEN = "eyJhbGciOiJSUzI1NiJ9.e30.c2lnbmF0dXJl-test-only"


def _bearer(**extra) -> dict:
    return {"type": "bearer", "token": TOKEN, **extra}


def _client(profile, session):
    return ProcesioClient(profile=profile, name="platform", session=session)


# -- headers ----------------------------------------------------------------

def test_bearer_headers_carry_the_token_and_workspace():
    h = auth.auth_headers("p", _bearer(workspace_id="WS"), FakeSession())
    assert h == {"Authorization": f"Bearer {TOKEN}", "workspaceid": "WS"}


def test_bearer_headers_without_workspace():
    h = auth.auth_headers("p", _bearer(), FakeSession())
    assert h == {"Authorization": f"Bearer {TOKEN}"}


def test_bearer_without_token_is_an_auth_error():
    with pytest.raises(AuthError):
        auth.auth_headers("p", {"type": "bearer"}, FakeSession())


def test_bearer_request_never_sends_x_requested_by_but_sends_x_version():
    """x-requested-by switches the Web API to cookie mode, which a bearer call must not do."""
    sess = FakeSession(queue=[FakeResp(200, [])])
    _client(_bearer(), sess).get("/api/Workspaces")
    headers = {k.lower(): v for k, v in sess.calls[0]["headers"].items()}
    assert headers["authorization"] == f"Bearer {TOKEN}"
    assert "x-requested-by" not in headers
    assert "x-version" in headers
    assert "cookie" not in headers
    assert "key" not in headers and "value" not in headers


def test_workspace_flag_overrides_the_profile_workspace():
    sess = FakeSession(queue=[FakeResp(200, [])])
    c = ProcesioClient(profile=_bearer(workspace_id="A"), name="p", session=sess,
                       workspace_id="B")
    c.get("/api/Workspaces")
    assert sess.calls[0]["headers"]["workspaceid"] == "B"


# -- 401 / 403: final, classified, never retried -----------------------------

@pytest.mark.parametrize("status,code", [(401, "auth_expired"), (403, "forbidden")])
def test_rejection_is_final_and_classified(status, code):
    sess = FakeSession(queue=[FakeResp(status, {"message": "no"}), FakeResp(200, [])])
    with pytest.raises(BearerRejected) as e:
        _client(_bearer(), sess).get("/api/Workspaces")
    assert len(sess.calls) == 1                     # no re-login, no retry
    assert isinstance(e.value, ProcesioAPIError)    # existing handlers still catch it
    got, _msg, details, exit_code = classify(e.value)
    assert got == code and exit_code == 1
    assert details["status"] == status and details["hint"]
    assert TOKEN not in json.dumps(details)


def test_rejection_on_a_write_is_final_too():
    sess = FakeSession(queue=[FakeResp(401, {"message": "expired"})])
    with pytest.raises(BearerRejected):
        _client(_bearer(), sess).post("/api/Projects", body={"x": 1})
    assert len(sess.calls) == 1


def test_rejection_on_multipart_upload_is_final():
    sess = FakeSession(queue=[FakeResp(401, {"message": "expired"})])
    with pytest.raises(BearerRejected):
        _client(_bearer(), sess).request_multipart(
            "/api/CustomActions", files={"file": ("a.nupkg", b"x", "application/zip")})
    assert len(sess.calls) == 1


def test_rejection_on_a_raw_byte_request_is_raised():
    sess = FakeSession(queue=[FakeResp(403, {"message": "denied"})])
    with pytest.raises(BearerRejected) as e:
        _client(_bearer(), sess).request_bytes("GET", "/api/File/download")
    assert e.value.status == 403


def test_other_statuses_keep_their_usual_codes():
    sess = FakeSession(queue=[FakeResp(404, {"message": "missing"})])
    with pytest.raises(ProcesioAPIError) as e:
        _client(_bearer(), sess).get("/api/Projects/x")
    assert not isinstance(e.value, BearerRejected)
    assert classify(e.value)[0] == "not_found"


def test_apikey_codes_are_unchanged():
    """Only the bearer profile gets the new codes; an apikey 401 stays auth_required."""
    sess = FakeSession(queue=[FakeResp(401, {"message": "no"})])
    c = _client({"type": "apikey", "key": "N", "value": "V"}, sess)
    with pytest.raises(ProcesioAPIError) as e:
        c.get("/api/Workspaces")
    assert not isinstance(e.value, BearerRejected)
    assert classify(e.value)[0] == "auth_required"


# -- profiles: environment only, redacted ------------------------------------

def test_bearer_cannot_be_stored(store):
    with pytest.raises(UsageError):
        profiles.save_profile("p", _bearer())


def test_bearer_from_the_environment_backend_is_read(store):
    """The host writes the blob straight into the credential backend; get_profile reads it."""
    store.set_secret("procesio", "cred-platform", json.dumps(_bearer()))
    assert profiles.get_profile("platform")["token"] == TOKEN


def test_bearer_blob_without_token_is_refused(store):
    store.set_secret("procesio", "cred-platform", json.dumps({"type": "bearer"}))
    with pytest.raises(AuthError):
        profiles.get_profile("platform")


def test_public_view_hides_the_token(store):
    view = profiles.public_view(_bearer(), "platform")
    assert view["has_token"] is True
    assert TOKEN not in json.dumps(view)


def test_add_credential_offers_no_bearer_type():
    import argparse

    from tools.procesio.handlers import profile_admin
    p = argparse.ArgumentParser()
    profile_admin.ACTIONS["add-credential"].add_args(p)
    with pytest.raises(SystemExit):
        p.parse_args(["--name", "x", "--type", "bearer"])


# -- auth actions ------------------------------------------------------------

def _action_client(sess):
    return _client(_bearer(), sess)


def test_check_auth_reports_bearer_mode():
    sess = FakeSession(queue=[FakeResp(200, [{"id": 1}])])
    out = auth_actions.check_auth(_action_client(sess), None)
    assert out["authenticated"] is True and out["mode"] == "bearer"
    assert TOKEN not in json.dumps(out)


def test_check_auth_reports_a_rejected_token_without_raising():
    sess = FakeSession(queue=[FakeResp(401, {"message": "expired"})])
    out = auth_actions.check_auth(_action_client(sess), None)
    assert out["authenticated"] is False and out["status"] == 401
    assert TOKEN not in json.dumps(out)


def test_login_confirms_bearer_without_a_network_call():
    sess = FakeSession()
    out = auth_actions.login(_action_client(sess), None)
    assert out["mode"] == "bearer" and out["authenticated"] is True
    assert sess.calls == []
    assert TOKEN not in json.dumps(out)


def test_logout_on_bearer_calls_nothing(store):      # logout reads the token cache: never the real one
    sess = FakeSession()
    out = auth_actions.logout(_action_client(sess), None)
    assert sess.calls == []
    assert out["cleared_cached_token"] is False
