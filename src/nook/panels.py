"""The two panels side by side, with a border between them that can be dragged."""

from __future__ import annotations

from textual import events
from textual.containers import Horizontal

from nook import settings
from nook.panel import Panel

SMALLEST = 20  # columns a panel can be dragged down to


class Panels(Horizontal):
    DEFAULT_CSS = "Panels { height: 1fr; }"

    def __init__(self, left: Panel, right: Panel) -> None:
        super().__init__(left, right)
        left.divider, right.divider = "right", "left"
        self._left = left
        self._share = settings.load_split()
        self._grabbed: int | None = None
        """How far the left panel's edge was from the mouse when the drag began."""
        self._moved = False

    def on_mount(self) -> None:
        self._place(self.app.size.width)

    def on_resize(self, event: events.Resize) -> None:
        self._place(event.size.width)

    def _place(self, width: int) -> None:
        smallest = min(SMALLEST, width // 2)
        self._left.styles.width = max(smallest, min(round(width * self._share), width - smallest))

    def pointer_at(self, x: int, y: int) -> str:
        return "ew-resize"  # only asked while dragging: otherwise the mouse is over a panel

    def _on_divider(self, event: events.MouseEvent) -> bool:
        return event.screen_x - self.region.x - self._left.size.width in (-1, 0)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button == 1 and self._on_divider(event):
            self._grabbed = self._left.size.width - event.screen_x
            self._moved = False
            self.capture_mouse()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._grabbed is None:
            return
        width = event.screen_x + self._grabbed
        if self._moved or width != self._left.size.width:
            self._moved = True
            self._share = width / self.size.width
            self._place(self.size.width)

    def on_mouse_up(self) -> None:
        if self._grabbed is None:
            return
        self._grabbed = None
        self.release_mouse()
        if self._moved:
            # What is on screen, rather than how far past the limit the mouse went.
            self._share = self._left.styles.width.value / self.size.width
            settings.save_split(self._share)

    def on_click(self, event: events.Click) -> None:
        if event.chain == 2 and self._on_divider(event):
            self._share = settings.DEFAULT_SPLIT
            self._place(self.size.width)
            settings.save_split(self._share)
