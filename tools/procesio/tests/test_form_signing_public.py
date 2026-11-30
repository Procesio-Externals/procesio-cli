"""Public signing envelopes for an outside signer (handlers/form_signing_public.py).

What must hold: the public calls are anonymous (no cookie, no API key, no workspace header) and
carry the x-signing-token once it exists; the token goes to the credential store and never into
the output; a run that stops part way names what it created; the classes are right (send, start
and void irreversible).
"""
from __future__ import annotations

import json

import pytest

from agents._lib import reversibility
from tools.procesio import main
from tools.procesio.client import ProcesioClient
from tools.procesio.errors import ProcesioAPIError, SigningIncomplete, SigningTokenMissing, \
    UsageError
from tools.procesio.handlers import form_signing_public as fsp
from tools.procesio.tests.conftest import FakeResp, FakeSession

APIKEY = {"type": "apikey", "key": "N", "value": "V", "workspace_id": "WS1"}
FORM, EL, ENV, SUB = ("F1", "e1e1e1e1-0000-0000-0000-000000000001",
                      "aaaaaaaa-0000-0000-0000-00000000000e", "5ub5ub00-0000-0000-0000-000000000005")
TOKEN = "T" * 43
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


@pytest.fixture
def vault(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(fsp.creds, "set_secret", lambda t, n, v: store.__setitem__((t, n), v))
    monkeypatch.setattr(fsp.creds, "get_optional", lambda t, n: store.get((t, n)))
    monkeypatch.setattr(fsp.creds, "delete", lambda t, n: store.pop((t, n), None))
    return store


@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "contract.pdf"
    p.write_bytes(PDF)
    return p


def _form(**over) -> dict:
    form = {"id": FORM, "name": "Sign", "isPrivate": False, "status": 1, "state": True,
            "workspaceId": "WS1", "assignees": [], "customUrl": None,
            "data": {"elements": [{"id": EL, "type": "document-signing", "configs": [
                {"id": "c1", "key": "name", "value": "Contract"}]}]}}
    form.update(over)
    return form


def _envelope(status="DRAFT", row=0, **over) -> dict:
    env = {"id": ENV, "status": status, "rowVersion": row, "formTemplateId": FORM,
           "elementId": EL, "workspaceId": "WS1",
           "document": {"originalHash": "abc123"},
           "parties": [{"id": "p1", "firstName": "Ana", "lastName": "Pop", "status": "PENDING"}]}
    env.update(over)
    return env


class Public(FakeSession):
    """The anonymous side: answers by route, records every request."""

    def __init__(self, fail=None):
        super().__init__(responder=self.answer)
        self.fail = fail or {}

    def answer(self, method, url, kw):
        path = url.split("procesio.app", 1)[-1] if "procesio.app" in url else url
        key = (method, path.split("?")[0])
        for (m, frag), resp in self.fail.items():
            if m == method and frag in path:
                return resp
        if key == ("POST", "/api/form/signing/public/envelope"):
            return FakeResp(200, {"envelope": _envelope(), "accessToken": TOKEN})
        if method == "PUT":
            return FakeResp(200, _envelope(row=1))
        if method == "GET":
            return FakeResp(200, _envelope())
        if key == ("POST", "/api/Form"):
            return FakeResp(200, SUB)
        if path.startswith(f"/api/form/signing/public/envelope/{ENV}/send"):
            return FakeResp(200, _envelope("SENT", 1, sentOn="2026-11-30T10:00:00Z",
                                           expiresOn="2026-12-14T10:00:00Z"))
        return FakeResp(404, [{"statusCode": 710, "value": "not found"}])


def _run(action, argv, owner: FakeSession, public: Public, monkeypatch):
    monkeypatch.setattr(fsp, "_anon_session", lambda: public)
    return main.dispatch(
        action, argv,
        client_builder=lambda prof: ProcesioClient(profile=APIKEY, name="t", session=owner))


def _identity(call) -> list:
    return [k for k in (call["headers"] or {}) if k.lower() in fsp._IDENTITY_HEADERS]


# -- create -----------------------------------------------------------------------------------

def test_create_is_anonymous_and_keeps_the_token_out_of_the_output(vault, pdf, monkeypatch, capsys):
    owner, public = FakeSession(queue=[FakeResp(200, _form())]), Public()
    out = _run("form-signing-public-create", ["--form-id", FORM, "--pdf", str(pdf),
                                              "--first-name", "Ana", "--last-name", "Pop"],
               owner, public, monkeypatch)
    (create,) = public.calls
    assert create["method"] == "POST" and create["files"]["package"][1] == PDF
    assert create["data"] == {"formTemplateId": FORM, "workspaceId": "WS1", "elementId": EL,
                              "name": "contract.pdf", "firstName": "Ana", "lastName": "Pop"}
    assert _identity(create) == [] and "x-signing-token" not in create["headers"]
    assert vault == {("procesio", f"signing-token-{ENV}"): TOKEN}
    assert out["token_credential"] == f"agents-and-tools:procesio:signing-token-{ENV}"
    assert out["envelope_id"] == ENV and out["status"] == "DRAFT"
    assert out["original_hash"] == "abc123" and out["element_id"] == EL
    assert TOKEN not in json.dumps(out) and TOKEN not in capsys.readouterr().err


def test_create_with_spots_puts_them_for_the_one_party(vault, pdf, tmp_path, monkeypatch):
    spots = tmp_path / "spots.json"
    spots.write_text('[{"type": "SIGNATURE", "page": 1, "x": 0.1, "y": 0.76, "w": 0.3, "h": 0.08}]',
                     encoding="utf-8")
    public = Public()
    out = _run("form-signing-public-create", ["--form-id", FORM, "--pdf", str(pdf), "--first-name",
                                              "A", "--last-name", "P", "--spots-file", str(spots)],
               FakeSession(queue=[FakeResp(200, _form())]), public, monkeypatch)
    put = public.calls[1]
    assert put["method"] == "PUT" and put["headers"]["x-signing-token"] == TOKEN
    assert put["json"]["rowVersion"] == 0 and put["json"]["parties"] == []
    (spot,) = put["json"]["spots"]
    assert spot["partyId"] == "p1" and spot["required"] is True and spot["spotId"]
    assert out["spots"] == 1 and out["row_version"] == 1


@pytest.mark.parametrize("over,needle", [({"isPrivate": True}, "private"),
                                         ({"status": 0}, "not published"),
                                         ({"state": False}, "disabled")])
def test_create_refuses_a_form_that_cannot_take_a_public_envelope(over, needle, vault, pdf,
                                                                   monkeypatch):
    public = Public()
    with pytest.raises(UsageError, match=needle):
        _run("form-signing-public-create", ["--form-id", FORM, "--pdf", str(pdf), "--first-name",
                                            "A", "--last-name", "P"],
             FakeSession(queue=[FakeResp(200, _form(**over))]), public, monkeypatch)
    assert public.calls == []


def test_create_refuses_a_file_that_is_not_a_pdf(vault, tmp_path, monkeypatch):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"hello")
    with pytest.raises(UsageError, match="not a PDF"):
        _run("form-signing-public-create", ["--form-id", FORM, "--pdf", str(bad), "--first-name",
                                            "A", "--last-name", "P"],
             FakeSession(), Public(), monkeypatch)


