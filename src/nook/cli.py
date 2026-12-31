from __future__ import annotations

import argparse
import os
import sys
from importlib.metadata import version
from pathlib import Path

from nook import iterm, pointer
from nook.app import NookApp

NAME_WINDOW = "\x1b[22;0t\x1b]0;nook\x07"  # remember the current title, then set ours
RESTORE_WINDOW_NAME = "\x1b[23;0t"


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="nook", description="A two-pane terminal file browser with an editable preview."
    )
    parser.add_argument("path", nargs="?", default=".", help="folder to open, or a file to select")
    parser.add_argument(
        "--setup-iterm",
        action="store_true",
        help="make Cmd+S, Ctrl +/- and the icons work in iTerm2, then exit",
    )
    parser.add_argument("--version", action="version", version=version("nook"))
    options = parser.parse_args()

    if options.setup_iterm:
        print(f"Added an iTerm2 profile: {iterm.install()}\nDelete that file to undo.")
        return

    path = Path(os.path.abspath(Path(options.path).expanduser()))
    if not path.exists():
        parser.error(f"no such file or folder: {options.path}")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("needs an interactive terminal")
    folder, select = (path, None) if path.is_dir() else (path.parent, path)

    app = NookApp(folder, select)
    switch_profile = iterm.available()
    if switch_profile:
        print(iterm.enter_sequence(), end="")
    print(NAME_WINDOW, end="", flush=True)
    try:
        app.run()
    finally:
        print(pointer.reset_sequence(), end="", flush=True)
        if switch_profile:
            print(iterm.leave_sequence(), end="")
        print(RESTORE_WINDOW_NAME, end="", flush=True)
