"""add-credential reads a secret from the clipboard and refuses a Ctrl+V pasted into the hidden prompt.

On Windows, getpass does not paste: Ctrl+V inserts U+0016, so a pasted password used to be stored
wrong without any error and the first login failed ("Authentication token is null!"). The
clipboard options read the text directly and clear the clipboard after saving. No test touches
the real clipboard or the OS credential store.
"""
from __future__ import annotations

import argparse

import pytest

from tools._lib import clipboard
from tools.procesio.errors import UsageError
from tools.procesio.handlers import profile_admin


@pytest.fixture
def saved(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(profile_admin.profiles, "save_profile", lambda name, blob: store.__setitem__(name, blob))
    monkeypatch.setattr(profile_admin.profiles, "set_default", lambda name: None)
    monkeypatch.setattr(profile_admin.profiles, "get_default", lambda: "account")
    return store


@pytest.fixture
def clip(monkeypatch):
    state = {"text": "", "cleared": 0}
    monkeypatch.setattr(clipboard, "read_text", lambda: state["text"])

    def _clear():
        state["cleared"] += 1
        state["text"] = ""
    monkeypatch.setattr(clipboard, "clear", _clear)
    return state


def _args(argv):
    p = argparse.ArgumentParser()
    profile_admin._add_args(p)
    return p.parse_args(argv)


def test_userpass_password_comes_from_the_clipboard_and_the_clipboard_is_cleared(saved, clip):
    clip["text"] = "s3cret-Pass\r\n"
    out = profile_admin.add_credential(_args(["--name", "seller", "--type", "userpass",
                                              "--username", "a@example.com", "--password-from-clipboard"]))
    assert saved["seller"]["password"] == "s3cret-Pass"
    assert saved["seller"]["username"] == "a@example.com"
    assert out["clipboard_cleared"] is True and clip["cleared"] == 1
    assert "s3cret" not in str(out)


def test_apikey_value_comes_from_the_clipboard(saved, clip):
    clip["text"] = "VALUE-123"
    out = profile_admin.add_credential(_args(["--name", "k", "--type", "apikey", "--key", "N",
                                              "--value-from-clipboard", "--workspace-id", "WS"]))
    assert saved["k"]["value"] == "VALUE-123" and saved["k"]["key"] == "N"
    assert out["clipboard_cleared"] is True


def test_an_empty_clipboard_saves_nothing(saved, clip):
    clip["text"] = ""
    with pytest.raises(UsageError, match="no text"):
        profile_admin.add_credential(_args(["--name", "s", "--type", "userpass", "--username", "a@example.com",
                                            "--password-from-clipboard"]))
    assert saved == {} and clip["cleared"] == 0


def test_a_clipboard_with_several_lines_is_not_taken_for_a_password(saved, clip):
    clip["text"] = "user@example.com\nhunter2"
    with pytest.raises(UsageError) as e:
        profile_admin.add_credential(_args(["--name", "s", "--type", "userpass", "--username", "a@example.com",
                                            "--password-from-clipboard"]))
    assert "hunter2" not in str(e.value)
    assert saved == {}


def test_the_clipboard_flag_must_match_the_profile_type(saved, clip):
    clip["text"] = "x"
    with pytest.raises(UsageError):
        profile_admin.add_credential(_args(["--name", "s", "--type", "apikey", "--key", "N",
                                            "--password-from-clipboard"]))
    with pytest.raises(UsageError):
        profile_admin.add_credential(_args(["--name", "s", "--type", "userpass", "--username", "a@example.com",
                                            "--value-from-clipboard"]))


def test_ctrl_v_typed_into_the_hidden_prompt_is_refused(saved, monkeypatch):
    monkeypatch.setattr(profile_admin.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(profile_admin.getpass, "getpass", lambda prompt="": "\x16")
    with pytest.raises(UsageError, match="control character"):
        profile_admin.add_credential(_args(["--name", "s", "--type", "userpass", "--username", "a@example.com"]))
    assert saved == {}


def test_keep_clipboard_lets_a_second_profile_take_the_same_secret(saved, clip):
    clip["text"] = "shared-pass"
    first = profile_admin.add_credential(_args(["--name", "a", "--type", "userpass", "--username", "a@example.com",
                                                "--password-from-clipboard", "--keep-clipboard"]))
    second = profile_admin.add_credential(_args(["--name", "b", "--type", "userpass", "--username", "b@example.com",
                                                 "--password-from-clipboard"]))
    assert saved["a"]["password"] == saved["b"]["password"] == "shared-pass"
    assert first["clipboard_cleared"] is False and second["clipboard_cleared"] is True
    assert clip["cleared"] == 1


def test_read_secret_strips_only_the_trailing_line_break(monkeypatch):
    monkeypatch.setattr(clipboard, "read_text", lambda: "  spaced pass  \n")
    assert clipboard.read_secret("password") == "  spaced pass  "