# -- start ------------------------------------------------------------------------------------

def test_start_runs_create_submit_send_and_every_later_call_carries_the_token(vault, pdf,
                                                                               monkeypatch):
    public = Public()
    out = _run("form-signing-public-start", ["--form-id", FORM, "--pdf", str(pdf),
                                             "--first-name", "Ana", "--last-name", "Pop"],
               FakeSession(queue=[FakeResp(200, _form())]), public, monkeypatch)
    methods = [(c["method"], c["url"].split("procesio.app")[-1].split("?")[0]) for c in public.calls]
    assert methods == [("POST", "/api/form/signing/public/envelope"), ("POST", "/api/Form"),
                       ("GET", f"/api/form/signing/public/envelope/{ENV}"),
                       ("POST", f"/api/form/signing/public/envelope/{ENV}/send")]
    submit = public.calls[1]["json"]
    assert submit["pid"] == FORM and submit["chainStage"] == 1 and submit["workspaceId"] == "WS1"
    assert submit["data"] == {"valueMap": {EL: {"envelopeId": ENV, "status": "DRAFT",
                                                "signedFileId": None}}, "elements": []}
    send = public.calls[3]
    assert send["params"] == {"formId": SUB, "rowVersion": 0}
    assert all(_identity(c) == [] for c in public.calls)
    assert all(c["headers"].get("x-signing-token") == TOKEN for c in public.calls[2:])
    assert out["status"] == "SENT" and out["submission_id"] == SUB
    assert out["expires_on"] == "2026-12-14T10:00:00Z" and TOKEN not in json.dumps(out)


