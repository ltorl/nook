"""Sort orders, and the macOS dates that ordinary file times don't include."""

from __future__ import annotations

import ctypes
import os
import struct
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from nook.files import Entry

SORTS = {
    "name": "Name",
    "size": "Size",
    "changed": "Recently changed",
    "added": "Recently added",
    "opened": "Recently opened",
}


def sort_entries(
    entries: list[Entry],
    sort: str,
    backwards: bool,
    value: Callable[[Entry], float | None],
) -> list[Entry]:
    """Names go A to Z with folders first. Everything else goes biggest or newest first, with
    folders and files mixed and unknown values last."""
    by_name = sorted(
        entries, key=lambda e: (e.name.lower(), e.name), reverse=backwards and sort == "name"
    )
    if sort == "name":
        return sorted(by_name, key=lambda e: not e.is_dir)
    values = {entry.path: value(entry) for entry in entries}
    known = [entry for entry in by_name if values[entry.path] is not None]
    unknown = [entry for entry in by_name if values[entry.path] is None]
    sign = 1 if backwards else -1
    return sorted(known, key=lambda e: sign * values[e.path]) + unknown


# --- date added ---


class _AttrList(ctypes.Structure):
    _fields_ = [
        ("count", ctypes.c_ushort),
        ("reserved", ctypes.c_ushort),
        *((name, ctypes.c_uint32) for name in ("common", "volume", "dir", "file", "fork")),
    ]


_ADDED_TIME = _AttrList(count=5, common=0x10000000)  # ATTR_CMN_ADDEDTIME
_NO_FOLLOW = 1
_libc = ctypes.CDLL(None) if sys.platform == "darwin" else None


def added_time(path: Path) -> float | None:
    """When an item arrived in its folder: Finder's "Date Added"."""
    if _libc is not None:
        buffer = ctypes.create_string_buffer(20)
        failed = _libc.getattrlist(
            os.fsencode(path),
            ctypes.byref(_ADDED_TIME),
            buffer,
            ctypes.c_size_t(len(buffer)),
            ctypes.c_ulong(_NO_FOLLOW),
        )
        if not failed:
            _, seconds, nanoseconds = struct.unpack("=Iqq", buffer.raw)
            return seconds + nanoseconds / 1e9
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return getattr(info, "st_birthtime", info.st_ctime)


# --- last opened ---


def opened_times(paths: list[Path]) -> dict[Path, float | None]:
    """When items were last opened, according to Spotlight. None means never, or not recorded.

    File access times are no use here: anything that reads a file changes them, us included.
    """
    result: dict[Path, float | None] = {}
    for start in range(0, len(paths), 200):
        result |= _ask_spotlight(paths[start : start + 200])
    return result


def _ask_spotlight(paths: list[Path]) -> dict[Path, float | None]:
    try:
        output = subprocess.run(
            ["mdls", "-raw", "-name", "kMDItemLastUsedDate", *paths],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        ).stdout
    except OSError:
        return dict.fromkeys(paths)
    answers = output.split("\0")
    if len(answers) != len(paths):
        # One missing file spoils the whole answer, so narrow it down.
        if len(paths) < 2:
            return dict.fromkeys(paths)
        half = len(paths) // 2
        return _ask_spotlight(paths[:half]) | _ask_spotlight(paths[half:])
    return {path: _parse(answer) for path, answer in zip(paths, answers, strict=True)}


def _parse(answer: str) -> float | None:
    try:
        return datetime.strptime(answer.strip(), "%Y-%m-%d %H:%M:%S %z").timestamp()
    except ValueError:
        return None
