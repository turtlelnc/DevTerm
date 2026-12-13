"""Read and write the operating system clipboard without third-party modules."""

import base64
import os
from pathlib import Path
import shutil
import subprocess
import sys

# The clipboard helpers must never delay the editor for long.
TIMEOUT = 4
_reader = None


def _run(command, data=None):
    try:
        result = subprocess.run(
            command, input=data, capture_output=True, timeout=TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _decode(data):
    if not data:
        return ""
    for encoding in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _shell(name):
    return shutil.which(name)


def _windows_read():
    """Read the clipboard through the Win32 API, which is instant and flashes no window."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    for _ in range(6):
        if user32.OpenClipboard(None):
            break
    else:
        return None
    try:
        handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    except OSError:
        return None
    finally:
        user32.CloseClipboard()


def reader_command():
    """Return the command that prints the clipboard, or None when unavailable."""
    global _reader
    if _reader is not None:
        return _reader or None
    candidates = []
    if os.name == "nt":
        _reader = _windows_read
        return _reader
        for shell in ("powershell", "pwsh"):
            if _shell(shell):
                candidates.append([shell, "-NoProfile", "-NonInteractive", "-Command",
                                   "Get-Clipboard -Raw"])
                break
    elif sys.platform == "darwin":
        candidates.append(["/usr/bin/pbpaste"])
    else:
        if _shell("wl-paste"):
            candidates.append(["wl-paste", "--no-newline"])
        if _shell("xclip"):
            candidates.append(["xclip", "-selection", "clipboard", "-o"])
        if _shell("xsel"):
            candidates.append(["xsel", "--clipboard", "--output"])
    for command in candidates:
        if _run(command) is not None:
            _reader = command
            return command
    _reader = []
    return None


def read_clipboard():
    """Return the clipboard text, or None when the platform cannot provide it."""
    command = reader_command()
    if command is None:
        return None
    if callable(command):
        text = command()
        if text is None:
            return None
        return text.replace("\r\n", "\n").replace("\r", "\n")
    data = _run(command)
    if data is None:
        return None
    return _decode(data).replace("\r\n", "\n").replace("\r", "\n")


def write_clipboard(text):
    """Copy text to the clipboard, returning True when a system helper accepted it."""
    if os.name == "nt":
        clip = _shell("clip") or _shell("clip.exe")
        if clip and _run([clip], text.encode("utf-16")) is not None:
            return True
    elif sys.platform == "darwin":
        if Path("/usr/bin/pbcopy").exists() and _run(["/usr/bin/pbcopy"], text.encode("utf-8")) is not None:
            return True
    else:
        for command in (["wl-copy"], ["xclip", "-selection", "clipboard", "-i"],
                        ["xsel", "--clipboard", "--input"]):
            if _shell(command[0]) and _run(command, text.encode("utf-8")) is not None:
                return True
    return False


def osc52(text):
    """Return the escape sequence that stores text in the terminal clipboard."""
    payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return f"\x1b]52;c;{payload}\x07"