def test_start_stops_after_a_failed_submit_and_names_the_envelope(vault, pdf, monkeypatch):
    public = Public(fail={("POST", "/api/Form"): FakeResp(400, [{"statusCode": 502,
                                                                 "value": "bad form"}])})
    with pytest.raises(SigningIncomplete) as ei:
        _run("form-signing-public-start", ["--form-id", FORM, "--pdf", str(pdf), "--first-name",
                                           "A", "--last-name", "P"],
             FakeSession(queue=[FakeResp(200, _form())]), public, monkeypatch)
    d = ei.value.details
    assert d["failed_step"] == "submit" and d["created"]["envelope_id"] == ENV
    assert "submission_id" not in d["created"] and "delete-form-signing-public-envelope" in d["undo"]
    assert not any("/send" in c["url"] for c in public.calls)
    assert TOKEN not in json.dumps(d)


def test_start_after_a_failed_send_points_at_the_void(vault, pdf, monkeypatch):
    public = Public(fail={("POST", "/send"): FakeResp(409, [{"statusCode": 711, "value": "state"}])})
    with pytest.raises(SigningIncomplete) as ei:
        _run("form-signing-public-start", ["--form-id", FORM, "--pdf", str(pdf), "--first-name",
                                           "A", "--last-name", "P"],
             FakeSession(queue=[FakeResp(200, _form())]), public, monkeypatch)
    d = ei.value.details
    assert d["failed_step"] == "send" and d["created"]["submission_id"] == SUB
    assert d["undo"] == f"form-signing-public-void --submission-id {SUB}" and d["status"] == 409


# -- the token ---------------------------------------------------------------------------------

def test_a_missing_token_is_token_missing(vault, monkeypatch):
    with pytest.raises(SigningTokenMissing, match="returned once"):
        _run("form-signing-public-send", ["--envelope-id", ENV, "--submission-id", SUB],
             FakeSession(), Public(), monkeypatch)
    from tools.procesio import errors
    code, _, details, _ = errors.classify(SigningTokenMissing("x", {"credential": "c"}))
    assert code == "token_missing" and details == {"credential": "c"}


def test_a_public_call_holding_an_identity_is_refused_before_sending(vault, monkeypatch):
    class Jar(Public):
        cookies = {"__Host-procesio.access": "jwt"}

    vault[("procesio", fsp.token_secret(ENV))] = TOKEN
    public = Jar()
    with pytest.raises(UsageError, match="must be anonymous"):
        _run("form-signing-public-send", ["--envelope-id", ENV, "--submission-id", SUB],
             FakeSession(), public, monkeypatch)
    assert public.calls == []


def test_a_refused_token_says_so_without_printing_it(vault, monkeypatch):
    vault[("procesio", fsp.token_secret(ENV))] = TOKEN
    public = Public(fail={("GET", "/envelope/"): FakeResp(401, None)})
    with pytest.raises(ProcesioAPIError) as ei:
        _run("form-signing-public-send", ["--envelope-id", ENV, "--submission-id", SUB],
             FakeSession(), public, monkeypatch)
    assert ei.value.status == 401 and "x-signing-token was refused" in str(ei.value)
    assert TOKEN not in str(ei.value) and TOKEN not in json.dumps(ei.value.details)


# -- status and void (the owner's session) ------------------------------------------------------

def test_status_reads_with_the_owner_session(vault, monkeypatch):
    env = _envelope("COMPLETED", 3, completedOn="2026-11-30T11:00:00Z", formId=SUB,
                    document={"originalHash": "abc", "currentHash": "def",
                              "signedFileId": "file-1"},   # the owner read nests it (live)
                    parties=[{"firstName": "Ana", "lastName": "Pop", "status": "SIGNED",
                              "signedOn": "2026-11-30T11:00:00Z"}])
    owner, public = FakeSession(queue=[FakeResp(200, env)]), Public()
    out = _run("form-signing-public-status", ["--envelope-id", ENV], owner, public, monkeypatch)
    assert owner.calls[0]["url"].endswith(f"/api/form/signing/envelope/{ENV}")
    assert public.calls == []
    assert out["status"] == "COMPLETED" and out["current_hash"] == "def"
    assert out["signed_file_id"] == "file-1" and out["submission_id"] == SUB
    assert out["parties"] == [{"name": "Ana Pop", "email": None, "status": "SIGNED",
                               "signed_on": "2026-11-30T11:00:00Z", "decline_reason": None}]
    assert out["token_stored"] is False


def test_void_deletes_the_submission_then_the_token(vault, monkeypatch):
    vault[("procesio", fsp.token_secret(ENV))] = TOKEN
    submission = {"id": SUB, "data": json.dumps({"valueMap": {EL: {"envelopeId": ENV}}})}
    owner = FakeSession(queue=[FakeResp(200, submission), FakeResp(200, {}),
                               FakeResp(200, _envelope("VOIDED", 2))])
    out = _run("form-signing-public-void", ["--submission-id", SUB], owner, Public(), monkeypatch)
    assert [c["method"] for c in owner.calls] == ["GET", "DELETE", "GET"]
    assert owner.calls[1]["url"].endswith(f"/api/Form/{SUB}")
    assert out["envelope"]["status"] == "VOIDED" and out["envelope_id"] == ENV
    assert vault == {} and out["token_deleted"].endswith(ENV)


