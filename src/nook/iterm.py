"""Make Cmd+S, zooming and the icons work in iTerm2.

iTerm2 keeps Cmd+S for its own "Save Contents" menu item, and a program can't change the font size.
We install an extra profile that is a copy of yours plus key mappings, a font for the icons and the
zoomed font size, switch the tab to it while running, and switch back on exit. iTerm2 applies
changes to the profile file right away, which is what makes zooming work. Your own profile is never
modified; deleting PROFILE_FILE undoes the whole thing.
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from nook import settings

PROFILE = "nook"
GUID = "nook-file-browser-profile"
PROFILE_FILE = Path.home() / "Library/Application Support/iTerm2/DynamicProfiles" / "nook.json"
SMALLEST, LARGEST = 6, 48

_SYMBOLS_FONT = "SymbolsNF"  # PostScript name of "Symbols Nerd Font"
_SEND_ESCAPE_SEQUENCE = 10
_CTRL, _SHIFT, _CMD, _KEYPAD = 0x40000, 0x20000, 0x100000, 0x200000


def _key(character: str, modifiers: int) -> str:
    return f"0x{ord(character):x}-0x{modifiers:x}"


def _send(character: str, modifiers: int) -> dict:
    """Pass a key on the way terminals with the kitty keyboard protocol do."""
    return {"Action": _SEND_ESCAPE_SEQUENCE, "Text": f"[{ord(character)};{modifiers}u"}


_KEYS = {_key("s", _CMD): _send("s", 9)}
for _modifier in (_CTRL, _CMD):
    _KEYS |= {
        _key("=", _modifier): _send("=", 5),
        _key("+", _modifier | _SHIFT): _send("=", 5),
        _key("+", _modifier | _KEYPAD): _send("=", 5),
        _key("-", _modifier): _send("-", 5),
        _key("-", _modifier | _KEYPAD): _send("-", 5),
        _key("0", _modifier): _send("0", 5),
    }


def install() -> Path:
    """Write the profile, at the remembered zoom."""
    parent_name = _current_profile() or "Default"
    parent = _read_profile(parent_name)
    profile = {
        "Name": PROFILE,
        "Guid": GUID,
        "Dynamic Profile Parent Name": parent_name,
        "Keyboard Map": parent.get("Keyboard Map", {}) | _KEYS,
        **_fonts(parent, settings.load_zoom()),
    }
    # Moved into place whole: iTerm2 watches the folder and complains about half a file. The
    # draft can't be in that folder, as iTerm2 would read it too.
    draft = settings.settings_file().with_name("iterm-profile.json")
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.write_text(json.dumps({"Profiles": [profile]}, indent=2) + "\n")
    PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(draft, PROFILE_FILE)
    return PROFILE_FILE


def zoom(step: int) -> float | None:
    """Make the text a point bigger or smaller, or 0 for normal, and remember it.

    Returns the font size, or None if the profile's font isn't known.
    """
    parent = _read_profile(_current_profile() or "Default")
    normal = _split_font(parent.get("Normal Font", ""))[1]
    if not normal:
        return None
    wanted = normal + settings.load_zoom() + step if step else normal
    size = max(SMALLEST, min(wanted, LARGEST)) if step else normal
    settings.save_zoom(round(size - normal))
    install()
    return size


@lru_cache
def _read_profile(name: str) -> dict:
    exported = subprocess.run(
        ["defaults", "export", "com.googlecode.iterm2", "-"], capture_output=True, check=False
    ).stdout
    try:
        profiles = plistlib.loads(exported).get("New Bookmarks", [])
    except plistlib.InvalidFileException:
        return {}
    return next((profile for profile in profiles if profile.get("Name") == name), {})


def _split_font(font: str) -> tuple[str, float]:
    """iTerm2 writes fonts as "Monaco 12"."""
    name, _, size = font.rpartition(" ")
    try:
        return name, float(size)
    except ValueError:
        return font, 0


def _fonts(parent: dict, zoom: int) -> dict:
    """Font settings that differ from the parent profile's: the zoom, and icons if it has none.

    iTerm2 doesn't find icons by itself when the main font lacks them: they show up as "?" boxes.
    """
    font, size = _split_font(parent.get("Normal Font", ""))
    if not size:
        return {}
    result: dict = {}
    if zoom:
        result["Normal Font"] = f"{font} {size + zoom:g}"
    if parent.get("Use Non-ASCII Font"):
        if zoom and (second := _split_font(parent.get("Non Ascii Font", "")))[1]:
            result["Non Ascii Font"] = f"{second[0]} {max(second[1] + zoom, 1):g}"
        return result
    installed = any(
        (fonts / "SymbolsNerdFont-Regular.ttf").exists()
        for fonts in (Path.home() / "Library/Fonts", Path("/Library/Fonts"))
    )
    if installed and "Nerd" not in font and "NF" not in font:
        result |= {
            "Use Non-ASCII Font": True,
            "Non Ascii Font": f"{_SYMBOLS_FONT} {size + zoom:g}",
        }
    return result


def _current_profile() -> str:
    name = os.environ.get("ITERM_PROFILE", "")
    return "" if name == PROFILE else name


def available() -> bool:
    return (
        os.environ.get("TERM_PROGRAM") == "iTerm.app"
        and "TMUX" not in os.environ
        and bool(_current_profile())
        and PROFILE_FILE.exists()
    )


def enter_sequence() -> str:
    return f"\x1b]1337;SetProfile={PROFILE}\x07"


def leave_sequence() -> str:
    return f"\x1b]1337;SetProfile={_current_profile()}\x07"


def cmd_s_works() -> bool:
    """Whether to tell the user about Cmd+S or Ctrl+S."""
    if "TMUX" in os.environ:
        return False
    return available() or os.environ.get("TERM_PROGRAM") == "ghostty" or "KITTY_PID" in os.environ
