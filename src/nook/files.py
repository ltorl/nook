"""Everything that touches the disk: listing, reading, saving, renaming, metadata."""

from __future__ import annotations

import grp
import os
import pwd
import re
import stat
import subprocess
import sys
import tarfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from textual.document._document import Document

from nook.icons import ALIASES

MAX_EDITABLE = 2_000_000
TRUNCATED_READ = 256_000
_DATALESS = 0x40000000  # macOS SF_DATALESS: an iCloud file that isn't downloaded


@dataclass(frozen=True)
class Entry:
    name: str
    path: Path
    is_dir: bool
    is_link: bool
    # Facts for sorting and the size column. They come and go while it stays the same item.
    size: int = field(default=0, compare=False)
    changed: int = field(default=0, compare=False)


def printable(text: str) -> str:
    """Swap control characters for visible symbols.

    File names and contents are untrusted: a raw escape byte would otherwise reach the terminal.
    Every replacement is one character, so offsets into the text stay valid.
    """
    if text.isprintable():
        return text
    return "".join(
        chr(0x2400 + ord(c)) if c < " " and c != "\t" else "\ufffd" if "\x7f" <= c <= "\x9f" else c
        for c in text
    )


def list_dir(path: Path, show_hidden: bool = True) -> list[Entry]:
    entries = []
    with os.scandir(path) as found:
        for item in found:
            if not show_hidden and item.name.startswith("."):
                continue
            try:
                is_dir = item.is_dir()
            except OSError:
                is_dir = False
            try:
                info = item.stat()
            except OSError:
                info = item.stat(follow_symlinks=False)  # a broken link
            entries.append(
                Entry(
                    item.name,
                    Path(item.path),
                    is_dir,
                    item.is_symlink(),
                    info.st_size,
                    info.st_mtime_ns,
                )
            )
    return sorted(entries, key=lambda e: (not e.is_dir, e.name.lower(), e.name))


def open_in_default_app(path: Path) -> str:
    """Open something the way double-clicking it in Finder does. Returns what went wrong, if anything."""
    command = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        result = subprocess.run([command, path], capture_output=True, text=True, check=False)
    except OSError as error:
        return error.strerror or str(error)
    if result.returncode == 0:
        return ""
    lines = result.stderr.strip().splitlines()
    return lines[0] if lines else "it couldn't be opened"


