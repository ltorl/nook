"""The mouse pointer.

A hand over things to click, an I-beam over text, a double arrow over the border to drag, and an
arrow elsewhere.
"""

from __future__ import annotations

import os

from textual.screen import Screen
from textual.scrollbar import ScrollBar, ScrollBarCorner

# iTerm2 knows only the old X11 names and ignores the standard ones, leaving the I-beam everywhere.
_ITERM_NAMES = {
    "default": "left_ptr",
    "pointer": "hand2",
    "text": "xterm",
    "wait": "watch",
    "ew-resize": "sb_h_double_arrow",
}


def _in_iterm() -> bool:
    return os.environ.get("TERM_PROGRAM") == "iTerm.app"


def shape_name(shape: str) -> str:
    return _ITERM_NAMES.get(shape, "left_ptr") if _in_iterm() else shape


def reset_sequence() -> str:
    """Hand the pointer back to the terminal. For iTerm2 that's an empty name."""
    return f"\x1b]22;{'' if _in_iterm() else 'text'}\x07"


class PointerScreen(Screen):
    """A screen that lets widgets choose a pointer per spot, with `pointer_at(x, y)`.

    Widgets without that method use the `pointer` style, as usual in Textual.
    """

    def update_pointer_shape(self) -> None:
        widget = self.app.mouse_over
        if isinstance(widget, ScrollBar | ScrollBarCorner):
            self._pointer_shape = "default"
        elif self._selecting or not hasattr(widget, "pointer_at"):
            super().update_pointer_shape()
        else:
            spot = self.app.mouse_position - widget.region.offset
            self._pointer_shape = widget.pointer_at(spot.x, spot.y)

    def on_screen_resume(self) -> None:
        # Each screen remembers its own shape, but the terminal has only one.
        self.app._set_pointer_shape(self._pointer_shape)
