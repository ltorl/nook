"""The bordered panel both sides share: header, divider, body, and labels on the bottom edge."""

from __future__ import annotations

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from textual.reactive import reactive
from textual.strip import Strip
from textual.widget import Widget

from nook import theme


def fit_end(text: str, width: int) -> str:
    """Shorten from the left, keeping the end: the useful part of a path."""
    if cell_len(text) <= width:
        return text
    while text and cell_len(text) > width - 3:
        text = text[1:]
    return ("..." + text)[: max(width, 0)]


class Panel(Widget):
    # The border colour is this widget's `color`, so focus changes repaint it for free.
    DEFAULT_CSS = f"""
    Panel {{
        height: 1fr;
        layout: vertical;
        background: {theme.BG};
        color: {theme.BORDER};
        &:focus-within {{ color: {theme.BORDER_ACTIVE}; }}
        & > .body {{ margin: 3 1 1 1; width: 1fr; height: 1fr; }}
    }}
    """

    icon: reactive[tuple[str, str]] = reactive(("", theme.HEADER_ICON))
    title: reactive[str] = reactive("")
    unsaved: reactive[bool] = reactive(False)
    labels: reactive[tuple[str, ...]] = reactive(())

    ALLOW_SELECT = False

    divider = ""
    """The side ("left" or "right") that can be dragged to resize the panels."""

    def on_divider(self, x: int) -> bool:
        return (self.divider == "left" and x == 0) or (
            self.divider == "right" and x == self.size.width - 1
        )

    def pointer_at(self, x: int, y: int) -> str:
        return "ew-resize" if self.on_divider(x) else "default"

    def render_line(self, y: int) -> Strip:
        width, height = self.size
        inner = width - 2
        if inner < 1:
            return Strip.blank(width)
        border = self.rich_style
        if y == 0:
            segments = [Segment("╭" + "─" * inner + "╮", border)]
        elif y == 1:
            segments = [Segment("│", border), *self._header(inner), Segment("│", border)]
        elif y == 2:
            segments = [Segment("├" + "─" * inner + "┤", border)]
        elif y == height - 1:
            segments = [Segment("╰" + self._footer(inner) + "╯", border)]
        else:
            segments = [Segment("│" + " " * inner + "│", border)]
        return Strip(segments).adjust_cell_length(width, border)

    def _header(self, width: int) -> Strip:
        background = Style(bgcolor=theme.BG)
        glyph, colour = self.icon
        marker = " ●" if self.unsaved else ""
        path = fit_end(self.title, width - 4 - len(marker))
        return Strip(
            [
                Segment(f" {glyph} ", background + Style(color=colour)),
                Segment(path, background + Style(color=theme.HEADER_PATH)),
                Segment(marker, background + Style(color=theme.UNSAVED)),
            ]
        ).adjust_cell_length(width, background)

    def _footer(self, width: int) -> str:
        labels = list(self.labels)
        while labels:
            text = "─".join(f"┤{label}├" for label in labels)
            if cell_len(text) < width:
                return "─" * (width - cell_len(text) - 1) + text + "─"
            labels.pop(0)
        return "─" * width
