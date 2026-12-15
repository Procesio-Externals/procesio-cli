"""The file root: the one folder a call may read and write when a host sets AAT_FILE_ROOT.

On a person's machine a tool reads and writes wherever that person points it, and nothing here
changes that: with AAT_FILE_ROOT unset every function below returns what it was given. A host that
runs a tool for somebody else (a hosted server, one child per call) sets the variable to a folder
it made for that call. Then every path the caller names must end up inside that folder:

    a relative path   is taken from the root, not from the current directory;
    an absolute path  is accepted only when it is inside the root;
    `..`              is followed, and refused when it leaves the root;
    a symbolic link   is followed, and refused when it leads out of the root.

A refusal is `PathOutsideRoot`, which a tool reports as the error code `path_outside_root`.

HOW A TOOL USES IT
    An argument that is a path and nothing else takes `type=fileroot.arg` in its declaration, so
    the handler receives a path that is already inside the root and needs no check of its own.
    `fileroot.keyed_arg` does the same for a `NAME=PATH` argument, and `fileroot.arg_or_stdin`
    for one where `-` means standard input. An argument that can be a path OR something else
    (an id, raw JSON) cannot be converted when it is parsed: its handler calls `resolve` at the
    point where it decides the value is a path. A path that a handler builds itself from
    something the caller wrote (a file named inside a JSON document) goes through `resolve` too.

WHAT IT DOES NOT COVER
    Files the tool reads as part of itself (its own package data), and the state it keeps for
    itself (the user-data folder, lock files in the temp folder): no caller names those.
    The check is made when the path is resolved. Something that changes a link between the check
    and the use is not caught, so the root must be a folder only the call itself writes to.
"""
from __future__ import annotations

import os
from pathlib import Path

ENV = "AAT_FILE_ROOT"
CODE = "path_outside_root"
STDIN = "-"


class PathOutsideRoot(Exception):
    """The path a caller named does not resolve inside the file root. The message names the path
    as it was given, never where it resolved to: that would describe the host's disk."""

    def __init__(self, given: str):
        super().__init__(f"{given!r} is outside the folder this call may read and write")
        self.given = given


def root() -> Path | None:
    """The file root with links resolved, or None when no host set one."""
    raw = (os.environ.get(ENV) or "").strip()
    return Path(os.path.realpath(raw)) if raw else None


def active() -> bool:
    return root() is not None


def _is_device(path: Path) -> bool:
    """Windows reads a reserved name (NUL, CON, COM1, ...) as a device in any folder, so such a
    path is in no folder at all, whatever it looks like."""
    if os.name != "nt":
        return False
    reserved = getattr(os.path, "isreserved", None)
    if reserved is not None:                                    # Python 3.13 and later
        return bool(reserved(str(path)))
    from pathlib import PureWindowsPath
    return any(PureWindowsPath(part).is_reserved() for part in path.parts[1:])


def _inside(path: Path, base: Path) -> bool:
    here, there = os.path.normcase(str(path)), os.path.normcase(str(base))
    return here == there or here.startswith(there.rstrip("\\/") + os.sep)


def resolve(value) -> Path:
    """The path to use for `value`. Without a root: `value`, untouched. With one: the real path,
    inside the root, or PathOutsideRoot."""
    base = root()
    if base is None:
        return Path(value)
    given = os.fspath(value)
    if not given.strip() or "\x00" in given:
        raise PathOutsideRoot(given)
    # Joining keeps an absolute path as it is and, on Windows, lets a drive or a leading slash
    # replace the root's: every such path is then judged by where it really is.
    joined = base / given
    real = Path(os.path.realpath(joined))
    if not _inside(real, base) or _is_device(joined):
        raise PathOutsideRoot(given)
    return real


def arg(value: str) -> str:
    """argparse `type` of an argument that is a path."""
    return str(resolve(value)) if active() else value


def arg_or_stdin(value: str) -> str:
    """argparse `type` of an argument that is a path, or `-` for standard input."""
    return value if value == STDIN else arg(value)


def keyed_arg(value: str) -> str:
    """argparse `type` of a `NAME=PATH` argument: the path part is resolved. A value without `=`
    is returned as it is, for the handler to refuse with its own message."""
    if not active():
        return value
    name, sep, path = value.partition("=")
    if not sep or not path.strip():
        return value
    return f"{name}={resolve(path.strip())}"


def display(path) -> str:
    """How a result names a file: relative to the root, with forward slashes, when there is a
    root and the file is in it; otherwise the path as it is. A caller of a hosted tool can use
    the relative name and learns nothing about the host's disk from it."""
    base = root()
    text = os.fspath(path)
    if base is None or not os.path.isabs(text):
        return text
    real = Path(os.path.realpath(text))
    if not _inside(real, base):
        return text
    return Path(os.path.relpath(real, base)).as_posix()


def relative_names(result):
    """`result` with every string that is exactly a path inside the root replaced by its name
    relative to the root. Applied once to what an action returns, so no handler has to remember
    it. Without a root, `result` is returned untouched."""
    base = root()
    if base is None:
        return result
    prefix = os.path.normcase(str(base))

    def walk(value):
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, str) and os.path.normcase(value).startswith(prefix) \
                and "\n" not in value:
            return display(value)
        return value

    return walk(result)
