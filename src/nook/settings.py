"""Choices remembered between runs."""

from __future__ import annotations

import json
import os
from contextlib import suppress
from pathlib import Path

from nook.sorting import SORTS

DEFAULT_SPLIT = 0.4


def settings_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "nook/settings.json"


def _load() -> dict:
    try:
        saved = json.loads(settings_file().read_text())
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _save(**changes: object) -> None:
    with suppress(OSError):  # not worth interrupting anyone over
        path = settings_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_load() | changes) + "\n")


def load_sort() -> tuple[str, bool]:
    """The last sort order and whether it was reversed. By name if there's nothing usable."""
    saved = _load()
    if saved.get("sort") not in list(SORTS):
        return "name", False
    return saved["sort"], saved.get("backwards") is True


def save_sort(sort: str, backwards: bool) -> None:
    _save(sort=sort, backwards=backwards)


def load_zoom() -> int:
    """How many points bigger than the terminal's own font size to be."""
    zoom = _load().get("zoom")
    return zoom if type(zoom) is int else 0


def save_zoom(zoom: int) -> None:
    _save(zoom=zoom)


def load_split() -> float:
    """The file list's share of the window's width."""
    split = _load().get("split")
    return split if isinstance(split, float) and 0 < split < 1 else DEFAULT_SPLIT


def save_split(split: float) -> None:
    _save(split=round(split, 4))
