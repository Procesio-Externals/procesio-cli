"""Importing the entry point is not running it.

`main.py` of the procesio tool, and of the procesio agent, runs itself again under the framework's
.venv when another interpreter started it. That is right for the program and wrong for an import:
a host that imports `dispatch` (a hosted server with a warm parent, a script, a test) must not be
replaced by the CLI, least of all by one that exits 0 having done nothing.

The framework's .venv is faked here: the path is made to exist, and the process it would start is
recorded and never started."""
from __future__ import annotations

import importlib.util
import pathlib
import runpy
import subprocess
import sys

import pytest

FRAMEWORK_ROOT = pathlib.Path(__file__).resolve().parents[3]
ENTRY_POINTS = {
    "tool": FRAMEWORK_ROOT / "tools" / "procesio" / "main.py",
    "agent": FRAMEWORK_ROOT / "agents" / "procesio" / "main.py",
}
VENV_PY = (FRAMEWORK_ROOT / ".venv" / "Scripts" / "python.exe" if sys.platform == "win32"
           else FRAMEWORK_ROOT / ".venv" / "bin" / "python")


class _Finished:
    returncode = 7


@pytest.fixture
def another_interpreter(monkeypatch, tmp_path):
    """This process is not the framework's .venv, and that .venv exists. Returns the list of
    processes the code under test tried to start. Both halves are faked, because a checkout with its
    own .venv (a fresh clone, CI) runs these tests from it."""
    started = []
    real_exists = pathlib.Path.exists

    def exists(self, *args, **kwargs):
        return True if self == VENV_PY else real_exists(self, *args, **kwargs)

    def run(argv, *args, **kwargs):
        started.append([str(a) for a in argv])
        return _Finished()

    monkeypatch.setattr(pathlib.Path, "exists", exists)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.delenv("AAT_NO_VENV_REEXEC", raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "another-python.exe"))
    return started


def _import_as_library(path: pathlib.Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("which", sorted(ENTRY_POINTS))
def test_an_import_starts_no_process_and_does_not_exit(another_interpreter, monkeypatch, which):
    # The arguments of the importing program are not the tool's: the import must not read them.
    monkeypatch.setattr(sys, "argv", ["some-host-program", "its-own-argument"])
    module = _import_as_library(ENTRY_POINTS[which], f"procesio_{which}_as_library")
    assert another_interpreter == []
    assert callable(module.dispatch) and module.ACTIONS


@pytest.mark.parametrize("which", sorted(ENTRY_POINTS))
def test_the_program_still_runs_again_under_the_venv(another_interpreter, monkeypatch, which):
    path = ENTRY_POINTS[which]
    monkeypatch.setattr(sys, "argv", [str(path), "some-action", "--flag"])
    with pytest.raises(SystemExit) as exit_:
        runpy.run_path(str(path), run_name="__main__")
    assert exit_.value.code == _Finished.returncode       # the child's exit code is passed on
    assert another_interpreter == [[str(VENV_PY), str(path), "some-action", "--flag"]]


def test_a_host_can_run_the_program_under_its_own_interpreter(another_interpreter, monkeypatch, capsys):
    path = ENTRY_POINTS["tool"]
    monkeypatch.setenv("AAT_NO_VENV_REEXEC", "1")
    monkeypatch.setattr(sys, "argv", [str(path), "--help"])
    with pytest.raises(SystemExit) as exit_:
        runpy.run_path(str(path), run_name="__main__")
    assert exit_.value.code == 0 and another_interpreter == []
    assert "list-processes" in capsys.readouterr().err   # it ran here: the action list is this process's
