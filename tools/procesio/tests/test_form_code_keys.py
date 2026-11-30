"""form-code-key per environment: one key per installation, never borrowed.

The platform encrypts a form's Data.code with a key that is the same on every workspace
of an installation and not guaranteed to match on another. A blob written with the
wrong installation's key is one the renderer cannot open, so the form goes blank. These
pin the lookup: a stored override first, then the legacy bare key for the default
environment only (the web platform's on-premise route), then the value the installation's
web app publishes (versioned for the Main-* installations, environments.json for a
client's), and otherwise an error that says where to read the value.
"""
from __future__ import annotations

import pytest

from tools.procesio import form_code_keys
from tools.procesio.dto.form import builder as fb
from tools.procesio.dto.form import code_cipher
from tools.procesio.errors import UsageError
from tools.procesio.handlers import form_code


@pytest.fixture
def registry(monkeypatch):
    """A fake environments.json with two client installations."""
    entries = {"Acme-PROD": {"name": "Acme-PROD"}, "Acme-QA": {"name": "Acme-QA"}}

    def get(name):
        if name in entries:
            return entries[name]
        raise UsageError(f"no PROCESIO environment named '{name}'")
    monkeypatch.setattr("tools.procesio.environments.get", get)
    return entries


@pytest.fixture
def store(monkeypatch, registry):
    """A fake Credential Manager for the procesio tool, with Main-PROD as default."""
    secrets: dict[str, str] = {}
    monkeypatch.setattr("tools._lib.creds.get_optional",
                        lambda tool, name: secrets.get(name) if tool == "procesio" else None)
    monkeypatch.setattr("tools.procesio.environments.get_default", lambda: "Main-PROD")
    known = {"internal-prod": "Main-PROD", "internal-qa": "Main-QA"}
    monkeypatch.setattr("tools.procesio.environments.canonical_name",
                        lambda name: known.get(str(name).lower()))
    return secrets


PUBLIC = form_code_keys.MAIN_PUBLIC_KEY


class _Client:
    def __init__(self, env_name):
        self.env = {"name": env_name}


def test_secret_name_carries_the_environment():
    assert form_code_keys.secret_name("Main-QA") == "form-code-key@Main-QA"


def test_procesio_installations_need_nothing_stored(store):
    for env in ("Main-PROD", "Main-QA", "Main-DEV", "internal-qa", None):    # names are canonicalised
        assert form_code_keys.key_for(env) == PUBLIC


def test_the_legacy_key_still_overrides_the_default_environment(store):
    """The web platform runs an on-premise installation under the default environment's name
    and hands that installation's key as the bare name: it has to win there."""
    store["form-code-key"] = "L"
    assert form_code_keys.key_for(None) == "L"
    assert form_code_keys.key_for("internal-prod") == "L"     # names are canonicalised
    assert form_code_keys.key_for("Main-QA") == PUBLIC       # never borrowed by another environment


def test_a_client_default_environment_still_reads_the_legacy_key(store, monkeypatch):
    monkeypatch.setattr("tools.procesio.environments.get_default", lambda: "Acme-PROD")
    store["form-code-key"] = "L"
    assert form_code_keys.key_for(None) == "L"
    assert form_code_keys.key_for("Acme-PROD") == "L"


def test_a_client_installation_reads_its_value_from_environments_json(store, registry):
    registry["Acme-QA"]["form_code_key"] = "A"
    store["form-code-key"] = "L"
    assert form_code_keys.key_for("Acme-QA") == "A"


def test_an_environment_key_wins_over_the_legacy_one(store):
    store["form-code-key"] = "L"
    store["form-code-key@Main-PROD"] = "P"
    assert form_code_keys.key_for("Main-PROD") == "P"


def test_another_environment_uses_its_own_key(store):
    store["form-code-key"] = "L"
    store["form-code-key@Main-QA"] = "Q"
    assert form_code_keys.key_for("Main-QA") == "Q"


def test_another_environment_never_borrows_the_default_key(store):
    """The one rule that keeps a form from going blank: no silent fallback."""
    store["form-code-key"] = "L"
    with pytest.raises(UsageError) as e:
        form_code_keys.key_for("Acme-QA")
    message = str(e.value)
    assert "set-credential.py procesio form-code-key@Acme-QA" in message
    assert "form_code_key" in message and "PASSWORD_KEY" in message
    assert "never used for another installation" in message


def test_form_get_and_set_code_use_the_clients_environment(store):
    store["form-code-key"] = "L"
    store["form-code-key@Main-QA"] = "Q"
    assert form_code._code_key(_Client("Main-QA")) == "Q"
    assert form_code._code_key(_Client("Main-PROD")) == "L"
    assert form_code._code_key(_Client("Main-DEV")) == PUBLIC


def test_form_create_encrypts_with_the_environments_key(store):
    store["form-code-key@Main-QA"] = "Q"
    blob = fb._build_code({"css": "a{color:red}"}, {"form_code_env": "Main-QA"})
    assert code_cipher.decrypt_code(blob, "Q")["CSS"] == "a{color:red}"


def test_form_create_refuses_to_encrypt_with_another_installations_key(store):
    store["form-code-key"] = "L"
    with pytest.raises(UsageError):
        fb._build_code({"css": "a{}"}, {"form_code_env": "Acme-QA"})


def test_form_create_works_on_procesio_installations_with_nothing_stored(store):
    blob = fb._build_code({"css": "a{color:red}"}, {"form_code_env": "Main-PROD"})
    assert code_cipher.decrypt_code(blob, PUBLIC)["CSS"] == "a{color:red}"


def test_the_form_context_records_the_environment():
    ctx = fb._prepare_ctx(_Client("Main-QA"), {"name": "F", "elements": []})
    assert ctx == {"form_code_env": "Main-QA"}


def test_a_key_stored_under_the_pre_rename_name_still_resolves(store):
    """No migration after the Internal-* -> Main-* rename: a form-code-key saved under the old
    env name is still found when the call asks for the new canonical env."""
    store["form-code-key@Internal-QA"] = "Q"
    assert form_code_keys.key_for("Main-QA") == "Q"
