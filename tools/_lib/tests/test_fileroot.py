"""fileroot.py: the folder a call may read and write when a host sets AAT_FILE_ROOT."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from tools._lib import fileroot


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A file root with one file in it, and a folder beside it that a call must not reach."""
    inside = tmp_path / "root"
    (inside / "sub").mkdir(parents=True)
    (inside / "sub" / "in.json").write_text("{}", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("not for the caller", encoding="utf-8")
    monkeypatch.setenv(fileroot.ENV, str(inside))
    monkeypatch.chdir(outside)          # the current directory is NOT the root
    return Path(os.path.realpath(inside))


def link_folder(link: Path, target: Path) -> bool:
    """Make `link` lead to the folder `target`. A symbolic link where the system allows one, a
    junction on Windows otherwise (it needs no privilege and is followed the same way)."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32":
        import _winapi
        try:
            _winapi.CreateJunction(str(target), str(link))
            return True
        except OSError:
            return False
    return False


# --- no root: nothing changes -----------------------------------------------------------------

def test_without_a_root_every_value_is_returned_as_given(monkeypatch, tmp_path):
    monkeypatch.delenv(fileroot.ENV, raising=False)
    assert fileroot.root() is None and not fileroot.active()
    for value in ("a.json", "../up/a.json", str(tmp_path / "abs.json"), ""):
        assert fileroot.arg(value) == value
        assert fileroot.arg_or_stdin(value) == value
        assert fileroot.display(value) == value
    assert fileroot.resolve("../up/a.json") == Path("../up/a.json")
    assert fileroot.keyed_arg("VAR=../up/a.json") == "VAR=../up/a.json"
    result = {"saved": str(tmp_path / "abs.json")}
    assert fileroot.relative_names(result) is result


def test_an_empty_setting_is_no_root(monkeypatch):
    monkeypatch.setenv(fileroot.ENV, "   ")
    assert fileroot.root() is None


# --- inside the root --------------------------------------------------------------------------

def test_a_relative_path_is_taken_from_the_root_not_the_current_directory(root):
    assert fileroot.resolve("sub/in.json") == root / "sub" / "in.json"
    assert fileroot.resolve("out.png") == root / "out.png"          # a file that does not exist yet
    assert fileroot.resolve("new/deep/out.png") == root / "new" / "deep" / "out.png"
    assert not (Path.cwd() / "out.png").exists()


def test_an_absolute_path_inside_the_root_is_accepted(root):
    assert fileroot.resolve(str(root / "sub" / "in.json")) == root / "sub" / "in.json"
    assert fileroot.resolve(str(root)) == root


def test_dots_that_stay_inside_are_followed(root):
    assert fileroot.resolve("sub/../sub/in.json") == root / "sub" / "in.json"
    assert fileroot.resolve("./sub/./in.json") == root / "sub" / "in.json"


def test_a_link_that_stays_inside_is_followed(root):
    if not link_folder(root / "alias", root / "sub"):
        pytest.skip("this system makes neither a symbolic link nor a junction")
    assert fileroot.resolve("alias/in.json") == root / "sub" / "in.json"


# --- outside the root -------------------------------------------------------------------------

ESCAPES = ["../outside/secret.txt", "sub/../../outside/secret.txt", "..", "../root-neighbour/x"]


@pytest.mark.parametrize("given", ESCAPES)
def test_dots_that_leave_the_root_are_refused(root, given):
    with pytest.raises(fileroot.PathOutsideRoot) as refused:
        fileroot.resolve(given)
    assert refused.value.given == given


def test_an_absolute_path_outside_the_root_is_refused(root):
    outside = root.parent / "outside" / "secret.txt"
    assert outside.is_file()
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve(str(outside))
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve(str(root.parent))


def test_a_folder_whose_name_starts_like_the_root_is_not_the_root(root):
    neighbour = Path(str(root) + "-neighbour")
    neighbour.mkdir()
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve(str(neighbour / "x.json"))


def test_a_link_that_leads_out_is_refused_for_reading_and_for_a_new_file(root):
    if not link_folder(root / "way-out", root.parent / "outside"):
        pytest.skip("this system makes neither a symbolic link nor a junction")
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve("way-out/secret.txt")                  # an existing file behind the link
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve("way-out/new-file.txt")                # a file the call would create there
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve("way-out")


def test_a_file_link_that_leads_out_is_refused(root):
    try:
        os.symlink(root.parent / "outside" / "secret.txt", root / "looks-local.txt")
    except (OSError, NotImplementedError):
        pytest.skip("this system does not let this user make a symbolic link to a file")
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve("looks-local.txt")


@pytest.mark.parametrize("given", ["", "   ", "a\x00b"])
def test_a_value_that_is_no_path_is_refused(root, given):
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve(given)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path forms")
@pytest.mark.parametrize("given", [r"\Windows\win.ini", r"C:\Windows\win.ini", r"\\server\share\x.txt",
                                    r"\\?\C:\Windows\win.ini", "NUL", r"sub\CON", "COM1.txt"])
def test_windows_forms_that_do_not_stay_in_the_root_are_refused(root, given):
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.resolve(given)


def test_the_root_may_itself_be_reached_through_a_link(tmp_path, monkeypatch):
    real = tmp_path / "real-root"
    real.mkdir()
    if not link_folder(tmp_path / "linked-root", real):
        pytest.skip("this system makes neither a symbolic link nor a junction")
    monkeypatch.setenv(fileroot.ENV, str(tmp_path / "linked-root"))
    assert fileroot.resolve("a.json") == Path(os.path.realpath(real)) / "a.json"


def test_the_refusal_names_what_was_given_and_nothing_of_the_host(root):
    with pytest.raises(fileroot.PathOutsideRoot) as refused:
        fileroot.resolve("../outside/secret.txt")
    assert "../outside/secret.txt" in str(refused.value)
    assert str(root.parent) not in str(refused.value)


# --- the argument types -----------------------------------------------------------------------

def test_arg_returns_the_resolved_path_as_text(root):
    assert fileroot.arg("sub/in.json") == str(root / "sub" / "in.json")
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.arg("../outside/secret.txt")


def test_stdin_is_not_a_path(root):
    assert fileroot.arg_or_stdin("-") == "-"
    assert fileroot.arg_or_stdin("sub/in.json") == str(root / "sub" / "in.json")
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.arg_or_stdin("../outside/secret.txt")


def test_keyed_arg_resolves_the_path_part_only(root):
    assert fileroot.keyed_arg("Invoice=sub/in.json") == f"Invoice={root / 'sub' / 'in.json'}"
    assert fileroot.keyed_arg(" Invoice = sub/in.json ") == f" Invoice ={root / 'sub' / 'in.json'}"
    assert fileroot.keyed_arg("no-equals-sign") == "no-equals-sign"      # the handler refuses it
    assert fileroot.keyed_arg("Invoice=") == "Invoice="
    with pytest.raises(fileroot.PathOutsideRoot):
        fileroot.keyed_arg("Invoice=../outside/secret.txt")


def test_an_argument_parser_lets_the_refusal_through(root):
    """argparse turns a ValueError from a `type` into its own usage error. The refusal is not
    one, so it reaches the tool's error classifier with its own code."""
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=fileroot.arg, default="default-name.bin")
    assert parser.parse_args([]).out == str(root / "default-name.bin")   # a text default is resolved too
    assert parser.parse_args(["--out", "sub/x.bin"]).out == str(root / "sub" / "x.bin")
    with pytest.raises(fileroot.PathOutsideRoot):
        parser.parse_args(["--out", "../outside/x.bin"])


# --- how a result names a file ----------------------------------------------------------------

def test_a_result_names_a_file_relative_to_the_root(root):
    assert fileroot.display(root / "sub" / "in.json") == "sub/in.json"
    assert fileroot.display(str(root)) == "."
    outside = str(root.parent / "outside" / "secret.txt")
    assert fileroot.display(outside) == outside
    assert fileroot.display("already/relative.txt") == "already/relative.txt"


def test_relative_names_rewrites_exact_paths_and_leaves_the_rest(root):
    result = {"result": {"saved": str(root / "out" / "shot.png"),
                         "files": [str(root / "a.md"), "plain text"],
                         "count": 2, "note": f"wrote {root / 'a.md'} just now",
                         "neighbour": str(root) + "-neighbour" + os.sep + "x"}}
    named = fileroot.relative_names(result)
    assert named["result"]["saved"] == "out/shot.png"
    assert named["result"]["files"] == ["a.md", "plain text"]
    assert named["result"]["count"] == 2
    assert named["result"]["note"] == result["result"]["note"]          # a sentence is not a path
    assert named["result"]["neighbour"] == result["result"]["neighbour"]
    assert result["result"]["saved"] == str(root / "out" / "shot.png")  # the input is not changed
