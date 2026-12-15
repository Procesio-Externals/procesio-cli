"""save-session --plain-chrome: a login through an ordinary Chrome window, no real browser here."""
from __future__ import annotations

import pytest

from tools.web import api, sessions


class FakeProc:
    def __init__(self, argv):
        self.argv = argv
        self.exited = None

    def poll(self):
        return self.exited

    def wait(self, timeout=None):
        self.exited = 0
        return 0


def _run(isolated, page_lists, *, wait_seconds=600, state=None, monkeypatch=None):
    """Drive save_session_plain_chrome with a scripted list of page snapshots."""
    launched, exported, slept = [], [], []
    snaps = iter(page_lists)
    t = {"now": 0.0}

    def launcher(argv):
        p = FakeProc(argv)
        launched.append(p)
        return p

    def pages(port):
        try:
            return next(snaps)
        except StopIteration:
            return [{"type": "page", "url": "https://app.example.com/home"}]

    def export(port):
        exported.append(port)
        return state if state is not None else {"cookies": [{"name": "sid", "domain": "api.example.com"},
                                                            {"name": "g", "domain": ".google.com"}],
                                                "origins": []}

    def sleep(s):
        slept.append(s)
        t["now"] += s

    out = api.save_session_plain_chrome("mgr", "https://app.example.com/home", wait_seconds=wait_seconds,
                                        launcher=launcher, pages=pages, export=export, sleep=sleep,
                                        clock=lambda: t["now"])
    return out, launched, exported, slept


def _pages(*urls):
    return [{"type": "page", "url": u} for u in urls]


@pytest.fixture(autouse=True)
def _chrome(monkeypatch, tmp_path):
    exe = tmp_path / "chrome.exe"
    exe.write_text("")
    monkeypatch.setenv("AAT_CHROME_PATH", str(exe))


def test_login_watch_needs_a_visit_elsewhere_then_all_pages_back_home():
    w = api.LoginWatch("https://forms.example.app/x/app")
    assert w.done(["https://forms.example.app/x/app"]) is None             # before any sign-in
    assert w.done(["https://example.app/signin"]) is None
    assert w.done(["https://example.app/signin", "https://accounts.google.com/o/oauth2"]) is None
    assert w.done(["https://forms.example.app/x/app?path=/oferte", "about:blank"]) \
        == "https://forms.example.app/x/app?path=/oferte"
    assert w.done(["https://forms.example.app/a", "https://accounts.google.com/x"]) is None


def test_plain_chrome_launches_chrome_unautomated_and_saves_the_state(isolated_sessions):
    out, launched, exported, slept = _run(isolated_sessions, [
        None,                                                                 # Chrome still starting
        _pages("https://app.example.com/home"),
        _pages("https://login.example.com/signin"),
        _pages("https://login.example.com/signin", "https://accounts.google.com/signin"),
        _pages("https://app.example.com/home?ok=1"),
    ])
    argv = launched[0].argv
    assert argv[0].endswith("chrome.exe")
    assert any(a.startswith("--user-data-dir=") and a.endswith("mgr.chrome-login") for a in argv)
    assert any(a.startswith("--remote-debugging-port=") for a in argv)
    assert not any("enable-automation" in a for a in argv)
    assert argv[-1] == "https://app.example.com/home"
    assert out["login_detected"] is True and out["final_url"] == "https://app.example.com/home?ok=1"
    # the Google account's cookies are dropped: the session is for example.com only
    assert out["cookies_saved"] == 1 and out["cookie_domains"] == ["api.example.com"]
    assert len(exported) == 1 and 8 in slept                                 # settled before export
    assert sessions.load_state("mgr")["cookies"][0]["name"] == "sid"
    assert out["login_profile_removed"] is True
    assert not (isolated_sessions / "mgr.chrome-login").exists()


def test_plain_chrome_timeout_saves_what_is_there_and_says_so(isolated_sessions):
    out, _, exported, _ = _run(isolated_sessions, [_pages("https://login.example.com/signin")] * 100,
                               wait_seconds=10)
    assert out["login_detected"] is False and out["final_url"] is None
    assert len(exported) == 1


def test_plain_chrome_window_closed_early_is_an_error(isolated_sessions):
    launched = []

    def launcher(argv):
        p = FakeProc(argv)
        p.exited = 0
        launched.append(p)
        return p

    snaps = iter([_pages("https://login.example.com/signin"), None])
    with pytest.raises(api.BrowserError, match="closed before"):
        api.save_session_plain_chrome("mgr", "https://app.example.com/home", launcher=launcher,
                                      pages=lambda port: next(snaps), export=lambda port: {},
                                      sleep=lambda s: None, clock=lambda: 0.0)
    assert not (isolated_sessions / "mgr.chrome-login").exists()


def test_site_only_keeps_the_site_and_its_subdomains():
    state = {"cookies": [{"name": "a", "domain": "webapi.example.app"}, {"name": "b", "domain": ".example.app"},
                         {"name": "g", "domain": ".google.com"}, {"name": "x", "domain": "notexample.app"}],
             "origins": [{"origin": "https://forms.example.app", "localStorage": []},
                         {"origin": "https://accounts.google.com", "localStorage": []}]}
    out = api.site_only(state, "https://forms.example.app/x/app")
    assert [c["name"] for c in out["cookies"]] == ["a", "b"]
    assert [o["origin"] for o in out["origins"]] == ["https://forms.example.app"]
    assert api.site_domain("https://forms.example.app/x") == "example.app"


def test_plain_chrome_rejects_a_bad_wait(isolated_sessions):
    with pytest.raises(api.UsageError):
        api.save_session_plain_chrome("mgr", "https://x.test", wait_seconds=0)


def test_cli_refuses_plain_chrome_with_persistent(isolated_sessions):
    import argparse
    from tools.web.handlers import sessmgmt
    args = argparse.Namespace(name="mgr", url="https://x.test", channel=None, persistent=True,
                              wait_seconds=None, wait_until_url_excludes=None, plain_chrome=True)
    with pytest.raises(api.UsageError):
        sessmgmt.save_session(args)