def move_to_trash(path: Path) -> str:
    """Move something to the Trash, from where Finder can put it back. Returns what went wrong.

    There is deliberately no fallback to deleting.
    """
    command = ["/usr/bin/trash"] if sys.platform == "darwin" else ["gio", "trash"]
    try:
        result = subprocess.run([*command, path], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return "this system has no trash command (macOS 15 or newer has one)"
    except OSError as error:
        return error.strerror or str(error)
    if result.returncode == 0 and not os.path.lexists(path):
        return ""
    reason = re.search(r'Code=-?\d+ "(.+?)" UserInfo', result.stderr)
    return reason[1] if reason else "the system refused"


def rename(entry: Entry, new_name: str) -> Path:
    """Rename within the same folder, never replacing something that already exists."""
    if not new_name.strip():
        raise ValueError("The name can't be empty")
    if "/" in new_name or "\0" in new_name or new_name in (".", ".."):
        raise ValueError(f"“{printable(new_name)}” isn't a valid name")
    target = entry.path.with_name(new_name)
    if os.path.lexists(target):
        # On a case-insensitive disk "readme" -> "README" finds itself; that one is fine.
        same = os.path.samestat(os.lstat(entry.path), os.lstat(target))
        if not (same and new_name.lower() == entry.name.lower()):
            raise ValueError(f"“{printable(new_name)}” already exists")
    os.rename(entry.path, target)
    return target


def moved(path: Path, old: Path, new: Path) -> Path:
    """Where a path ends up after `old` (itself or a folder above it) was renamed to `new`."""
    return new / path.relative_to(old) if path.is_relative_to(old) else path


# --- text ---------------------------------------------------------------------------------------


@dataclass
class TextFile:
    path: Path
    text: str
    encoding: str
    signature: tuple[int, int] | None
    """Modification time and size when read, used to notice changes made by other programs."""
    read_only: str = ""
    """Why the file can't be edited, or empty if it can."""


def signature(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_size


def read_text(path: Path) -> TextFile | None:
    """Read a file as text. None means it isn't text (or isn't a regular, local file)."""
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_flags", 0) & _DATALESS:
        return None
    truncated = info.st_size > MAX_EDITABLE
    with path.open("rb") as file:
        data = file.read(TRUNCATED_READ) if truncated else file.read()
    if b"\0" in data or data.startswith(b"%PDF-"):
        return None
    if truncated:
        data = data[: data.rfind(b"\n") + 1] or data

    encoding = "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"
    try:
        text = data.decode(encoding, errors="replace" if truncated else "strict")
    except UnicodeDecodeError:
        encoding = "latin-1"  # maps every byte to itself, so saving can't corrupt the rest
        text = data.decode(encoding)
        if any(c < " " and c not in "\t\n\r\f\x1b" for c in text):
            return None

    read_only = ""
    if truncated:
        read_only = "too large to edit, showing the start"
    elif not os.access(path, os.W_OK):
        read_only = "no write permission"
    elif Document(text).text != text:
        # The editor would silently normalise these on save.
        read_only = "mixed line endings"
    return TextFile(path, text, encoding, (info.st_mtime_ns, info.st_size), read_only)


def write_text(file: TextFile, text: str) -> None:
    data = text.encode(file.encoding)  # encode first: failing here leaves the file untouched
    with file.path.open("wb") as out:
        out.write(data)
    file.text = text
    file.signature = signature(file.path)


# --- metadata -----------------------------------------------------------------------------------

Row = tuple[str, str]


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{size} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    raise AssertionError


def _count(number: int, noun: str) -> str:
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def _date(timestamp: float) -> str:
    return time.strftime("%d %b %Y, %H:%M", time.localtime(timestamp))


def _owner(info: os.stat_result) -> str:
    try:
        user = pwd.getpwuid(info.st_uid).pw_name
    except KeyError:
        user = str(info.st_uid)
    try:
        group = grp.getgrgid(info.st_gid).gr_name
    except KeyError:
        group = str(info.st_gid)
    return f"{user}:{group}"


def is_archive(entry: Entry) -> bool:
    extension = entry.name.rpartition(".")[2]
    return not entry.is_dir and ALIASES.get(extension.lower(), extension.lower()) == "zip"


def _kind(entry: Entry, info: os.stat_result) -> str:
    if stat.S_ISLNK(info.st_mode):
        return "Broken link"
    if stat.S_ISDIR(info.st_mode):
        return "Folder"
    if not stat.S_ISREG(info.st_mode):
        return "Special file"
    extension = Path(entry.name).suffix[1:].upper()
    if is_archive(entry):
        return f"{extension} archive"
    return f"{extension} file" if extension else "File"


def metadata(entry: Entry) -> list[Row]:
    """The facts that are instant to look up."""
    link = os.lstat(entry.path)
    try:
        info = entry.path.stat()
    except OSError:
        info = link
    rows = [("Name", entry.name), ("Kind", _kind(entry, info))]
    if entry.is_link:
        rows.append(("Links to", os.readlink(entry.path)))
    if entry.is_dir:
        try:
            children = list_dir(entry.path)
        except OSError as error:
            rows.append(("Contains", error.strerror or "Can't be read"))
        else:
            folders = sum(child.is_dir for child in children)
            files = len(children) - folders
            rows.append(("Contains", f"{_count(folders, 'folder')}, {_count(files, 'file')}"))
    else:
        rows.append(("Size", human_size(info.st_size)))
    rows.append(("Modified", _date(info.st_mtime)))
    if created := getattr(info, "st_birthtime", None):
        rows.append(("Created", _date(created)))
    rows += [
        ("Permissions", stat.filemode(info.st_mode)),
        ("Owner", _owner(info)),
        ("Location", str(entry.path.parent)),
    ]
    return rows


def slow_metadata(entry: Entry, cancelled: Callable[[], bool]) -> list[Row]:
    """The facts that need a walk of the folder or a read of the archive."""
    if entry.is_dir:
        return _folder_size(entry.path, cancelled)
    if is_archive(entry):
        return _archive_contents(entry.path, cancelled)
    return []


def _folder_size(root: Path, cancelled: Callable[[], bool]) -> list[Row]:
    if Path.home().is_relative_to(root) or root == Path.home() / "Library":
        # Huge, and walking them makes macOS ask for access to Photos, Contacts and so on.
        return []
    measured = measure_folder(root, cancelled)
    if measured is None:
        return []
    note = "" if measured.complete else " (some folders can't be read)"
    size = human_size(measured.size)
    return [("Total size", f"{size} in {_count(measured.files, 'file')}{note}")]


@dataclass(frozen=True)
class FolderSize:
    size: int
    files: int
    complete: bool


def measure_folder(root: Path, cancelled: Callable[[], bool]) -> FolderSize | None:
    """Add up everything inside a folder. None if cancelled or the folder is gone."""
    size = files = 0
    complete = True
    try:
        device = os.stat(root).st_dev
    except OSError:
        return None
    pending = [os.fspath(root)]
    while pending:
        if cancelled():
            return None
        try:
            with os.scandir(pending.pop()) as found:
                for item in found:
                    info = item.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        if info.st_dev == device:
                            pending.append(item.path)
                    else:
                        size += info.st_size
                        files += 1
        except OSError:
            complete = False
    return FolderSize(size, files, complete)


def _archive_contents(path: Path, cancelled: Callable[[], bool]) -> list[Row]:
    files = folders = size = 0
    encrypted = False
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            return []
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                for member in archive.infolist():
                    folders += member.is_dir()
                    files += not member.is_dir()
                    size += member.file_size
                    encrypted |= bool(member.flag_bits & 1)
        else:
            with tarfile.open(path) as archive:
                for member in archive:
                    if cancelled():
                        return []
                    folders += member.isdir()
                    files += not member.isdir()
                    size += member.size
    except (tarfile.TarError, zipfile.BadZipFile, EOFError):
        return []  # a format we can't look inside; the basic facts still show
    except Exception as error:  # damaged archives raise all sorts (zlib, lzma, struct, ...)
        return [("Contents", f"Can't be read ({type(error).__name__})")]
    rows = [
        ("Contents", f"{_count(folders, 'folder')}, {_count(files, 'file')}"),
        ("Unpacked", human_size(size)),
    ]
    if size:
        rows.append(("Compressed", f"to {path.stat().st_size / size:.0%} of unpacked size"))
    if encrypted:
        rows.append(("Encrypted", "Yes"))
    return rows
