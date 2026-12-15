"""Read and clear the OS clipboard, for secrets a person copies instead of typing.

Why this exists: a hidden prompt (getpass) on Windows does not paste. Ctrl+V there
inserts the control character U+0016 instead of the clipboard text, so a person who
pastes a password into the prompt stores a wrong one without any error, and the first
login fails. Reading the clipboard directly removes that trap and keeps the secret out
of the command line, the shell history and the process list.

Standard library only: ctypes on Windows, pbpaste/pbcopy on macOS, wl-paste/wl-copy,
xclip or xsel on Linux. A missing backend raises ClipboardError with what to install.
"""
from __future__ import annotations

import shutil
import subprocess
import sys


class ClipboardError(RuntimeError):
    """The clipboard could not be read or cleared on this machine."""


_CF_UNICODETEXT = 13


def _win_read() -> str:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not user32.OpenClipboard(None):
        raise ClipboardError("the clipboard is busy (another program holds it); try again")
    try:
        handle = user32.GetClipboardData(_CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _win_clear() -> None:
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    if not user32.OpenClipboard(None):
        raise ClipboardError("the clipboard is busy (another program holds it)")
    try:
        user32.EmptyClipboard()
    finally:
        user32.CloseClipboard()


def _first(*names: str) -> str | None:
    for n in names:
        if shutil.which(n):
            return n
    return None


def _unix_read() -> str:
    if sys.platform == "darwin":
        cmd = ["pbpaste"]
    else:
        tool = _first("wl-paste", "xclip", "xsel")
        if not tool:
            raise ClipboardError("no clipboard tool found: install wl-clipboard, xclip or xsel")
        cmd = {"wl-paste": ["wl-paste", "--no-newline"], "xclip": ["xclip", "-selection", "clipboard", "-o"],
               "xsel": ["xsel", "--clipboard", "--output"]}[tool]
    out = subprocess.run(cmd, capture_output=True, check=False)
    if out.returncode != 0:
        return ""
    return out.stdout.decode("utf-8", errors="replace")


def _unix_clear() -> None:
    if sys.platform == "darwin":
        subprocess.run(["pbcopy"], input=b"", check=False)
        return
    tool = _first("wl-copy", "xclip", "xsel")
    if not tool:
        raise ClipboardError("no clipboard tool found: install wl-clipboard, xclip or xsel")
    cmd = {"wl-copy": ["wl-copy", "--clear"], "xclip": ["xclip", "-selection", "clipboard", "-i"],
           "xsel": ["xsel", "--clipboard", "--clear"]}[tool]
    subprocess.run(cmd, input=b"", check=False)


def read_text() -> str:
    """The clipboard's text, or an empty string when it holds no text."""
    return _win_read() if sys.platform == "win32" else _unix_read()


def clear() -> None:
    """Empty the clipboard (the current item; Windows clipboard history keeps its own copy)."""
    _win_clear() if sys.platform == "win32" else _unix_clear()


def read_secret(label: str) -> str:
    """Read one secret from the clipboard: the text without a trailing line break.

    Refuses an empty clipboard and text that spans lines or holds control characters,
    which means something other than the secret was copied. Never puts the value in the
    error message.
    """
    raw = read_text()
    value = raw.rstrip("\r\n")
    if not value:
        raise ClipboardError(f"the clipboard holds no text: copy the {label} first, then run the command again")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ClipboardError(f"the clipboard text spans several lines or holds control characters, "
                             f"so it is not just the {label}: copy only the {label} and try again")
    return value