# -- classes ------------------------------------------------------------------------------------

@pytest.mark.parametrize("action,reversible", [
    ("form-signing-public-create", True), ("form-signing-public-submit", True),
    ("form-signing-public-send", False), ("form-signing-public-start", False),
    ("form-signing-public-void", False)])
def test_reversibility_classes(action, reversible):
    assert reversibility.classify("procesio", [action])["reversible"] is reversible
    assert reversibility.is_read_only("procesio", ["form-signing-public-status"]) is True


# -- review fixes (2026-11-30) ------------------------------------------------------------------

def test_a_failed_spots_put_names_the_envelope_and_how_to_discard_it(vault, pdf, tmp_path,
                                                                     monkeypatch):
    spots = tmp_path / "s.json"
    spots.write_text('[{"type": "SIGNATURE", "page": 1, "x": 0.1, "y": 0.7, "w": 0.3, "h": 0.1}]',
                     encoding="utf-8")
    for action in ("form-signing-public-create", "form-signing-public-start"):
        public = Public(fail={("PUT", "/envelope/"): FakeResp(409, [{"statusCode": 712}])})
        with pytest.raises(SigningIncomplete) as ei:
            _run(action, ["--form-id", FORM, "--pdf", str(pdf), "--first-name", "A",
                          "--last-name", "P", "--spots-file", str(spots)],
                 FakeSession(queue=[FakeResp(200, _form())]), public, monkeypatch)
        d = ei.value.details
        assert d["failed_step"] == "spots" and d["created"]["envelope_id"] == ENV
        assert d["undo"].startswith("delete-form-signing-public-envelope-by-id --id " + ENV)


def test_a_network_error_on_send_says_the_outcome_is_unknown(vault, pdf, monkeypatch):
    import requests

    class Flaky(Public):
        def answer(self, method, url, kw):
            if "/send" in url:
                raise requests.ConnectionError("reset by peer")
            return super().answer(method, url, kw)

    with pytest.raises(SigningIncomplete) as ei:
        _run("form-signing-public-start", ["--form-id", FORM, "--pdf", str(pdf), "--first-name",
                                           "A", "--last-name", "P"],
             FakeSession(queue=[FakeResp(200, _form())]), Flaky(), monkeypatch)
    d = ei.value.details
    assert d["failed_step"] == "send" and d["outcome"].startswith("unknown")
    assert d["undo"] == f"form-signing-public-void --submission-id {SUB}"


def test_a_cookie_the_server_sets_does_not_block_the_next_call(vault, pdf, monkeypatch):
    class Sticky(Public):
        def __init__(self):
            super().__init__()
            self.cookies = {}

        def answer(self, method, url, kw):
            self.cookies["ARRAffinity"] = "lb-node-3"      # a load balancer's affinity cookie
            return super().answer(method, url, kw)

    public = Sticky()
    out = _run("form-signing-public-start", ["--form-id", FORM, "--pdf", str(pdf),
                                             "--first-name", "A", "--last-name", "P"],
               FakeSession(queue=[FakeResp(200, _form())]), public, monkeypatch)
    assert out["status"] == "SENT" and public.trust_env is False


def test_public_calls_do_not_follow_redirects(vault, pdf, monkeypatch):
    seen = []

    class Watch(Public):
        def request(self, method, url, **kw):
            seen.append(kw.get("allow_redirects"))
            return super().request(method, url, **kw)

    _run("form-signing-public-create", ["--form-id", FORM, "--pdf", str(pdf), "--first-name",
                                        "A", "--last-name", "P"],
         FakeSession(queue=[FakeResp(200, _form())]), Watch(), monkeypatch)
    assert seen == [False]


def test_void_refuses_an_envelope_id_the_submission_does_not_hold(vault, monkeypatch):
    other = "bbbbbbbb-0000-0000-0000-00000000000f"
    vault[("procesio", fsp.token_secret(other))] = TOKEN
    submission = {"id": SUB, "data": json.dumps({"valueMap": {EL: {"envelopeId": ENV}}})}
    owner = FakeSession(queue=[FakeResp(200, submission)])
    with pytest.raises(UsageError, match="holds envelope"):
        _run("form-signing-public-void", ["--submission-id", SUB, "--envelope-id", other],
             owner, Public(), monkeypatch)
    assert [c["method"] for c in owner.calls] == ["GET"] and vault   # nothing deleted
